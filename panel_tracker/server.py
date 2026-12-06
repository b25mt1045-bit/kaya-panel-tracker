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
from typing import Annotated

from mcp_types import CallToolResult, TextContent
from pydantic import Field

from . import actions, llm, pipeline, render, sources
from .agents import approval, commitment, invoice, receiving
from .agents.common import as_of_date, resolve
from .ids import panel_key
from .docs import SUPPORTED, load_project
from .runlog import LOG_DIR, log_run
from .schema import AgentResult

UI_URI = "ui://panel-tracker/dashboard.html"
_last: dict[str, AgentResult] = {}
_stamps: dict[str, tuple] = {}  # what _last[key] was computed from: the date and every file's size and time


def _stamp(key: str, day: str | None) -> tuple:
    root = Path(key)
    return day, tuple(sorted((str(p.relative_to(root)), p.stat().st_size, p.stat().st_mtime_ns) for p in root.rglob("*")
                             if p.is_file() and p.suffix.lower() in SUPPORTED and p.name != "labels.json"))


def _fresh(key: str, day: str | None) -> AgentResult | None:
    """The remembered result, only if no file was added, removed or changed since and the date is the same.
    Claude Desktop may run two server processes, so a refresh in one must not leave the other answering stale."""
    return _last[key] if key in _last and _stamps.get(key) == _stamp(key, day) else None


def _remember(key: str, day: str | None, res: AgentResult) -> None:
    _last[key], _stamps[key] = res, _stamp(key, day)


PROJECTS_DIR = Path(os.getenv("PANEL_TRACKER_PROJECTS_DIR", Path(__file__).resolve().parents[1] / "data" / "projects"))


# Hand-written real-style test projects (data/realdoc) are listed too, after the generated ones.
REALDOC_DIR = Path(__file__).resolve().parents[1] / "data" / "realdoc"


# The user's own projects: one subfolder per purchase order. The installer lets them pick this folder.
MY_DIR = Path(os.getenv("PANEL_TRACKER_MY_PROJECTS") or Path.home() / "Documents" / "Panel Tracker").expanduser()
GROUPS = ("My projects", "Demo", "Real-style paperwork", "Evaluation sets")


def _key(name: str) -> str:
    """How a project is looked up: 'Riverside DC', 'riverside-dc' and 'riverside_dc' are the same project."""
    return name.strip().lower().replace(" ", "_").replace("-", "_")


def _projects() -> dict[str, Path]:
    out = {}
    for root in (MY_DIR, PROJECTS_DIR, REALDOC_DIR):
        if root.is_dir():
            out |= {_key(d.name): d for d in sorted(root.iterdir())
                    if d.is_dir() and not d.name.startswith(".") and _key(d.name) not in out}
    return out


def _group(d: Path) -> str:
    return ("My projects" if d.parent == MY_DIR else "Demo" if d.name == "alpha"
            else "Real-style paperwork" if d.parent == REALDOC_DIR else "Evaluation sets")


def _project_order(name: str) -> tuple:
    """Your own projects first, then the demo, the real-style projects and the evaluation sets."""
    d = _projects().get(name)
    return (GROUPS.index(_group(d)) if d else 9, name)


def complete_value(arg: str, typed: str, project: str | None) -> list[str]:
    """Suggestions for a prompt argument, filtered by what has been typed (any part of the name matches)."""
    t = typed.strip().lower().replace(" ", "").replace("-", "").replace("_", "")
    norm = lambda v: v.lower().replace(" ", "").replace("-", "").replace("_", "")
    if arg == "project":  # search the name and the project's description
        found = []
        for name in sorted(_projects(), key=_project_order):
            meta = _projects()[name] / "project.json"
            desc = json.loads(meta.read_text(encoding="utf-8")).get("description", "") if meta.exists() else ""
            if t in norm(name) or t in norm(desc):
                found.append(name)
        return found[:100]
    if arg == "panel":
        try:
            key, _ = _resolve(project or "alpha", None)
        except ValueError:
            return []
        res = _last.get(key)  # panels are only known once the project has been read; never run the agents here
        pool = list(res.panels) if res else []
        k = panel_key(typed)  # "p1", "Panel 1" -> P-01
        return [v for v in pool if t in norm(v) or (k is not None and panel_key(v) == k)][:100]
    return []


