"""Specialist 1 - Approval and Release.

Reads the submittal log and the PO's release clause, and decides which panels
the buyer can release for manufacture. For every held panel it names the
missing approval and the release-by date: the last day it can be released and
still arrive by its required-on-site date, given the supplier's quoted lead time.
Only the latest revision of a submittal counts.
"""

from __future__ import annotations

import sys
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel

from .. import llm
from ..ids import expand_tags
from ..schema import AgentResult, ReleaseStatus as RL, StageState
from .common import (TRANSIT_DAYS, Cite, Project, as_of_date, extract_po, finding, finish, known_panels, line_cites,
                     load, new_result, resolve, serve)

AGENT = "approval"
ENGINEER_OK = {"A", "B"}
NAMES = {"engineer_of_record": "Engineer of Record approval", "owner": "Owner approval"}


class SubmittalRow(BaseModel):
    submittal_number: str | None
    revision: int | None
    panel_tags: list[str]  # as written; ranges like "P-01 thru P-04" are fine
    engineer_action_code: Literal["A", "B", "C", "D", "pending", "unknown"]
    engineer_action_text: str | None
    owner_approved: bool | None  # None = can't tell
    comments: str | None
    cite: Cite


class ApprovalExtract(BaseModel):
    rows: list[SubmittalRow]
    notes: str | None


class LeadTime(BaseModel):
    panel_tag: str  # or "all" when one lead time covers every panel
    weeks: float
    cite: Cite


class LeadTimes(BaseModel):
    lead_times: list[LeadTime]
    notes: str | None


def extract(p: Project) -> ApprovalExtract | None:
    docs = p.of("submittal_log")
    if not docs:
        return ApprovalExtract(rows=[], notes="no submittal log")
    return llm.extract(
        ApprovalExtract,
        "Extract every row of the submittal / transmittal log. panel_tags lists the panels the row covers exactly "
        "as written (keep ranges such as 'P-01 thru P-04' as one item). engineer_action_code maps the engineer's "
        "review action: A = approved / no exceptions taken, B = approved as noted / make corrections noted, "
        "C = revise and resubmit, D = rejected, pending = still under review / no response yet, unknown = "
        "unclear. owner_approved=true only if the owner "
        "column shows an approval, false if it is blank, null if unclear. Quote the row.",
        docs, p.stats,
    )


def extract_lead_times(p: Project) -> LeadTimes | None:
    # Lead times often arrive in an email rather than the acknowledgement, so "other" documents are read too.
    docs = p.of("order_acknowledgement", "other")
    if not docs:
        return None
    return llm.extract(
        LeadTimes,
        "List the supplier's quoted manufacturing lead time for each panel, in weeks counted from release for "
        "manufacture (or from approval / order, if that is how it is stated). Use panel_tag 'all' if one lead time "
        "covers every panel; if one line lists several panels, return one entry per panel. Ignore documents with "
        "no lead times. Quote the row or sentence for each.", docs, p.stats,
    )


def release_by(need: str | None, weeks: float | None) -> date | None:
    try:
        return date.fromisoformat(need) - timedelta(days=TRANSIT_DAYS + round(7 * weeks)) if need and weeks else None
    except ValueError:
        return None


