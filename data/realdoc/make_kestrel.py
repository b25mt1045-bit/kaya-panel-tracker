"""Builds the hand-written "real-document" test project: data/realdoc/kestrel_ridge.

Unlike data/generator, these documents copy the look of real job paperwork:
real panel tags (DP-1A, LP-2B), US dates, NET/MCN/R&R review codes, ratings in amps,
"Cu"/"Type 1"/"UL67" shorthand, catalog numbers in the item column, a freight line,
an email with lead times, a carrier e-signature POD, an unsigned POD and a phone
photo of a delivery ticket. The answer key is expected.json, written before any run.

    uv run python data/realdoc/make_kestrel.py
"""

from pathlib import Path

from openpyxl import Workbook
from PIL import Image, ImageDraw, ImageFilter, ImageFont
from reportlab.lib import colors
from reportlab.lib.pagesizes import letter
from reportlab.lib.styles import getSampleStyleSheet
from reportlab.platypus import PageBreak, Paragraph, SimpleDocTemplate, Spacer, Table, TableStyle

OUT = Path(__file__).parent / "kestrel_ridge"
OUT.mkdir(parents=True, exist_ok=True)
ss = getSampleStyleSheet()
H, N, S = ss["Heading2"], ss["Normal"], ss["BodyText"]


def pdf(name, flow):
    doc = SimpleDocTemplate(str(OUT / name), pagesize=letter, invariant=1,
                            leftMargin=50, rightMargin=50, topMargin=50, bottomMargin=50)
    doc.build(flow)


CELL = ss["BodyText"].clone("cell", fontSize=7.5, leading=9)


def table(rows, widths=None):
    rows = [[Paragraph(c, CELL) if isinstance(c, str) and len(c) > 24 else c for c in r] for r in rows]
    t = Table(rows, colWidths=widths, repeatRows=1)
    t.setStyle(TableStyle([("GRID", (0, 0), (-1, -1), 0.4, colors.grey), ("FONTSIZE", (0, 0), (-1, -1), 7.5),
                           ("BACKGROUND", (0, 0), (-1, 0), colors.HexColor("#e8e8e8")), ("VALIGN", (0, 0), (-1, -1), "TOP")]))
    return t


P = lambda t, st=N: Paragraph(t, st)