def _resolve(project: str, as_of: str | None) -> tuple[str, str | None]:
    """A project name (e.g. 'alpha') or a folder path -> (folder, as_of).

    When `as_of` isn't given, a project.json in the folder may supply the date the project is set on;
    otherwise deadlines are computed from today."""
    p = Path(project).expanduser()
    if not p.is_dir():
        p = _projects().get(_key(project))
        if p is None:
            raise ValueError(f"No project called {project!r}. Known projects: {', '.join(_projects()) or 'none'}; "
                             "or pass the path of a folder with the PO documents.")
    if as_of is None and (p / "project.json").exists():
        as_of = json.loads((p / "project.json").read_text(encoding="utf-8")).get("as_of")
    as_of_date(as_of)  # validates YYYY-MM-DD
    return str(p.resolve()), as_of


def _reply(markdown: str, data: dict) -> CallToolResult:
    return CallToolResult(content=[TextContent(type="text", text=markdown)], structured_content=data)


def _safe(fn) -> CallToolResult:
    try:
        return fn()
    except llm.ConfigError:  # no API key: a setup card, not an error string
        text = ("Panel Tracker needs a free Google Gemini API key before it can read documents. Get one at "
                "https://aistudio.google.com/apikey (about 2 minutes, no card needed), then paste it in Claude: "
                "Settings → Extensions → Panel Tracker → Gemini API key.")
        return CallToolResult(content=[TextContent(type="text", text=text)], is_error=True,
                              structured_content={"setup_needed": {"text": text, "link": "https://aistudio.google.com/apikey"}})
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
    _remember(key, as_of, res)
    log_run(res, "run_all", {"project_dir": project_dir, "as_of": as_of})
    return res, as_of


# ---- "what changed": a small snapshot per project after each dashboard run, diffed on refresh ----
STAGES = ("release", "commitment", "compliance", "readiness", "receipt", "billing")


def _label(stage: str, st) -> str | None:
    if st is None:
        return None
    return st.detail.get("decision", st.status) if stage == "billing" and st.detail else st.status


def snapshot(key: str, res: AgentResult, todo: list[actions.Action]) -> dict:
    from datetime import datetime

    return {"at": datetime.now().isoformat(timespec="seconds"),
            "files": sorted(d.file for d in load_project(key)),
            "money_on_hold": sum(a.money_on_hold or 0 for a in todo), "actions": len(todo),
            "panels": {pid: {k: _label(k, getattr(p, k)) for k in STAGES} for pid, p in res.panels.items()}}


def _snap_path(key: str) -> Path:
    return LOG_DIR / "snapshots" / f"{Path(key).name}.json"


def save_snapshot(key: str, snap: dict) -> None:
    path = _snap_path(key)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(snap, indent=1), encoding="utf-8")


def load_snapshot(key: str) -> dict | None:
    path = _snap_path(key)
    return json.loads(path.read_text(encoding="utf-8")) if path.exists() else None


def diff(old: dict | None, new: dict) -> dict:
    """What moved between two snapshots: documents, every panel stage, money on hold, number of actions."""
    if old is None:
        return {"since": None, "first_look": True}
    moved = [{"panel": pid, "stage": k, "from": (old["panels"].get(pid) or {}).get(k), "to": v}
             for pid, stages in new["panels"].items() for k, v in stages.items()
             if (old["panels"].get(pid) or {}).get(k) != v]
    return {"since": old["at"], "first_look": False,
            "files_added": sorted(set(new["files"]) - set(old["files"])),
            "files_removed": sorted(set(old["files"]) - set(new["files"])),
            "money_before": old["money_on_hold"], "money_after": new["money_on_hold"],
            "actions_before": old["actions"], "actions_after": new["actions"], "moved": moved}


def changes_md(ch: dict, project: str) -> str:
    if ch.get("first_look"):
        return f"First look at **{project}** in this workspace; nothing earlier to compare with. Ask again after the documents change."
    w = lambda s: str(s or "none").replace("_", " ").lower()
    out = [f"**What changed on {project}** since {ch['since'].replace('T', ' ')}:"]
    out += [f"- New document: `{f}`" for f in ch["files_added"]] + [f"- Removed document: `{f}`" for f in ch["files_removed"]]
    out += [f"- {m['panel']} {m['stage']}: {w(m['from'])} → **{w(m['to'])}**" for m in ch["moved"]]
    if ch["money_before"] != ch["money_after"]:
        out.append(f"- Money on hold: USD {ch['money_before']:,.0f} → **USD {ch['money_after']:,.0f}**")
    if ch["actions_before"] != ch["actions_after"]:
        out.append(f"- Actions for people: {ch['actions_before']} → {ch['actions_after']}")
    return "\n".join(out) if len(out) > 1 else f"Nothing changed on **{project}** since {ch['since'].replace('T', ' ')}."


