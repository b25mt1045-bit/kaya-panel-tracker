"""Generate synthetic data center procurement projects with ground-truth labels.

    uv run python data/generator/generate.py            # alpha + 6 dev + 6 holdout
    uv run python data/generator/generate.py --only alpha

Every company and person is fictional. Ground truth (labels.json) is derived from
the scenario here, never from the agents. Dev and holdout use different wording
templates and panel-ID styles, so tuning on dev can't memorise holdout.

Real-job messiness (random per project, never in alpha's fixed story): transmittals
covering a range of panels, XLSX logs, split shipments with a missing section, a
photographed receipt, and change orders that revise a price or a need date.
"""

from __future__ import annotations

import argparse
import csv
import json
import random
import re
import shutil
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

OUT = Path(__file__).resolve().parents[1] / "projects"
TRANSIT_DAYS = 7

SUPPLIERS = ["Northwind Electrical Mfg.", "Bluegate Switchgear Ltd.", "Corvane Power Systems", "Halden Panel Works"]
OWNERS = ["Alpha Data Campus LLC", "Meridian Compute Park", "Silverline DC Holdings"]
EORS = ["Kestrel Engineering Group", "Orion MEP Consultants", "Tamsin & Vale Engineers"]
RECEIVERS = ["R. Iyer", "M. Costa", "A. Banerjee", "T. Okafor"]

# Wording templates. "dev" and "holdout" differ on purpose.
TEMPLATES = {
    "dev": {
        "id_fmt": lambda n: f"P-{n:02d}",
        "range": "{a} thru {b}",
        "release": "Supplier shall not release any panel for manufacture until its shop drawings are approved by the Engineer of Record (action A or B) and approved by the Owner.",
        "bill": {
            "on_receipt": "Supplier may invoice each panel only upon signed receipt of that panel at site.",
            "on_shipment": "Supplier may invoice each panel upon shipment of that panel from the factory.",
        },
        "log_cols": ["Submittal No", "Rev", "Panels", "EOR Action", "EOR Date", "Owner Action", "Owner Date", "Comments"],
        "signed": "Received by: {name} (Site Receiver)   Signature: [signed]   Date: {d}",
        "unsigned": "Received by: ____________________   Signature: ____________   Date: ______",
        "lead_head": "Manufacturing lead times (weeks after release for manufacture):",
        "section": "section {i} of {n}",
        "co_head": "CHANGE ORDER {co} TO PURCHASE ORDER {po}",
        "co_price": "Line {line}, panel {pid}: unit price revised from USD {old:,} to USD {new:,}.",
        "co_date": "Line {line}, panel {pid}: required on site date revised from {old} to {new}.",
    },
    "holdout": {
        "id_fmt": lambda n: f"PNL-{n:03d}",
        "range": "{a} to {b}",
        "release": "No panelboard may be released to production unless the Engineer of Record has marked the shop drawing No Exceptions Taken or Make Corrections Noted, and the Owner has also given written approval.",
        "bill": {
            "on_receipt": "Invoicing for any panelboard is permitted once the jobsite has signed for its delivery.",
            "on_shipment": "Invoicing for any panelboard is permitted once it has left the manufacturer's facility.",
        },
        "log_cols": ["Transmittal #", "Revision", "Equipment Tags", "Engineer Review", "Engineer Reviewed On", "Owner Review", "Owner Reviewed On", "Notes"],
        "signed": "Delivery accepted by {name}, site receiving.  Sign: [signed]  On: {d}",
        "unsigned": "Delivery accepted by: (not completed)  Sign: (blank)  On: (blank)",
        "lead_head": "Quoted production time from release to ex-works, in weeks:",
        "section": "shipping split {i}/{n}",
        "co_head": "PO AMENDMENT {co} (ref. {po})",
        "co_price": "Item {line} ({pid}) price amended: was USD {old:,}, now USD {new:,}.",
        "co_date": "Item {line} ({pid}) site need date moved: was {old}, now {new}.",
    },
}
EOR_WORDS = {
    "dev": {"A": "A - Approved", "B": "B - Approved as Noted", "C": "C - Revise and Resubmit", "D": "D - Rejected"},
    "holdout": {"A": "No Exceptions Taken", "B": "Make Corrections Noted", "C": "Revise and Resubmit", "D": "Rejected"},
}


