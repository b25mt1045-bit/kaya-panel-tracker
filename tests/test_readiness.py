"""Site readiness rules: is the panel early for its room, and what happens when the schedule doesn't say."""

from datetime import date
from pathlib import Path

import pytest

from panel_tracker import actions, llm
from panel_tracker.agents import common, readiness, receiving
from panel_tracker.docs import Document
from panel_tracker.schema import AgentResult, PanelState, StageState
from test_pipeline_offline import PROJECTS, fake_extract, fake_transcribe

SCHED = "Elec Room 1 ready 2027-03-15\nElec Room 1 ready 2027-04-01\nP-01 is in Elec Room 1\nP-01 is in Elec Room 2\nElec Room 2 ready 2027-02-10"
PO = "P-01 wanted on site 2027-03-01"
ACK = "P-01 ships 2027-02-01"


class Row:
    def __init__(self, ship):
        self.promised_ship_date, self.cite = ship, common.Cite(file="ack.txt", page=1, quote=ACK)


def run(monkeypatch, rooms, places, ship="2027-02-01", slack=None, shipped=False, schedule=True, today=date(2027, 1, 10)):
    """One panel, P-01, against a schedule the model is said to have read as `rooms` and `places`."""
    texts = {"po.txt": PO, "ack.txt": ACK} | ({"sched.txt": SCHED} if schedule else {})
    docs = [Document(doc_id=f[:-4], file=f, path=Path(__file__), kind="text", pages=[t]) for f, t in texts.items()]
    p = common.Project("t", Path("."), docs, {"sched.txt": "site_schedule"})
    q = lambda f, s: common.Cite(file=f, page=1, quote=s)
    po = common.POExtract(po_number=None, po_total=None, po_total_cite=None, release_clause=None, billing_clause=None,
                          notes=None, lines=[common.POLine(line="1", panel_tag="P-01", description=None, qty=1, unit_price=1,
                                                           required_on_site="2027-03-01", cite=q("po.txt", PO))])
    ex = readiness.ScheduleExtract(
        rooms=[readiness.RoomDate(room=r, ready_date=d, cite=q("sched.txt", f"{r} ready {d}" if d else r)) for r, d in rooms],
        panel_rooms=[readiness.PanelRoom(panel_tag=t, room=r, cite=q("sched.txt", f"P-01 is in {r}")) for t, r in places], notes=None)
    asn = [receiving.ShipLine(panel_tag="P-01", serial=None, ship_date=None, section=None, sections_total=None,
                              cite=q("ack.txt", ACK))] if shipped else []
    monkeypatch.setattr(llm, "extract", lambda M, *a, **k: ex)
    monkeypatch.setattr(receiving, "extract", lambda p: receiving.ReceivingExtract(shipped=asn, receipts=[], notes=None))
    r = AgentResult(agent="commitment", project_id="t", inputs_digest="")
    r.panels["P-01"] = PanelState(panel_id="P-01", release=StageState(status="ON_HOLD", detail={"slack_days": slack}))
    out = readiness.check(p, po, r, {"P-01": Row(ship)} if ship else {}, today)
    if "P-01" in out:
        f, r.panels["P-01"].readiness = out["P-01"]
        r.findings.append(f)
        return f, r
    return None, r


ROOM1 = ("Elec Room 1", "2027-03-15")


def test_early_from_the_suppliers_promise(monkeypatch):
    f, r = run(monkeypatch, [ROOM1], [("P-01", "elec room 1")])  # ships 02-01 + 7 days = 02-08; room 03-15
    assert f.status == "EARLY" and "35 day(s) in storage" in f.reason and "USD" not in f.reason
    assert f.human_role == "buyer" and f.question_for_human == "Ask the supplier to hold P-01 until 2027-03-15: room not ready."
    assert {c.file for c in f.citations} == {"sched.txt", "ack.txt"} and all(c.verified for c in f.citations)
    (a,) = actions.build(r)
    assert (a.due, a.days_left, a.role) == ("2027-02-01", 22, "buyer")  # before it leaves the factory


def test_promised_date_already_passed_means_ask_today_not_overdue_release(monkeypatch):
    _, r = run(monkeypatch, [ROOM1], [("P-01", "Elec Room 1")], today=date(2027, 2, 3))
    (a,) = actions.build(r)
    assert (a.due, a.days_left) == ("now", 0)


