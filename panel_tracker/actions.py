"""Turn the suite's findings into one prioritised to-do list: who does what, by when, with what at stake.

Order: releases already past their release-by date (most overdue first), then money on hold
(largest first), then releases coming due (soonest first), then everything else.
Findings about the same panel for the same person are merged into one action.
"""

from __future__ import annotations

from collections import defaultdict

from pydantic import BaseModel

from .schema import AgentResult, Citation, Finding, HumanRole


class Action(BaseModel):
    rank: int
    role: HumanRole | None
    panel_id: str | None
    do: str  # what the person should do, in one or more sentences
    due: str | None  # YYYY-MM-DD, "now", or None
    days_left: int | None  # negative = already late
    money_on_hold: float | None  # invoice amount held or rejected until this is resolved
    why: list[str]
    finding_ids: list[str]
    citations: list[Citation]


def _money(res: AgentResult, f: Finding) -> float:
    st = res.panels.get(f.panel_id) if f.panel_id else None
    if f.agent != "invoice" or st is None or st.billing is None:
        return 0.0
    return sum(ln["amount"] or 0 for ln in st.billing.detail.get("lines", [])
               if ln["finding_id"] == f.id and ln["decision"] != "APPROVE")


def build(res: AgentResult) -> list[Action]:
    groups: dict[tuple, list[Finding]] = defaultdict(list)
    for f in res.findings:
        if f.needs_human:
            groups[(f.human_role, f.panel_id or f.id)].append(f)

    actions = []
    for (role, _), fs in groups.items():
        pid = fs[0].panel_id
        rel = res.panels[pid].release if pid in res.panels else None
        slack = rel.detail.get("slack_days") if rel and any(f.check == "release" for f in fs) else None
        hold = next((res.panels[pid].readiness.detail for f in fs if f.check == "readiness" and f.status == "EARLY"), None)
        money = sum(_money(res, f) for f in fs) or None
        due = ("now" if (slack is not None and slack < 0) or money else
               rel.detail.get("release_by") if slack is not None else hold["ask_by"] if hold else None)
        if slack is None and hold:  # a release deadline on the same panel always comes first
            slack = hold["ask_days_left"]
        ask_fs = [f for f in fs if not (f.agent == "invoice" and any(g.agent == "receiving" for g in fs))]
        asks = list(dict.fromkeys(f.question_for_human or f.suggested_action or f.reason for f in ask_fs))
        do = " ".join(asks)
        if money:
            do += f" USD {money:,.0f} is on hold until this is resolved."
        cits = list({(c.file, c.page, c.quote): c for f in fs for c in f.citations}.values())
        actions.append(Action(rank=0, role=role, panel_id=pid, do=do, due=due, days_left=slack, money_on_hold=money,
                              why=[f.reason for f in fs], finding_ids=[f.id for f in fs], citations=cits))

    def key(a: Action):
        if a.days_left is not None and a.days_left < 0:
            return (0, a.days_left)
        if a.money_on_hold:
            return (1, -a.money_on_hold)
        if a.days_left is not None:
            return (2, a.days_left)
        return (3, 0)

    actions.sort(key=key)
    for i, a in enumerate(actions, 1):
        a.rank = i
    return actions


def render(actions: list[Action]) -> str:
    out = []
    for a in actions:
        when = ("" if a.due is None else " [overdue]" if a.days_left is not None and a.days_left < 0 else
                " [today]" if a.due == "now" else f" [by {a.due}, {a.days_left}d]")
        out.append(f"{a.rank:>2}. ({a.role or 'review'}) {a.panel_id or '-'}{when}: {a.do}")
    return "\n".join(out)