@dataclass
class Panel:
    n: int
    pid: str
    desc: str
    amps: int
    price: int  # effective price (after any change order)
    required_on_site: date  # effective need date (after any change order)
    lead_weeks: int
    eor: list[str] = field(default_factory=list)  # actions by revision, e.g. ["C", "A"]
    owner: str | None = None  # "A" or None
    committed: bool = False
    ship_date: date | None = None
    proposed: dict = field(default_factory=dict)
    shipped: bool = False
    sections: list[str | None] = field(default_factory=list)  # per shipped section: signed|unsigned|damaged|None
    orig_price: int = 0
    orig_need: date | None = None


def _spec(rng):
    return {"voltage": "480Y/277V, 3-phase, 4-wire", "aic_ka": rng.choice([35, 42, 65]),
            "enclosure": "NEMA 1", "bus": "copper", "listing": "UL 67"}


def releasable(p: Panel) -> bool:
    return bool(p.eor) and p.eor[-1] in ("A", "B") and p.owner == "A"


AS_OF_DAYS = 110  # "today" is ~3.5 months after the PO: early panels delivered, later ones still in approval


def _phase(panels: list[Panel], as_of: date, rng: random.Random) -> None:
    """Make every date consistent with `as_of`, the way a real job looks on one morning.

    Shipped panels shipped and were signed for before today. Promised-but-unshipped panels
    ship after today. Panels not yet released are needed on site after today. A panel that
    was meant to arrive late (ship + transit after need) stays late, and vice versa.
    """
    transit = timedelta(days=TRANSIT_DAYS)
    for p in panels:
        late = bool(p.ship_date) and p.ship_date + transit > p.required_on_site
        if p.shipped and p.ship_date + transit >= as_of:
            p.ship_date = as_of - transit - timedelta(days=rng.randint(2, 25))
        elif p.committed and not p.shipped and p.ship_date and p.ship_date <= as_of:
            p.ship_date = as_of + timedelta(days=rng.randint(5, 60))
        if p.ship_date:
            if late and p.ship_date + transit <= p.required_on_site:
                p.required_on_site = p.ship_date + timedelta(days=rng.randint(1, 6))
            elif not late and p.ship_date + transit > p.required_on_site:
                p.required_on_site = p.ship_date + transit + timedelta(days=rng.randint(5, 40))
        if not releasable(p):
            p.required_on_site = as_of + timedelta(days=rng.randint(20, 170))
        p.orig_need = p.required_on_site