# ---------------- purchase order ----------------
po_lines = [
    ("1", "DP-1A", "Distribution panelboard, 800A MCB, 480Y/277V 3PH 4W, 42 kAIC", "1", "EA", "48,750.00", "48,750.00", "12/14/2026"),
    ("2", "DP-1B", "Distribution panelboard, 800A MCB, 480Y/277V 3PH 4W, 42 kAIC", "1", "EA", "48,750.00", "48,750.00", "12/21/2026"),
    ("3", "LP-1A", "Lighting panelboard, 225A MLO, 480Y/277V, 42 ckt", "1", "EA", "14,200.00", "14,200.00", "12/14/2026"),
    ("4", "LP-1B", "Lighting panelboard, 225A MLO, 480Y/277V, 42 ckt", "1", "EA", "14,200.00", "14,200.00", "12/14/2026"),
    ("5", "LP-2A", "Lighting panelboard, 225A MLO, 480Y/277V, 42 ckt", "1", "EA", "18,400.00", "18,400.00", "03/15/2027"),
    ("6", "LP-2B", "Lighting panelboard, 225A MLO, 480Y/277V, 42 ckt", "1", "EA", "18,400.00", "18,400.00", "03/15/2027"),
    ("7", "PP-1", "Power panelboard, 400A MCB, 480Y/277V, 42 kAIC", "1", "EA", "22,980.00", "22,980.00", "03/01/2027"),
    ("8", "PP-2", "Power panelboard, 400A MCB, 480Y/277V, 42 kAIC", "1", "EA", "22,980.00", "22,980.00", "03/22/2027"),
    ("9", "FRT", "Freight to jobsite, all shipments", "1", "LOT", "3,600.00", "3,600.00", ""),
]
pdf("PO KR2-E-0417.pdf", [
    P("<b>CORVANE BUILDERS, INC.</b><br/>2200 Harbor Point Rd, Suite 400<br/>Tacoma, WA 98421", N),
    Spacer(1, 8), P("PURCHASE ORDER", H),
    table([["PO Number", "KR2-E-0417", "PO Date", "08/18/2026"],
           ["Project", "Kestrel Ridge Data Hall 2 (Job 2614)", "Terms", "Net 45"],
           ["Vendor", "Brightmoor Electrical Supply Co.", "Ship To", "Kestrel Ridge DH2, Gate 3, Quincy WA"]]),
    Spacer(1, 10),
    table([["Item", "Tag", "Description", "Qty", "UOM", "Unit Price", "Ext. Price", "Need Date"]] + [list(r) for r in po_lines],
          [28, 38, 200, 26, 30, 58, 58, 56]),
    Spacer(1, 6), P("Subtotal: $212,260.00 &nbsp;&nbsp; Sales tax: exempt (resale cert. on file) &nbsp;&nbsp; <b>PO Total: $212,260.00</b>"),
    Spacer(1, 6), P("Need Date = required on site. Terms and conditions on page 2 form part of this order."),
    PageBreak(),
    P("SPECIAL TERMS AND CONDITIONS", H),
    P("<b>SC-3 Release.</b> Seller shall not release any equipment for fabrication until the associated shop drawings "
      "have been returned by the Engineer of Record marked No Exceptions Taken or Make Corrections Noted and have been "
      "countersigned by the Owner's Representative. Fabrication started without release is at Seller's risk."),
    Spacer(1, 6),
    P("<b>SC-7 Invoicing.</b> Seller shall not invoice for any equipment prior to its delivery to the Project site, as "
      "evidenced by a delivery ticket signed by Buyer's site representative. Freight may be invoiced with the "
      "corresponding delivery."),
    Spacer(1, 6), P("<b>SC-8 Retainage.</b> Ten percent (10%) of each approved invoice will be retained until final acceptance."),
    Spacer(1, 6), P("<b>SC-9 Shop drawings.</b> Submit per Specification Section 26 24 16. Review time 10 working days."),
    Spacer(1, 20), P("Authorized by: M. Thurgood, Procurement Manager"),
])

# ---------------- change order ----------------
pdf("CO-01 KR2-E-0417.pdf", [
    P("CORVANE BUILDERS, INC.", H), P("PURCHASE ORDER CHANGE ORDER"),
    table([["PO", "KR2-E-0417", "Change Order", "No. 01"], ["Date", "10/06/2026", "Vendor", "Brightmoor Electrical Supply Co."]]),
    Spacer(1, 10),
    P("1. Item 6, tag LP-2B: add 225A feed-through lugs per RFI-118. Unit price revised from $18,400.00 to $19,150.00."),
    P("2. Item 8, tag PP-2: Owner schedule change. Need date revised from 03/22/2027 to 04/23/2027."),
    Spacer(1, 6), P("Net change to PO value: +$750.00. Revised PO total: $213,010.00. All other terms unchanged."),
    Spacer(1, 16), P("Accepted: Brightmoor Electrical Supply Co. / Corvane Builders, Inc."),
])

# ---------------- spec section ----------------
pdf("26 24 16 Panelboards.pdf", [
    P("SECTION 26 24 16 - PANELBOARDS", H),
    P("PART 1 - GENERAL"),
    P("1.01 SUMMARY. Section includes distribution, power and lighting panelboards and associated overcurrent devices."),
    P("1.03 ACTION SUBMITTALS. Product data and shop drawings for each panelboard, showing dimensions, short-circuit "
      "current rating, bus material and enclosure. Include series rating documentation where applicable."),
    P("1.05 WARRANTY. Manufacturer's standard warranty, not less than 18 months from shipment."),
    PageBreak(),
    P("PART 2 - PRODUCTS"),
    P("2.01 MANUFACTURERS. Tallis Switchgear, or approved equal."),
    P("2.02 PANELBOARDS"),
    P("A. Voltage rating: 480Y/277 V, three phase, four wire, 60 Hz."),
    P("B. Short-circuit current rating: fully rated, not less than 42,000 A rms symmetrical."),
    P("C. Enclosures: NEMA 250, Type 1, unless otherwise indicated."),
    P("D. Phase, neutral and ground buses: hard-drawn copper, 98 percent conductivity, tin plated."),
    P("E. Panelboards shall be listed and labeled per UL 67."),
    P("2.03 SURGE PROTECTIVE DEVICES. Integral SPD rated 200 kA per phase where scheduled."),
    P("PART 3 - EXECUTION"),
    P("3.01 Install panelboards plumb, with tops at 6 ft 6 in above finished floor."),
])