# ---- portfolio overview: every PO at once, worst first, never waiting on the model ----
def _act(a: actions.Action) -> dict:
    return {"role": render.ROLE.get(a.role, "Review"), "panel": a.panel_id, "do": a.do.split(" USD ")[0],
            "due": a.due, "days_left": a.days_left, "money": a.money_on_hold}


def portfolio_row(d: Path) -> dict:
    """One project's line in the overview. Reads only saved answers: an unread project says so instead of waiting."""
    key = str(d.resolve())
    row = {"name": d.name, "group": _group(d)}
    files = sorted(x.file for x in load_project(key))
    if not files:
        return row | {"state": "empty"}
    try:
        _, day = _resolve(key, None)
        res = _fresh(key, day)
        if res is None:
            with llm.cache_only():
                res = pipeline.run(key, day)
            _remember(key, day, res)
    except llm.CacheMiss:
        return row | {"state": "unread", "documents": len(files)}
    except Exception as e:
        return row | {"state": "error", "error": f"{type(e).__name__}: {e}"}
    todo = actions.build(res)
    c = dashboard_data(res, todo, day)["counts"]
    by_role: dict[str, dict] = {}
    for a in todo:
        r = by_role.setdefault(render.ROLE.get(a.role, "Review"), {"count": 0, "money": 0, "top": _act(a)})
        r["count"] += 1
        r["money"] += a.money_on_hold or 0
    snap = load_snapshot(key)
    return row | {"state": "ok", "as_of": day, "documents": len(files), "panels": c["panels"],
                  "money_on_hold": sum(a.money_on_hold or 0 for a in todo), "overdue": c["overdue"],
                  "at_risk": c["at_risk"], "actions": c["actions"], "top": _act(todo[0]) if todo else None,
                  "by_role": by_role, "changed": snap is not None and snap.get("files") != files}


def portfolio_data() -> dict:
    rows = [portfolio_row(d) for name, d in sorted(_projects().items(), key=lambda kv: _project_order(kv[0]))
            if _group(d) != "Evaluation sets"]
    urgency = lambda r: (-r["overdue"], -r["money_on_hold"], (r["top"] or {}).get("days_left") or 10**6)
    ok = sorted((r for r in rows if r["state"] == "ok"), key=urgency)
    rest = [r for r in rows if r["state"] != "ok"]
    total = lambda k: sum(r[k] for r in ok)
    return {"rows": ok + rest, "totals": {"projects": len(ok), "money_on_hold": total("money_on_hold"),
            "overdue": total("overdue"), "at_risk": total("at_risk"), "actions": total("actions"),
            "unread": sum(r["state"] == "unread" for r in rows)}}


def portfolio_md(pf: dict) -> str:
    t = pf["totals"]
    out = [f"**Portfolio:** {t['projects']} purchase order(s) · **USD {t['money_on_hold']:,.0f} on hold** · "
           f"{t['overdue']} release(s) overdue · {t['at_risk']} panel(s) with a problem · {t['actions']} action(s)",
           "", "| project | on hold | overdue | at risk | most urgent |", "|---|---|---|---|---|"]
    for r in pf["rows"]:
        if r["state"] == "ok":
            top = r["top"]
            out.append(f"| `{r['name']}` | USD {r['money_on_hold']:,.0f} | {r['overdue']} | {r['at_risk']} | "
                       + (f"{top['role']}: {top['panel'] or ''} {top['do']}" if top else "nothing to do") + " |")
        else:
            out.append(f"| `{r['name']}` | | | | {dict(unread='not read yet', empty='no documents yet').get(r['state'], r.get('error', ''))} |")
    return "\n".join(out)


def picker_data() -> dict:
    """Every project for the in-chat picker, grouped; money on hold only for projects already opened this session."""
    portfolio = portfolio_data()  # first, so the cards below can show money for every project already read
    out = []
    for name in sorted(_projects(), key=_project_order):
        d = _projects()[name]
        meta = json.loads((d / "project.json").read_text(encoding="utf-8")) if (d / "project.json").exists() else {}
        res = _last.get(str(d.resolve()))
        out.append({"name": d.name, "group": _group(d), "description": meta.get("description", ""),
                    "as_of": meta.get("as_of"), "supplier": meta.get("supplier"),
                    "documents": len(load_project(d)),
                    "opened": res is not None, "panels": len(res.panels) if res else None,
                    "money_on_hold": sum(a.money_on_hold or 0 for a in actions.build(res)) if res else None})
    return {"picker": out, "my_folder": str(MY_DIR), "portfolio": portfolio}


