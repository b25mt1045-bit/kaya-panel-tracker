"""One MCP server exposing the whole suite, for Amber or Claude Desktop to connect with a single entry.

    uv run panel-tracker        # stdio MCP server

Every tool returns two things: readable Markdown (what a chat shows) and the same result as structured
JSON (what another agent consumes). `dashboard` also renders an interactive view inside hosts that support
MCP Apps (e.g. Claude Desktop); elsewhere it falls back to the Markdown action list.
"""

from __future__ import annotations

from pathlib import Path

from mcp_types import CallToolResult, TextContent

from . import actions, pipeline, render
from .agents import approval, commitment, invoice, receiving
from .agents.common import as_of_date, resolve
from .runlog import log_run
from .schema import AgentResult

UI_URI = "ui://panel-tracker/dashboard.html"
_last: dict[str, AgentResult] = {}


def _check(project_dir: str, as_of: str | None) -> str:
    if not Path(project_dir).is_dir():
        raise ValueError(f"project_dir is not a directory: {project_dir}")
    as_of_date(as_of)  # validates YYYY-MM-DD
    return str(Path(project_dir).resolve())


def _reply(markdown: str, data: dict) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=markdown)], structured_content=data)


def _safe(fn) -> CallToolResult:
    try:
        return fn()
    except Exception as e:  # readable error for the calling agent, never a stack trace
        msg = f"{type(e).__name__}: {e}"
        return CallToolResult(content=[TextContent(type="text", text=f"Error: {msg}")],
                              structured_content={"error": msg}, is_error=True)


def _specialist(agent, project_dir, upstream, as_of) -> CallToolResult:
    key = _check(project_dir, as_of)
    res = agent.analyze(key, AgentResult.model_validate(upstream) if upstream else None, as_of)
    log_run(res, "analyze", {"project_dir": project_dir, "as_of": as_of, "upstream": bool(upstream)})
    return _reply(render.result_md(res), res.model_dump(mode="json"))


def _full(project_dir: str, as_of: str | None) -> AgentResult:
    key = _check(project_dir, as_of)
    res = pipeline.run(key, as_of)
    _last[key] = res
    log_run(res, "run_all", {"project_dir": project_dir, "as_of": as_of})
    return res


def dashboard_data(res: AgentResult, todo: list[actions.Action], as_of: str | None) -> dict:
    """Everything the dashboard draws, already computed: the UI makes no model or tool calls."""
    stages = ("release", "commitment", "compliance", "receipt", "billing")
    st = lambda s: {"status": s.status, "detail": s.detail} if s else None
    cite = lambda c: {"file": c.file, "page": c.page, "quote": c.quote, "verified": c.verified,
                      "photo": bool(c.locator and "transcribed" in c.locator)}
    return {
        "project": res.project_id, "as_of": as_of or str(as_of_date(None)),
        "money_on_hold": sum(a.money_on_hold or 0 for a in todo),
        "counts": {"panels": len(res.panels), "actions": len(todo),
                   "overdue": sum(1 for a in todo if a.days_left is not None and a.days_left < 0),
                   "at_risk": sum(1 for p in res.panels.values() if any(
                       s and render.DOT.get(s.status) == "🔴" for s in (getattr(p, x) for x in stages)))},
        "actions": [{"rank": a.rank, "role": render.ROLE.get(a.role, "Review"), "panel": a.panel_id,
                     "do": a.do.split(" USD ")[0], "due": a.due, "days_left": a.days_left,
                     "money": a.money_on_hold, "findings": a.finding_ids} for a in todo],
        "panels": [{"id": pid, "description": p.description, **{x: st(getattr(p, x)) for x in stages}}
                   for pid, p in res.panels.items()],
        "findings": {f.id: {"panel": f.panel_id, "status": f.status, "reason": f.reason,
                            "confidence": f.confidence, "needs_human": f.needs_human,
                            "role": render.ROLE.get(f.human_role) if f.human_role else None,
                            "ask": f.question_for_human, "check": f.check,
                            "citations": [cite(c) for c in f.citations]} for f in res.findings},
        "unresolved": res.unresolved,
        "run": {"models": res.run_stats.models, "calls": res.run_stats.model_calls, "cost_usd": res.run_stats.cost_usd},
    }


