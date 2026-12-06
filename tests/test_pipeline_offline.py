"""End-to-end rules check without the Claude API.

`llm.extract` is replaced by a regex reader for the generator's *dev* template,
so quotes still come verbatim from the real PDFs/CSVs and still pass through the
citation verifier. Everything else (routing, matching, rules, chaining,
confidence) runs for real and is compared with each project's labels.json.
"""

import json
import os
import re
from pathlib import Path

import pytest

from panel_tracker import llm, pipeline
from panel_tracker.agents import approval, commitment, common, invoice, readiness, receiving

PROJECTS = Path(os.getenv("PANEL_TRACKER_PROJECTS", Path(__file__).resolve().parents[1] / "data" / "projects"))
DEV = sorted(p for p in PROJECTS.glob("*") if p.name == "alpha" or p.name.startswith("eval_dev_"))


def _lines(doc):
    for page_no, text in enumerate(doc.pages, 1):
        for ln in text.splitlines():
            yield page_no, ln.strip()


def _cite(doc, page, quote):
    return common.Cite(file=doc.file, page=page, quote=quote)


def fake_extract(M, instruction, docs, stats, model=None):
    if M in (common._DocTypes, common._SiteDocTypes):
        row = common._DocType if M is common._DocTypes else common._SiteDocType
        kinds = [("purchase_order", "purchase_order"), ("change_order", "change_order"),
                 ("spec_", "specification"), ("submittal_log", "submittal_log"),
                 ("acknowledgement", "order_acknowledgement"), ("shipping_notice", "shipping_notice"),
                 ("delivery_receipt", "delivery_receipt"), ("invoice", "invoice"), ("readiness_schedule", "site_schedule")]
        return M(docs=[row(file=d.file, doc_type=next((t for k, t in kinds if k in d.file), "other"))
                       for d in docs])
    if M is common.POExtract:
        (d,) = docs
        lines, rel, bill, total, total_cite = [], None, None, None, None
        for pg, ln in _lines(d):
            if m := re.match(r"^(\d+) \| (\S+) \| (.+?) \| (\d+) \| ([\d,]+) \| (\d{4}-\d\d-\d\d)$", ln):
                lines.append(common.POLine(line=m[1], panel_tag=m[2], description=m[3], qty=float(m[4]),
                                           unit_price=float(m[5].replace(",", "")), required_on_site=m[6],
                                           cite=_cite(d, pg, ln)))
            elif "release any panel" in ln:
                rel = common.ReleaseClause(requires_engineer_approval=True, requires_owner_approval=True, cite=_cite(d, pg, ln))
            elif "may invoice each panel" in ln:
                bill = common.BillingClause(condition="on_receipt" if "receipt" in ln else "on_shipment", cite=_cite(d, pg, ln))
            elif ln.startswith("PO total"):
                total, total_cite = float(ln.split("USD")[1].replace(",", "")), _cite(d, pg, ln)
        return M(po_number=None, lines=lines, po_total=total, po_total_cite=total_cite, release_clause=rel,
                 billing_clause=bill, notes=None)
    if M is common.ChangeExtract:
        changes = []
        for d in docs:
            for pg, ln in _lines(d):
                if m := re.search(r"panel (\S+): unit price revised from USD [\d,]+ to USD ([\d,]+)", ln):
                    changes.append(common.POChange(panel_tag=m[1], field="unit_price", new_value=m[2], cite=_cite(d, pg, ln)))
                elif m := re.search(r"panel (\S+): required on site date revised from \S+ to (\d{4}-\d\d-\d\d)", ln):
                    changes.append(common.POChange(panel_tag=m[1], field="required_on_site", new_value=m[2], cite=_cite(d, pg, ln)))
        return M(changes=changes, notes=None)
    if M is approval.LeadTimes:
        (d,) = docs
        return M(lead_times=[approval.LeadTime(panel_tag=m[1], weeks=float(m[2]), cite=_cite(d, pg, ln))
                             for pg, ln in _lines(d) if (m := re.match(r"^(\S+) \| (\d+) weeks$", ln))], notes=None)
    if M is approval.ApprovalExtract:
        (d,) = docs
        rows = []
        for pg, ln in _lines(d):
            if m := re.match(r"^\[row \d+\] (.*)$", ln):
                f = [x.strip() for x in m[1].split("|")]
                rows.append(approval.SubmittalRow(submittal_number=f[0], revision=int(f[1]), panel_tags=[f[2]],
                                                  engineer_action_code=f[3][0], engineer_action_text=f[3],
                                                  owner_approved=f[5] == "Approved", comments=f[7] or None,
                                                  cite=_cite(d, pg, ln)))
        return M(rows=rows, notes=None)
    if M is commitment.SpecExtract:
        (d,) = docs
        reqs = []
        for pg, ln in _lines(d):
            c = _cite(d, pg, ln)
            if ln.startswith("A. System voltage:"):
                reqs.append(commitment.Requirement(attribute="voltage", min_number=None, text=ln.split(": ", 1)[1].rstrip("."), cite=c))
            elif m := re.search(r"not less than (\d+) kA", ln):
                reqs.append(commitment.Requirement(attribute="aic_ka", min_number=float(m[1]), text=None, cite=c))
            elif ln.startswith("C. Enclosure:"):
                reqs.append(commitment.Requirement(attribute="enclosure", min_number=None, text="NEMA 1", cite=c))
            elif ln.startswith("D. Bus material:"):
                reqs.append(commitment.Requirement(attribute="bus", min_number=None, text=ln.split(": ")[1].split(",")[0], cite=c))
            elif ln.startswith("E. Listing:"):
                reqs.append(commitment.Requirement(attribute="listing", min_number=None, text="UL 67", cite=c))
        return M(requirements=reqs, notes=None)
    if M is commitment.AckExtract:
        (d,) = docs
        rows, conds = [], []
        for pg, ln in _lines(d):
            f = [x.strip() for x in ln.split("|")]
            if len(f) == 7 and re.match(r"\d{4}-", f[1]):
                rows.append(commitment.AckRow(panel_tag=f[0], promised_ship_date=f[1], voltage=f[2],
                                              aic_ka=float(f[3].split()[0]), enclosure=f[4], bus=f[5], listing=f[6],
                                              cite=_cite(d, pg, ln)))
            elif ln.startswith("Ship dates assume"):
                conds.append(commitment.Condition(text=ln, cite=_cite(d, pg, ln)))
        return M(rows=rows, conditions=conds, notes=None)
    if M is readiness.ScheduleExtract:
        (d,) = docs
        got = [(pg, ln, m) for pg, ln in _lines(d) if (m := re.match(r"^(\S+) \| (.+) \| (\d{4}-\d\d-\d\d)$", ln))]
        return M(rooms=[readiness.RoomDate(room=m[1], ready_date=m[3], cite=_cite(d, pg, ln)) for pg, ln, m in got],
                 panel_rooms=[readiness.PanelRoom(panel_tag=t, room=m[1], cite=_cite(d, pg, ln))
                              for pg, ln, m in got for t in m[2].split(", ")], notes=None)
    if M is receiving.ReceivingExtract:
        shipped, receipts = [], []
        for d in docs:
            if "shipping_notice" in d.file:
                for pg, ln in _lines(d):
                    f = [x.strip() for x in ln.split("|")]
                    if len(f) in (3, 4) and f[1].startswith("SN-"):
                        sec = re.match(r"section (\d+) of (\d+)", f[3]) if len(f) == 4 else None
                        shipped.append(receiving.ShipLine(
                            panel_tag=f[0], serial=f[1], ship_date=f[2], section=int(sec[1]) if sec else None,
                            sections_total=int(sec[2]) if sec else None, cite=_cite(d, pg, ln)))
                continue
            item = sig = None
            exc = None
            for pg, ln in _lines(d):
                if ln.startswith("Item:"):
                    item = (pg, ln)
                elif "ignature" in ln or "Sign:" in ln:
                    sig = (pg, ln)
                elif ln.startswith("Exceptions:"):
                    exc = None if ln.endswith("none") else ln.split(": ", 1)[1]
            m = re.match(r"Item: (\S+)(?: \(section (\d+) of (\d+)\))? Serial: (\S+)", re.sub(r"\s+", " ", item[1]))
            receipts.append(receiving.Receipt(
                file=d.file, panel_tag=m[1], serial=m[4], section=int(m[2]) if m[2] else None,
                sections_total=int(m[3]) if m[3] else None,
                signed="[signed]" in sig[1] or "[signature]" in sig[1], signer=None, received_date=None,
                exception=exc, cite_item=_cite(d, *item), cite_signature=_cite(d, *sig)))
        return M(shipped=shipped, receipts=receipts, notes=None)
    if M is invoice.InvoiceExtract:
        lines = []
        for d in docs:
            inv = re.search(r"INV-\d+", d.file)[0]
            for pg, ln in _lines(d):
                f = [x.strip() for x in ln.split("|")]
                if len(f) == 5 and f[2].isdigit():
                    lines.append(invoice.InvoiceLine(invoice_number=inv, panel_tag=f[0], qty=float(f[2]),
                                                     unit_price=float(f[3].replace(",", "")),
                                                     amount=float(f[4].replace(",", "")), cite=_cite(d, pg, ln)))
        return M(lines=lines, notes=None)
    raise AssertionError(f"unexpected extraction model {M}")


