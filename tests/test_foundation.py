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
])
def test_expand_tags(raw, want):
    assert expand_tags(raw) == want