def picker_md(data: dict) -> str:
    head = portfolio_md(data["portfolio"]) + "\n\n" if data.get("portfolio") else ""
    rows = [f"| `{p['name']}` | {p['group']} | {p['description']} |" for p in data["picker"]]
    return head + ("**Panel Tracker projects** (say e.g. *show the dashboard for alpha*):\n\n| project | kind | about |\n"
            "|---|---|---|\n" + "\n".join(rows))


def dashboard_data(res: AgentResult, todo: list[actions.Action], as_of: str | None) -> dict:
    """Everything the dashboard draws, already computed: the UI makes no model or tool calls."""
    stages = STAGES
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
        "report": render.weekly_report(res, todo, as_of or str(as_of_date(None))),
        "run": {"models": res.run_stats.models, "calls": res.run_stats.model_calls, "cost_usd": res.run_stats.cost_usd},
    }


DOC_HINT = ("the purchase order, the submittal log, the supplier's order acknowledgement, shipping notices, "
            "site delivery receipts (phone photos are fine) and invoices: PDF, Excel, CSV, email or photo, any file names")


def empty_state(key: str) -> CallToolResult | None:
    """A project folder with no documents yet: say what to put in it instead of running the agents on nothing."""
    if load_project(key):
        return None
    name = Path(key).name
    return _reply(f"**{name}** has no documents yet. Put {DOC_HINT} into `{key}`, then ask for the dashboard again.",
                  {"empty_project": {"name": name, "folder": key, "hint": DOC_HINT}})


def _safe_name(name: str) -> str:
    clean = "".join(ch for ch in name if ch not in '/\\:*?"<>|').strip().lstrip(".")[:60].strip()
    if not clean:
        raise ValueError("Give the project a name, e.g. 'Riverside DC'.")
    return clean


def _open_in_finder(path: Path) -> bool:
    import subprocess
    import sys

    if os.getenv("PANEL_TRACKER_NO_OPEN"):  # tests and headless runs
        return False
    try:
        if sys.platform == "darwin":
            subprocess.Popen(["open", str(path)])
        elif sys.platform == "win32":
            os.startfile(str(path))  # type: ignore[attr-defined]
        else:
            subprocess.Popen(["xdg-open", str(path)])
        return True
    except Exception:
        return False


