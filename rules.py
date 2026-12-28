"""STEP 8: LEARN. Rules the agent learned from its reviewer. No AI in this file.

A learned rule can only answer a question the agent would otherwise ask our reviewer
(a check marked "learnable"). It can never clear something the vendor must fix,
a rejected vendor, or a check that isn't marked learnable.
"""
from dataclasses import dataclass, field

from checks import clean_id, clean_name


@dataclass
class Condition:
    label: str   # shown to the reviewer
    hint: str    # tells the AI what to look for in the reviewer's reason


CONDITIONS = {
    "pan_is_person": Condition(
        "The PAN belongs to a person (sole proprietor), not a company",
        "Words saying the vendor is one person, an individual, an owner, a proprietor or a sole proprietorship."),
    "both_names_on_certificate": Condition(
        "The GST certificate shows both the legal name and the trade name",
        "Words saying the GST certificate shows or links both names."),
    "gst_is_active": Condition(
        "The GST registration is active in the registry",
        "Words saying the GST registration is active or valid."),
}


@dataclass
class Rule:
    number: int
    conditions: list          # keys of CONDITIONS, all must be true
    learned_from: str         # the vendor that taught us
    reason: str               # the reviewer's own words
    used_for: list = field(default_factory=list)

    def in_words(self):
        return ("Accept a bank account in the vendor's trade name if: "
                + "; and ".join(CONDITIONS[c].label for c in self.conditions))


def facts_about(docs, registry):
    """Which conditions are true for this vendor? Worked out by code, not AI."""
    gst = docs["gst_certificate"]
    legal, trade = clean_name(gst["legal_name"]), clean_name(gst["trade_name"])
    return {
        "pan_is_person": clean_id(docs["pan"]["pan"])[3:4] == "P",
        "both_names_on_certificate": bool(legal and trade and legal != trade),
        "gst_is_active": registry.get(clean_id(gst["gstin"]), {}).get("status") == "Active",
    }


def apply_rules(checks, facts, rules):
    """Let approved rules answer learnable questions. Returns what happened, in words."""
    notes = []
    for check in checks:
        if check.passed or not check.learnable:
            continue
        for rule in rules:
            unmet = [CONDITIONS[c].label for c in rule.conditions if not facts[c]]
            if rule.conditions and not unmet:
                check.cleared_by = (f"Rule {rule.number} answered \"{check.name}\". "
                                    f"Learned from {rule.learned_from}: \"{rule.reason}\"")
                notes.append(("used", rule, f"Rule {rule.number} applies. {rule.in_words()}."))
                break
            notes.append(("skipped", rule, f"Rule {rule.number} doesn't apply. Not true here: {'; '.join(unmet)}."))
    return notes
