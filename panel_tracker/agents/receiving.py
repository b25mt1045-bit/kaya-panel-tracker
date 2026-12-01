"""Specialist 3 - Site Receiving.

Matches the panels on the supplier's shipping records to signed site delivery
receipts, section by section for split shipments. An unsigned receipt never
counts as received; a panel that shipped without a signed receipt for every
section is routed to the site receiver to verify.
"""

from __future__ import annotations

import re
import sys

from pydantic import BaseModel

from .. import llm
from ..schema import AgentResult, ReceiptStatus as RS, StageState
from .common import Cite, Project, extract_po, finding, finish, load, new_result, resolve, serve

AGENT = "receiving"


class ShipLine(BaseModel):
    panel_tag: str
    serial: str | None
    ship_date: str | None
    section: int | None  # for split shipments: this line's section number
    sections_total: int | None  # for split shipments: how many sections the panel ships in
    cite: Cite


class Receipt(BaseModel):
    file: str
    panel_tag: str | None
    serial: str | None
    section: int | None
    sections_total: int | None
    signed: bool | None  # None = can't tell from the document
    signer: str | None
    received_date: str | None
    exception: str | None  # null when the receipt states no exceptions
    cite_item: Cite
    cite_signature: Cite | None


class ReceivingExtract(BaseModel):
    shipped: list[ShipLine]
    receipts: list[Receipt]
    notes: str | None


def extract(p: Project) -> ReceivingExtract | None:
    docs = p.of("shipping_notice", "delivery_receipt")
    if not docs:
        return ReceivingExtract(shipped=[], receipts=[], notes="no shipping or receiving documents")
    return llm.extract(
        ReceivingExtract,
        "From the shipping notices list every shipped line (panel tag as written, serial, ship date; for panels "
        "shipped in several sections or splits, the section number and total). From each site delivery receipt "
        "extract the panel tag, serial, section and total if stated, whether it is signed, signer, date and any "
        "exception noted. signed=true only if a signature mark is explicitly present (for example '[signed]' or "
        "'[signature]'); signed=false if the signature line is blank or not completed; null if you cannot tell. "
        "exception=null when the receipt says none. In a receiving log (one row per delivery), each row is a receipt: "
        "initials or a name in the received-by column count as signed, a blank one as not signed. panel_tag is the "
        "tag only; put any 'section / split N of M' in section and sections_total. cite_item quotes the item line; "
        "cite_signature quotes the signature line (for a log row, quote the whole row, never a single cell).",
        docs, p.stats,
    )


def _status(ships: list[ShipLine], recs: list[Receipt]) -> tuple[str, str]:
    """Panel receipt status from all its shipped sections and receipts, with a plain reason."""
    total = max([x.sections_total or 1 for x in ships + recs] or [1])
    if any(r.signed is None for r in recs):
        return RS.UNCERTAIN.value, "a receipt exists but its signature can't be read"
    signed = [r for r in recs if r.signed]
    exc = [r.exception for r in signed if r.exception]
    if not ships:
        return (RS.RECEIVED_NOT_SHIPPED.value, "signed for at site but on no shipping notice") if signed else \
               (RS.NOT_SHIPPED.value, "not shipped")
    got = {r.section or 1 for r in signed}
    if total > 1 and 0 < len(got) < total:
        missing = sorted(set(range(1, total + 1)) - got)
        return RS.PARTIALLY_RECEIVED.value, f"only {len(got)} of {total} sections signed for (missing section {', '.join(map(str, missing))})"
    if len(got) >= total:
        if exc:
            return RS.RECEIVED_WITH_EXCEPTION.value, f"signed for at site with exception: {exc[0]}"
        return RS.RECEIVED.value, "shipped and signed for at site" + (f" (all {total} sections)" if total > 1 else "")
    why = "its receipt is not signed" if recs else "there is no site delivery receipt for it"
    return RS.SHIPPED_NOT_RECEIVED.value, f"shipped, but {why}"


_SECTION = re.compile(r"[\s,(-]*\b(section|sect|split|part|shipping split)\b.*$", re.I)


def _tag(raw: str | None) -> str | None:
    """'MDP-1 split 1 of 2' -> 'MDP-1': section words are not part of the tag."""
    return _SECTION.sub("", raw).strip() if raw else raw