def main() -> None:
    from mcp.server.apps import Apps
    from mcp.server.mcpserver import MCPServer

    apps = Apps()
    apps.add_html_resource(UI_URI, (Path(__file__).parent / "ui" / "dashboard.html").read_text(),
                           title="Panel Tracker dashboard", prefers_border=False)

    @apps.tool(resource_uri=UI_URI, name="dashboard", title="Panel Tracker dashboard")
    def dashboard(project_dir: str, as_of: str | None = None) -> CallToolResult:
        """Interactive dashboard of a project: money on hold, the ranked action list, every panel's stage
        status, and the cited evidence behind each finding. Best answer to 'show me the project' or
        'what should we do today'. Falls back to the Markdown action list where UI isn't supported."""
        def go():
            res = _full(project_dir, as_of)
            todo = actions.build(res)
            return _reply(render.actions_md(todo, res.project_id, as_of), dashboard_data(res, todo, as_of))
        return _safe(go)

    server = MCPServer(
        name="panel-tracker",
        extensions=[apps],
        instructions=(
            "Specialist agents for data center electrical panel procurement, from design approval to invoice. "
            "For an overview or 'what should we do today', call dashboard (interactive) or action_list. Use run_all "
            "for every panel's status, the four specialist tools for one step, panel_status for one panel and "
            "explain for the evidence behind a finding. Each tool's text reply is already formatted Markdown: show "
            "it as is (tables and quotes included) and add at most a short summary; do not restate it as JSON. "
            "Every finding cites file, page and a verbatim quote, carries a confidence score, and names who must "
            "decide when the agent is not sure. Pass as_of=YYYY-MM-DD to fix 'today' for deadlines."),
    )

    @server.tool()
    def approval_release(project_dir: str, upstream: dict | None = None, as_of: str | None = None) -> CallToolResult:
        """Which panels can be released for manufacture, the missing approval for each held panel, and its
        release-by date from the supplier's lead time."""
        return _safe(lambda: _specialist(approval, project_dir, upstream, as_of))

    @server.tool()
    def supplier_commitment(project_dir: str, upstream: dict | None = None, as_of: str | None = None) -> CallToolResult:
        """What the supplier committed to and when, schedule risk against required-on-site dates, and
        attribute-by-attribute compliance with the spec."""
        return _safe(lambda: _specialist(commitment, project_dir, upstream, as_of))

    @server.tool()
    def site_receiving(project_dir: str, upstream: dict | None = None, as_of: str | None = None) -> CallToolResult:
        """Which shipped panels (and split-shipment sections) have signed site receipts, photos and scans included."""
        return _safe(lambda: _specialist(receiving, project_dir, upstream, as_of))

    @server.tool()
    def invoice_reconciliation(project_dir: str, upstream: dict | None = None, as_of: str | None = None) -> CallToolResult:
        """Every invoice line checked against the PO (as amended), its billing clause and site receipts:
        APPROVE / HOLD / REJECT with reasons."""
        return _safe(lambda: _specialist(invoice, project_dir, upstream, as_of))

    @server.tool()
    def run_all(project_dir: str, as_of: str | None = None) -> CallToolResult:
        """Run all four specialists in order, each feeding the next: every panel's status across all stages."""
        def go():
            res = _full(project_dir, as_of)
            return _reply(render.panels_md(res), res.model_dump(mode="json"))
        return _safe(go)

    @server.tool()
    def action_list(project_dir: str, as_of: str | None = None) -> CallToolResult:
        """Prioritised to-do list: who must do what, by when, and how much money is on hold. Overdue releases
        first, then money on hold, then upcoming deadlines. Each action cites its evidence."""
        def go():
            res = _full(project_dir, as_of)
            todo = actions.build(res)
            return _reply(render.actions_md(todo, res.project_id, as_of),
                          {"actions": [a.model_dump(mode="json") for a in todo],
                           "money_on_hold": sum(a.money_on_hold or 0 for a in todo)})
        return _safe(go)

    @server.tool()
    def panel_status(project_dir: str, panel_id: str, as_of: str | None = None) -> CallToolResult:
        """Everything known about one panel (any ID spelling, e.g. P-04, P04, Panel 4) with its cited findings."""
        def go():
            key = _check(project_dir, as_of)
            res = _last.get(key) or _full(project_dir, as_of)
            pid, _ = resolve(panel_id, list(res.panels))
            if pid is None:
                raise ValueError(f"Panel {panel_id!r} is not on the purchase order. Known: {', '.join(res.panels)}")
            fs = [f for f in res.findings if f.panel_id == pid]
            return _reply(render.panel_md(pid, res.panels[pid], fs),
                          {"panel": res.panels[pid].model_dump(mode="json"), "findings": [f.model_dump(mode="json") for f in fs]})
        return _safe(go)

    @server.tool()
    def explain(project_dir: str, finding_id: str, as_of: str | None = None) -> CallToolResult:
        """The evidence behind one finding: reason, cited quotes with file and page, confidence, who decides.
        `finding_id` can also be a panel ID, to explain every finding on that panel."""
        def go():
            key = _check(project_dir, as_of)
            res = _last.get(key) or _full(project_dir, as_of)
            fs = [f for f in res.findings if f.id == finding_id]
            if not fs:  # convenience: a panel ID explains all its findings
                pid, _ = resolve(finding_id, list(res.panels))
                fs = [f for f in res.findings if pid and f.panel_id == pid]
            if not fs:
                raise ValueError(f"Unknown finding_id {finding_id!r}. Try a panel ID such as P-04.")
            return _reply("\n\n".join(render.finding_md(f) for f in fs), {"findings": [f.model_dump(mode="json") for f in fs]})
        return _safe(go)

    server.run("stdio")


if __name__ == "__main__":
    main()