def build_scenario(name: str, split: str, seed: int, fixed: bool = False) -> dict:
    rng = random.Random(seed)
    t = TEMPLATES[split]
    po_date = date(2026, 9, 1) + timedelta(days=rng.randint(0, 30))
    spec = _spec(rng)
    if fixed:
        spec["aic_ka"] = 35
    n_panels = 12 if fixed else rng.randint(8, 14)
    panels = []
    for n in range(1, n_panels + 1):
        amps = rng.choice([225, 400, 600, 800])
        price = rng.choice([18500, 21400, 26800, 31200]) + amps * 10
        need = po_date + timedelta(days=rng.randint(90, 150))
        panels.append(Panel(n, t["id_fmt"](n), f"Panelboard, {amps}A main bus, 42 circuits", amps, price, need,
                            rng.choice([6, 8, 10, 12, 14, 16]), orig_price=price, orig_need=need))
    mess = {"ranges": False, "xlsx": False, "image_receipt": None, "co": []}
    if fixed:  # the brief's story: P-01..P-04 released + shipped; P-01..P-03 signed; P-04 invoiced anyway
        for p in panels:
            p.eor, p.owner = (["A"], "A") if p.n <= 4 else (["A"], None) if p.n <= 7 else (["C"], None) if p.n <= 9 else ([], None)
        panels[1].eor = ["B"]  # approved as noted
        panels[2].eor = ["C", "A"]  # superseded revision
        for p in panels[:4]:
            p.committed, p.shipped = True, True
            p.ship_date = p.required_on_site - timedelta(days=20)
            p.proposed = dict(spec)
            p.sections = ["signed"] if p.n <= 3 else [None]
        panels[3].proposed["aic_ka"] = 22  # deviation: 22 kA vs 35 kA specified
        bill_rule, dup, price_drift = "on_receipt", False, None
        invoiced = panels[:4]
    else:
        for p in panels:
            r = rng.random()
            p.eor = ["A"] if r < .45 else ["B"] if r < .6 else ["C", "A"] if r < .7 else ["C"] if r < .8 else ["D"] if r < .85 else []
            p.owner = "A" if p.eor and p.eor[-1] in "AB" and rng.random() < .85 else None
        for p in panels:
            if releasable(p) or rng.random() < .08:  # occasionally commits to an unreleased panel
                p.committed = True
                late = rng.random() < .2
                p.ship_date = p.required_on_site - timedelta(days=rng.randint(-10, -2) if late else rng.randint(10, 40))
                p.proposed = dict(spec)
                if rng.random() < .2:
                    k = rng.choice(["aic_ka", "bus"])
                    p.proposed[k] = {"aic_ka": spec["aic_ka"] - rng.choice([10, 13, 20]), "bus": "aluminum"}[k]
        for p in panels:
            if releasable(p) and p.committed and rng.random() < .75:
                p.shipped = True
                if rng.random() < .3:  # split shipment: two sections, the second may be missing at site
                    p.sections = ["signed", rng.choice(["signed", None])]
                else:
                    r = rng.random()
                    p.sections = ["signed" if r < .65 else "unsigned" if r < .75 else "damaged" if r < .85 else None]
        bill_rule = rng.choice(["on_receipt", "on_shipment"])
        invoiced = [p for p in panels if p.shipped and rng.random() < .85]
        dup = len(invoiced) > 1 and rng.random() < .5
        price_drift = rng.choice(invoiced).pid if invoiced and rng.random() < .4 else None
        mess["ranges"] = rng.random() < .6
        mess["xlsx"] = rng.random() < .4
        single = [p for p in panels if len(p.sections) == 1 and p.sections[0] is not None]
        if single and rng.random() < .6:
            mess["image_receipt"] = rng.choice(single).pid
    as_of = po_date + timedelta(days=AS_OF_DAYS)
    _phase(panels, as_of, random.Random(seed + 2))
    if not fixed:
        if rng.random() < .6:  # change orders, applied to the effective values the labels use
            cands = [p for p in invoiced if p.pid != price_drift]
            if cands:
                p = rng.choice(cands)
                p.price = p.orig_price + 2000
                mess["co"].append(("price", p.pid))
            cands = [p for p in panels if p.committed and releasable(p) and not p.shipped and p.ship_date
                     and p.ship_date + timedelta(days=TRANSIT_DAYS) <= p.required_on_site]
            if cands:
                p = rng.choice(cands)
                p.required_on_site = p.ship_date + timedelta(days=3)  # pulled in: now lands late
                mess["co"].append(("date", p.pid))

    return {"name": name, "split": split, "seed": seed, "po_number": f"4500-{name.upper().replace('_', '-')}-ELEC",
            "po_date": po_date, "as_of": as_of, "supplier": rng.choice(SUPPLIERS),
            "owner": rng.choice(OWNERS), "eor": rng.choice(EORS), "receiver": rng.choice(RECEIVERS), "spec": spec,
            "panels": panels, "bill_rule": bill_rule, "invoiced": [p.pid for p in invoiced], "dup": dup,
            "price_drift": price_drift, "mess": mess}


# ---------------- site schedule (room readiness) ----------------