def fake_transcribe(doc, stats):
    """Photos and text-less scanned PDFs: use the generator's reference transcript instead of a vision call."""
    scanned = doc.kind == "image" and not doc.pages or doc.kind == "pdf" and not "".join(doc.pages).strip()
    if scanned:
        text = json.loads((doc.path.parent / "labels.json").read_text())["image_text"][doc.path.name]
        doc.pages, doc.transcribed = [text], True
    return doc


@pytest.fixture(autouse=True)
def no_api(monkeypatch):
    monkeypatch.setattr(llm, "extract", fake_extract)
    monkeypatch.setattr(llm, "transcribe_image", fake_transcribe)


@pytest.mark.parametrize("project", DEV, ids=lambda p: p.name)
def test_pipeline_matches_labels(project):
    labels = json.loads((project / "labels.json").read_text())
    res = pipeline.run(str(project), labels["as_of"])
    assert set(res.panels) == set(labels["panels"])
    for pid, want in labels["panels"].items():
        st = res.panels[pid]
        assert st.release.status == want["release"], pid
        assert st.release.detail["missing_approvals"] == want["missing_approvals"], pid
        if "release_by" in want:
            assert st.release.detail["release_by"] == want["release_by"], pid
            assert st.release.detail["slack_days"] == want["slack_days"], pid
        assert st.commitment.status == want["commitment"], pid
        got_dev = st.compliance.detail["deviations"] if st.compliance else []
        assert got_dev == want["deviations"], pid
        assert st.receipt.status == want["receipt"], pid
        assert (st.readiness.status if st.readiness else None) == want.get("readiness"), pid  # None: stays silent
        assert (st.readiness.detail.get("days_early", 0) if st.readiness else 0) == want.get("days_early", 0), pid
    bills = [f for f in res.findings if f.agent == "invoice" and f.check.startswith("line:")]
    want_lines = sorted((ln["invoice"], ln["panel_id"], ln["decision"]) for ln in labels["invoice_lines"])
    got_lines = sorted((f.id.split(":")[1], f.panel_id, f.suggested_action.split()[0]) for f in bills)
    assert got_lines == want_lines
    assert all(c.verified for f in res.findings for c in f.citations)  # every quote found in its source


