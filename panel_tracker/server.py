"""One MCP server exposing the whole suite, for Amber or Claude Desktop to connect with a single entry.

    uv run panel-tracker        # stdio MCP server

Each specialist is still its own tool (and its own standalone server, see agents/*), so a caller can use
exactly the expertise a step needs, or run everything and get the prioritised action list.
"""

from __future__ import annotations

from pathlib import Path

from . import actions, pipeline
from .agents import approval, commitment, invoice, receiving
from .agents.common import as_of_date, resolve
from .runlog import log_run
from .schema import AgentResult

_last: dict[str, AgentResult] = {}


def _check(project_dir: str, as_of: str | None) -> str:
    if not Path(project_dir).is_dir():
        raise ValueError(f"project_dir is not a directory: {project_dir}")
    as_of_date(as_of)  # validates YYYY-MM-DD
    return str(Path(project_dir).resolve())


def _safe(fn):
    try:
        return fn()
    except Exception as e:  # structured error the calling agent can read, never a stack trace
        return {"error": f"{type(e).__name__}: {e}"}


def _specialist(agent, project_dir, upstream, as_of):
    key = _check(project_dir, as_of)
    res = agent.analyze(key, AgentResult.model_validate(upstream) if upstream else None, as_of)
    log_run(res, "analyze", {"project_dir": project_dir, "as_of": as_of, "upstream": bool(upstream)})
    return res.model_dump(mode="json")


def _full(project_dir: str, as_of: str | None) -> AgentResult:
    key = _check(project_dir, as_of)
    res = pipeline.run(key, as_of)
    _last[key] = res
    log_run(res, "run_all", {"project_dir": project_dir, "as_of": as_of})
    return res


def main() -> None:
    from mcp.server.mcpserver import MCPServer

    server = MCPServer(
        name="panel-tracker",
        instructions=(
            "Specialist agents for data center electrical panel procurement, from design approval to invoice. "
            "Use action_list(project_dir) for 'what should we do today'; run_all for the full per-panel picture; "
            "the four specialist tools for one step. Every finding cites file, page and a verbatim quote, carries "
            "a confidence score, and says which person must decide when the agent is not sure. Pass "
            "as_of=YYYY-MM-DD to fix 'today' for deadlines. Uses Gemini (free tier) by default; cost and model "
            "time are in run_stats."),
    )

    @server.tool()
    def approval_release(project_dir: str, upstream: dict | None = None, as_of: str | None = None) -> dict:
        """Which panels can be released for manufacture, the missing approval for each held panel, and its
        release-by date from the supplier's lead time. Returns an AgentResult."""
        return _safe(lambda: _specialist(approval, project_dir, upstream, as_of))

    @server.tool()
    def supplier_commitment(project_dir: str, upstream: dict | None = None, as_of: str | None = None) -> dict:
        """What the supplier committed to and when, schedule risk against required-on-site dates, and
        attribute-by-attribute compliance with the spec. Returns an AgentResult."""
        return _safe(lambda: _specialist(commitment, project_dir, upstream, as_of))

    @server.tool()
    def site_receiving(project_dir: str, upstream: dict | None = None, as_of: str | None = None) -> dict:
        """Which shipped panels (and split-shipment sections) have signed site receipts, photos and scans
        included. Returns an AgentResult."""
        return _safe(lambda: _specialist(receiving, project_dir, upstream, as_of))

    @server.tool()
    def invoice_reconciliation(project_dir: str, upstream: dict | None = None, as_of: str | None = None) -> dict:
        """Every invoice line checked against the PO (as amended), its billing clause and site receipts:
        APPROVE / HOLD / REJECT with reasons. Returns an AgentResult."""
        return _safe(lambda: _specialist(invoice, project_dir, upstream, as_of))

    @server.tool()
    def run_all(project_dir: str, as_of: str | None = None) -> dict:
        """Run all four specialists in order, each feeding the next. Returns the combined AgentResult."""
        return _safe(lambda: _full(project_dir, as_of).model_dump(mode="json"))

    @server.tool()
    def action_list(project_dir: str, as_of: str | None = None) -> dict:
        """Prioritised to-do list across the suite: who must do what, by when, and how much money is on hold.
        Overdue releases first, then money on hold, then upcoming deadlines. Each action cites its evidence."""
        def go():
            todo = actions.build(_full(project_dir, as_of))
            return {"actions": [a.model_dump(mode="json") for a in todo],
                    "money_on_hold": sum(a.money_on_hold or 0 for a in todo)}
        return _safe(go)

    @server.tool()
    def panel_status(project_dir: str, panel_id: str, as_of: str | None = None) -> dict:
        """Everything known about one panel (any ID spelling, e.g. P-04, P04, Panel 4) with its findings."""
        def go():
            key = _check(project_dir, as_of)
            res = _last.get(key) or _full(project_dir, as_of)
            pid, _ = resolve(panel_id, list(res.panels))
            if pid is None:
                return {"error": f"Panel {panel_id!r} is not on the purchase order.", "known_panels": list(res.panels)}
            return {"panel": res.panels[pid].model_dump(mode="json"),
                    "findings": [f.model_dump(mode="json") for f in res.findings if f.panel_id == pid]}
        return _safe(go)

    @server.tool()
    def explain(project_dir: str, finding_id: str, as_of: str | None = None) -> dict:
        """The full evidence behind one finding: reason, cited quotes with file and page, confidence."""
        def go():
            key = _check(project_dir, as_of)
            res = _last.get(key) or _full(project_dir, as_of)
            f = next((f for f in res.findings if f.id == finding_id), None)
            return f.model_dump(mode="json") if f else {"error": "unknown finding_id", "ids": [x.id for x in res.findings]}
        return _safe(go)

    server.run("stdio")


if __name__ == "__main__":
    main()
