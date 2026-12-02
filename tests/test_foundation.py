from pathlib import Path

import pytest

from panel_tracker.citations import index_docs, verify
from panel_tracker.confidence import combine, evidence_confidence, handoff
from panel_tracker.docs import Document, load_project
from panel_tracker.ids import canonical, match_to_known, panel_key
from panel_tracker.schema import AgentResult, Citation, PanelState, StageState


# ---- ids ----

@pytest.mark.parametrize("raw", ["P-04", "P04", "p-4", "Panel 4", "PNL-004", "Panel P-04", "P 04", "PANEL-04"])
def test_panel_variants_normalise_to_same_key(raw):
    assert canonical(raw) == "P-04"


def test_suffix_is_kept_distinct():
    assert canonical("P-04A") == "P-04A"
    assert panel_key("P-04A") != panel_key("P-04")


def test_non_tag_returns_none():
    assert panel_key("Main switchboard") is None


def test_match_exact_normalized_and_none():
    known = ["P-01", "P-02", "P-04"]
    assert match_to_known("P-04", known).quality == "exact"
    m = match_to_known("PNL-004", known)
    assert (m.quality, m.panel_id) == ("normalized", "P-04")
    miss = match_to_known("LP-04", known)  # different prefix: never auto-matched
    assert miss.panel_id is None and miss.candidates == ["P-04"]


# ---- citations ----

def _doc():
    return Document(doc_id="po", file="po.pdf", path=Path("po.pdf"), kind="pdf",
                    pages=["Purchase Order 4500\nLine 1 P-01", "Billing: Supplier may invoice each\npanel upon signed receipt at site."])


def test_verify_exact_page():
    docs = index_docs([_doc()])
    c = verify(Citation(doc_id="po", file="po.pdf", page=2, quote="invoice each panel upon signed receipt"), docs)
    assert c.verified and c.page == 2  # whitespace/newline differences tolerated


def test_verify_corrects_wrong_page():
    docs = index_docs([_doc()])
    c = verify(Citation(doc_id="po", file="po.pdf", page=1, quote="upon signed receipt at site"), docs)
    assert c.verified and c.page == 2


def test_verify_rejects_fabricated_quote():
    docs = index_docs([_doc()])
    c = verify(Citation(doc_id="po", file="po.pdf", page=2, quote="invoice on shipment"), docs)
    assert not c.verified


def test_verify_rejects_unknown_doc_and_tiny_quote():
    docs = index_docs([_doc()])
    assert not verify(Citation(doc_id="nope", file="nope.pdf", page=1, quote="Purchase Order"), docs).verified
    assert not verify(Citation(doc_id="po", file="po.pdf", page=1, quote="P"), docs).verified


# ---- confidence ----

def test_confidence_and_handoff():
    assert combine(0.95, 1.0) == 0.95
    assert handoff(0.9) == (False, False)
    assert handoff(0.7) == (True, False)
    assert handoff(0.3) == (True, True)
    unverified = [Citation(doc_id="x", file="x", quote="abc", verified=False)]
    assert evidence_confidence(unverified) <= 0.4
    assert evidence_confidence([]) == 0.0


# ---- schema chaining ----

def test_merge_upstream_carries_stages_without_overwriting():
    up = AgentResult(agent="approval", project_id="alpha", inputs_digest="x")
    up.panels["P-04"] = PanelState(panel_id="P-04", release=StageState(status="RELEASABLE"))
    down = AgentResult(agent="receiving", project_id="alpha", inputs_digest="y")
    down.panels["P-04"] = PanelState(panel_id="P-04", receipt=StageState(status="SHIPPED_NOT_RECEIVED"))
    down.merge_upstream(up)
    p = down.panels["P-04"]
    assert p.release.status == "RELEASABLE" and p.receipt.status == "SHIPPED_NOT_RECEIVED"
    roundtrip = AgentResult.model_validate_json(down.model_dump_json())
    assert roundtrip == down


# ---- docs ----

