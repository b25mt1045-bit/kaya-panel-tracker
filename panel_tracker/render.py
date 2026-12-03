"""Markdown views of results, so a chat host shows clean tables and cited quotes instead of raw JSON.

Pure formatting of data the agents already produced: no model calls.
"""

from __future__ import annotations

from collections import Counter

from .actions import Action
from .schema import AgentResult, Finding, PanelState

# green = done/fine, yellow = needs attention, red = problem, white = not started yet
DOT = {
    "RELEASABLE": "🟢", "ON_TRACK": "🟢", "COMPLIES": "🟢", "RECEIVED": "🟢", "READY": "🟢", "OK": "🟢",
    "ON_HOLD": "🟡", "AT_RISK": "🟡", "RECEIVED_WITH_EXCEPTION": "🟡", "PARTIALLY_RECEIVED": "🟡",
    "SHIPPED_NOT_RECEIVED": "🟡", "MISSING": "🟡", "EARLY": "🟡", "UNKNOWN": "🟡", "UNCERTAIN": "🟡",
    "NOT_SUBMITTED": "🔴", "DEVIATES": "🔴", "COMMITTED_NOT_RELEASED": "🔴", "RECEIVED_NOT_SHIPPED": "🔴",
    "BILLED_BEFORE_ALLOWED": "🔴", "DUPLICATE": "🔴", "PRICE_MISMATCH": "🔴", "QTY_MISMATCH": "🔴",
    "OVER_PO_TOTAL": "🔴", "MISSING_EVIDENCE": "🔴",
    "NOT_COMMITTED": "⚪", "NOT_SHIPPED": "⚪",
}
ROLE = {"buyer": "Buyer", "engineer": "Engineer", "site_receiver": "Site receiver", "accounts_payable": "Accounts payable"}


def label(status: str | None) -> str:
    if not status:
        return "–"
    return f"{DOT.get(status, '')} {status.replace('_', ' ').lower()}".strip()


def _cell(text: str) -> str:
    return str(text).replace("|", "\\|").replace("\n", " ")


# shortcut: all our POs are priced in USD; read the currency from the PO header if others appear
def _money(x: float | None) -> str:
    return f"USD {x:,.0f}" if x else ""


def actions_md(todo: list[Action], project: str, as_of: str | None) -> str:
    held = sum(a.money_on_hold or 0 for a in todo)
    overdue = sum(1 for a in todo if a.days_left is not None and a.days_left < 0)
    out = [f"### What to do today: {project}" + (f" (as of {as_of})" if as_of else ""),
           f"**{len(todo)} actions · {_money(held) or 'USD 0'} on hold · {overdue} overdue release(s)**", "",
           "| # | Who | Panel | When | What to do | On hold |", "|---|---|---|---|---|---|"]
    for a in todo:
        when = ("🔴 overdue" if a.days_left is not None and a.days_left < 0 else "🟡 today" if a.due == "now"
                else f"by {a.due} ({a.days_left}d)" if a.due else "")
        do = a.do.split(" USD ")[0]  # money has its own column
        out.append(f"| {a.rank} | {ROLE.get(a.role, 'Review')} | {a.panel_id or '–'} | {when} | {_cell(do)} | "
                   f"{_money(a.money_on_hold)} |")
    out.append("\nEvery action is backed by cited quotes; ask to *explain* any of them to see the evidence.")
    return "\n".join(out)


def weekly_report(res: AgentResult, todo: list[Action], as_of: str) -> str:
    """One purchase order's week as plain text, ready to paste into an email. Only verified quotes are used."""
    held = sum(a.money_on_hold or 0 for a in todo)
    overdue = sum(1 for a in todo if a.days_left is not None and a.days_left < 0)
    out = [f"Weekly status: {res.project_id}, as of {as_of}", "",
           f"{len(res.panels)} panels. {_money(held) or 'USD 0'} of invoices on hold. {overdue} release(s) overdue. "
           f"{len(todo)} open action(s).", "", "WHERE THE PANELS STAND"]
    for name, stage in (("Release", "release"), ("Supplier", "commitment"), ("Spec", "compliance"),
                        ("Room ready", "readiness"), ("Site receipt", "receipt"), ("Invoices", "billing")):
        states = [s for p in res.panels.values() if (s := getattr(p, stage))]
        n = Counter(s.detail.get("decision", s.status) if stage == "billing" else s.status for s in states)
        if n:
            out.append(f"- {name}: " + ", ".join(f"{k} {w.replace('_', ' ').lower()}" for w, k in n.most_common()))
    week = [a for a in todo if a.due == "now" or (a.days_left is not None and a.days_left <= 7)]
    out += ["", "NEEDS ACTION THIS WEEK"] + ([] if week else ["Nothing is due this week."])
    for i, a in enumerate(week, 1):
        when = (f"{-a.days_left} day(s) overdue" if a.days_left is not None and a.days_left < 0 else
                "now" if a.due == "now" else f"by {a.due}")
        out.append(f"{i}. {a.panel_id or 'Whole order'} ({ROLE.get(a.role, 'Review')}, {when}): {a.do}")
        good = [c for c in a.citations if c.verified]
        # the first quote shows the fact, the last one the rule or date it is measured against
        for c in good[:1] + good[1:][-1:]:
            photo = ", read from a photo or scan" if c.locator and "transcribed" in c.locator else ""
            out.append(f'   "{" ".join(c.quote.split())}" ({c.file}' + (f", p. {c.page}" if c.page else "") + f"{photo})")
        if not good:
            out.append("   No verified quote: check the documents before acting.")
    later = Counter(ROLE.get(a.role, "Review") for a in todo if a not in week)
    if later:
        out += ["", "ALSO OPEN (later, or no date): " + ", ".join(f"{r} {n}" for r, n in later.most_common())]
    if res.unresolved:
        out += ["", "COULD NOT VERIFY (no guess made)"] + [f"- {u}" for u in res.unresolved]
    return "\n".join(out)


