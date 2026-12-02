"""Score the suite against generated projects' ground truth.

    uv run python eval/run_eval.py --split holdout          # live model, unseen wording
    uv run python eval/run_eval.py --split dev --offline    # rules-only check, no API (dev template only)

Writes eval/report_<split>.md and eval/results_<split>.json. An UNCERTAIN answer
counts as "abstained", not wrong: handing a hard case to a person is what we want.
"Confident wrong" = wrong and not sent to a person; the target is zero.
"""

from __future__ import annotations

import argparse
import json
import sys
from collections import defaultdict
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from panel_tracker import pipeline  # noqa: E402

PROJECTS = ROOT / "data" / "projects"
CHECKS = ["release", "missing_approvals", "release_by", "commitment", "deviations", "readiness", "days_early", "receipt", "billing"]


def score_project(project: Path) -> dict:
    labels = json.loads((project / "labels.json").read_text())
    res = pipeline.run(str(project), labels.get("as_of"))
    human = {(f.panel_id, f.check) for f in res.findings if f.needs_human}
    rows = []  # [check, outcome, confidence, sent_to_person]

    def add(check, finding_check, pid, got, want, stage):
        if stage is None or stage.status == "UNCERTAIN":
            rows.append([check, "abstained", stage.confidence if stage else 0.0, True])
        else:
            rows.append([check, "correct" if got == want else "wrong", stage.confidence,
                         (pid, finding_check) in human])

    for pid, want in labels["panels"].items():
        st = res.panels.get(pid)
        if st is None:
            rows += [[c, "abstained", 0.0, True] for c in CHECKS[:-1]
                     if c not in ("release_by", "readiness", "days_early") or c in want]
            continue
        rel = st.release
        add("release", "release", pid, rel and rel.status, want["release"], rel)
        add("missing_approvals", "release", pid, rel and rel.detail.get("missing_approvals"), want["missing_approvals"], rel)
        if "release_by" in want:
            got_rb = rel.detail.get("release_by") if rel else None
            if got_rb is None:  # lead time not available: the agent says so instead of guessing
                rows.append(["release_by", "abstained", 0.0, True])
            else:
                add("release_by", "release", pid, got_rb, want["release_by"], rel)
        add("commitment", "commitment", pid, st.commitment and st.commitment.status, want["commitment"], st.commitment)
        if st.commitment is None or st.commitment.status == "UNCERTAIN":
            rows.append(["deviations", "abstained", 0.0, True])  # acknowledgement unreadable: nothing checked
        else:
            got_dev = st.compliance.detail.get("deviations", []) if st.compliance else []
            sent = any((pid, f"compliance:{a}") in human for a in got_dev)
            rows.append(["deviations", "correct" if got_dev == want["deviations"] else "wrong",
                         st.compliance.confidence if st.compliance else 0.9, sent])
        site = st.readiness
        if "readiness" in want:
            add("readiness", "readiness", pid, site and site.status, want["readiness"], site)
            add("days_early", "readiness", pid, site and site.detail.get("days_early", 0), want["days_early"], site)
        elif site is not None:  # no schedule, or already shipped: the check must stay silent
            rows.append(["readiness", "wrong", site.confidence, (pid, "readiness") in human])
        add("receipt", "receipt", pid, st.receipt and st.receipt.status, want["receipt"], st.receipt)

    bills = {(f.id.split(":")[1], f.panel_id): f for f in res.findings
             if f.agent == "invoice" and f.check.startswith("line:")}
    for ln in labels["invoice_lines"]:
        f = bills.pop((ln["invoice"], ln["panel_id"]), None)
        if f is None or f.status == "UNCERTAIN":
            rows.append(["billing", "abstained", f.confidence if f else 0.0, True])
        else:
            got = f.suggested_action.split()[0]
            rows.append(["billing", "correct" if got == ln["decision"] else "wrong", f.confidence, f.needs_human])
    rows += [["billing", "wrong", f.confidence, f.needs_human] for f in bills.values()]  # lines that don't exist

    cits = [c for f in res.findings for c in f.citations]
    return {"project": project.name, "rows": rows, "citations": len(cits),
            "citations_verified": sum(c.verified for c in cits), "run_stats": res.run_stats.model_dump(),
            "unresolved": res.unresolved}


