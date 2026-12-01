"""The signed site receipt for P-04, for the demo's "new evidence" moment.

Drop it into data/projects/alpha, press Refresh on the dashboard, and P-04's
USD 26,500 invoice line moves from HOLD to APPROVE. Remove it afterwards:

    uv run python data/demo/make_p04_receipt.py          # writes data/demo/delivery_receipt_P-04.pdf
    cp data/demo/delivery_receipt_P-04.pdf data/projects/alpha/
    rm data/projects/alpha/delivery_receipt_P-04.pdf runs/snapshots/alpha.json   # reset
"""

from pathlib import Path

from reportlab.lib.pagesizes import letter
from reportlab.pdfgen import canvas

out = Path(__file__).parent / "delivery_receipt_P-04.pdf"
c = canvas.Canvas(str(out), pagesize=letter, invariant=1)  # same layout as alpha's other receipts
y = 750
for ln in ["# SITE DELIVERY RECEIPT", "PO 4500-ALPHA-ELEC", "Item: P-04  Serial: SN-007004  Qty: 1", "Exceptions: none",
           "Received by: T. Okafor (Site Receiver)  Signature: [signed]  Date: 2026-12-29"]:
    c.setFont("Helvetica-Bold" if ln.startswith("#") else "Helvetica", 11 if ln.startswith("#") else 9)
    c.drawString(50, y, ln.lstrip("# "))
    y -= 15
c.showPage()
c.save()
print("wrote", out)