# ---------------- submittal register (xlsx) ----------------
wb = Workbook()
ws = wb.active
ws.title = "Div 26"
ws.append(["Spec Sect", "Sub #", "Rev", "Description", "Tags", "Sent to A/E", "A/E Status", "Returned",
           "Owner Rep Review", "Ball in Court", "Remarks"])
for row in [
    ["26 24 16", "26 24 16-01", 0, "Distribution panelboards", "DP-1A / DP-1B", "08/24/2026", "R&R", "09/02/2026", "", "Vendor", "Provide series rating calc for 42kAIC"],
    ["26 24 16", "26 24 16-01", 1, "Distribution panelboards", "DP-1A / DP-1B", "09/08/2026", "NET", "09/20/2026", "Approved - J. Lindqvist 09/24/2026", "Closed", ""],
    ["26 24 16", "26 24 16-02", 0, "Lighting panelboards L1", "LP-1A, LP-1B", "08/28/2026", "MCN", "09/10/2026", "Approved 09/15/2026", "Closed", "Labels per Owner standard EL-04"],
    ["26 24 16", "26 24 16-03", 0, "Lighting panelboards L2", "LP-2A & 2B", "09/01/2026", "NET", "09/12/2026", "", "Owner", "Awaiting Owner Rep"],
    ["26 24 16", "26 24 16-04", 0, "Power panelboard PP-1", "PP-1", "09/15/2026", "REJ", "10/01/2026", "", "Vendor", "Wrong frame size"],
    ["26 24 16", "26 24 16-04", 1, "Power panelboard PP-1", "PP-1", "10/09/2026", "NET", "10/20/2026", "Approved 10/23/2026", "Closed", ""],
]:
    ws.append(row)
ws.append([])
ws.append(["Legend: NET = No Exceptions Taken, MCN = Make Corrections Noted, R&R = Revise and Resubmit, REJ = Rejected"])
wb.save(OUT / "Submittal Register - Div 26.xlsx")

