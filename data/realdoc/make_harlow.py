"""Builds the second, blind real-document test project: data/realdoc/harlow_gap.

Written after the Kestrel Ridge fixes and run once, unseen, to measure them honestly.
Different conventions from Kestrel: tags like "PNL 2HA", "dd-Mon-yy" dates, a Procore-style
CSV where approvals sit inside one cell and panels are named in the title, an
image-only scanned acknowledgement, billing on shipment, no owner approval needed,
208V and 480V panels with different required ratings, a site receiving log
spreadsheet with initials, a PO change by email, a qty mismatch and a price drift.
Answer key: expected_harlow.json.

    uv run python data/realdoc/make_harlow.py
"""

import csv
from pathlib import Path

from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

OUT = Path(__file__).parent / "harlow_gap"
OUT.mkdir(parents=True, exist_ok=True)
ss = getSampleStyleSheet()
H, N = ss["Heading2"], ss["Normal"]
CELL = ss["BodyText"].clone("cell", fontSize=7.5, leading=9)
P = lambda t, st=N: Paragraph(t, st)


def pdf(name, flow):
    SimpleDocTemplate(str(OUT / name), pagesize=letter, invariant=1, leftMargin=50, rightMargin=50,
                      topMargin=50, bottomMargin=50).build(flow)


