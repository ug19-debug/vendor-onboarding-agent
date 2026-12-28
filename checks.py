"""STEPS 3, 4, 6, 7 and 9: CHECK, COMPARE, DECIDE, REVIEW, REPLY. Plain rules, no AI.

The same input always gives the same decision, and every decision has reasons.
"""
import re
from dataclasses import dataclass

DOC_LABELS = {"gst_certificate": "GST certificate", "pan": "PAN", "bank_proof": "bank proof"}
HOLDER_TYPES = {"P": "a person", "C": "a company", "F": "a firm or LLP", "H": "a family (HUF)",
                "T": "a trust", "A": "an association"}

# What to call it when a check fails.
PROBLEMS = {
    "Nothing is missing": "Some details are missing",
    "Right documents attached": "Wrong document attached",
    "PAN format is valid": "The PAN isn't valid",
    "GSTIN format is valid": "The GSTIN isn't valid",
    "PAN sits inside the GSTIN": "The PAN and GSTIN don't belong together",
    "GSTIN is active in the registry": "The GST registry doesn't confirm this vendor",
    "Form and GST certificate names match": "The form and GST certificate names differ",
    "PAN and GST certificate names match": "The PAN and GST certificate names differ",
    "Bank account belongs to the vendor": "The bank account is in a different name",
    "PAN matches the form": "The PAN differs from the form",
    "GSTIN matches the form": "The GSTIN differs from the form",
    "Account number matches the form": "The account number differs from the form",
    "IFSC matches the form": "The IFSC differs from the form",
    "Bank account hasn't changed since last time": "The bank account changed since last time",
}


@dataclass
class Check:
    stage: str      # "Check" or "Compare"
    name: str
    passed: bool
    detail: str
    # If this check fails: who acts next, and what do we ask the vendor for?
    owner: str = "vendor"   # "vendor", "reviewer", "stop" (reviewer, before anything else) or "reject"
    fix: str = ""
    question: str = ""      # what we ask our reviewer, if it needs judgment
    learnable: bool = False  # may a learned rule answer this question next time?
    cleared_by: str = ""     # the learned rule that answered it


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

    def add(name, passed, detail, fix, owner="vendor", question=""):
        results.append(Check("Check", name, bool(passed), detail, owner, fix, question))

    missing = [f"form {k.replace('_', ' ')}" for k, v in form.items() if not (v or "").strip()]
    for kind, fields in docs.items():
        for key, value in fields.items():
            if not (value or "").strip() and key != "trade_name":  # trade name is optional
                missing.append(f"{DOC_LABELS[kind]} {key.replace('_', ' ')}")
    add("Nothing is missing", not missing,
        "All required fields are present" if not missing else "Missing " + ", ".join(missing),
        "Send the missing or unreadable details: " + ", ".join(missing) + ".")

    wrong = [DOC_LABELS[k] for k, f in docs.items() if f["document_type"] != k]
    add("Right documents attached", not wrong,
        "Each file is the document we asked for" if not wrong else "Wrong file given for " + ", ".join(wrong),
        "Attach the correct file for: " + ", ".join(wrong) + ".")

    pan = clean_id(docs["pan"]["pan"])
    gstin = clean_id(docs["gst_certificate"]["gstin"])
    holder = HOLDER_TYPES.get(pan[3:4], "an unknown type")
    add("PAN format is valid", valid_pan(pan),
        f"4th letter '{pan[3:4]}' means the holder is {holder}" if valid_pan(pan) else f"'{pan}' is not a valid PAN",
        "Check your PAN and send a clear copy.")
    add("GSTIN format is valid", valid_gstin(gstin),
        "Format and check character are correct" if valid_gstin(gstin) else f"'{gstin}' fails the GSTIN check",
        "Check your GSTIN and send a clear copy of the GST certificate.")
    add("PAN sits inside the GSTIN", pan and gstin[2:12] == pan,
        f"GSTIN contains '{gstin[2:12]}', PAN is '{pan}'",
        "Send a PAN and GST certificate that belong to the same business.")

    record = registry.get(gstin)
    name = "GSTIN is active in the registry"
    if not record:
        add(name, False, "GSTIN not found in the mock registry", "Check that your GSTIN is correct.")
    elif record["status"] != "Active":
        # The certificate may still look fine, so we trust the registry over the PDF.
        add(name, False, f"Mock registry says this registration is {record['status']}",
            "Your GST registration is not active. You can apply again once it is.", owner="reject")
    else:
        on_certificate = clean_name(docs["gst_certificate"]["legal_name"])
        # A missing name is already requested by "Nothing is missing".
        same = not on_certificate or on_certificate == clean_name(record["legal_name"])
        add(name, same, f"Mock registry: {record['legal_name']}, {record['status']}", "", owner="reviewer",
            question="The registry and the certificate show different legal names. Is this the same business?")
    return results


# ---------- step 4: do the documents describe the same business? ----------
def check_bank_name(pan, gst, bank):
    """The heart of the project: does this bank account belong to this vendor?"""
    holder, legal, trade = bank["account_holder"], gst["legal_name"], gst["trade_name"]
    is_person = clean_id(pan["pan"])[3:4] == "P"
    matches_legal = bool(clean_name(holder)) and clean_name(holder) == clean_name(legal)
    matches_trade = bool(clean_name(holder)) and clean_name(holder) == clean_name(trade)

    check = Check("Compare", "Bank account belongs to the vendor", matches_legal,
                  f"Bank: {holder or 'missing'} | GST legal name: {legal or 'missing'} | "
                  f"GST trade name: {trade or 'none'}")
    if matches_legal or not (holder and legal):
        return check  # passed, or a missing name that "Nothing is missing" already asks for

    if matches_trade:
        # Scenario 2: the names differ, but the GST certificate links them. This needs judgment,
        # and it is the only question a learned rule may answer.
        check.owner, check.learnable = "reviewer", True
        kind = "a person" if is_person else "a company or firm, not a person"
        check.question = (f"The bank account is in the trade name ({trade}), not the legal name ({legal}). "
                          f"The GST certificate shows both names. The PAN belongs to {kind}. "
                          "Is this account acceptable?")
        return check

    # Scenario 3, or a name we can't link to the vendor at all: the vendor must fix it.
    allowed = f"{legal} or {trade}" if is_person and trade else legal
    check.fix = (f"Send bank proof for an account in the name of {allowed}. "
                 f"The account you sent is in the name of {holder}.")
    return check