def analyze(project_dir: str, upstream: AgentResult | None = None, as_of: str | None = None) -> AgentResult:
    today = as_of_date(as_of)
    p = load(project_dir)
    po = extract_po(p)
    r = new_result(AGENT, p, po)
    r.merge_upstream(upstream)
    ex = extract(p)
    if ex is None:
        r.unresolved.append("Could not read the submittal log; no release decisions given.")
        return finish(r, p)

    rc = po.release_clause if po else None
    rc_cite = p.cite(rc.cite) if rc else None
    clause_ok = bool(rc_cite and rc_cite.verified)
    need = {"engineer_of_record": rc.requires_engineer_approval if clause_ok else True,
            "owner": rc.requires_owner_approval if clause_ok else True}
    if not clause_ok:
        r.unresolved.append("No verifiable release clause in the PO; assumed engineer and owner approval are both required.")
    base = 0.95 if clause_ok else 0.7
    po_lines = known_panels(po, p)

    leads: dict[str, tuple[float, object]] = {}
    lt = extract_lead_times(p)
    if lt is None:
        r.unresolved.append("No readable supplier lead times; release-by dates not computed.")
    for x in lt.lead_times if lt else []:
        cit = p.cite(x.cite)
        if not cit.verified:
            continue
        targets = list(r.panels) if x.panel_tag.strip().lower() == "all" else \
            [pid for t in expand_tags(x.panel_tag) if (pid := resolve(t, list(r.panels))[0])]
        for pid in targets:
            leads[pid] = (x.weeks, cit)

    by_panel: dict[str, list[SubmittalRow]] = {}
    for row in ex.rows:
        if not p.cite(row.cite).verified:
            r.unresolved.append(f"Dropped a submittal row whose quote is not in the log: {row.cite.quote[:60]!r}")
            continue
        for raw in row.panel_tags:
            for tag in expand_tags(raw):
                pid, _ = resolve(tag, list(r.panels))
                if pid is None:
                    r.unresolved.append(f"Submittal {row.submittal_number} covers {tag!r}, which is not on the PO.")
                else:
                    by_panel.setdefault(pid, []).append(row)

    for pid, st in r.panels.items():
        rows = by_panel.get(pid, [])
        weeks, lead_cite = leads.get(pid, (None, None))
        rb = release_by(po_lines[pid].required_on_site, weeks)
        slack = (rb - today).days if rb else None
        deadline = ("" if rb is None else
                    f" Already {-slack} day(s) past its release-by date {rb}: it will land late even if released today."
                    if slack < 0 else f" Must be released by {rb} ({slack} day(s) from {today}) to arrive on time.")
        dl_cites = (line_cites(po, p, pid) + [lead_cite]) if rb else []
        if not rows:
            missing = [m for m in need if need[m]]
            f = finding(AGENT, pid, "release", RL.NOT_SUBMITTED.value,
                        f"{pid} is on the PO but has no shop drawing submittal in the log; it cannot be released.{deadline}",
                        line_cites(po, p, pid) + [rc_cite] + dl_cites[1:], base_conf=base * 0.95, role="buyer",
                        question=f"Chase the supplier for the {pid} shop drawing submittal"
                        + (f"; it must be released by {rb}." if rb and slack >= 0 else "; it is already late." if rb else "."),
                        force_human=True)
            detail = {"missing_approvals": missing}
        else:
            latest = max(rows, key=lambda x: x.revision if x.revision is not None else -1)
            revs = [x.revision for x in rows]
            unclear = (latest.engineer_action_code == "unknown" or (need["owner"] and latest.owner_approved is None)
                       or revs.count(latest.revision) > 1)
            missing = [m for m in need if need[m] and not (
                latest.engineer_action_code in ENGINEER_OK if m == "engineer_of_record" else latest.owner_approved is True)]
            cits = [p.cite(latest.cite), rc_cite]
            conf = 0.5 if unclear else base
            if not missing:
                note = (f" Engineer's notes to carry into fabrication: {latest.comments}"
                        if latest.engineer_action_code == "B" and latest.comments else "")
                f = finding(AGENT, pid, "release", RL.RELEASABLE.value,
                            f"{pid}: latest submittal (rev {latest.revision}) has every approval the PO requires.{note}",
                            cits, base_conf=conf, role="buyer", action="Release for manufacture")
            else:
                who = " and ".join(NAMES[m] for m in missing)
                f = finding(AGENT, pid, "release", RL.ON_HOLD.value,
                            f"{pid} on hold: missing {who} on the latest submittal (rev {latest.revision}, engineer "
                            f"action: {latest.engineer_action_text or latest.engineer_action_code}).{deadline}",
                            cits + dl_cites, base_conf=conf, role="buyer",
                            question=f"Obtain {who} for {pid}" + (f" by {rb}." if rb and slack >= 0 else " now; it is already late."
                                                                 if rb else " before releasing."), force_human=True)
            detail = {"missing_approvals": missing, "latest_revision": latest.revision,
                      "engineer_action": latest.engineer_action_code, "owner_approved": latest.owner_approved,
                      "engineer_notes": latest.comments if latest.engineer_action_code == "B" else None}
        if f.status != RL.RELEASABLE.value:
            detail |= {"release_by": rb.isoformat() if rb else None, "slack_days": slack, "lead_time_weeks": weeks,
                       "as_of": today.isoformat()}
        r.findings.append(f)
        st.release = StageState(status=f.status, citations=f.citations, confidence=f.confidence, detail=detail)
    return finish(r, p)


def main() -> None:
    if len(sys.argv) > 1:
        from .common import cli
        return cli(analyze, sys.argv[1:])
    serve("panel-tracker-approval",
          "Approval and Release specialist: decides which panels can be released for manufacture from the "
          "submittal log and the PO release clause, names the missing approval for each held panel, and gives its "
          "release-by date from the supplier's lead time (pass as_of=YYYY-MM-DD to fix 'today').", analyze)


if __name__ == "__main__":
    main()