def table(rows, widths=None):
    rows = [[Paragraph(c, CELL) if isinstance(c, str) and len(c) > 24 else c for c in r] for r in rows]
    t = Table(rows, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#dfe7ef"))]))
    return t


# ---------------- PO ----------------
pdf("Purchase Order 7741-0093.pdf", [
    P("<b>HALVORSEN DIGITAL INFRASTRUCTURE LLC</b> - Harlow Gap Campus, Building B", N),
    P("Purchase Order 7741-0093", H),
    table([["Issued", "14-Aug-2026", "Supplier", "Orrin & Vale Power Products"],
           ["Ship to", "Harlow Gap Bldg B, Dock 2", "Payment", "Net 30"]]),
    Spacer(1, 8),
    table([["#", "Equipment", "Qty", "Unit $", "Total $", "Required at site"],
           ["10", "Main distribution panelboard MDP-1, 1200A, 480Y/277V", "1", "61,400.00", "61,400.00", "20-Jan-2027"],
           ["20", "PNL 2HA, 400A, 480Y/277V", "1", "16,900.00", "16,900.00", "15-Dec-2026"],
           ["30", "PNL 2HB, 400A, 480Y/277V", "1", "16,900.00", "16,900.00", "15-Dec-2026"],
           ["40", "PNL 2LA, 225A, 208Y/120V", "1", "9,180.00", "9,180.00", "05-Jan-2027"],
           ["50", "PNL 2LB, 225A, 208Y/120V", "1", "9,180.00", "9,180.00", "22-Dec-2026"],
           ["60", "PNL 3HA, 400A, 480Y/277V", "1", "16,900.00", "16,900.00", "20-Apr-2027"],
           ["70", "PNL 3LA, 225A, 208Y/120V", "1", "9,180.00", "9,180.00", "30-Mar-2027"]],
          [24, 230, 28, 62, 62, 80]),
    Spacer(1, 6), P("Order value: $139,640.00"),
    Spacer(1, 10), P("<b>Conditions</b>"),
    P("4. Submittals. Seller shall not proceed with fabrication of any item until its submittal has been approved "
      "(Approved or Approved as Noted) by the Engineer. Owner approval of submittals is not required."),
    P("6. Billing. Seller may invoice each item upon shipment from the factory, supported by a bill of lading."),
    P("7. Lead times quoted by Seller run from the date of approved submittal."),
])

(OUT / "PO 7741-0093 revision 1.eml").write_text(
    "From: Priya Nandakumar <pnandakumar@halvorsen.example>\n"
    "To: orders@orrinvale.example\nSubject: PO 7741-0093 revision 1 - MDP-1 date\n"
    "Date: Fri, 06 Nov 2026 09:12:40 -0600\n\n"
    "Team,\n\nPlease note PO 7741-0093 is revised as follows (revision 1):\n\n"
    "Item 10, MDP-1: required at site date revised from 20-Jan-2027 to 12-Jan-2027 (utility energization moved up).\n\n"
    "No change to pricing. All other items unchanged.\n\nPriya Nandakumar\nSourcing, Halvorsen Digital Infrastructure\n")

# ---------------- spec ----------------
pdf("Spec 262416 Panelboards Rev B.pdf", [
    P("SECTION 262416 - PANELBOARDS (Rev B, issued for construction)", H),
    P("PART 2 PRODUCTS"),
    P("2.1 GENERAL REQUIREMENTS"),
    P("A. Panelboards shall be listed and labeled under UL 67, dead-front, door-in-door trim."),
    P("B. Bus: copper, silver or tin plated. Aluminum bus is not acceptable."),
    P("C. Enclosure: NEMA 1 indoor."),
    P("2.2 RATINGS"),
    P("A. 480Y/277V panelboards (including MDP-1): fully rated short-circuit current rating not less than 65 kA."),
    P("B. 208Y/120V panelboards: fully rated short-circuit current rating not less than 22 kA."),
    P("C. System voltages as scheduled on the drawings and purchase order."),
])

# ---------------- Procore-style submittal export ----------------
with open(OUT / "Harlow Gap - Submittals Export.csv", "w", newline="") as f:
    w = csv.writer(f)
    w.writerow(["Number", "Rev", "Title", "Spec Section", "Status", "Approvers / Responses", "Ball In Court", "Due"])
    w.writerow(["262416-001", "0", "Panelboards Level 2 high side (PNL 2HA, 2HB)", "262416", "Closed",
                "Ridgeway Engineering: Approved as Noted (09/22/2026)", "", ""])
    w.writerow(["262416-002", "0", "Panelboards Level 2 low side (PNL 2LA, PNL 2LB)", "262416", "Closed",
                "Ridgeway Engineering: Revise and Resubmit (09/25/2026)", "", ""])
    w.writerow(["262416-002", "1", "Panelboards Level 2 low side (PNL 2LA, PNL 2LB)", "262416", "Closed",
                "Ridgeway Engineering: Approved (10/14/2026)", "", ""])
    w.writerow(["262416-003", "0", "Panelboards Level 3 (PNL 3HA, PNL 3LA)", "262416", "Open",
                "Ridgeway Engineering: Pending", "Ridgeway Engineering", "01/15/2027"])
    w.writerow(["262416-004", "0", "Main distribution panelboard MDP-1", "262416", "Closed",
                "Ridgeway Engineering: Approved (09/10/2026)", "", ""])

# ---------------- scanned acknowledgement (image-only PDF) ----------------
img = Image.new("RGB", (1700, 2200), (250, 250, 246))
d = ImageDraw.Draw(img)
try:
    f = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial.ttf", 34)
    fb = ImageFont.truetype("/System/Library/Fonts/Supplemental/Arial Bold.ttf", 44)
except OSError:
    f = fb = ImageFont.load_default()
lines = [("ORRIN & VALE POWER PRODUCTS", fb), ("ORDER CONFIRMATION  OC-55931", fb), ("", f),
         ("Your PO: 7741-0093      Date: 02-Oct-26", f), ("", f),
         ("Tag       Ship date   Voltage     SCCR     Bus   Encl     UL", f),
         ("MDP-1     08-Jan-27   480Y/277V   100kA    CU    NEMA 1   UL 67", f),
         ("PNL 2HA   04-Dec-26   480Y/277V   65kA     CU    NEMA 1   UL 67", f),
         ("PNL 2HB   04-Dec-26   480Y/277V   65kA     CU    NEMA 1   UL 67", f),
         ("PNL 2LA   18-Dec-26   208Y/120V   22kA     CU    NEMA 1   UL 67", f),
         ("PNL 2LB   18-Dec-26   208Y/120V   10kA     CU    NEMA 1   UL 67", f),
         ("PNL 3HA   30-Mar-27   480Y/277V   42kA     CU    NEMA 1   UL 67", f),
         ("PNL 3LA   30-Mar-27   208Y/120V   22kA     CU    NEMA 1   UL 67", f), ("", f),
         ("Lead time: all panelboards 12 weeks after approved submittal.", f),
         ("Ship dates for Level 3 assume approval by 05-Jan-27.", f)]
y = 140
for t, font in lines:
    d.text((110, y), t, fill=(25, 25, 25), font=font)
    y += 62
img = img.rotate(0.8, expand=False, fillcolor=(250, 250, 246)).filter(ImageFilter.GaussianBlur(0.6))
img.save(OUT / "OC-55931 scan.pdf", "PDF", resolution=200)

# ---------------- bills of lading ----------------
for name, no, date, rows in [
    ("BOL 118204.pdf", "118204", "12/04/2026", [["1", "Panelboard PNL 2HA", "1 crate"], ["2", "Panelboard PNL 2HB", "1 crate"]]),
    ("BOL 118377.pdf", "118377", "12/18/2026", [["1", "Panelboard PNL 2LA", "1 crate"], ["2", "Panelboard PNL 2LB", "1 crate"]]),
    ("BOL 118502.pdf", "118502", "01/08/2027", [["1", "MDP-1 shipping split 1 of 2", "1 skid"], ["2", "MDP-1 shipping split 2 of 2", "1 skid"]]),
]:
    pdf(name, [P("STRAIGHT BILL OF LADING - NOT NEGOTIABLE", H),
               table([["BOL No.", no, "Ship date", date], ["Shipper", "Orrin & Vale Power Products", "Ref", "PO 7741-0093"]]),
               Spacer(1, 8), table([["Line", "Description", "Packaging"]] + rows)])

# ---------------- site receiving log ----------------
wb = Workbook()
ws = wb.active
ws.title = "Receiving"
ws.append(["Date", "PO", "BOL", "Item / Tag", "Qty", "Condition", "Rec'd By (initials)", "Remarks"])
for row in [["12/08/2026", "7741-0093", "118204", "PNL 2HA", 1, "Good", "JT", ""],
            ["12/08/2026", "7741-0093", "118204", "2-HB", 1, "Crated, OK", "JT", ""],
            ["12/22/2026", "7741-0093", "118377", "PNL 2LA", 1, "Good", "JT", ""],
            ["12/22/2026", "7741-0093", "118377", "PNL 2LB", 1, "", "", "On truck, not offloaded - driver to return"],
            ["01/11/2027", "7741-0093", "118502", "MDP-1 split 1 of 2", 1, "Good", "KD", "Split 2 not on truck"]]:
    ws.append(row)
wb.save(OUT / "Bldg B Site Receiving Log.xlsx")

# ---------------- invoices ----------------
def invoice(name, no, date, rows):
    total = sum(float(r[-1].replace(",", "")) for r in rows)
    pdf(name, [P("<b>ORRIN &amp; VALE POWER PRODUCTS</b>", N), P(f"Invoice {no}", H),
               table([["Date", date, "PO", "7741-0093"], ["Customer", "Halvorsen Digital Infrastructure LLC", "Terms", "Net 30"]]),
               Spacer(1, 8), table([["Item", "Description", "Qty", "Unit", "Amount"]] + rows, [30, 250, 30, 70, 70]),
               Spacer(1, 6), P(f"Invoice total: ${total:,.2f}")])


invoice("OV Invoice 90-3311.pdf", "90-3311", "05-Dec-2026", [
    ["20", "PNL 2HA panelboard 400A", "1", "16,900.00", "16,900.00"],
    ["30", "PNL 2HB panelboard 400A", "2", "16,900.00", "33,800.00"]])
invoice("OV Invoice 90-3390.pdf", "90-3390", "19-Dec-2026", [
    ["40", "PNL 2LA panelboard 225A", "1", "9,450.00", "9,450.00"],
    ["50", "PNL 2LB panelboard 225A", "1", "9,180.00", "9,180.00"]])
invoice("OV Invoice 90-3456.pdf", "90-3456", "09-Jan-2027", [
    ["10", "MDP-1 main distribution panelboard", "1", "61,400.00", "61,400.00"],
    ["60", "PNL 3HA panelboard 400A", "1", "16,900.00", "16,900.00"]])
print("wrote", sorted(p.name for p in OUT.iterdir()))
