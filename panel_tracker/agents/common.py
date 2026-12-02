"""Shared kit for the specialists: project loading, document routing, PO extraction,
citation checking, finding construction and the MCP server factory."""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field, replace
from datetime import date
from pathlib import Path
from typing import Callable, Literal

from pydantic import BaseModel, PrivateAttr

from .. import llm
from ..citations import index_docs, verify
from ..confidence import evidence_confidence, handoff
from ..docs import Document, digest, load_project
from ..ids import match_to_known
from ..schema import AgentResult, Citation, Finding, HumanRole, PanelState, RunStats

# shortcut: fixed factory-to-site transit allowance; read it from the PO or carrier data when available
TRANSIT_DAYS = 7

DocTypeName = Literal[
    "purchase_order", "change_order", "specification", "submittal_log", "order_acknowledgement",
    "shipping_notice", "delivery_receipt", "invoice", "other",
]


# ---------------- LLM output pieces shared by all agents ----------------

class Cite(BaseModel):
    file: str
    page: int | None
    quote: str


class _DocType(BaseModel):
    file: str
    doc_type: DocTypeName


class _DocTypes(BaseModel):
    docs: list[_DocType]


# A file that looks like a schedule of rooms or areas is routed in a request of its own, the only one that offers
# site_schedule. Every other document is routed exactly as before that type existed (same request, same saved answer).
class _SiteDocType(BaseModel):
    file: str
    doc_type: Literal[DocTypeName, "site_schedule"]


class _SiteDocTypes(BaseModel):
    docs: list[_SiteDocType]


_SCHEDULE = re.compile(r"schedule|look-?\s?ahead|programme|milestone|turnover|handover|readiness", re.I)
_ROOM = re.compile(r"\b(rooms?|rms?|areas?|spaces?|buildings?|bldgs?)\b", re.I)


def looks_like_schedule(d: Document) -> bool:
    head = (d.pages[0] if d.pages else "")[:1500]
    return bool(_SCHEDULE.search(head) and _ROOM.search(head))


class POLine(BaseModel):
    line: str | None
    panel_tag: str
    description: str | None
    qty: float | None
    unit_price: float | None
    required_on_site: str | None  # ISO date
    cite: Cite
    is_equipment: bool = True  # False for freight, tax, services, spare-parts lots and other non-equipment lines


class ReleaseClause(BaseModel):
    requires_engineer_approval: bool
    requires_owner_approval: bool
    cite: Cite


class BillingClause(BaseModel):
    condition: Literal["on_receipt", "on_shipment", "on_release", "milestone", "other"]
    cite: Cite


class POExtract(BaseModel):
    po_number: str | None
    lines: list[POLine]
    po_total: float | None
    po_total_cite: Cite | None
    release_clause: ReleaseClause | None
    billing_clause: BillingClause | None
    notes: str | None
    _change_cites: dict = PrivateAttr(default_factory=dict)  # panel tag -> [Citation] of change orders applied


class POChange(BaseModel):
    panel_tag: str
    field: Literal["unit_price", "required_on_site", "qty", "other"]
    new_value: str  # number, or YYYY-MM-DD for dates
    cite: Cite


class ChangeExtract(BaseModel):
    changes: list[POChange]
    notes: str | None


# ---------------- project context ----------------

@dataclass
class Project:
    id: str
    dir: Path
    docs: list[Document]
    types: dict[str, str]
    stats: RunStats = field(default_factory=RunStats)

    def __post_init__(self):
        self.idx = index_docs(self.docs)
        self.digest = digest(self.docs)

    def of(self, *types: str) -> list[Document]:
        return [d for d in self.docs if self.types.get(d.file) in types]

    def cite(self, c: Cite | None) -> Citation | None:
        if c is None:
            return None
        doc = next((d for d in self.docs if d.file == c.file or d.doc_id == Path(c.file).stem), None)
        out = verify(Citation(doc_id=doc.doc_id if doc else Path(c.file).stem, file=c.file, page=c.page, quote=c.quote), self.idx)
        if doc is not None and doc.transcribed:
            out.locator = (out.locator or "") + "transcribed-image"
        return out