def compare_documents(form, docs):
    results = []

    def same(name, clean, label_a, a, label_b, b, fix, owner="vendor"):
        passed = bool(clean(a)) and clean(a) == clean(b)
        detail = f"{label_a}: {a or 'missing'} | {label_b}: {b or 'missing'}"
        # A missing value is already requested by "Nothing is missing", so don't ask twice.
        results.append(Check("Compare", name, passed, detail, owner, fix if a and b else ""))

    gst, pan, bank = docs["gst_certificate"], docs["pan"], docs["bank_proof"]
    same("Form and GST certificate names match", clean_name, "Form", form["legal_name"], "GST", gst["legal_name"],
         "Use the exact legal name from your GST certificate on the form.")
    same("PAN and GST certificate names match", clean_name, "PAN", pan["name"], "GST", gst["legal_name"],
         "Send a PAN and GST certificate in the same legal name.")

    results.append(check_bank_name(pan, gst, bank))

    same("PAN matches the form", clean_id, "Form", form["pan"], "PAN", pan["pan"],
         "The PAN on your form and document differ. Tell us which is correct.")
    same("GSTIN matches the form", clean_id, "Form", form["gstin"], "GST", gst["gstin"],
         "The GSTIN on your form and certificate differ. Tell us which is correct.")
    same("Account number matches the form", clean_id, "Form", form["account_number"], "Bank", bank["account_number"],
         "The account number on your form and bank proof differ. Send matching details.")
    same("IFSC matches the form", clean_id, "Form", form["ifsc"], "Bank", bank["ifsc"],
         "The IFSC on your form and bank proof differ. Send matching details.")
    return results


# ---------- step 6: decide ----------
@dataclass
class Decision:
    status: str       # APPROVED, PENDING or REJECTED
    next_step: str    # who acts next
    reasons: list


def decide(checks):
    """Approve only when every check passes. If several fail, the most serious one wins."""
    failed = [c for c in checks if not c.passed and not c.cleared_by]
    if checks and not failed:
        cleared = [c.cleared_by for c in checks if c.cleared_by]
        if cleared:
            return Decision("APPROVED", "Ready to pay",
                            [f"{len(checks) - len(cleared)} of {len(checks)} checks passed"] + cleared)
        return Decision("APPROVED", "Ready to pay", [f"All {len(checks)} checks passed"])
    # Leave out checks that failed only because something else is missing.
    main = [c for c in failed if c.fix or c.question] or failed
    reasons = [f"{PROBLEMS[c.name]}. {c.detail}" for c in main]
    owners = {c.owner for c in failed}
    if "reject" in owners:
        return Decision("REJECTED", "Case closed", reasons)
    if "stop" in owners:  # possible payment fraud, so a human looks before we ask the vendor anything
        return Decision("PENDING", "Waiting for our reviewer", reasons)
    if "vendor" in owners:  # no point asking a reviewer until the vendor has fixed their part
        return Decision("PENDING", "Waiting for the vendor", reasons)
    return Decision("PENDING", "Waiting for our reviewer", reasons)


# ---------- step 7: ask a human ----------
REVIEW_CHOICES = {
    "Approve this vendor": ("APPROVED", "Approved by our reviewer"),
    "Ask the vendor for something": ("PENDING", "Waiting for the vendor"),
    "Reject this vendor": ("REJECTED", "Rejected by our reviewer"),
}


def open_questions(checks):
    """What the reviewer still has to answer."""
    return [c for c in checks if not c.passed and not c.cleared_by and c.owner in ("reviewer", "stop")]


def apply_review(choice, reason, checks):
    """The reviewer answers the agent's questions, and their note is kept."""
    status, next_step = REVIEW_CHOICES[choice]
    if status == "APPROVED":
        # Approving answers our questions only. Anything the vendor must fix is still open.
        for c in open_questions(checks):
            c.cleared_by = f"Our reviewer approved \"{c.name}\""
        decision = decide(checks)
        if decision.status != "APPROVED":
            return decision
    return Decision(status, next_step, [f"Reviewer's note: {reason}"])


# ---------- step 9: reply ----------
def vendor_message(vendor, decision, checks, request=""):
    """Built from fixed text, so it can only ask for what actually failed.

    request is what a reviewer wants from the vendor. Their private reason is never included."""
    if decision.status == "APPROVED":
        body = "Your onboarding is complete. No action is needed."
    elif decision.next_step == "Waiting for our reviewer":
        body = "Our team is reviewing your documents. No action is needed for now, and we'll contact you if it is."
    else:
        fixes = f"- {request}" if request else "\n".join(f"- {c.fix}" for c in checks if not c.passed and c.fix)
        intro = ("We can't onboard you at the moment." if decision.status == "REJECTED"
                 else "We need the following before we can finish your onboarding:")
        body = f"{intro}\n\n{fixes}".strip()
    return f"Hello {vendor or 'there'},\n\n{body}\n\nVendor Onboarding Team"
