"""STEPS 3, 4 and 6: CHECK, COMPARE, DECIDE. Plain rules, no AI.

The same input always gives the same decision, and every decision has reasons.
"""
import re
from dataclasses import dataclass

DOC_LABELS = {"gst_certificate": "GST certificate", "pan": "PAN", "bank_proof": "bank proof"}
HOLDER_TYPES = {"P": "a person", "C": "a company", "F": "a firm or LLP", "H": "a family (HUF)",
                "T": "a trust", "A": "an association"}


@dataclass
class Check:
    stage: str      # "Check" or "Compare"
    name: str
    passed: bool
    detail: str


# ---------- small helpers ----------
def clean_id(value):
    """'29aakc 0000' -> '29AAKC0000'"""
    return re.sub(r"[^A-Z0-9]", "", (value or "").upper())


def clean_name(value):
    """'Kaveri Furniture Pvt. Ltd.' -> 'KAVERI FURNITURE PRIVATE LIMITED'"""
    text = (value or "").upper().replace("&", " AND ")
    text = re.sub(r"[^A-Z0-9 ]", " ", text)
    text = re.sub(r"\bPVT\b", "PRIVATE", text)
    text = re.sub(r"\bLTD\b", "LIMITED", text)
    return " ".join(text.split())


def gstin_check_character(first14):
    """The 15th character is calculated from the first 14, which catches typos."""
    chars = "0123456789ABCDEFGHIJKLMNOPQRSTUVWXYZ"
    total = 0
    for position, character in enumerate(first14):
        product = chars.index(character) * (1 if position % 2 == 0 else 2)
        total += product // 36 + product % 36
    return chars[(36 - total % 36) % 36]


def valid_pan(pan):
    return bool(re.fullmatch(r"[A-Z]{5}[0-9]{4}[A-Z]", pan))


def valid_gstin(gstin):
    pattern = r"[0-9]{2}[A-Z]{5}[0-9]{4}[A-Z][0-9A-Z]Z[0-9A-Z]"
    return bool(re.fullmatch(pattern, gstin)) and gstin[14] == gstin_check_character(gstin[:14])


# ---------- step 3: is each document complete and valid by itself? ----------
def check_documents(form, docs, registry):
    results = []

    def add(name, passed, detail):
        results.append(Check("Check", name, bool(passed), detail))

    missing = [f"form: {k}" for k, v in form.items() if not (v or "").strip()]
    for kind, fields in docs.items():
        for key, value in fields.items():
            if not (value or "").strip() and key != "trade_name":  # trade name is optional
                missing.append(f"{DOC_LABELS[kind]}: {key}")
    add("Nothing is missing", not missing,
        "All required fields are present" if not missing else "Missing " + ", ".join(missing))

    wrong = [DOC_LABELS[k] for k, f in docs.items() if f["document_type"] != k]
    add("Right documents attached", not wrong,
        "Each file is the document we asked for" if not wrong else "Wrong file given for " + ", ".join(wrong))

    pan = clean_id(docs["pan"]["pan"])
    gstin = clean_id(docs["gst_certificate"]["gstin"])
    holder = HOLDER_TYPES.get(pan[3:4], "an unknown type")
    add("PAN format is valid", valid_pan(pan),
        f"4th letter '{pan[3:4]}' means the holder is {holder}" if valid_pan(pan) else f"'{pan}' is not a valid PAN")
    add("GSTIN format is valid", valid_gstin(gstin),
        "Format and check character are correct" if valid_gstin(gstin) else f"'{gstin}' fails the GSTIN check")
    add("PAN sits inside the GSTIN", pan and gstin[2:12] == pan,
        f"GSTIN contains '{gstin[2:12]}', PAN is '{pan}'")

    record = registry.get(gstin)
    if not record:
        add("GSTIN is active in the registry", False, "GSTIN not found in the mock registry")
    else:
        same = clean_name(record["legal_name"]) == clean_name(docs["gst_certificate"]["legal_name"])
        add("GSTIN is active in the registry", record["status"] == "Active" and same,
            f"Mock registry: {record['legal_name']}, {record['status']}")
    return results


# ---------- step 4: do the documents describe the same business? ----------
def compare_documents(form, docs):
    results = []

    def same(name, clean, label_a, a, label_b, b):
        passed = bool(clean(a)) and clean(a) == clean(b)
        results.append(Check("Compare", name, passed, f"{label_a}: {a or 'missing'} | {label_b}: {b or 'missing'}"))

    gst, pan, bank = docs["gst_certificate"], docs["pan"], docs["bank_proof"]
    same("Form and GST certificate names match", clean_name, "Form", form["legal_name"], "GST", gst["legal_name"])
    same("PAN and GST certificate names match", clean_name, "PAN", pan["name"], "GST", gst["legal_name"])
    same("Bank account belongs to the vendor", clean_name, "Bank", bank["account_holder"], "GST", gst["legal_name"])
    same("PAN matches the form", clean_id, "Form", form["pan"], "PAN", pan["pan"])
    same("GSTIN matches the form", clean_id, "Form", form["gstin"], "GST", gst["gstin"])
    same("Account number matches the form", clean_id, "Form", form["account_number"], "Bank", bank["account_number"])
    same("IFSC matches the form", clean_id, "Form", form["ifsc"], "Bank", bank["ifsc"])
    return results


# ---------- step 6: decide ----------
def decide(checks):
    """Approve only when every check passes. Anything else waits."""
    failed = [c for c in checks if not c.passed]
    if checks and not failed:
        return "APPROVED", [f"All {len(checks)} checks passed"]
    return "PENDING", [f"{c.name}: {c.detail}" for c in failed]
