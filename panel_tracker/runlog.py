"""Append-only JSONL log of every agent run: inputs, models, tokens, cost, latency, findings."""

from __future__ import annotations

import json
import os
from datetime import datetime, timezone
from pathlib import Path

from .schema import AgentResult

LOG_DIR = Path(os.getenv("PANEL_TRACKER_RUN_LOG", "runs"))


def log_run(result: AgentResult, tool: str, args: dict) -> None:
    LOG_DIR.mkdir(parents=True, exist_ok=True)
    entry = {
        "ts": datetime.now(timezone.utc).isoformat(),
        "agent": result.agent,
        "tool": tool,
        "args": args,
        "project_id": result.project_id,
        "inputs_digest": result.inputs_digest,
        "run_stats": result.run_stats.model_dump(),
        "n_findings": len(result.findings),
        "n_needs_human": sum(f.needs_human for f in result.findings),
    }
    with (LOG_DIR / f"{result.agent}.jsonl").open("a", encoding="utf-8") as f:
        f.write(json.dumps(entry) + "\n")