def analyze(project_dir: str, upstream: AgentResult | None = None, as_of: str | None = None) -> AgentResult:
    p = load(project_dir)
    po = extract_po(p)
    r = new_result(AGENT, p, po)
    r.merge_upstream(upstream)
    known = list(r.panels)
    ex = extract(p)
    if ex is None:
        r.unresolved.append("Could not read the shipping/receiving documents; no receipt statuses given.")
        return finish(r, p)

    shipped: dict[str, list[ShipLine]] = {}
    serial_to_pid: dict[str, str] = {}
    for s in ex.shipped:
        pid, _ = resolve(_tag(s.panel_tag), known)
        if pid is None:
            r.unresolved.append(f"Shipping notice lists {s.panel_tag!r}, which is not on the PO.")
            continue
        shipped.setdefault(pid, []).append(s)
        if s.serial:
            serial_to_pid[s.serial.strip().upper()] = pid

    receipts: dict[str, list[Receipt]] = {}
    for rc in ex.receipts:
        pid, _ = resolve(_tag(rc.panel_tag), known)
        if pid is None and rc.serial:
            pid = serial_to_pid.get(rc.serial.strip().upper())
        if pid is None:
            r.findings.append(finding(
                AGENT, None, f"receipt:{rc.file}", RS.UNCERTAIN.value,
                f"Receipt {rc.file} names {rc.panel_tag or 'no panel'}; it does not match any PO panel.",
                [p.cite(rc.cite_item)], base_conf=0.5, role="site_receiver",
                question=f"Which PO panel does receipt {rc.file} belong to?"))
            continue
        receipts.setdefault(pid, []).append(rc)

    for pid, st in r.panels.items():
        ships, recs = shipped.get(pid, []), receipts.get(pid, [])
        status, why = _status(ships, recs)
        if status == RS.NOT_SHIPPED.value:
            st.receipt = StageState(status=status, confidence=0.9,
                                    detail={"note": "not on any shipping notice or receipt provided"})
            continue
        cits = [p.cite(s.cite) for s in ships] + [c for rc in recs for c in (p.cite(rc.cite_item), p.cite(rc.cite_signature))]
        serials = ", ".join(s.serial for s in ships if s.serial) or "unknown"
        reason = f"{pid}: {why}."
        kw = {}
        if status == RS.UNCERTAIN.value:
            kw = dict(base_conf=0.5, role="site_receiver", question=f"Is the delivery receipt for {pid} signed?")
        elif status == RS.RECEIVED_WITH_EXCEPTION.value:
            kw = dict(role="site_receiver", question=f"Has the exception on {pid} been inspected and cleared?",
                      action="Inspect before installation", force_human=True)
        elif status == RS.RECEIVED_NOT_SHIPPED.value:
            kw = dict(role="buyer", question=f"Ask the supplier to confirm shipment of {pid}.", force_human=True)
        elif status in (RS.SHIPPED_NOT_RECEIVED.value, RS.PARTIALLY_RECEIVED.value):
            kw = dict(role="site_receiver", force_human=True,
                      question=f"Did every section of {pid} (serials {serials}) arrive on site? If so, sign for it.",
                      action="Verify on site before any invoice for this panel is approved")
        if not kw:  # RECEIVED: a check only happens if evidence is weak (e.g. a photographed receipt)
            kw = dict(role="site_receiver", question=f"Confirm the receipt for {pid} is signed (it was read from a photo or scan).")
        f = finding(AGENT, pid, "receipt", status, reason, cits, **kw)
        r.findings.append(f)
        st.receipt = StageState(status=f.status, citations=f.citations, confidence=f.confidence,
                                detail={"serials": [s.serial for s in ships], "ship_date": ships[0].ship_date if ships else None,
                                        "sections_signed": sorted({rc.section or 1 for rc in recs if rc.signed}),
                                        "exception": next((rc.exception for rc in recs if rc.exception), None)})
    return finish(r, p)


def main() -> None:
    if len(sys.argv) > 1:
        from .common import cli
        return cli(analyze, sys.argv[1:])
    serve("panel-tracker-receiving",
          "Site Receiving specialist: matches shipped panels (including split shipments) to signed site delivery "
          "receipts, photos included. Call analyze(project_dir). Uses Gemini (free tier) by default; run cost and "
          "latency are in run_stats.", analyze)


if __name__ == "__main__":
    main()
