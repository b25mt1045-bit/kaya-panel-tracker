"""Grade a pipeline JSON (from `pipeline --json`) against data/realdoc/expected.json.

    uv run python data/realdoc/grade.py runs/kestrel.json [expected_harlow.json]
"""

import json
import sys
from pathlib import Path

exp = json.loads((Path(__file__).parent / (sys.argv[2] if len(sys.argv) > 2 else "expected.json")).read_text())
res = json.loads(Path(sys.argv[1]).read_text())
panels = res["panels"]
rows, ok = [], 0


def check(name, want, got):
    global ok
    good = want == got
    ok += good
    rows.append(f"{'ok ' if good else 'XX '} {name:<34} want {want!s:<26} got {got}")


check("panel list", sorted(exp["panels"]), sorted(panels))
for stage in ("release", "commitment", "compliance", "receipt"):
    for pid, want in exp[stage].items():
        st = (panels.get(pid) or {}).get(stage)
        check(f"{stage} {pid}", want, st and st["status"])
for pid, want in exp["missing_approvals"].items():
    st = (panels.get(pid) or {}).get("release") or {}
    check(f"missing approvals {pid}", want, st.get("detail", {}).get("missing_approvals"))
for pid, want in exp["release_by"].items():
    st = (panels.get(pid) or {}).get("release") or {}
    check(f"release_by {pid}", want, st.get("detail", {}).get("release_by"))
for pid, want in exp["deviations"].items():
    st = (panels.get(pid) or {}).get("compliance") or {}
    check(f"deviations {pid}", want, st.get("detail", {}).get("deviations"))
got_lines = {}
for pid, st in panels.items():
    for ln in ((st.get("billing") or {}).get("detail") or {}).get("lines", []):
        got_lines[f"{ln['invoice']}:{pid}"] = ln["decision"]
for k, want in exp["invoice_lines"].items():
    check(f"invoice {k}", want, got_lines.get(k))

cits = [c for f in res["findings"] for c in f["citations"]]
print("\n".join(rows))
print(f"\n{ok}/{len(rows)} checks correct | citations verified {sum(c['verified'] for c in cits)}/{len(cits)}")
print("extra invoice lines:", {k: v for k, v in got_lines.items() if k not in exp["invoice_lines"]} or "none")
print("project-level findings:", [(f["id"], f["status"]) for f in res["findings"] if f["panel_id"] is None] or "none")
print("unresolved:", *res["unresolved"], sep="\n  ")