def load(project_dir: str | Path) -> Project:
    root = Path(project_dir).resolve()
    docs = load_project(root)
    stats = RunStats()
    for d in docs:
        llm.transcribe_image(d, stats)
    heads = [replace(d, pages=[(d.pages[0] if d.pages else "")[:1500]]) for d in docs]
    ask = "Classify every document by its type. Return one entry per file, using the exact file name shown in the page markers."
    site = [h for h in heads if looks_like_schedule(h)]
    rest = [h for h in heads if h not in site]
    got = [llm.extract(_DocTypes, ask, rest, stats, model=llm.FAST_MODEL)]
    if site:
        got.append(llm.extract(
            _SiteDocTypes, ask + " Use site_schedule only for a construction or room-readiness schedule that says when rooms "
            "or areas are ready; a submittal log or a supplier's own delivery dates are not one.", site, stats, model=llm.FAST_MODEL))
    types = {t.file: t.doc_type for g in got if g for t in g.docs}
    return Project(root.name, root, docs, types, stats)


def extract_po(p: Project) -> POExtract | None:
    """The PO as currently amended: change orders are applied to the lines they revise."""
    po = llm.extract(
        POExtract,
        "Extract the purchase order: every line item (panel tag exactly as written, description, quantity, "
        "unit price as a number, required-on-site date as YYYY-MM-DD), the PO total, the clause that says when "
        "equipment may be released for manufacture (which approvals it requires), and the clause that says when "
        "the supplier may invoice. For billing condition use on_receipt if invoicing needs signed delivery at site, "
        "on_shipment if it is allowed once shipped, on_release if allowed once released, milestone for percentage "
        "milestones, other otherwise. Set is_equipment=false for lines that are not a piece of equipment (freight, "
        "tax, services, start-up, spare-parts lots). Quote each line row and each clause sentence.",
        p.of("purchase_order"), p.stats,
    )
    if po is None or not p.of("change_order"):
        return po
    ch = llm.extract(
        ChangeExtract,
        "List every change these change orders / PO amendments make to a line item: the panel tag as written, which "
        "field changes (unit_price, required_on_site, qty, or other) and the new value (a plain number, or a date as "
        "YYYY-MM-DD). Quote the sentence that makes each change.", p.of("change_order"), p.stats,
    )
    by_tag = {ln.panel_tag: ln for ln in po.lines}
    for c in ch.changes if ch else []:
        cit = p.cite(c.cite)
        tag, _ = resolve(c.panel_tag, list(by_tag))
        if tag is None or not cit.verified or c.field == "other":
            continue
        try:
            val = c.new_value if c.field == "required_on_site" else float(c.new_value.replace(",", ""))
        except ValueError:
            continue
        setattr(by_tag[tag], c.field, val)
        po._change_cites.setdefault(tag, []).append(cit)
    return po


def line_cites(po: POExtract, p: Project, tag: str) -> list[Citation]:
    """Citations for a PO line as amended: the line itself plus any change order that revised it."""
    ln = next(x for x in po.lines if x.panel_tag == tag)
    return [p.cite(ln.cite)] + po._change_cites.get(tag, [])


# ---------------- findings ----------------

def finding(
    agent: str, pid: str | None, check: str, status: str, reason: str,
    citations: list[Citation | None], base_conf: float = 0.95,
    role: HumanRole | None = None, question: str | None = None, action: str | None = None,
    force_human: bool = False,
) -> Finding:
    """Build a finding; confidence comes from the evidence, and low confidence turns it UNCERTAIN."""
    cits = [c for c in citations if c is not None]
    conf = evidence_confidence(cits, base_conf)
    if any(c.locator and "transcribed-image" in c.locator for c in cits):
        conf = min(conf, 0.8)  # quote checked against a model transcript, not a text layer
    needs_human, uncertain = handoff(conf)
    if uncertain:
        reason = f"Not confident ({conf:.2f}): {reason}"
        status = "UNCERTAIN"
    return Finding(
        id=f"{agent}:{pid or 'project'}:{check}", agent=agent, panel_id=pid, check=check, status=status,
        reason=reason, citations=cits, confidence=conf, needs_human=needs_human or force_human,
        human_role=role if (needs_human or force_human) else None,
        question_for_human=question if (needs_human or force_human) else None, suggested_action=action,
    )


def known_panels(po: POExtract | None, p: Project) -> dict[str, POLine]:
    """Equipment PO lines whose citation verified, keyed by the tag as the PO writes it."""
    if po is None:
        return {}
    return {ln.panel_tag: ln for ln in po.lines if ln.is_equipment and (c := p.cite(ln.cite)) and c.verified}