def report(results: list[dict], split: str, offline: bool) -> str:
    by = defaultdict(lambda: defaultdict(int))
    buckets = defaultdict(lambda: [0, 0])
    confident_wrong = 0
    for r in results:
        for check, outcome, conf, sent in r["rows"]:
            by[check][outcome] += 1
            if outcome != "abstained":
                b = "0.95+" if conf >= 0.95 else "0.85-0.95" if conf >= 0.85 else "0.60-0.85" if conf >= 0.6 else "<0.60"
                buckets[b][0] += outcome == "correct"
                buckets[b][1] += 1
            confident_wrong += outcome == "wrong" and not sent
    pct = lambda a, b: f"{a / b:.1%}" if b else "-"
    out = [f"# Evaluation report: split `{split}`" + (" (offline rules check, model stubbed)" if offline else ""),
           "", f"Projects: {', '.join(r['project'] for r in results)}", "",
           "| check | total | correct | wrong | abstained | accuracy | accuracy when answered |",
           "|---|---|---|---|---|---|---|"]
    tot = defaultdict(int)
    for check in CHECKS:
        d = by[check]
        n = d["correct"] + d["wrong"] + d["abstained"]
        if n:
            for k in ("correct", "wrong", "abstained"):
                tot[k] += d[k]
            out.append(f"| {check} | {n} | {d['correct']} | {d['wrong']} | {d['abstained']} | "
                       f"{pct(d['correct'], n)} | {pct(d['correct'], d['correct'] + d['wrong'])} |")
    n = sum(tot.values())
    out.append(f"| **all** | {n} | {tot['correct']} | {tot['wrong']} | {tot['abstained']} | "
               f"{pct(tot['correct'], n)} | {pct(tot['correct'], tot['correct'] + tot['wrong'])} |")
    cits = sum(r["citations"] for r in results)
    ver = sum(r["citations_verified"] for r in results)
    out += ["", f"**Confident wrong answers** (wrong and not sent to a person): {confident_wrong}",
            f"**Citations verified** (quote found on the cited page): {ver}/{cits} ({pct(ver, cits)})",
            "", "Calibration (answered checks only):", "", "| confidence | answered | accuracy |", "|---|---|---|"]
    out += [f"| {b} | {buckets[b][1]} | {pct(*buckets[b])} |" for b in ("0.95+", "0.85-0.95", "0.60-0.85", "<0.60")
            if buckets[b][1]]
    k = max(len(results), 1)
    calls = sum(r["run_stats"]["model_calls"] for r in results)
    cost = sum(r["run_stats"]["cost_usd"] for r in results)
    ms = sum(r["run_stats"]["latency_ms"] for r in results)
    models = sorted({m for r in results for m in r["run_stats"]["models"]})
    out += ["", f"Models: {', '.join(models) or 'none'}",
            f"Per project (mean): {calls / k:.1f} model calls, ${cost / k:.4f}, {ms / k / 1000:.1f}s model time "
            "(includes free-tier rate-limit waits; cached calls cost nothing and are not counted)."]
    unresolved = sorted({u for r in results for u in r["unresolved"]})
    if unresolved:
        out += ["", "Unresolved (the agents declined to guess):"] + [f"- {u}" for u in unresolved]
    return "\n".join(out) + "\n"


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--split", choices=["alpha", "dev", "holdout", "all"], default="holdout")
    ap.add_argument("--offline", action="store_true", help="stub the model with the dev-template reader in tests/")
    a = ap.parse_args()
    if a.offline:
        if a.split in ("holdout", "all"):
            sys.exit("--offline only understands the dev template; use --split alpha or dev.")
        sys.path.insert(0, str(ROOT / "tests"))
        import test_pipeline_offline as t

        from panel_tracker import llm
        llm.extract, llm.transcribe_image = t.fake_extract, t.fake_transcribe
    pick = {"alpha": lambda n: n == "alpha", "dev": lambda n: n.startswith("eval_dev_"),
            "holdout": lambda n: n.startswith("eval_holdout_"), "all": lambda n: True}[a.split]
    projects = sorted(p for p in PROJECTS.iterdir() if p.is_dir() and pick(p.name))
    results = []
    for p in projects:
        print(f"scoring {p.name} ...", flush=True)
        results.append(score_project(p))
    text = report(results, a.split, a.offline)
    name = f"{a.split}{'_offline' if a.offline else ''}"
    (ROOT / "eval" / f"report_{name}.md").write_text(text)
    (ROOT / "eval" / f"results_{name}.json").write_text(json.dumps(results, indent=2, default=str))
    print(text)


if __name__ == "__main__":
    main()