def test_ready_needs_nobody(monkeypatch):
    f, r = run(monkeypatch, [("Elec Room 2", "2027-02-10")], [("P-01", "Elec Room 2")], ship="2027-02-03")  # lands on the day
    assert f.status == "READY" and not f.needs_human and actions.build(r) == []


@pytest.mark.parametrize("slack, status, days", [(10, "EARLY", 14), (-10, "EARLY", 4), (-14, "READY", 0)])
def test_without_a_promise_the_po_date_counts_moved_out_by_a_late_release(monkeypatch, slack, status, days):
    f, r = run(monkeypatch, [ROOM1], [("P-01", "Elec Room 1")], ship=None, slack=slack)
    assert (f.status, r.panels["P-01"].readiness.detail["days_early"]) == (status, days)
    assert "has not promised a date" in f.reason


@pytest.mark.parametrize("rooms, places, why", [
    ([ROOM1], [("P-01", "Elec Room 1"), ("P-01", "Elec Room 2")], "more than one room"),
    ([("Elec Room 1", None)], [("P-01", "Elec Room 1")], "no ready date"),
    ([ROOM1, ("Elec Room 1", "2027-04-01")], [("P-01", "Elec Room 1")], "more than one ready date"),
    ([("Elec Room 1", "2027-09-09")], [("P-01", "Elec Room 1")], "no ready date"),  # invented: quote isn't in the schedule
])
def test_missing_or_contradictory_schedule_is_unknown(monkeypatch, rooms, places, why):
    f, _ = run(monkeypatch, rooms, places)
    assert f.status == "UNKNOWN" and why in f.reason and f.human_role == "buyer"


def test_silent_when_shipped_or_no_schedule_or_unrelated_schedule(monkeypatch):
    assert run(monkeypatch, [ROOM1], [("P-01", "Elec Room 1")], shipped=True)[0] is None
    f, r = run(monkeypatch, [ROOM1], [("P-01", "Elec Room 1")], schedule=False)
    assert f is None and r.unresolved == []
    f, r = run(monkeypatch, [ROOM1], [("CRAH-9", "Elec Room 1")])
    assert f is None and len(r.unresolved) == 1


def test_a_schedule_the_model_could_not_sort_is_reported(monkeypatch):
    text = "Room readiness schedule\nRoom | Ready"
    p = common.Project("t", Path("."), [Document(doc_id="s", file="s.txt", path=Path(__file__), kind="text", pages=[text])], {})
    r = AgentResult(agent="commitment", project_id="t", inputs_digest="", panels={"P-01": PanelState(panel_id="P-01")})
    assert readiness.check(p, None, r, {}, date(2027, 1, 1)) == {} and "s.txt" in r.unresolved[0]


def test_only_schedule_projects_use_the_new_document_type(monkeypatch):
    """Every other document must be routed with the request it always had, so its saved answers still apply."""
    seen = {}

    def spy(M, instruction, docs, stats, model=None):
        if M is common._SiteDocTypes:
            seen[cur] = [d.file for d in docs]
        return fake_extract(M, instruction, docs, stats, model)

    monkeypatch.setattr(llm, "extract", spy)
    monkeypatch.setattr(llm, "transcribe_image", lambda d, s: fake_transcribe(d, s) if (d.path.parent / "labels.json").exists() else d)
    dirs = [d for root in (PROJECTS, PROJECTS.parent / "realdoc") for d in root.iterdir() if d.is_dir()]
    for d in dirs:
        cur = d.name
        common.load(d)
    assert seen == {"alpha": ["room_readiness_schedule.pdf"], "eval_holdout_0": ["area_turnover_lookahead.pdf"]}


def test_a_late_panel_is_not_expedited_into_an_unready_room(monkeypatch):
    """AT_RISK and EARLY on one panel: the buyer must not be told to pay to speed it up."""
    from panel_tracker.agents import commitment

    state = StageState(status="EARLY", detail={"hold_until": "2027-06-01"})
    d = PROJECTS / "eval_dev_4"
    monkeypatch.setattr(llm, "extract", fake_extract)
    monkeypatch.setattr(llm, "transcribe_image", fake_transcribe)
    ask = lambda: next(f.question_for_human for f in commitment.analyze(str(d), None, "2027-01-19").findings
                       if f.panel_id == "P-01" and f.check == "commitment")
    assert "pull in P-01" in ask()
    f = common.finding("commitment", "P-01", "readiness", "EARLY", "x", [])
    monkeypatch.setattr(readiness, "check", lambda *a: {"P-01": (f, state)})
    assert ask() == "Don't pay to expedite P-01: its room is not ready until 2027-06-01."
