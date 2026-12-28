"""The record of every run: what the agent decided, what a human changed, and when. No AI in this file."""
import csv
import io
import uuid

from checks import PROBLEMS, Decision


def add_event(run, when, who, what):
    run["log"].append({"time": when, "who": who, "what": what})


def failed_run(form, vendor_id, problem, when):
    run = {"id": uuid.uuid4().hex, "form": dict(form), "vendor_id": vendor_id, "log": [], "notes": [],
           "review": None, "decision": Decision("NOT DECIDED", "Run it again", [problem])}
    add_event(run, when, "Agent", f"Stopped without a decision. {problem}")
    return run


def finished(history):
    return [r for r in history if r["decision"].status != "NOT DECIDED"]


def is_replaced(run, history):
    """True if the same vendor has a newer finished submission. Only the newest one can be acted on."""
    same_vendor = [r for r in finished(history) if r["vendor_id"] == run["vendor_id"]]
    return any(r is run for r in same_vendor) and same_vendor[-1] is not run


def used_rule(run):
    return any(outcome == "used" for outcome, _, _ in run["notes"])


def needed_human(run):
    return bool(run["review"]) or run["decision"].next_step == "Waiting for our reviewer"


def summary(history):
    done = finished(history)
    latest = [r for r in done if not is_replaced(r, history)]
    count = lambda text: sum(text in (r["decision"].status, r["decision"].next_step) for r in latest)
    seconds = [r["seconds"] for r in done]
    return {
        "vendors": {"Approved": count("APPROVED"), "Waiting for our reviewer": count("Waiting for our reviewer"),
                    "Waiting for the vendor": count("Waiting for the vendor"), "Rejected": count("REJECTED")},
        "agent": {"Runs finished": f"{len(done)} of {len(history)}",
                  "Handled without a human": f"{sum(not needed_human(r) for r in done)} of {len(done)}",
                  "Used a learned rule": sum(used_rule(r) for r in done),
                  "Average time": f"{sum(seconds) / len(seconds):.1f}s" if seconds else "none"},
    }


def why(run):
    """One line for the dashboard."""
    checks = run.get("checks", [])
    if run["review"]:
        return f"Reviewer's note: {run['review']['reason']}"
    if used_rule(run) and run["decision"].status == "APPROVED":
        return next(words.split(".")[0] for outcome, _, words in run["notes"] if outcome == "used") + "."
    failed = [c for c in checks if not c.passed and not c.cleared_by]
    main = [c for c in failed if c.fix or c.question] or failed
    if main:
        return ". ".join(PROBLEMS[c.name] for c in main) + "."
    return run["decision"].reasons[0]


def to_csv(history):
    """One row per event, so the file is a full audit trail."""
    safe = lambda text: "'" + text if text[:1] in ("=", "+", "-", "@") else text  # stops spreadsheet formulas
    out = io.StringIO()
    writer = csv.writer(out)
    writer.writerow(["Vendor", "GSTIN", "Time", "Who", "What happened", "Current status", "Next step", "Why"])
    for run in history:
        step = "Replaced by a newer submission" if is_replaced(run, history) else run["decision"].next_step
        for e in run["log"]:
            row = [run["form"]["legal_name"], run["vendor_id"], e["time"], e["who"], e["what"],
                   run["decision"].status, step, why(run)]
            writer.writerow([safe(str(v)) for v in row])
    return out.getvalue()