def test_load_csv_rows_have_spreadsheet_row_numbers(tmp_path):
    (tmp_path / "log.csv").write_text("Submittal,Panels,Action\nS-001,P-01;P-02,A\nS-002,P-03,C\n")
    (tmp_path / "labels.json").write_text("{}")  # ground truth must never be loaded as input
    docs = load_project(tmp_path)
    assert [d.file for d in docs] == ["log.csv"]
    d = docs[0]
    assert d.rows[0]["_row"] == 2 and d.rows[1]["Action"] == "C"
    assert "[row 3] S-002 | P-03 | C" in d.pages[0]


# ---- range expansion ----

from panel_tracker.ids import expand_tags  # noqa: E402


@pytest.mark.parametrize("raw,want", [
    ("P-01 thru P-03", ["P-01", "P-02", "P-03"]),
    ("PNL-001 to PNL-003", ["P-01", "P-02", "P-03"]),
    ("P-04, P-05", ["P-04", "P-05"]),
    ("Panels P-01 thru P-02", ["P-01", "P-02"]),
    ("LP-1 thru P-3", ["LP-1 thru P-3"]),  # mismatched prefixes: kept as-is so matching rejects it
    ("LP-2A & 2B", ["LP-2A", "LP-02B"]),  # log shorthand borrows the prefix
    ("LP-2A/B", ["LP-2A", "LP-02B"]),
    ("DP-1A / DP-1B", ["DP-1A", "DP-1B"]),
])
def test_expand_tags(raw, want):
    assert expand_tags(raw) == want


# ---- spec compliance text compare ----

from panel_tracker.agents.commitment import Requirement, compare  # noqa: E402
from panel_tracker.agents.common import Cite  # noqa: E402


@pytest.mark.parametrize("attr,spec,proposed,want", [
    ("bus", "hard-drawn copper", "Cu", "COMPLIES"),
    ("bus", "copper, tin-plated", "Al", "DEVIATES"),
    ("listing", "UL 67", "UL67", "COMPLIES"),
    ("listing", "UL 67", "UL 891", "DEVIATES"),
    ("enclosure", "NEMA 250, Type 1", "Type 1", "COMPLIES"),
    ("enclosure", "NEMA 1", "NEMA 12", "DEVIATES"),
    ("enclosure", "NEMA 1", "NEMA 3R", "DEVIATES"),
    ("voltage", "480Y/277V, 3-phase, 4-wire", "480Y/277", "COMPLIES"),
    ("voltage", "480Y/277 V, three phase, four wire, 60 Hz", "208Y/120", "DEVIATES"),
])
def test_compare_text(attr, spec, proposed, want):
    req = Requirement(attribute=attr, min_number=None, text=spec, cite=Cite(file="s", page=1, quote="q"))
    assert compare(req, proposed) == want


def test_requirement_scoped_by_voltage():
    from panel_tracker.agents.commitment import applies
    q = Requirement(attribute="aic_ka", min_number=22, text=None, cite=Cite(file="s", page=1, quote="q"),
                    applies_to="208Y/120V panelboards")
    assert applies(q, "208Y/120V") and not applies(q, "480Y/277V") and applies(q, None)
    assert applies(q.model_copy(update={"applies_to": None}), "480Y/277V")


def test_receipt_tag_drops_section_words():
    from panel_tracker.agents.receiving import _tag
    assert _tag("MDP-1 split 1 of 2") == "MDP-1" and _tag("DP-1A Section 2 of 2") == "DP-1A" and _tag("PNL 2HA") == "PNL 2HA"


def test_project_suggestions_search_name_and_description():
    from panel_tracker.server import complete_value
    assert complete_value("project", "", None)[0] == "alpha"
    assert complete_value("project", "kest", None) == ["kestrel_ridge"]
    assert set(complete_value("project", "real", None)) == {"kestrel_ridge", "harlow_gap"}
    assert complete_value("panel", "4", "no_such_project") == []


def test_dashboard_without_project_lists_projects():
    from panel_tracker.server import picker_data, picker_md
    d = picker_data()
    names = [p["name"] for p in d["picker"]]
    assert names[0] == "alpha" and {"kestrel_ridge", "harlow_gap"} <= set(names)
    assert {p["group"] for p in d["picker"]} == {"Demo", "Real-style paperwork", "Evaluation sets"}
    assert "`alpha`" in picker_md(d)


