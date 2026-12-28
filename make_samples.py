"""Creates the specimen PDFs. Run on a computer with: pip install reportlab, then python make_samples.py
PAN digits are 0000, which are never issued, so these can't be a real business."""
import json
from pathlib import Path

from reportlab.lib.colors import Color, HexColor
from reportlab.lib.pagesizes import A5, landscape
from reportlab.pdfgen import canvas

from checks import gstin_check_character
from memory import remember

HERE = Path(__file__).parent


def make_pdf(path, title, rows):
    width, height = landscape(A5)
    c = canvas.Canvas(str(path), pagesize=(width, height), invariant=1)  # same input, same file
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


registry = {}


def make_company(folder, name, short_name, trade_name, state_code, state, city, pan, account, holder=None,
                 status="Active", certificate_name=True):
    """A company vendor. Pass holder to put the bank account in someone else's name."""
    gstin = state_code + pan + "1Z"
    gstin += gstin_check_character(gstin)
    spaced = " ".join(account[i:i + 4] for i in range(0, len(account), 4))
    make_vendor(
        folder,
        form={"legal_name": short_name, "pan": pan, "gstin": gstin, "account_number": account,
              "ifsc": "SPEC0000001"},
        # The certificate always says Active. Only the registry knows about a cancellation.
        gst=([("Legal name", name)] if certificate_name else [])
            + [("Trade name", trade_name), ("GSTIN", gstin), ("Status", "Active"), ("State", state)],
        pan=[("Name", name.upper()), ("PAN", pan)],
        bank=[("Bank", f"Specimen Bank, {city}"),
              ("Account holder", holder or name.upper().replace("PRIVATE LIMITED", "PVT LTD")),
              ("Account number", spaced), ("IFSC", "SPEC0000001")],
    )
    registry[gstin] = {"legal_name": name, "status": status}
    return gstin


# The PAN's 4th letter is C for a company. The 5th is the first letter of its name.
make_company("1_all_good", "Kaveri Office Furniture Private Limited", "Kaveri Office Furniture Pvt. Ltd.",
             "Kaveri Furniture", "29", "Karnataka", "Bengaluru", "AAKCK0000K", "000011112222")
make_company("3_personal_account", "ABC Interiors Private Limited", "ABC Interiors Pvt. Ltd.",
             "ABC Interiors", "36", "Telangana", "Hyderabad", "AABCA0000B", "000033334444",
             holder="RAMESH KUMAR SHARMA")
make_company("x_cancelled_gst", "Deccan Paper Supplies Private Limited", "Deccan Paper Supplies Pvt. Ltd.",
             "Deccan Paper", "27", "Maharashtra", "Pune", "AAHCD0000D", "000055556666", status="Cancelled")


def make_proprietor(folder, owner, shop, state_code, state, city, pan, account, holder):
    """One person trading under a shop name. The PAN and legal name are the owner's."""
    gstin = state_code + pan + "1Z"
    gstin += gstin_check_character(gstin)
    spaced = " ".join(account[i:i + 4] for i in range(0, len(account), 4))
    make_vendor(
        folder,
        form={"legal_name": owner, "pan": pan, "gstin": gstin, "account_number": account, "ifsc": "SPEC0000001"},
        gst=[("Legal name", owner), ("Trade name", shop), ("GSTIN", gstin), ("Status", "Active"), ("State", state)],
        pan=[("Name", owner.upper()), ("PAN", pan)],
        bank=[("Bank", f"Specimen Bank, {city}"), ("Account holder", holder.upper()),
              ("Account number", spaced), ("IFSC", "SPEC0000001")],
    )
    registry[gstin] = {"legal_name": owner, "status": "Active"}


# The PAN's 4th letter is P for a person. The 5th is the first letter of the surname.
make_proprietor("2_shop_name", "Ramesh Kumar Sharma", "Sharma Traders", "08", "Rajasthan", "Jaipur",
                "AARPS0000R", "000077778888", holder="Sharma Traders")
make_proprietor("2x_same_surname", "Anil Sharma", "Sharma Hardware", "07", "Delhi", "Delhi",
                "AAAPS0000A", "000099991111", holder="Sunita Sharma")
make_proprietor("2x_similar_shop", "Arjun Mehta", "Mehta Electricals", "24", "Gujarat", "Ahmedabad",
                "AAAPM0000A", "000022223333", holder="Mehta Electronics")
# These two test what the agent learned from Sharma Traders.
make_proprietor("2y_after_learning", "Priya Nair", "Nair Stationery", "32", "Kerala", "Kochi",
                "AAAPN0000P", "000044446666", holder="Nair Stationery")
make_company("2y_company_trade_name", "Godavari Foods Private Limited", "Godavari Foods Pvt. Ltd.",
             "Godavari Fresh", "37", "Andhra Pradesh", "Vijayawada", "AAACG0000G", "000088881111",
             holder="GODAVARI FRESH")
# Scenario 4. First the certificate has no legal name, so we ask for a clearer copy.
# The vendor sends a perfect certificate, but the bank account number has changed too.
coral = ("Coral Printing Services Private Limited", "Coral Printing Services Pvt. Ltd.", "Coral Prints",
         "33", "Tamil Nadu", "Chennai", "AABCC0000C")
make_company("4a_first_submission", *coral, "000077771111", certificate_name=False)
gstin = make_company("4b_quiet_change", *coral, "000099992222")
# The first submission is already on file, so 4b works even if nobody runs 4a first.
earlier = {gstin: remember({"account_number": "000077771111", "ifsc": "SPEC0000001",
                            "account_holder": "CORAL PRINTING SERVICES PVT LTD"},
                           "26 Dec 2026", "Send a clearer copy of the GST certificate.")}
(HERE / "earlier_submissions.json").write_text(json.dumps(earlier, indent=2))
(HERE / "mock_registry.json").write_text(json.dumps(registry, indent=2))