# room -> (panel numbers, days its ready date falls after the earliest of their arrivals; None = date to be confirmed).
# Positive = a panel would arrive early. Panels in no room test UNKNOWN. Other projects have no schedule at all.
ROOMS = {
    "alpha": {"E-101": ([1, 2, 3, 4], -5), "E-102": ([5], 20), "E-103": ([6, 7, 8, 9], -20), "E-104": ([10, 11], -14)},
    "eval_holdout_0": {"Elec Rm 2A": ([1, 10, 11, 12], -6), "Elec Rm 2B": ([4], 16), "Elec Rm 3A": ([8], 25),
                       "Elec Rm 3B": ([2, 3, 5, 9], -10), "Elec Rm 4A": ([6], None)},
}


def arrival(p: Panel, as_of: date) -> date:
    """Earliest the panel can be on site: the supplier's promise, else the PO date (later if its release is overdue)."""
    if p.committed:
        return p.ship_date + timedelta(days=TRANSIT_DAYS)
    if releasable(p):
        return p.required_on_site
    return max(p.required_on_site, as_of + timedelta(days=TRANSIT_DAYS + 7 * p.lead_weeks))


def rooms(s: dict) -> list[tuple[str, list[Panel], date | None]]:
    by_n = {p.n: p for p in s["panels"]}
    out = []
    for room, (ns, off) in ROOMS.get(s["name"], {}).items():
        ps = [by_n[n] for n in ns]
        out.append((room, ps, None if off is None else min(arrival(p, s["as_of"]) for p in ps) + timedelta(days=off)))
    return out


def write_schedule(d: Path, s: dict) -> None:
    rs = rooms(s)
    if not rs:
        return
    issued = s["as_of"] - timedelta(days=5)
    if s["split"] == "dev":
        pdf(d / "room_readiness_schedule.pdf", [[
            "# ELECTRICAL ROOM READINESS SCHEDULE", f"Issued: {issued.isoformat()}",
            "A room is ready when it is dry, lockable and its housekeeping pads are cured.", "",
            "Room | Panels | Ready for equipment"]
            + [f"{room} | {', '.join(p.pid for p in ps)} | {ready.isoformat() if ready else 'to be confirmed'}"
               for room, ps, ready in rs]])
    else:  # dates and panel locations sit in two tables; the superseded baseline date is a trap
        fmt = lambda x: x.strftime("%d %b %Y")
        pdf(d / "area_turnover_lookahead.pdf", [
            ["# AREA TURNOVER LOOK-AHEAD", f"Data date: {fmt(issued)}",
             "Forecast dates govern; baseline dates are kept for reference only.", "",
             "Area | Baseline handover | Forecast handover to electrical"]
            + [f"{room} | {fmt(ready - timedelta(days=30)) if ready else 'TBC'} | {fmt(ready) if ready else 'TBC'}"
               for room, _, ready in rs],
            ["# Equipment locations", "Tag | Area"] + [f"{p.pid} | {room}" for room, ps, _ in rs for p in ps]])


# ---------------- labels (ground truth) ----------------

def receipt_status(p: Panel) -> str:
    if not p.shipped:
        return "NOT_SHIPPED"
    if len(p.sections) > 1:
        got = sum(s == "signed" for s in p.sections)
        return "RECEIVED" if got == len(p.sections) else "PARTIALLY_RECEIVED" if got else "SHIPPED_NOT_RECEIVED"
    return {"signed": "RECEIVED", "damaged": "RECEIVED_WITH_EXCEPTION"}.get(p.sections[0], "SHIPPED_NOT_RECEIVED")


