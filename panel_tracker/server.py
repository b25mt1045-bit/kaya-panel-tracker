"""One MCP server exposing the whole suite, for Amber or Claude Desktop to connect with a single entry.

    uv run panel-tracker        # stdio MCP server

Every tool returns two things: readable Markdown (what a chat shows) and the same result as structured
JSON (what another agent consumes). `dashboard` also renders an interactive view inside hosts that support
MCP Apps (e.g. Claude Desktop); elsewhere it falls back to the Markdown action list.
"""

from __future__ import annotations

import json
import os
from pathlib import Path

from mcp_types import CallToolResult, TextContent

from . import actions, pipeline, render
from .agents import approval, commitment, invoice, receiving
from .agents.common import as_of_date, resolve
from .runlog import log_run
from .schema import AgentResult

UI_URI = "ui://panel-tracker/dashboard.html"
_last: dict[str, AgentResult] = {}


PROJECTS_DIR = Path(os.getenv("PANEL_TRACKER_PROJECTS_DIR", Path(__file__).resolve().parents[1] / "data" / "projects"))


def _projects() -> dict[str, Path]:
    return {d.name.lower(): d for d in sorted(PROJECTS_DIR.iterdir()) if d.is_dir()} if PROJECTS_DIR.is_dir() else {}


def _resolve(project: str, as_of: str | None) -> tuple[str, str | None]:
    """A project name (e.g. 'alpha') or a folder path -> (folder, as_of).

    When `as_of` isn't given, a project.json in the folder may supply the date the project is set on;
    otherwise deadlines are computed from today."""
    p = Path(project).expanduser()
    if not p.is_dir():
        p = _projects().get(project.strip().lower().replace(" ", "_").replace("-", "_"))
        if p is None:
            raise ValueError(f"No project called {project!r}. Known projects: {', '.join(_projects()) or 'none'}; "
                             "or pass the path of a folder with the PO documents.")
    if as_of is None and (p / "project.json").exists():
        as_of = json.loads((p / "project.json").read_text()).get("as_of")
    as_of_date(as_of)  # validates YYYY-MM-DD
    return str(p.resolve()), as_of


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
    key, as_of = _resolve(project_dir, as_of)
    res = agent.analyze(key, AgentResult.model_validate(upstream) if upstream else None, as_of)
    log_run(res, "analyze", {"project_dir": project_dir, "as_of": as_of, "upstream": bool(upstream)})
    return _reply(render.result_md(res), res.model_dump(mode="json"))