def test_source_view_highlights_and_stays_in_project():
    from pathlib import Path
    from panel_tracker.sources import source_view
    alpha = Path(__file__).resolve().parents[1] / "data" / "projects" / "alpha"
    v = source_view(alpha, "purchase_order.pdf", 2, "Supplier may invoice each panel only upon signed receipt of that panel at site.")
    assert v["found"] and len(v["boxes"]) == 1 and all(0 <= b["x"] and b["x"] + b["w"] <= 1.0001 for b in v["boxes"])
    t = source_view(alpha, "submittal_log.csv", 1, "26 24 16-004 | 0 | P-04")
    assert t["kind"] == "text" and t["found"]
    with pytest.raises(ValueError):
        source_view(alpha, "../../../README.md", 1, "x")


def test_what_changed_diff():
    from panel_tracker.server import changes_md, diff
    old = {"at": "2026-12-01T09:00:00", "files": ["a.pdf"], "money_on_hold": 26500, "actions": 10,
           "panels": {"P-04": {"receipt": "SHIPPED_NOT_RECEIVED", "billing": "HOLD"}}}
    new = {"at": "2026-12-01T09:05:00", "files": ["a.pdf", "delivery_receipt_P-04.pdf"], "money_on_hold": 0, "actions": 9,
           "panels": {"P-04": {"receipt": "RECEIVED", "billing": "APPROVE"}}}
    ch = diff(old, new)
    assert ch["files_added"] == ["delivery_receipt_P-04.pdf"] and len(ch["moved"]) == 2
    md = changes_md(ch, "alpha")
    assert "USD 26,500 → **USD 0**" in md and "P-04 billing: hold → **approve**" in md
    assert "Nothing changed" in changes_md(diff(new, new), "alpha") and diff(None, new)["first_look"]


def test_my_projects_new_project_and_empty_state(tmp_path, monkeypatch):
    from panel_tracker import server
    monkeypatch.setattr(server, "MY_DIR", tmp_path / "Panel Tracker")
    monkeypatch.setenv("PANEL_TRACKER_NO_OPEN", "1")
    assert server._key("Riverside DC") == server._key("riverside-dc") == "riverside_dc"
    assert server._safe_name(' ../Ri/ver:side DC ') == "Riverside DC"
    with pytest.raises(ValueError):
        server._safe_name(" / ")
    (tmp_path / "Panel Tracker" / "Riverside DC").mkdir(parents=True)
    key, _ = server._resolve("riverside dc", None)
    assert key.endswith("Riverside DC") and server.empty_state(key).structured_content["empty_project"]["name"] == "Riverside DC"
    pk = server.picker_data()["picker"]
    assert pk[0]["name"] == "Riverside DC" and pk[0]["group"] == "My projects" and pk[0]["documents"] == 0


def test_portfolio_never_calls_the_model(tmp_path, monkeypatch):
    import shutil
    from pathlib import Path
    from panel_tracker import llm, server
    monkeypatch.setattr(server, "MY_DIR", tmp_path / "mine")
    monkeypatch.setattr(llm, "CACHE_DIR", tmp_path / "empty_cache")  # nothing saved: every project is unread
    monkeypatch.setattr(server, "_last", {})
    (tmp_path / "mine" / "Empty PO").mkdir(parents=True)
    (tmp_path / "mine" / "New PO").mkdir()
    shutil.copy(Path(__file__).resolve().parents[1] / "data/projects/alpha/purchase_order.pdf", tmp_path / "mine" / "New PO")
    monkeypatch.setattr(llm, "_call", lambda *a, **k: (_ for _ in ()).throw(AssertionError("live model call")))
    rows = {r["name"]: r["state"] for r in server.portfolio_data()["rows"]}
    assert rows["Empty PO"] == "empty" and rows["New PO"] == "unread" and rows["alpha"] == "unread"
    assert "not read yet" in server.portfolio_md(server.portfolio_data())