# ---------------- order acknowledgement + lead time email ----------------
pdf("Brightmoor SO-88213 Acknowledgment.pdf", [
    P("<b>BRIGHTMOOR ELECTRICAL SUPPLY CO.</b> - Sales Order Acknowledgment", N),
    table([["Sales Order", "SO-88213", "Customer PO", "KR2-E-0417"], ["Date", "10/12/2026", "Mfr", "Tallis Switchgear"]]),
    Spacer(1, 10),
    table([["Ln", "Mark", "Catalog No.", "Est. Ship", "Volts", "SCCR", "Encl", "Bus", "Listing"],
           ["1", "DP-1A", "TSD-800M-42", "11/30/2026", "480Y/277", "65kA", "Type 1", "Cu", "UL67"],
           ["2", "DP-1B", "TSD-800M-42", "12/09/2026", "480Y/277", "65kA", "Type 1", "Cu", "UL67"],
           ["3", "LP-1A", "TSL-225L-42", "12/02/2026", "480Y/277", "42kA", "Type 1", "Cu", "UL67"],
           ["4", "LP-1B", "TSL-225L-42", "12/02/2026", "480Y/277", "42kA", "Type 1", "Al", "UL67"],
           ["5", "LP-2A", "TSL-225L-22", "01/25/2027", "480Y/277", "22kA", "Type 1", "Cu", "UL67"],
           ["6", "LP-2B", "TSL-225L-42", "01/25/2027", "480Y/277", "42kA", "Type 1", "Cu", "UL67"],
           ["7", "PP-1", "TSP-400M-42", "02/26/2027", "480Y/277", "42kA", "Type 1", "Cu", "UL67"]]),
    Spacer(1, 8),
    P("Ln 8 PP-2 will be scheduled upon receipt of approved drawings. Ship dates are estimates, subject to factory "
      "confirmation, and assume release within 5 working days of drawing approval."),
])
(OUT / "RE_ KR2-E-0417 lead times.eml").write_text(
    "From: Dana Kowalczyk <dkowalczyk@brightmoor.example>\n"
    "To: Procurement <procurement@corvane.example>\n"
    "Subject: RE: KR2-E-0417 lead times\n"
    "Date: Mon, 12 Oct 2026 14:05:11 -0700\n\n"
    "Hi Mark,\n\n"
    "Confirming factory lead times for SO-88213 / your PO KR2-E-0417, in weeks after receipt of approved drawings "
    "and release to manufacture:\n\n"
    "  DP-1A, DP-1B - 16 wks\n"
    "  LP-1A, LP-1B, LP-2A, LP-2B - 10 wks\n"
    "  PP-1, PP-2 - 14 wks\n\n"
    "Let me know if you need anything pulled in.\n\nThanks,\nDana\n\n"
    "> From: Mark Thurgood\n> Can you confirm lead times on the Tallis panels?\n")

# ---------------- packing lists ----------------
for name, no, date, rows in [
    ("Packing List PL-7781.pdf", "PL-7781", "11/30/2026", [
        ["DP-1A", "Section 1 of 2", "TS-24-11870-1", "1"], ["LP-1A", "", "TS-24-11873", "1"], ["LP-1B", "", "TS-24-11874", "1"]]),
    ("Packing List PL-7794.pdf", "PL-7794", "12/09/2026", [
        ["DP-1A", "Section 2 of 2", "TS-24-11870-2", "1"], ["DP-1B", "", "TS-24-11871", "1"]]),
]:
    pdf(name, [P("<b>TALLIS SWITCHGEAR</b> - PACKING LIST", N),
               table([["Packing List", no, "Ship Date", date], ["Customer PO", "KR2-E-0417", "Carrier", "Ridgeline Freight, PRO 0049917"]]),
               Spacer(1, 8), table([["Mark", "Section", "Serial No.", "Qty"]] + rows)])

# ---------------- proof of delivery (carrier e-sign) ----------------
pdf("POD PRO 0049917-1.pdf", [
    P("<b>RIDGELINE FREIGHT</b> - PROOF OF DELIVERY", N),
    table([["PRO", "0049917-1", "Delivered", "12/03/2026 10:42"], ["Consignee", "Kestrel Ridge DH2, Gate 3", "Ref", "PO KR2-E-0417 / PL-7781"]]),
    Spacer(1, 8),
    table([["Pcs", "Description"], ["1", "DP-1A Section 1 of 2, S/N TS-24-11870-1"]]),
    Spacer(1, 8),
    P("Received in good order, no exceptions."),
    P("Signed by: R. MENDES (electronic signature captured on driver device)"),
])
pdf("POD PRO 0049931.pdf", [
    P("<b>RIDGELINE FREIGHT</b> - PROOF OF DELIVERY", N),
    table([["PRO", "0049931", "Delivered", "12/11/2026 16:20"], ["Consignee", "Kestrel Ridge DH2, Gate 3", "Ref", "PO KR2-E-0417 / PL-7794"]]),
    Spacer(1, 8),
    table([["Pcs", "Description"], ["1", "DP-1A Section 2 of 2, S/N TS-24-11870-2"], ["1", "DP-1B, S/N TS-24-11871"]]),
    Spacer(1, 8),
    P("Consignee signature: ____________________ Print name: ____________________"),
    P("Driver note: no site rep available after 4pm, freight left at Gate 3 laydown per guard."),
])