def _full(project_dir: str, as_of: str | None) -> tuple[AgentResult, str | None]:
    key, as_of = _resolve(project_dir, as_of)
    res = pipeline.run(key, as_of)
    _last[key] = res
    log_run(res, "run_all", {"project_dir": project_dir, "as_of": as_of})
    return res, as_of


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
        """Panel Tracker dashboard for a data center panelboard procurement project (named, e.g. 'alpha'; see
        list_projects): money on hold, the ranked action list, every panel's stage status, and the cited
        evidence behind each finding. Best answer to 'show me the project' or
        'what should we do today'. Falls back to the Markdown action list where UI isn't supported."""
        def go():
            res, day = _full(project_dir, as_of)
            todo = actions.build(res)
            return _reply(render.actions_md(todo, res.project_id, day), dashboard_data(res, todo, day))
        return _safe(go)

    @apps.tool(resource_uri=UI_URI, name="panel_status", title="Panel Tracker: one panel")
    def panel_status(project_dir: str, panel_id: str, as_of: str | None = None) -> CallToolResult:
        """Panel Tracker: everything known about one panel (any ID spelling, e.g. P-04, P04, Panel 4) as a stage
        timeline (approval, supplier, spec, site receipt, billing) with its cited findings. Interactive in Claude."""
        def go():
            key, day = _resolve(project_dir, as_of)
            res = _last.get(key) or _full(key, day)[0]
            pid, _ = resolve(panel_id, list(res.panels))
            if pid is None:
                raise ValueError(f"Panel {panel_id!r} is not on the purchase order. Known: {', '.join(res.panels)}")
            fs = [f for f in res.findings if f.panel_id == pid]
            return _reply(render.panel_md(pid, res.panels[pid], fs),
                          {**dashboard_data(res, actions.build(res), day), "focus": pid})
        return _safe(go)

    server = MCPServer(
        name="panel-tracker",
        extensions=[apps],
        instructions=(
            "Panel Tracker: specialist agents for data center electrical panel procurement, from design approval to "
            "invoice. Whenever the user mentions a Panel Tracker project by name (e.g. 'alpha', 'eval_holdout_2'), a "
            "panel ID (e.g. P-04) or asks about panels, submittals, releases, receipts or invoices, use these tools. "
            "Projects are named (e.g. 'alpha'); call list_projects to see them, and pass the name as project_dir "
            "(a folder path also works). The as_of date defaults to the date the project is set on. "
            "For an overview or 'what should we do today', call dashboard (interactive) or action_list. Use run_all "
            "for every panel's status, the four specialist tools for one step, panel_status for one panel and "
            "explain for the evidence behind a finding. Each tool's text reply is already formatted Markdown: show "
            "it as is (tables and quotes included) and add at most a short summary; do not restate it as JSON. "
            "Every finding cites file, page and a verbatim quote, carries a confidence score, and names who must "
            "decide when the agent is not sure. Pass as_of=YYYY-MM-DD to fix 'today' for deadlines."),
    )

    @server.prompt(title="Panel Tracker: what to do today")
    def today(project: str = "alpha") -> str:
        """Open the Panel Tracker dashboard for a project and summarise what the team should do today."""
        return (f"Use the panel-tracker dashboard tool for project '{project}'. Then, in two or three sentences, "
                "say what the team should do first today and how much money is on hold.")

    @server.prompt(title="Panel Tracker: explain a panel")
    def explain_panel(panel: str = "P-04", project: str = "alpha") -> str:
        """Show everything Panel Tracker knows about one panel, with its cited evidence."""
        return (f"Use panel-tracker's panel_status tool for panel '{panel}' in project '{project}', then explain "
                "in plain language what is blocking it and who must act, quoting the cited evidence.")

    @server.tool()
    def list_projects() -> CallToolResult:
        """Panel Tracker projects available by name (e.g. 'alpha', 'eval_holdout_2'): each is one purchase order's
        folder of procurement documents for data center electrical panels, with the date it is set on."""
        def go():
            rows = []
            for name, d in _projects().items():
                meta = json.loads((d / "project.json").read_text()) if (d / "project.json").exists() else {}
                rows.append({"name": d.name, "as_of": meta.get("as_of"), "description": meta.get("description"),
                             "files": sum(1 for f in d.iterdir() if f.is_file() and f.name not in ("labels.json", "project.json"))})
            md = ["### Projects", "", "| Project | As of | Files | About |", "|---|---|---|---|"]
            md += [f"| **{r['name']}** | {r['as_of'] or 'today'} | {r['files']} | {r['description'] or ''} |" for r in rows]
            md.append("\nAsk for a project by name, e.g. \"show me the dashboard for alpha\".")
            return _reply("\n".join(md), {"projects": rows})
        return _safe(go)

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
            res, _ = _full(project_dir, as_of)
            return _reply(render.panels_md(res), res.model_dump(mode="json"))
        return _safe(go)

    @server.tool()
    def action_list(project_dir: str, as_of: str | None = None) -> CallToolResult:
        """Prioritised to-do list: who must do what, by when, and how much money is on hold. Overdue releases
        first, then money on hold, then upcoming deadlines. Each action cites its evidence."""
        def go():
            res, day = _full(project_dir, as_of)
            todo = actions.build(res)
            return _reply(render.actions_md(todo, res.project_id, day),
                          {"actions": [a.model_dump(mode="json") for a in todo],
                           "money_on_hold": sum(a.money_on_hold or 0 for a in todo)})
        return _safe(go)

    @server.tool()
    def explain(project_dir: str, finding_id: str, as_of: str | None = None) -> CallToolResult:
        """The evidence behind one finding: reason, cited quotes with file and page, confidence, who decides.
        `finding_id` can also be a panel ID, to explain every finding on that panel."""
        def go():
            key, day = _resolve(project_dir, as_of)
            res = _last.get(key) or _full(key, day)[0]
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
