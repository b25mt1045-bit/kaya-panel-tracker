"""Entry point for the one-click Claude Desktop extension (panel-tracker.mcpb).

Keeps the answer cache and run logs in ~/.panel-tracker (the extension folder may be
read-only), seeds the cache with the bundled demo answers so the demo projects open
instantly, makes sure the user's projects folder exists, then starts the server.
"""

import os
import shutil
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

home = Path(os.environ.get("PANEL_TRACKER_HOME") or Path.home() / ".panel-tracker")
os.environ.setdefault("PANEL_TRACKER_LLM_CACHE", str(home / "cache"))
os.environ.setdefault("PANEL_TRACKER_RUN_LOG", str(home / "runs"))
for k in ("GEMINI_API_KEY", "PANEL_TRACKER_MY_PROJECTS"):  # an unfilled ${user_config...} must not look like a value
    if os.environ.get(k, "").startswith("${"):
        os.environ.pop(k)

cache = Path(os.environ["PANEL_TRACKER_LLM_CACHE"])
cache.mkdir(parents=True, exist_ok=True)
for f in (HERE / "seed_cache").glob("*.json"):
    if not (cache / f.name).exists():
        shutil.copy(f, cache / f.name)

mine = os.environ.get("PANEL_TRACKER_MY_PROJECTS")
if mine:
    Path(mine).expanduser().mkdir(parents=True, exist_ok=True)

from panel_tracker.server import main  # noqa: E402  (after the environment is set)

main()