def test_alpha_p04_story():
    res = pipeline.run(str(PROJECTS / "alpha"))
    p04 = next(f for f in res.findings if f.agent == "invoice" and f.panel_id == "P-04")
    assert p04.status == "BILLED_BEFORE_ALLOWED" and p04.human_role == "site_receiver"
    assert "upon signed receipt" in " ".join(c.quote for c in p04.citations)  # billing clause is cited


def test_nothing_to_read_never_reaches_the_model(monkeypatch):
    """Sorting failed, so there is no PO to read: say so, and don't ask the model to read an empty list."""
    monkeypatch.undo()  # the real llm.extract
    monkeypatch.setattr(llm, "_cached_call", lambda key, M, call: pytest.fail("model asked") if not key.get("docs", "x") else None)
    monkeypatch.setattr(llm, "transcribe_image", fake_transcribe)
    res = pipeline.run(str(PROJECTS / "alpha"), "2026-12-30")
    assert res.panels == {} and any("could not be sorted" in u for u in res.unresolved)


def test_alpha_action_list_order_and_merge():
    from panel_tracker import actions

    labels = json.loads((PROJECTS / "alpha" / "labels.json").read_text())
    todo = actions.build(pipeline.run(str(PROJECTS / "alpha"), labels["as_of"]))
    keys = [(a.days_left, a.money_on_hold) for a in todo]
    overdue = [d for d, _ in keys if d is not None and d < 0]
    assert keys[:len(overdue)] == sorted(keys[:len(overdue)])  # overdue first, most overdue on top
    p04 = [a for a in todo if a.panel_id == "P-04" and a.role == "site_receiver"]
    assert len(p04) == 1 and p04[0].money_on_hold == 26500 and p04[0].due == "now"  # merged, money shown
    assert all(a.citations for a in todo)  # every action carries its evidence


