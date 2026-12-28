"""STEP 5: LOOK BACK. Has this vendor's bank account changed since last time? No AI in this file.

A resubmission can pass every other check and still be dangerous: we ask for a clearer
certificate, and the bank account quietly changes too. Only memory can catch that.

We keep a fingerprint (SHA-256) of each bank detail, so we can tell that something changed
without storing the full account number. In production, use a secret key as well (HMAC),
because account numbers are short enough to guess.
"""
import hashlib

from checks import Check, clean_id, clean_name

BANK_FIELDS = {"account_number": ("account number", clean_id), "ifsc": ("IFSC", clean_id),
               "account_holder": ("account holder", clean_name)}


def fingerprint(value):
    return hashlib.sha256(value.encode()).hexdigest()


def remember(bank, when, asked_for):
    """What we keep about a submission. The account number is cut to its last 4 digits."""
    return {
        "when": when,
        "asked_for": asked_for,
        "fingerprints": {f: fingerprint(clean(bank[f])) for f, (_, clean) in BANK_FIELDS.items()},
        "shown": {"account_number": "ends in " + clean_id(bank["account_number"])[-4:],
                  "ifsc": bank["ifsc"], "account_holder": bank["account_holder"]},
    }


def complete(bank):
    return all(clean(bank[f]) for f, (_, clean) in BANK_FIELDS.items())


def look_back(bank, earlier):
    """A changed bank account always goes to a human. No learned rule can answer this."""
    name = "Bank account hasn't changed since last time"
    if not earlier:
        return Check("Look back", name, True, "First submission from this vendor")
    if not complete(bank):
        return Check("Look back", name, False, "Bank details are missing, so they can't be compared")
    now = remember(bank, "", "")["fingerprints"]
    changed = [label for f, (label, _) in BANK_FIELDS.items() if now[f] != earlier["fingerprints"][f]]
    if not changed:
        return Check("Look back", name, True, f"Bank details are the same as {earlier['when']}")
    asked = (f"Last time we asked: \"{earlier['asked_for']}\" " if earlier["asked_for"]
             else "We hadn't asked for any changes. ")
    return Check(
        "Look back", name, False, f"Changed since {earlier['when']}: {', '.join(changed)}", owner="stop",
        question=f"The bank details changed since {earlier['when']} ({', '.join(changed)}). {asked}"
                 "Call the vendor on a phone number already on file, not one from this submission. "
                 "Did they really change their account?")