def main() -> None:
    from mcp.server.apps import Apps
    from mcp.server.mcpserver import MCPServer

    apps = Apps()
    apps.add_html_resource(UI_URI, (Path(__file__).parent / "ui" / "dashboard.html").read_text(encoding="utf-8"),
                           title="Panel Tracker dashboard", prefers_border=False)

    @apps.tool(resource_uri=UI_URI, name="dashboard", title="Panel Tracker dashboard")
    def dashboard(project_dir: str | None = None, as_of: str | None = None) -> CallToolResult:
        """Panel Tracker dashboard for a data center panelboard procurement project (named, e.g. 'alpha'; see
        list_projects): money on hold, the ranked action list, every panel's stage status, and the cited
        evidence behind each finding. Best answer to 'show me the project' or
        'what should we do today'. Call it with no project_dir to show a searchable project picker. Falls back
        to the Markdown action list where UI isn't supported."""
        def go():
            if not (project_dir or "").strip():
                data = picker_data()
                return _reply(picker_md(data), data)
            key, _ = _resolve(project_dir, as_of)
            if (empty := empty_state(key)) is not None:
                return empty
            res, day = _full(project_dir, as_of)
            todo = actions.build(res)
            save_snapshot(key, snapshot(key, res, todo))
            return _reply(render.actions_md(todo, res.project_id, day), dashboard_data(res, todo, day))
        return _safe(go)

    @apps.tool(resource_uri=UI_URI, name="what_changed", title="Panel Tracker: what changed")
    def what_changed(project_dir: str, as_of: str | None = None) -> CallToolResult:
        """Re-read a Panel Tracker project's folder and say what changed since it was last looked at: new or removed
        documents, every panel stage that moved (e.g. a receipt now signed, an invoice line now approved), money on
        hold and the number of actions. Shows the refreshed dashboard with the changes on top."""
        def go():
            key, day = _resolve(project_dir, as_of)
            if (empty := empty_state(key)) is not None:
                return empty
            before = load_snapshot(key)
            res, day = _full(project_dir, as_of)
            todo = actions.build(res)
            snap = snapshot(key, res, todo)
            ch = diff(before, snap)
            save_snapshot(key, snap)
            return _reply(changes_md(ch, res.project_id), {**dashboard_data(res, todo, day), "changes": ch})
        return _safe(go)

    @apps.tool(resource_uri=UI_URI, name="new_project", title="Panel Tracker: new project")
    def new_project(name: str) -> CallToolResult:
        """Create a new Panel Tracker project (one purchase order) in the user's projects folder and open it in
        Finder or File Explorer, so they can drop in their documents. Use when the user wants to check their own documents."""
        def go():
            d = MY_DIR / _safe_name(name)
            d.mkdir(parents=True, exist_ok=True)
            opened = _open_in_finder(d)
            return _reply(f"Created project **{d.name}**" + (" and opened its folder" if opened else "") +
                          f": `{d}`.\n\nPut {DOC_HINT} into it, then say *show the dashboard for {d.name}*.",
                          {"empty_project": {"name": d.name, "folder": str(d), "hint": DOC_HINT, "created": True}})
        return _safe(go)

    @apps.tool(resource_uri=UI_URI, name="read_all_projects", title="Panel Tracker: read every project")
    def read_all_projects() -> CallToolResult:
        """Read every project the overview marks 'not read yet' (your own projects, the demo and the real-style
        projects), then show the portfolio overview. Each unread project can take up to a minute on the free tier."""
        def go():
            for name, d in _projects().items():
                if _group(d) != "Evaluation sets" and str(d.resolve()) not in _last and load_project(d):
                    res, day = _full(str(d), None)
                    save_snapshot(str(d.resolve()), snapshot(str(d.resolve()), res, actions.build(res)))
            data = picker_data()
            return _reply(picker_md(data), data)
        return _safe(go)

    @apps.tool(resource_uri=UI_URI, name="open_folder", title="Panel Tracker: open project folder", visibility=["app"])
    def open_folder(project_dir: str) -> CallToolResult:
        """Open a project's folder in Finder or File Explorer so the user can add documents."""
        def go():
            key, _ = _resolve(project_dir, None)
            ok = _open_in_finder(Path(key))
            return _reply(f"Opened `{key}`." if ok else f"Open this folder yourself: `{key}`.", {"folder": key, "opened": ok})
        return _safe(go)

    @apps.tool(resource_uri=UI_URI, name="source_page", title="Panel Tracker: source page", visibility=["app"])
    def source_page(project_dir: str, file: str, page: int | None = None, quote: str = "") -> CallToolResult:
        """The cited page of a project document with the quote highlighted (used by the dashboard's source viewer)."""
        def go():
            try:
                key, _ = _resolve(project_dir, None)
            except ValueError:  # a project opened by folder path: the dashboard only knows its folder name
                key = next((k for k in _last if Path(k).name.lower() == project_dir.lower()), None)
                if key is None:
                    raise
            v = sources.source_view(key, file, page, quote)
            where = f"{file}, page {v['page']}" + (" (quote highlighted)" if v["found"] else "")
            return _reply(where, v)
        return _safe(go)

    @apps.tool(resource_uri=UI_URI, name="panel_status", title="Panel Tracker: one panel")
    def panel_status(project_dir: str, panel_id: str, as_of: str | None = None) -> CallToolResult:
        """Panel Tracker: everything known about one panel (any ID spelling, e.g. P-04, P04, Panel 4) as a stage
        timeline (approval, supplier, spec, site receipt, billing) with its cited findings. Interactive in Claude."""
        def go():
            key, day = _resolve(project_dir, as_of)
            res = _fresh(key, day) or _full(key, day)[0]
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
            "For an overview, 'what to do today' or 'what should we do today', always call dashboard: it is the "
            "interactive view. Use action_list only when the user asks for a plain-text list. Use run_all "
            "for every panel's status, the four specialist tools for one step, panel_status for one panel and "
            "explain for the evidence behind a finding, and weekly_report for a status report to send to a project manager "
            "or owner. Each tool's text reply is already formatted Markdown: show "
            "it as is (tables and quotes included) and add at most a short summary; do not restate it as JSON. "
            "Every finding cites file, page and a verbatim quote, carries a confidence score, and names who must "
            "decide when the agent is not sure. Pass as_of=YYYY-MM-DD to fix 'today' for deadlines. "
            "Users may not know any project names or how this works: if they ask about their orders, panels or "
            "procurement or what to do today without naming a project, say hello, ask what Panel Tracker can do, or seem unsure, call "
            "dashboard with no project_dir to show the project picker, and never guess a project. If they want to "
            "check their own documents, call new_project with a name they give (ask for one if needed); it opens a "
            "folder for them to drop files into. Explain results in plain language, without status codes."),
    )

    @server.completion()
    async def suggest(ref, argument, context):
        from mcp_types import Completion
        project = (context.arguments or {}).get("project") if context else None
        vals = complete_value(argument.name, argument.value or "", project)
        return Completion(values=vals, total=len(vals), has_more=False)

    @server.prompt(title="Panel Tracker: what to do today")
    def today(project: Annotated[str, Field(
            description="Project name, e.g. alpha. Leave empty to pick from a searchable list")] = "") -> str:
        """Open the Panel Tracker dashboard for a project and summarise what the team should do today."""
        if not project.strip():
            return ("Call the panel-tracker dashboard tool with no project_dir to show the project picker, and ask "
                    "me which project to open. Do not pick one yourself.")
        return (f"Use the panel-tracker dashboard tool for project '{project}'. Then, in two or three sentences, "
                "say what the team should do first today and how much money is on hold.")

    @server.prompt(title="Panel Tracker: get started")
    def get_started() -> str:
        """New to Panel Tracker? See what it does, pick a project, or set up your own documents."""
        return ("In three short sentences, tell me what Panel Tracker does: it follows each electrical panel on a "
                "purchase order from design approval to invoice, says who must act today, and backs every answer "
                "with a quote from my documents. Then call the panel-tracker dashboard tool with no project_dir to "
                "show the project picker, and tell me I can open the demo project 'alpha' or create a project for "
                "my own documents.")

    @server.prompt(title="Panel Tracker: choose a project")
    def choose_project() -> str:
        """Show every Panel Tracker project in a searchable list and open the one you click."""
        return ("Call the panel-tracker dashboard tool with no project_dir to show the project picker, and ask me "
                "which project to open. Do not pick one yourself.")

    @server.prompt(title="Panel Tracker: explain a panel")
    def explain_panel(
        panel: Annotated[str, Field(description="Panel tag, e.g. P-04 (suggested once the project has been opened)")] = "P-04",
        project: Annotated[str, Field(description="Project name, e.g. alpha (start typing to search)")] = "alpha",
    ) -> str:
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
                meta = json.loads((d / "project.json").read_text(encoding="utf-8")) if (d / "project.json").exists() else {}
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
        """Plain-text to-do list: who must do what, by when, and how much money is on hold. Overdue releases
        first, then money on hold, then upcoming deadlines. Each action cites its evidence. For 'what to do today'
        call dashboard instead; use this only when the user asks for text."""
        def go():
            res, day = _full(project_dir, as_of)
            todo = actions.build(res)
            return _reply(render.actions_md(todo, res.project_id, day),
                          {"actions": [a.model_dump(mode="json") for a in todo],
                           "money_on_hold": sum(a.money_on_hold or 0 for a in todo)})
        return _safe(go)

    @server.tool()
    def weekly_report(project_dir: str, as_of: str | None = None) -> CallToolResult:
        """Short weekly status report for one purchase order, for the project manager or owner: where the panels
        stand, and what needs action this week with its quotes. Plain text, ready to paste or send."""
        def go():
            key, _ = _resolve(project_dir, as_of)
            if (empty := empty_state(key)) is not None:
                return empty
            res, day = _full(project_dir, as_of)
            text = render.weekly_report(res, actions.build(res), day or str(as_of_date(None)))
            return _reply(text, {"report": text})
        return _safe(go)

    @server.tool()
    def explain(project_dir: str, finding_id: str, as_of: str | None = None) -> CallToolResult:
        """The evidence behind one finding: reason, cited quotes with file and page, confidence, who decides.
        `finding_id` can also be a panel ID, to explain every finding on that panel."""
        def go():
            key, day = _resolve(project_dir, as_of)
            res = _fresh(key, day) or _full(key, day)[0]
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
