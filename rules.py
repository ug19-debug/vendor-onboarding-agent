"""STEP 8: LEARN. The agent learns from the reviewer's DECISION. No AI in this file.

When a reviewer approves, the proposed rule lists every fact that was true for that vendor.
That is the strictest rule that still fits, so it only covers vendors just like this one.
The reviewer can loosen it, and nothing is used until they approve it.

A learned rule can only answer a question the agent would otherwise ask our reviewer
(a check marked "learnable"). It can never clear something the vendor must fix,
a rejected vendor, or a check that isn't marked learnable.
"""
from dataclasses import dataclass, field

from checks import clean_id, clean_name


CONDITIONS = {
    "pan_is_person": "The PAN belongs to a person (sole proprietor)",
    "pan_is_company": "The PAN belongs to a company",
    "pan_is_other": "The PAN belongs to a firm, trust or other group",
    "both_names_on_certificate": "The GST certificate shows both the legal name and the trade name",
    "gst_is_active": "The GST registration is active in the registry",
}
VENDOR_TYPES = {"pan_is_person", "pan_is_company", "pan_is_other"}


@dataclass
class Rule:
    number: int
    conditions: list          # keys of CONDITIONS, all must be true
    learned_from: str         # the vendor that taught us
    reason: str               # the reviewer's note, kept as a record
    used_for: list = field(default_factory=list)

    def in_words(self):
        return ("Accept a bank account in the vendor's trade name if: "
                + "; and ".join(CONDITIONS[c] for c in self.conditions))


def facts_about(docs, registry):
    """Which conditions are true for this vendor? Worked out by code, not AI."""
    gst = docs["gst_certificate"]
    legal, trade = clean_name(gst["legal_name"]), clean_name(gst["trade_name"])
    holder = clean_id(docs["pan"]["pan"])[3:4]
    return {
        "pan_is_person": holder == "P",
        "pan_is_company": holder == "C",
        "pan_is_other": holder not in ("P", "C"),
        "both_names_on_certificate": bool(legal and trade and legal != trade),
        "gst_is_active": registry.get(clean_id(gst["gstin"]), {}).get("status") == "Active",
    }


def propose_conditions(facts):
    """Everything that was true when the reviewer said yes."""
    return [name for name in CONDITIONS if facts[name]]


def apply_rules(checks, facts, rules):
    """Let approved rules answer learnable questions. Returns what happened, in words."""
    notes = []
    for check in checks:
        if check.passed or not check.learnable:
            continue
        for rule in rules:
            unmet = [CONDITIONS[c] for c in rule.conditions if not facts[c]]
            if rule.conditions and not unmet:
                check.cleared_by = (f"Rule {rule.number} answered \"{check.name}\". "
                                    f"Learned from the decision on {rule.learned_from}. "
                                    f"Reviewer's note: \"{rule.reason}\"")
                notes.append(("used", rule, f"Rule {rule.number} applies. {rule.in_words()}."))
                break
            notes.append(("skipped", rule, f"Rule {rule.number} doesn't apply. Not true here: {'; '.join(unmet)}."))
    return notes