# ---------------- phone photo of a delivery ticket ----------------
W, Hh = 1100, 1400
img = Image.new("RGB", (W, Hh), (236, 232, 220))
d = ImageDraw.Draw(img)
try:
    f = ImageFont.truetype("/System/Library/Fonts/Supplemental/Courier New.ttf", 30)
    fb = ImageFont.truetype("/System/Library/Fonts/Supplemental/Courier New Bold.ttf", 36)
except OSError:
    f = fb = ImageFont.load_default()
y = 80
for line, font in [("BRIGHTMOOR ELECTRICAL SUPPLY", fb), ("DELIVERY TICKET  No. 55102", fb), ("", f),
                   ("Cust PO: KR2-E-0417   Job: Kestrel Ridge DH2", f), ("Date: 12/04/26", f), ("", f),
                   ("QTY  MARK    DESCRIPTION          SERIAL", f),
                   ("1    LP-1A   PNLBD 225A MLO 42CKT TS-24-11873", f),
                   ("1    LP-1B   PNLBD 225A MLO 42CKT TS-24-11874", f), ("", f),
                   ("Exceptions / damage:", f), ("", f), ("", f), ("", f),
                   ("Received by (print): R. MENDES", f), ("", f), ("Signature: ____________________", f)]:
    d.text((70, y), line, fill=(30, 30, 40), font=font)
    y += 52
# handwriting: the exception note and a signature scribble
d.text((110, 80 + 52 * 11), "LP-1B front cover dented - noted on BOL", fill=(20, 40, 140), font=f)
pts = [(260 + i * 9, 80 + 52 * 16 + (12 if i % 3 == 0 else -10 if i % 3 == 1 else 4)) for i in range(28)]
d.line(pts, fill=(20, 40, 140), width=4)
img = img.rotate(-2.5, expand=True, fillcolor=(90, 80, 70)).filter(ImageFilter.GaussianBlur(0.8))
img.convert("RGB").save(OUT / "IMG_20261204_0932.jpg", quality=80)

# ---------------- invoices ----------------
def invoice(name, no, date, rows):
    total = sum(float(r[-1].replace(",", "")) for r in rows)
    pdf(name, [
        P("<b>BRIGHTMOOR ELECTRICAL SUPPLY CO.</b><br/>Remit to: PO Box 4471, Spokane WA 99220", N),
        P("INVOICE", H),
        table([["Invoice No.", no, "Invoice Date", date], ["Customer PO", "KR2-E-0417", "Terms", "Net 45"],
               ["Bill To", "Corvane Builders, Inc.", "Sales Order", "SO-88213"]]),
        Spacer(1, 8),
        table([["Ln", "Item", "Description", "Qty", "U/M", "Unit Price", "Extension"]] + rows, [22, 80, 210, 28, 30, 62, 62]),
        Spacer(1, 6), P(f"Subtotal: ${total:,.2f} &nbsp; Tax: exempt &nbsp; <b>Amount due: ${total:,.2f}</b>"),
    ])


invoice("Inv 31-20477.pdf", "31-20477", "12/10/2026", [
    ["1", "TSD-800M-42", "Panelboard tag DP-1A, 800A MCB", "1", "EA", "48,750.00", "48,750.00"],
    ["2", "TSL-225L-42", "Panelboard tag LP-1A, 225A MLO", "1", "EA", "14,200.00", "14,200.00"],
    ["3", "TSL-225L-42", "Panelboard tag LP-1B, 225A MLO", "1", "EA", "14,200.00", "14,200.00"],
    ["4", "FRT", "Freight, shipment PL-7781", "1", "LOT", "1,800.00", "1,800.00"],
])
invoice("Inv 31-20511.pdf", "31-20511", "12/16/2026", [
    ["1", "TSD-800M-42", "Panelboard tag DP-1B, 800A MCB", "1", "EA", "48,750.00", "48,750.00"],
    ["2", "TSL-225L-42", "Panelboard tag LP-1A, 225A MLO", "1", "EA", "14,200.00", "14,200.00"],
])
print("wrote", sorted(p.name for p in OUT.iterdir()))
