"""Build dist/panel-tracker.mcpb: the one-click Claude Desktop extension.

    uv run python packaging/build_mcpb.py

Double-clicking the .mcpb in Finder installs it: Claude Desktop asks for a free Gemini
API key and a projects folder, installs Python and the dependencies itself (server type
"uv"), and starts Panel Tracker. Needs Node (npx) to run the official `mcpb pack`.
"""

import json
import shutil
import subprocess
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
STAGE = ROOT / "dist" / "panel-tracker"
OUT = ROOT / "dist" / "panel-tracker.mcpb"
VERSION = tomllib.loads((ROOT / "pyproject.toml").read_text())["project"]["version"]

shutil.rmtree(STAGE, ignore_errors=True)
STAGE.mkdir(parents=True)
junk = ("__pycache__", "*.pyc", ".DS_Store")
shutil.copytree(ROOT / "panel_tracker", STAGE / "panel_tracker", ignore=shutil.ignore_patterns(*junk))
# projects ship without ground-truth labels, builder scripts, or the demo receipt (that lives only in data/demo)
for d in ("data/projects", "data/realdoc"):
    shutil.copytree(ROOT / d, STAGE / d, ignore=shutil.ignore_patterns(*junk, "labels.json", "*.py", "expected*.json",
                                                                      "delivery_receipt_P-04.pdf"))
shutil.copytree(ROOT / "data/demo", STAGE / "data/demo", ignore=shutil.ignore_patterns(*junk, "*.py"))
for f in ("pyproject.toml", "uv.lock", "README.md"):
    if (ROOT / f).exists():
        shutil.copy(ROOT / f, STAGE / f)
shutil.copy(ROOT / "packaging" / "run_server.py", STAGE / "run_server.py")
(STAGE / "seed_cache").mkdir()
for f in (ROOT / ".cache" / "llm").glob("*.json"):
    shutil.copy(f, STAGE / "seed_cache" / f.name)

# icon: a simple panelboard glyph
from PIL import Image, ImageDraw  # noqa: E402

img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
d = ImageDraw.Draw(img)
d.rounded_rectangle((28, 20, 228, 236), 28, fill=(31, 30, 29, 255))
d.rounded_rectangle((52, 44, 204, 212), 14, fill=(243, 241, 236, 255))
for i, c in enumerate([(31, 122, 77), (31, 122, 77), (240, 180, 92), (31, 122, 77), (179, 38, 30)]):
    y = 62 + i * 29
    d.rounded_rectangle((70, y, 150, y + 17), 6, fill=(200, 196, 188, 255))
    d.ellipse((164, y, 181, y + 17), fill=c + (255,))
img.save(STAGE / "icon.png")

TOOLS = [
    ("dashboard", "Interactive view of a project: money on hold, today's actions, every panel's status, cited evidence. No project: a searchable project picker."),
    ("action_list", "Ranked to-do list: who must do what, by when, and how much money is on hold."),
    ("what_changed", "Re-read a project's folder and say what changed since it was last viewed."),
    ("weekly_report", "A short, quoted status report for the project manager or owner, ready to paste or send."),
    ("new_project", "Create a project folder for your own documents and open it in Finder."),
    ("panel_status", "Everything known about one panel, as a stage timeline with evidence."),
    ("explain", "The full evidence behind one finding: quotes with file and page, confidence."),
    ("run_all", "All four specialists in order: full per-panel state."),
    ("approval_release", "Specialist 1: which panels can be released for manufacture, and release-by dates."),
    ("supplier_commitment", "Specialist 2: supplier promises vs need dates, and spec compliance."),
    ("site_receiving", "Specialist 3: which shipped panels and sections were signed for at site."),
    ("invoice_reconciliation", "Specialist 4: approve, hold or reject each invoice line."),
    ("list_projects", "The projects available by name."),
]
manifest = {
    "manifest_version": "0.4",
    "name": "panel-tracker",
    "display_name": "Panel Tracker",
    "version": VERSION,
    "description": "Follows every electrical panel on a data center purchase order from design approval to invoice, "
                   "and tells your team what to do today. Every answer quotes your documents.",
    "long_description": (
        "Panel Tracker is four specialist agents for data center panelboard procurement: Approval & Release, "
        "Supplier Commitment & Compliance, Site Receiving, and PO & Invoice Reconciliation. Point it at one "
        "purchase order's documents (PO, submittal log, supplier acknowledgement, shipping notices, delivery "
        "receipts including phone photos, invoices) and ask what to do today.\n\n"
        "**Getting started:** after installing, type *Show me Panel Tracker* in a new chat. Open the demo project "
        "*alpha*, or create a project for your own documents and drop them into the folder that opens.\n\n"
        "Every finding cites the file, page and exact quote it came from; quotes are checked against the source "
        "before use, and when the agents are unsure they name the person who must decide."),
    "author": {"name": "Panel Tracker team (Kaya AI Grand Challenge, Track 03)"},
    "icon": "icon.png",
    "keywords": ["procurement", "construction", "data center", "electrical", "invoices", "submittals"],
    "server": {
        "type": "uv",
        "entry_point": "run_server.py",
        "mcp_config": {
            "command": "uv",
            "args": ["run", "--directory", "${__dirname}", "python", "${__dirname}/run_server.py"],
            "env": {"GEMINI_API_KEY": "${user_config.gemini_api_key}",
                    "PANEL_TRACKER_MY_PROJECTS": "${user_config.projects_folder}",
                    "PYTHONUTF8": "1"},  # Windows: read and write text as UTF-8
        },
    },
    "user_config": {
        "gemini_api_key": {
            "type": "string", "title": "Gemini API key", "sensitive": True, "required": True,
            "description": "Free key from https://aistudio.google.com/apikey (about 2 minutes, no card needed). "
                           "Panel Tracker uses it to read your documents. The demo projects work even before it is valid."},
        "projects_folder": {
            "type": "directory", "title": "Your projects folder", "required": False,
            "default": "${DOCUMENTS}/Panel Tracker",
            "description": "One subfolder per purchase order. Drop its PDFs, spreadsheets and photos in; "
                           "Panel Tracker can create these folders for you."},
    },
    "tools": [{"name": n, "description": t} for n, t in TOOLS],
    "compatibility": {"platforms": ["darwin", "win32", "linux"], "runtimes": {"python": ">=3.11"}},
}
(STAGE / "manifest.json").write_text(json.dumps(manifest, indent=2))
(STAGE / ".mcpbignore").write_text(".venv/\n__pycache__/\n*.pyc\n.DS_Store\n")

OUT.unlink(missing_ok=True)
subprocess.run(["npx", "-y", "@anthropic-ai/mcpb", "pack", str(STAGE), str(OUT)], check=True)
print(f"built {OUT} ({OUT.stat().st_size // 1024} KB)")