def panels_md(res: AgentResult) -> str:
    site = any(st.readiness for st in res.panels.values())  # no site schedule, no column
    out = [f"### Panel status: {res.project_id}", "",
           f"| Panel | Release | Release by | Supplier | Spec |{' Room ready |' if site else ''} Site receipt | Billing |",
           "|---|---|---|---|---|---|---|" + ("---|" if site else "")]
    for pid, st in res.panels.items():
        rb = st.release.detail.get("release_by") if st.release else None
        slack = st.release.detail.get("slack_days") if st.release else None
        rb = f"{rb} ({slack:+d}d)" if rb else ""
        bill = (f"{label(st.billing.status)} → {st.billing.detail.get('decision', '')}" if st.billing else "–")
        out.append(f"| **{pid}** | {label(st.release and st.release.status)} | {rb} | "
                   f"{label(st.commitment and st.commitment.status)} | {label(st.compliance and st.compliance.status)} | "
                   + (f"{label(st.readiness and st.readiness.status)} | " if site else "") +
                   f"{label(st.receipt and st.receipt.status)} | {bill} |")
    if res.unresolved:
        out += ["", "**Could not verify (no guess made):**"] + [f"- {u}" for u in res.unresolved]
    return "\n".join(out)


def finding_md(f: Finding) -> str:
    out = [f"#### {f.panel_id or 'Project'} · {label(f.status)}  _(confidence {f.confidence:.2f})_", "", f.reason]
    if f.needs_human:
        out += ["", f"**{ROLE.get(f.human_role, 'Someone')} to decide:** {f.question_for_human or f.suggested_action or ''}"]
    if f.citations:
        out += ["", "**Evidence**"]
        for c in f.citations:
            where = f"`{c.file}`" + (f" p.{c.page}" if c.page else "") + (" (read from a photo/scan)" if c.locator
                                                                         and "transcribed" in c.locator else "")
            out.append(f"> {_cell(c.quote)}  \n> — {where} {'✅ verified' if c.verified else '⚠️ not verified'}")
    out.append(f"\n<sub>finding id: `{f.id}`</sub>")
    return "\n".join(out)


def panel_md(pid: str, st: PanelState, findings: list[Finding]) -> str:
    rows = [("Release", st.release), ("Supplier", st.commitment), ("Spec", st.compliance),
            *([("Room ready", st.readiness)] if st.readiness else []), ("Site receipt", st.receipt), ("Billing", st.billing)]
    out = [f"### Panel {pid}" + (f": {st.description}" if st.description else ""), "",
           "| Stage | Status |", "|---|---|"]
    out += [f"| {name} | {label(s.status) if s else '–'} |" for name, s in rows]
    for ln in (st.billing.detail.get("lines", []) if st.billing else []):
        out.append(f"\nInvoice {ln['invoice']}: {_money(ln['amount'])} → **{ln['decision']}**")
    out += ["", "\n\n".join(finding_md(f) for f in findings) or "_No findings for this panel._"]
    return "\n".join(out)


def result_md(res: AgentResult) -> str:
    """One specialist's result: its panel table plus the findings someone must act on."""
    needs = [f for f in res.findings if f.needs_human]
    out = [panels_md(res), "", f"### {len(needs)} item(s) need a person ({res.agent})"]
    out += [f"- **{f.panel_id or 'Project'}** {label(f.status)}: {f.question_for_human or f.reason}" for f in needs]
    return "\n".join(out)
