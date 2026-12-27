"""Creates the specimen PDFs. Run on a computer with: pip install reportlab, then python make_samples.py
PAN digits are 0000, which are never issued, so these can't be a real business."""
import json
from pathlib import Path

from reportlab.lib.colors import Color, HexColor
from reportlab.lib.pagesizes import A5, landscape
from reportlab.pdfgen import canvas

from checks import gstin_check_character

HERE = Path(__file__).parent


def make_pdf(path, title, rows):
    width, height = landscape(A5)
    c = canvas.Canvas(str(path), pagesize=(width, height))
    c.setTitle(f"SPECIMEN {title}")
    c.saveState()
    c.translate(width / 2, height / 2)
    c.rotate(25)
    c.setFillColor(Color(0.75, 0.1, 0.1, alpha=0.12))
    c.setFont("Helvetica-Bold", 78)
    c.drawCentredString(0, -25, "SPECIMEN")
    c.restoreState()
    c.setFillColor(HexColor("#1f2937"))
    c.setFont("Helvetica-Bold", 18)
    c.drawString(40, height - 55, title)
    c.setFont("Helvetica", 9)
    c.drawString(40, height - 72, "Fictional document for a software demo. Not issued by any authority or bank.")
    y = height - 120
    for label, value in rows:
        c.setFont("Helvetica", 10)
        c.drawString(40, y, label)
        c.setFont("Helvetica-Bold", 13)
        c.drawString(210, y, value)
        y -= 34
    c.save()


def make_vendor(folder, form, gst, pan, bank):
    out = HERE / "samples" / folder
    out.mkdir(parents=True, exist_ok=True)
    (out / "form.json").write_text(json.dumps(form, indent=2))
    make_pdf(out / "gst_certificate.pdf", "GST Registration Certificate", gst)
    make_pdf(out / "pan.pdf", "Permanent Account Number (PAN)", pan)
    make_pdf(out / "bank_proof.pdf", "Bank Account Proof", bank)


pan = "AAKCK0000K"                      # 4th letter C = company
gstin = "29" + pan + "1Z"               # 29 = Karnataka
gstin += gstin_check_character(gstin)
make_vendor(
    "1_all_good",
    form={"legal_name": "Kaveri Office Furniture Pvt. Ltd.", "pan": pan, "gstin": gstin,
          "account_number": "000011112222", "ifsc": "SPEC0000001"},
    gst=[("Legal name", "Kaveri Office Furniture Private Limited"), ("Trade name", "Kaveri Furniture"),
         ("GSTIN", gstin), ("Status", "Active"), ("State", "Karnataka")],
    pan=[("Name", "KAVERI OFFICE FURNITURE PRIVATE LIMITED"), ("PAN", pan)],
    bank=[("Bank", "Specimen Bank, Bengaluru"), ("Account holder", "KAVERI OFFICE FURNITURE PVT LTD"),
          ("Account number", "0000 1111 2222"), ("IFSC", "SPEC0000001")],
)
registry = {gstin: {"legal_name": "Kaveri Office Furniture Private Limited", "status": "Active"}}
(HERE / "mock_registry.json").write_text(json.dumps(registry, indent=2))