def labels(s: dict) -> dict:
    out = {}
    pmap = {p.pid: p for p in s["panels"]}
    ready_on = {p.pid: ready for _, ps, ready in rooms(s) for p in ps}
    for p in s["panels"]:
        missing = []
        if not p.eor:
            rel, missing = "NOT_SUBMITTED", ["engineer_of_record", "owner"]
        else:
            if p.eor[-1] not in ("A", "B"):
                missing.append("engineer_of_record")
            if p.owner != "A":
                missing.append("owner")
            rel = "ON_HOLD" if missing else "RELEASABLE"
        deviations = sorted(k for k, v in p.proposed.items() if v != s["spec"][k]) if p.committed else []
        if not p.committed:
            com = "NOT_COMMITTED"
        elif rel != "RELEASABLE":
            com = "COMMITTED_NOT_RELEASED"
        elif p.ship_date + timedelta(days=TRANSIT_DAYS) > p.required_on_site:
            com = "AT_RISK"
        else:
            com = "ON_TRACK"
        lab = {"release": rel, "missing_approvals": missing, "commitment": com,
               "deviations": deviations, "receipt": receipt_status(p)}
        if rel != "RELEASABLE":
            rb = p.required_on_site - timedelta(days=TRANSIT_DAYS + 7 * p.lead_weeks)
            lab["release_by"] = rb.isoformat()
            lab["slack_days"] = (rb - s["as_of"]).days
        if ready_on and not p.shipped:  # only a panel that hasn't shipped can still be held
            ready, early = ready_on.get(p.pid), 0
            if ready:
                early = max(0, (ready - arrival(p, s["as_of"])).days)
            lab["readiness"] = "UNKNOWN" if ready is None else "EARLY" if early else "READY"
            lab["days_early"] = early
        out[p.pid] = lab
    lines = []
    for pid in s["invoiced"]:
        rec = receipt_status(pmap[pid])
        allowed = rec in ("RECEIVED", "RECEIVED_WITH_EXCEPTION") if s["bill_rule"] == "on_receipt" else pmap[pid].shipped
        flags = [] if allowed else ["BILLED_BEFORE_ALLOWED"]
        if pid == s["price_drift"]:
            flags.append("PRICE_MISMATCH")
        lines.append({"invoice": "INV-1001", "panel_id": pid, "flags": flags})
    if s["dup"]:
        lines.append({"invoice": "INV-1002", "panel_id": s["invoiced"][0], "flags": ["DUPLICATE"]})
    for ln in lines:
        ln["decision"] = "APPROVE" if not ln["flags"] else "REJECT" if "DUPLICATE" in ln["flags"] else "HOLD"
    return {"as_of": s["as_of"].isoformat(), "panels": out, "invoice_lines": lines, "bill_rule": s["bill_rule"],
            "messiness": {k: v for k, v in s["mess"].items() if v}}


# ---------------- documents ----------------

def pdf(path: Path, pages: list[list[str]]) -> None:
    c = canvas.Canvas(str(path), pagesize=letter, invariant=1)  # byte-stable output
    for lines in pages:
        y = 750
        for ln in lines:
            if y < 60:
                c.showPage()
                y = 750
            bold = ln.startswith("#")
            c.setFont("Helvetica-Bold" if bold else "Helvetica", 11 if bold else 9)
            c.drawString(50, y, ln.lstrip("# "))
            y -= 15
        c.showPage()
    c.save()


def photo(path: Path, lines: list[str], signed: bool, seed: int) -> str:
    """Render a receipt as a slightly rotated 'phone photo' with a hand-drawn signature mark.

    Returns the text a careful transcriber should produce (used only by the offline test)."""
    from PIL import Image, ImageDraw, ImageFont

    rng = random.Random(seed)
    img = Image.new("RGB", (1200, 640), (246, 244, 238))
    d = ImageDraw.Draw(img)
    font = ImageFont.load_default(size=26)
    y = 40
    for ln in lines:
        d.text((60, y), ln.lstrip("# "), fill=(30, 30, 30), font=font)
        y += 48
    d.text((60, y + 20), "Signature:", fill=(30, 30, 30), font=font)
    d.line([(220, y + 50), (700, y + 50)], fill=(60, 60, 60), width=2)
    if signed:  # a scribble, not the word "signed": the vision model has to see it
        pts = [(240 + i * 18, y + 40 - rng.randint(0, 30)) for i in range(22)]
        d.line(pts, fill=(20, 40, 140), width=4)
    img = img.rotate(rng.uniform(-2.5, 2.5), expand=True, fillcolor=(80, 80, 80))
    img.save(path)
    return "\n".join(ln.lstrip("# ") for ln in lines) + ("\nSignature: [signature]" if signed else "\nSignature: [blank signature]")