def test_markdown_and_dashboard_views():
    from panel_tracker import actions, render, server

    labels = json.loads((PROJECTS / "alpha" / "labels.json").read_text())
    res = pipeline.run(str(PROJECTS / "alpha"), labels["as_of"])
    todo = actions.build(res)
    md = render.actions_md(todo, res.project_id, labels["as_of"])
    assert "USD 26,500 on hold" in md and "| 1 |" in md
    assert "🔴 deviates" in render.panels_md(res)
    p04 = next(f for f in res.findings if f.id == "invoice:INV-1001:P-04")
    assert "upon signed receipt" in render.finding_md(p04) and "✅ verified" in render.finding_md(p04)
    d = server.dashboard_data(res, todo, labels["as_of"])
    assert d["money_on_hold"] == 26500 and len(d["panels"]) == 12
    assert all(fid in d["findings"] for a in d["actions"] for fid in a["findings"])  # every card opens its evidence
    json.dumps(d)  # the UI payload must serialise


def test_weekly_report_is_short_and_quotes_only_verified_evidence():
    from panel_tracker import actions, render

    labels = json.loads((PROJECTS / "alpha" / "labels.json").read_text())
    res = pipeline.run(str(PROJECTS / "alpha"), labels["as_of"])
    todo = actions.build(res)
    text = render.weekly_report(res, todo, labels["as_of"])
    assert "USD 26,500 of invoices on hold" in text and "4 release(s) overdue" in text
    assert '"Supplier may invoice each panel only upon signed receipt of that panel at site." (purchase_order.pdf, p. 2)' in text
    assert "P-10 (Buyer, by 2026-12-31)" in text and "P-11 (" not in text  # due in 1 day is in, 43 days is only counted
    for a in todo:
        for c in a.citations:
            c.verified = False
    text = render.weekly_report(res, todo, labels["as_of"])
    assert "signed receipt of that panel" not in text and "No verified quote" in text
    assert "Nothing is due this week." in render.weekly_report(res, [], labels["as_of"])


def test_explain_sees_a_receipt_added_after_the_last_run(monkeypatch, tmp_path):
    """Claude Desktop may run two server processes: a refresh in one must not leave explain stale in the other."""
    import asyncio
    import shutil

    from mcp.server.mcpserver import MCPServer
    from panel_tracker import server

    shutil.copytree(PROJECTS / "alpha", tmp_path / "alpha", ignore=shutil.ignore_patterns("delivery_receipt_P-04.pdf"))
    monkeypatch.setattr(server, "PROJECTS_DIR", tmp_path)
    box = {}
    monkeypatch.setattr(MCPServer, "run", lambda self, *a, **k: box.setdefault("s", self))
    server.main()
    explain = lambda: asyncio.run(box["s"].call_tool("explain", {"project_dir": "alpha", "finding_id": "P-04"})).content[0].text
    assert "delivery_receipt_P-04.pdf" not in explain()
    shutil.copy(PROJECTS.parent / "demo" / "delivery_receipt_P-04.pdf", tmp_path / "alpha")
    assert "delivery_receipt_P-04.pdf" in explain()  # no refresh in this process, yet the new receipt is used


def test_server_tools_by_project_name(monkeypatch):
    """Call every server tool the way a chat would: project by name, no path, no date."""
    import asyncio

    from mcp.server.mcpserver import MCPServer
    from panel_tracker import server

    monkeypatch.setattr(server, "PROJECTS_DIR", PROJECTS)
    box = {}
    monkeypatch.setattr(MCPServer, "run", lambda self, *a, **k: box.setdefault("s", self))
    server.main()
    call = lambda name, args: asyncio.run(box["s"].call_tool(name, args))
    for name, args in [("list_projects", {}), ("dashboard", {"project_dir": "alpha"}),
                       ("action_list", {"project_dir": "Alpha"}), ("run_all", {"project_dir": "alpha"}),
                       ("panel_status", {"project_dir": "alpha", "panel_id": "panel 4"}),
                       ("explain", {"project_dir": "alpha", "finding_id": "P-04"}),
                       ("weekly_report", {"project_dir": "alpha"}),
                       ("invoice_reconciliation", {"project_dir": "alpha"})]:
        r = call(name, args)
        assert not r.is_error, (name, r.content[0].text)
    assert call("dashboard", {"project_dir": "alpha"}).structured_content["as_of"] == "2026-12-30"  # from project.json
    assert call("action_list", {"project_dir": "nope"}).is_error  # unknown name: readable error, no crash
