"""Specialist 2 - Supplier Commitment and Technical Compliance.

Records what the supplier committed to build and when it promised to ship,
checks the promise against the PO's required-on-site dates and the release
status, and compares the proposed ratings with the specification attribute by
attribute, citing both documents.
"""

from __future__ import annotations

import re
import sys
from datetime import date, timedelta
from typing import Literal

from pydantic import BaseModel

from .. import llm
from ..schema import AgentResult, CommitmentStatus as CS, ComplianceStatus as CP, StageState
from . import approval, readiness
from .common import (TRANSIT_DAYS, Cite, Project, as_of_date, extract_po, finding, finish, known_panels, line_cites, load,
                     new_result, resolve, serve)

AGENT = "commitment"
ATTRS = ("voltage", "aic_ka", "enclosure", "bus", "listing")
NICE = {"voltage": "system voltage", "aic_ka": "short-circuit rating", "enclosure": "enclosure type",
        "bus": "bus material", "listing": "UL listing"}


class Requirement(BaseModel):
    attribute: Literal["voltage", "aic_ka", "enclosure", "bus", "listing"]
    min_number: float | None  # for ratings stated as "not less than"
    text: str | None  # short value, e.g. "copper", "NEMA 1"
    cite: Cite
    applies_to: str | None = None  # e.g. "208Y/120V panelboards" when the spec limits it to one class; None = all


_VOLTS = re.compile(r"\d{3}\s*Y\s*/\s*\d{3}", re.I)


def applies(req: Requirement, proposed_voltage: str | None) -> bool:
    """A requirement scoped to a voltage class ("208Y/120V panelboards") only binds panels of that voltage."""
    want = _VOLTS.search(req.applies_to or "")
    if not want:
        return True
    norm = lambda v: re.sub(r"\s", "", v.group(0)).upper()
    have = _VOLTS.search(proposed_voltage or "")
    return have is None or norm(want) == norm(have)  # unknown voltage: check it rather than skip it


class SpecExtract(BaseModel):
    requirements: list[Requirement]
    notes: str | None


class AckRow(BaseModel):
    panel_tag: str
    promised_ship_date: str | None  # YYYY-MM-DD
    voltage: str | None
    aic_ka: float | None
    enclosure: str | None
    bus: str | None
    listing: str | None
    cite: Cite


class Condition(BaseModel):
    text: str
    cite: Cite


class AckExtract(BaseModel):
    rows: list[AckRow]
    conditions: list[Condition]
    notes: str | None


# Standard trade shorthand, so "Cu" matches "copper" and "NEMA 1" matches "Type 1".
_SYNONYMS = {"cu": "copper", "al": "aluminum", "aluminium": "aluminum"}


def _tokens(s: str) -> list[str]:
    s = re.sub(r"\b(ul|nema|type)\s*(\d+\w*)", r"\1\2", s.lower())  # "UL 67" -> "ul67"
    s = re.sub(r"(\d)\s*v(olts?)?\b", r"\1", s)  # "480Y/277 V" -> "480y/277"
    toks = [_SYNONYMS.get(t, t) for t in re.findall(r"[a-z0-9/]+", s)]
    return [re.sub(r"^nema(\d)", r"type\1", t) for t in toks]


def compare(req: Requirement, proposed) -> str:
    if proposed is None:
        return CP.MISSING.value
    if req.min_number is not None:
        return CP.COMPLIES.value if float(proposed) >= req.min_number else CP.DEVIATES.value
    if req.text is None:
        return CP.UNCERTAIN.value
    a, b = _tokens(req.text), _tokens(str(proposed))
    sa, sb = f" {' '.join(a)} ", f" {' '.join(b)} "  # whole-token match: "type1" must not match "type12"
    ok = bool(a and b) and (sa in sb or sb in sa or set(a) <= set(b) or set(b) <= set(a))
    return CP.COMPLIES.value if ok else CP.DEVIATES.value