def _pin_zip_times(path: Path) -> None:
    """xlsx is a zip whose entries carry the save time; pin them so regeneration is byte-stable."""
    import zipfile

    with zipfile.ZipFile(path) as z:
        items = [(i, z.read(i.filename)) for i in z.infolist()]
    with zipfile.ZipFile(path, "w", zipfile.ZIP_DEFLATED) as z:
        for info, data in items:
            info.date_time = (2026, 1, 1, 0, 0, 0)
            if info.filename == "docProps/core.xml":  # openpyxl stamps "modified" at save time
                data = re.sub(rb"(<dcterms:modified[^>]*>)[^<]*", rb"\g<1>2026-01-01T00:00:00Z", data)
            z.writestr(info, data)


def _log_rows(s: dict) -> list[list]:
    t = TEMPLATES[s["split"]]
    fmt = lambda x: x.isoformat()
    # group consecutive panels with identical review history into one transmittal when "ranges" is on
    groups, P = [], s["panels"]
    for p in P:
        same = groups and s["mess"]["ranges"] and groups[-1][-1].eor == p.eor and groups[-1][-1].owner == p.owner \
            and groups[-1][-1].n == p.n - 1 and len(groups[-1]) < 4
        groups[-1].append(p) if same else groups.append([p])
    rows, sub = [], 1
    for g in groups:
        p0 = g[0]
        if not p0.eor:
            continue
        tags = p0.pid if len(g) == 1 else (t["range"].format(a=g[0].pid, b=g[-1].pid) if len(g) > 2
                                            else f"{g[0].pid}, {g[1].pid}")
        for rev, act in enumerate(p0.eor):
            last = rev == len(p0.eor) - 1
            eor_date = s["po_date"] + timedelta(days=14 + 10 * rev + p0.n)
            owner = "Approved" if (last and p0.owner == "A") else ""
            note = "Provide 20% spare breakers." if act == "B" else "Short-circuit rating not shown; resubmit." if act == "C" else ""
            if not last:
                note = (note + " Superseded by next revision.").strip()
            rows.append([f"26 24 16-{sub:03d}", rev, tags, EOR_WORDS[s["split"]][act], fmt(eor_date),
                         owner, fmt(eor_date + timedelta(days=5)) if owner else "", note])
        sub += 1
    return rows


def _check_dates(s: dict) -> None:
    """Nothing that already happened may be dated after 'today'."""
    for p in s["panels"]:
        assert not p.shipped or p.ship_date + timedelta(days=TRANSIT_DAYS) < s["as_of"], (s["name"], p.pid, "shipped in future")
        assert releasable(p) or p.required_on_site > s["as_of"], (s["name"], p.pid, "unreleased panel needed in the past")


