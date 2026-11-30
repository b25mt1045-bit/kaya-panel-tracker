"""Run the four specialists in order, each feeding the next, and print a panel summary.

    uv run python -m panel_tracker.pipeline data/projects/alpha [--json out.json]

This is what Amber does when it chains the MCP servers; it is also the demo backup.
"""

from __future__ import annotations

import argparse
import json

from .agents import approval, commitment, invoice, receiving
from .schema import AgentResult


def run(project_dir: str, as_of: str | None = None) -> AgentResult:
    a = approval.analyze(project_dir, None, as_of)
    if not a.panels:  # the PO read failed (usually a transient quota error): retry once, keep only the good run
        a = approval.analyze(project_dir, None, as_of)
    c = commitment.analyze(project_dir, a, as_of)
    rc = receiving.analyze(project_dir, c, as_of)
    inv = invoice.analyze(project_dir, rc, as_of)
    inv.findings = a.findings + c.findings + rc.findings + inv.findings
    inv.unresolved = sorted(set(a.unresolved + c.unresolved + rc.unresolved + inv.unresolved))
    for k in ("model_calls", "tokens_in", "tokens_out", "cache_read_tokens", "cost_usd", "latency_ms"):
        setattr(inv.run_stats, k, sum(getattr(x.run_stats, k) for x in (a, c, rc, inv)))
    inv.agent = "pipeline"
    return inv


def summary(res: AgentResult) -> str:
    s = lambda x: x.status if x else "-"
    slack = {pid: st.release.detail.get("slack_days") for pid, st in res.panels.items() if st.release}
    out = [f"{'panel':<9}{'release':<15}{'release by':<20}{'commitment':<24}{'compliance':<11}{'receipt':<25}billing"]
    for pid, st in res.panels.items():
        bill = f"{st.billing.status} -> {st.billing.detail.get('decision')}" if st.billing else "-"
        rb = st.release.detail.get("release_by") if st.release else None
        rb = f"{rb} ({slack[pid]:+d}d)" if rb else "-"
        out.append(f"{pid:<9}{s(st.release):<15}{rb:<20}{s(st.commitment):<24}{s(st.compliance):<11}"
                   f"{s(st.receipt):<25}{bill}")
    def urgency(f):  # overdue releases (negative slack), then invoices on hold (today), then deadlines, then the rest
        if f.check == "release" and slack.get(f.panel_id) is not None:
            return slack[f.panel_id]
        return 0 if f.agent == "invoice" else 10_000

    human = sorted((f for f in res.findings if f.needs_human), key=urgency)
    out.append(f"\n{len(human)} item(s) need a person, most urgent first:")
    out += [f"  [{f.human_role}] {f.panel_id or '-'}: {f.question_for_human or f.reason}" for f in human]
    rs = res.run_stats
    out.append(f"\nmodels: {', '.join(rs.models) or 'none (all cached)'} | calls {rs.model_calls} | "
               f"cost ${rs.cost_usd:.4f} | model time {rs.latency_ms / 1000:.1f}s")
    if res.unresolved:
        out.append("unresolved: " + " | ".join(res.unresolved))
    return "\n".join(out)


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("project_dir")
    ap.add_argument("--json")
    ap.add_argument("--as-of", help="YYYY-MM-DD used as 'today' for deadlines (default: today)")
    a = ap.parse_args()
    res = run(a.project_dir, a.as_of)
    print(summary(res))
    if a.json:
        with open(a.json, "w") as f:
            json.dump(res.model_dump(mode="json"), f, indent=2)


if __name__ == "__main__":
    main()