def analyze(project_dir: str, upstream: AgentResult | None = None, as_of: str | None = None) -> AgentResult:
    p = load(project_dir)
    po = extract_po(p)
    r = new_result(AGENT, p, po)
    r.merge_upstream(upstream)
    if any(st.release is None for st in r.panels.values()):
        up = approval.analyze(project_dir, None, as_of)
        r.merge_upstream(up)
        for k in ("model_calls", "tokens_in", "tokens_out", "cache_read_tokens", "cost_usd", "latency_ms"):
            setattr(p.stats, k, getattr(p.stats, k) + getattr(up.run_stats, k))
    po_lines = known_panels(po, p)

    spec = llm.extract(SpecExtract, "Extract the required ratings for the equipment: system voltage, short-circuit "
                       "(AIC) rating in kA as min_number, enclosure type, bus material (text, e.g. 'copper'), and "
                       "listing standard. If the spec gives different values for different classes of equipment (e.g. by "
                       "voltage), return one requirement per class and put the class in applies_to, e.g. "
                       "'208Y/120V panelboards'; leave applies_to null when it applies to all. Quote the sentence for each.", p.of("specification"), p.stats) \
        if p.of("specification") else None
    ack = llm.extract(AckExtract, "Extract each panel the supplier confirms it will build: tag as written, promised "
                      "ship date (YYYY-MM-DD) and the proposed voltage, AIC rating in kA (number), enclosure, bus "
                      "material and listing. Also list any conditions or exclusions attached to the dates. Quote "
                      "each row and condition.", p.of("order_acknowledgement"), p.stats) \
        if p.of("order_acknowledgement") else AckExtract(rows=[], conditions=[], notes="no acknowledgement")
    if ack is None:
        r.unresolved.append("Could not read the supplier acknowledgement.")
        return finish(r, p)
    reqs = [q for q in (spec.requirements if spec else []) if p.cite(q.cite).verified]
    if not reqs:
        r.unresolved.append("No verifiable specification requirements; technical compliance not checked.")
    cond_cites = [p.cite(c.cite) for c in ack.conditions]

    rows: dict[str, AckRow] = {}
    for row in ack.rows:
        pid, _ = resolve(row.panel_tag, list(r.panels))
        if pid is None:
            r.unresolved.append(f"Acknowledgement lists {row.panel_tag!r}, which is not on the PO.")
        elif p.cite(row.cite).verified:
            rows[pid] = row
    ready = readiness.check(p, po, r, rows, as_of_date(as_of))
    r.findings += [f for f, _ in ready.values()]
    for pid, (_, state) in ready.items():
        r.panels[pid].readiness = state

    for pid, st in r.panels.items():
        row = rows.get(pid)
        released = st.release is not None and st.release.status == "RELEASABLE"
        if row is None:
            st.commitment = StageState(status=CS.NOT_COMMITTED.value, confidence=0.9)
            if released:
                r.findings.append(finding(AGENT, pid, "commitment", CS.NOT_COMMITTED.value,
                                          f"{pid} is released but the supplier has not acknowledged it.",
                                          [p.cite(po_lines[pid].cite)] + st.release.citations, role="buyer",
                                          question=f"Ask the supplier to confirm a ship date for {pid}.", force_human=True))
            continue
        row_cite = p.cite(row.cite)
        line = po_lines[pid]
        if not released:
            f = finding(AGENT, pid, "commitment", CS.COMMITTED_NOT_RELEASED.value,
                        f"Supplier confirms building {pid}, but it is not released for manufacture "
                        f"({st.release.status if st.release else 'release unknown'}).",
                        [row_cite] + (st.release.citations if st.release else []), role="buyer",
                        question=f"Tell the supplier to stop work on {pid} until it is released.", force_human=True)
        else:
            try:
                ship, need = date.fromisoformat(row.promised_ship_date), date.fromisoformat(line.required_on_site)
            except (TypeError, ValueError):
                ship = need = None
            if ship is None:
                f = finding(AGENT, pid, "commitment", CS.UNCERTAIN.value, f"No readable ship date or required date for {pid}.",
                            [row_cite], base_conf=0.4, role="buyer", question=f"Confirm the promised ship date for {pid}.")
            elif ship + timedelta(days=TRANSIT_DAYS) > need:
                hold = st.readiness.detail["hold_until"] if st.readiness and st.readiness.status == "EARLY" else None
                late = (ship + timedelta(days=TRANSIT_DAYS) - need).days
                f = finding(AGENT, pid, "commitment", CS.AT_RISK.value,
                            f"{pid} promised to ship {ship}; with {TRANSIT_DAYS} days transit it lands {late} day(s) "
                            f"after the required-on-site date {need}.",
                            [row_cite] + line_cites(po, p, pid) + cond_cites, role="buyer",
                            question=f"Don't pay to expedite {pid}: its room is not ready until {hold}." if hold else
                            f"Ask the supplier to pull in {pid} or approve expediting.", force_human=True)
            else:
                f = finding(AGENT, pid, "commitment", CS.ON_TRACK.value,
                            f"{pid} promised to ship {ship}, ahead of the required-on-site date {need}.",
                            [row_cite] + line_cites(po, p, pid))
        r.findings.append(f)
        st.commitment = StageState(status=f.status, citations=f.citations, confidence=f.confidence,
                                   detail={"promised_ship_date": row.promised_ship_date,
                                           "conditions": [c.text for c in ack.conditions]})

        if not reqs:
            continue
        results = {}
        for q in (q for q in reqs if applies(q, row.voltage)):
            status = compare(q, getattr(row, q.attribute))
            results[q.attribute] = status
            if status != CP.COMPLIES.value:
                want = f"at least {q.min_number:g} kA" if q.min_number is not None else q.text
                r.findings.append(finding(
                    AGENT, pid, f"compliance:{q.attribute}", status,
                    f"{pid} {NICE[q.attribute]}: spec requires {want}; supplier proposes "
                    f"{getattr(row, q.attribute):g}{' kA' if q.min_number is not None else ''}."
                    if isinstance(getattr(row, q.attribute), float) else
                    f"{pid} {NICE[q.attribute]}: spec requires {want}; supplier proposes {getattr(row, q.attribute)}.",
                    [p.cite(q.cite), row_cite], role="engineer",
                    question=f"Accept or reject the {NICE[q.attribute]} deviation on {pid}?", force_human=True))
        overall = (CP.DEVIATES if CP.DEVIATES.value in results.values() else
                   CP.MISSING if CP.MISSING.value in results.values() else CP.COMPLIES).value
        st.compliance = StageState(status=overall, confidence=0.9 if overall == CP.COMPLIES.value else 0.95,
                                   detail={"attributes": results,
                                           "deviations": sorted(a for a, s in results.items() if s == CP.DEVIATES.value)},
                                   citations=[row_cite])
    return finish(r, p)


def main() -> None:
    if len(sys.argv) > 1:
        from .common import cli
        return cli(analyze, sys.argv[1:])
    serve("panel-tracker-commitment",
          "Supplier Commitment and Technical Compliance specialist: what the supplier committed to and when, whether "
          "that meets the required-on-site dates and release status, and attribute-by-attribute compliance with the "
          "spec (COMPLIES / DEVIATES / MISSING), citing both documents.", analyze)


if __name__ == "__main__":
    main()