def write_project(s: dict) -> Path:
    _check_dates(s)
    t = TEMPLATES[s["split"]]
    d = OUT / s["name"]
    if d.exists():
        shutil.rmtree(d)
    d.mkdir(parents=True)
    P, sp, mess = s["panels"], s["spec"], s["mess"]
    fmt = lambda x: x.isoformat()
    serial = lambda p, i=None: f"SN-{s['seed'] % 1000:03d}{p.n:03d}" + (f"-{i}" if i else "")
    line_no = {p.pid: i for i, p in enumerate(P, 1)}
    image_text = {}

    pdf(d / "purchase_order.pdf", [
        [f"# PURCHASE ORDER {s['po_number']}", f"Date: {fmt(s['po_date'])}", f"Buyer: {s['owner']}",
         f"Supplier: {s['supplier']}", "", "# Line items",
         "Line | Panel | Description | Qty | Unit price (USD) | Required on site"]
        + [f"{line_no[p.pid]} | {p.pid} | {p.desc} | 1 | {p.orig_price:,} | {fmt(p.orig_need)}" for p in P]
        + ["", f"PO total: USD {sum(p.orig_price for p in P):,}"],
        ["# Terms and conditions", "1. Release for manufacture.", t["release"], "", "2. Invoicing.",
         t["bill"][s["bill_rule"]], "", "3. Delivery. FOB jobsite. Each panel shall be shipped with its tag on the packing list.",
         "4. Payment. Net 45 days from an approved invoice."],
    ])
    if mess["co"]:
        pm = {p.pid: p for p in P}
        body = []
        for kind, pid in mess["co"]:
            p = pm[pid]
            body.append(t["co_price"].format(line=line_no[pid], pid=pid, old=p.orig_price, new=p.price) if kind == "price"
                        else t["co_date"].format(line=line_no[pid], pid=pid, old=fmt(p.orig_need), new=fmt(p.required_on_site)))
        pdf(d / "change_order_CO-01.pdf", [[f"# {t['co_head'].format(co='CO-01', po=s['po_number'])}",
                                            f"Date: {fmt(s['po_date'] + timedelta(days=30))}", ""] + body
                                           + ["", "All other terms of the purchase order remain unchanged."]])
    pdf(d / "spec_26_24_16_panelboards.pdf", [[
        "# SECTION 26 24 16 - PANELBOARDS", "2.1 Ratings and construction", f"A. System voltage: {sp['voltage']}.",
        f"B. Short-circuit rating: fully rated, not less than {sp['aic_ka']} kA AIC.",
        f"C. Enclosure: {sp['enclosure']}.", f"D. Bus material: {sp['bus']}, tin-plated.",
        f"E. Listing: {sp['listing']}.", "2.2 Main bus ampacity as scheduled on the purchase order.",
    ]])

    rows = _log_rows(s)
    if mess["xlsx"]:
        import openpyxl

        wb = openpyxl.Workbook()
        ws = wb.active
        ws.title = "Submittals"
        wb.properties.created = wb.properties.modified = datetime(2026, 1, 1)  # byte-stable output
        ws.append(t["log_cols"])
        for r in rows:
            ws.append(r)
        wb.save(d / "submittal_log.xlsx")
        _pin_zip_times(d / "submittal_log.xlsx")
    else:
        with (d / "submittal_log.csv").open("w", newline="") as f:
            w = csv.writer(f)
            w.writerow(t["log_cols"])
            w.writerows(rows)

    com = [p for p in P if p.committed]
    pdf(d / "supplier_order_acknowledgement.pdf", [
        [f"# ORDER ACKNOWLEDGEMENT - {s['supplier']}", f"Re: Purchase Order {s['po_number']}",
         "We confirm manufacture of the following panelboards:" if com else "No panelboards are confirmed for manufacture yet.",
         "Panel | Promised ship date | Voltage | AIC rating | Enclosure | Bus | Listing"]
        + [f"{p.pid} | {fmt(p.ship_date)} | {p.proposed['voltage']} | {p.proposed['aic_ka']} kA | "
           f"{p.proposed['enclosure']} | {p.proposed['bus']} | {p.proposed['listing']}" for p in com]
        + ["", "Ship dates assume no further drawing revisions."],
        [f"# {t['lead_head']}", "Panel | Lead time"] + [f"{p.pid} | {p.lead_weeks} weeks" for p in P],
    ])

    shipped = [p for p in P if p.shipped]
    if shipped:
        asn = []
        for p in shipped:
            n = len(p.sections)
            for i in range(1, n + 1):
                sec = f" | {t['section'].format(i=i, n=n)}" if n > 1 else ""
                asn.append(f"{p.pid} | {serial(p, i if n > 1 else None)} | {fmt(p.ship_date)}{sec}")
        pdf(d / "advance_shipping_notice.pdf", [[
            f"# ADVANCE SHIPPING NOTICE - {s['supplier']}", f"PO {s['po_number']}", "Panel | Serial | Ship date"] + asn])
    for p in shipped:
        n = len(p.sections)
        for i, st in enumerate(p.sections, 1):
            if st is None:
                continue
            rd = fmt(p.ship_date + timedelta(days=TRANSIT_DAYS))
            sec = f"  ({t['section'].format(i=i, n=n)})" if n > 1 else ""
            exc = ("Exceptions: crate damaged on arrival, door panel dented. Accepted subject to inspection."
                   if st == "damaged" else "Exceptions: none")
            head = ["# SITE DELIVERY RECEIPT", f"PO {s['po_number']}",
                    f"Item: {p.pid}{sec}  Serial: {serial(p, i if n > 1 else None)}  Qty: 1", exc]
            stem = f"delivery_receipt_{p.pid}" + (f"_s{i}" if n > 1 else "")
            if mess["image_receipt"] == p.pid:
                body = head + [f"Received by: {s['receiver']} (Site Receiver)  Date: {rd}"]
                # separate RNG so the choice doesn't reshuffle the rest of the project
                if random.Random(s["seed"] + 1).random() < .5:  # scanner output: image-only PDF, no text layer
                    tmp = d / f"_{stem}.png"
                    text = photo(tmp, body, st != "unsigned", s["seed"])
                    name = f"{stem}_scan.pdf"
                    c = canvas.Canvas(str(d / name), pagesize=letter, invariant=1)
                    c.drawImage(str(tmp), 40, 360, width=530, height=300)
                    c.save()
                    tmp.unlink()
                else:
                    name = f"{stem}_photo.png"
                    text = photo(d / name, body, st != "unsigned", s["seed"])
                image_text[name] = text
            else:
                sig = t["unsigned"] if st == "unsigned" else t["signed"].format(name=s["receiver"], d=rd)
                pdf(d / f"{stem}.pdf", [head + ["", sig]])

    if s["invoiced"]:
        pmap = {p.pid: p for p in P}
        head = "Panel | Description | Qty | Unit price (USD) | Amount (USD)"
        rows = []
        for pid in s["invoiced"]:
            price = pmap[pid].price + (1500 if pid == s["price_drift"] else 0)
            rows.append(f"{pid} | {pmap[pid].desc} | 1 | {price:,} | {price:,}")
        pdf(d / "invoice_INV-1001.pdf", [[f"# INVOICE INV-1001 - {s['supplier']}", f"PO {s['po_number']}", head] + rows])
        if s["dup"]:
            p0 = pmap[s["invoiced"][0]]
            pdf(d / "invoice_INV-1002.pdf", [[f"# INVOICE INV-1002 - {s['supplier']}", f"PO {s['po_number']}", head,
                                              f"{p0.pid} | {p0.desc} | 1 | {p0.price:,} | {p0.price:,}"]])

    write_schedule(d, s)
    lab = labels(s)
    if image_text:
        lab["image_text"] = image_text  # offline-test transcript stand-in; agents never read labels.json
    (d / "labels.json").write_text(json.dumps(lab, indent=2))
    about = ("Demo: the brief's story, 12 panelboards, P-04 billed before it arrived" if s["name"] == "alpha" else
             "Held-out project: different wording and IDs, never used for tuning" if s["split"] == "holdout" else
             "Development project")
    # not a document: agents don't read it; it only names the project and the date it is set on
    (d / "project.json").write_text(json.dumps({"name": s["name"], "as_of": s["as_of"].isoformat(), "description": about,
                                               "po_number": s["po_number"], "supplier": s["supplier"]}, indent=2))
    return d


def main() -> None:
    ap = argparse.ArgumentParser()
    ap.add_argument("--only", choices=["alpha"])
    ap.add_argument("--n", type=int, default=6)
    ap.add_argument("--out", type=Path, help="write projects here instead of data/projects")
    a = ap.parse_args()
    global OUT
    OUT = a.out or OUT
    made = [write_project(build_scenario("alpha", "dev", 7, fixed=True))]
    if not a.only:
        made += [write_project(build_scenario(f"eval_dev_{i}", "dev", 100 + i)) for i in range(a.n)]
        made += [write_project(build_scenario(f"eval_holdout_{i}", "holdout", 9000 + i)) for i in range(a.n)]
    for d in made:
        print(d, len(list(d.iterdir())), "files")


if __name__ == "__main__":
    main()