def resolve(raw: str | None, known: list[str]) -> tuple[str | None, str]:
    if not raw:
        return None, "none"
    m = match_to_known(raw, known)
    return m.panel_id, m.quality


def new_result(agent: str, p: Project, po: POExtract | None) -> AgentResult:
    r = AgentResult(agent=agent, project_id=p.id, inputs_digest=p.digest)
    for tag, ln in known_panels(po, p).items():
        r.panels[tag] = PanelState(panel_id=tag, po_line=ln.line, description=ln.description)
    if po is None:
        r.unresolved.append("No readable purchase order found; cannot list the panels on order." if p.types or not p.docs else
                            "The documents could not be sorted (the model was unavailable), so nothing was checked. Try again.")
    return r


def finish(r: AgentResult, p: Project) -> AgentResult:
    r.run_stats = p.stats
    return r


# ---------------- MCP server factory ----------------

def as_of_date(as_of: str | None) -> date:
    return date.fromisoformat(as_of) if as_of else date.today()


def serve(name: str, instructions: str, analyze_fn: Callable[..., AgentResult]) -> None:
    from mcp.server.mcpserver import MCPServer

    from ..runlog import log_run

    server = MCPServer(name=name, instructions=instructions)
    last: dict[str, AgentResult] = {}

    def run(project_dir: str, upstream: dict | None, as_of: str | None = None) -> AgentResult:
        if not Path(project_dir).is_dir():
            raise ValueError(f"project_dir is not a directory: {project_dir}")
        as_of_date(as_of)  # validate early: YYYY-MM-DD
        up = AgentResult.model_validate(upstream) if upstream else None
        res = analyze_fn(project_dir, up, as_of)
        last[str(Path(project_dir).resolve())] = res
        log_run(res, "analyze", {"project_dir": project_dir, "upstream": bool(upstream), "as_of": as_of})
        return res

    def cached(project_dir: str) -> AgentResult:
        return last.get(str(Path(project_dir).resolve())) or run(project_dir, None)

    @server.tool()
    def analyze(project_dir: str, upstream: dict | None = None, as_of: str | None = None) -> dict:
        """Analyze every panel in a project folder (PDF/CSV/XLSX/images). Optionally pass another
        specialist's AgentResult as `upstream` to reuse its findings, and `as_of` (YYYY-MM-DD, default
        today) for deadline maths. Returns an AgentResult: per-panel state, findings with citations and
        confidence, and run cost/latency."""
        try:
            return run(project_dir, upstream, as_of).model_dump(mode="json")
        except Exception as e:
            return {"error": f"{type(e).__name__}: {e}"}

    @server.tool()
    def panel_status(project_dir: str, panel_id: str) -> dict:
        """State and findings for one panel (any ID spelling, e.g. P-04, P04, Panel 4)."""
        try:
            res = cached(project_dir)
            pid, _ = resolve(panel_id, list(res.panels))
            if pid is None:
                return {"error": f"Panel {panel_id!r} is not on the purchase order.", "known_panels": list(res.panels)}
            return {"panel": res.panels[pid].model_dump(mode="json"),
                    "findings": [f.model_dump(mode="json") for f in res.findings if f.panel_id == pid]}
        except Exception as e:
            return {"error": f"{type(e).__name__}: {e}"}

    @server.tool()
    def explain(project_dir: str, finding_id: str) -> dict:
        """The full evidence behind one finding: reason, cited quotes with file and page, confidence."""
        try:
            res = cached(project_dir)
            f = next((f for f in res.findings if f.id == finding_id), None)
            return f.model_dump(mode="json") if f else {"error": "unknown finding_id", "ids": [x.id for x in res.findings]}
        except Exception as e:
            return {"error": f"{type(e).__name__}: {e}"}

    server.run("stdio")


def cli(analyze_fn: Callable[..., AgentResult], argv: list[str]) -> None:
    """`python -m panel_tracker.agents.<name> <project_dir> [as_of]` prints the AgentResult as JSON."""
    try:
        res = analyze_fn(argv[0], None, argv[1] if len(argv) > 1 else None)
    except llm.ConfigError as e:
        raise SystemExit(f"Setup error: {e}")
    print(json.dumps(res.model_dump(mode="json"), indent=2))
