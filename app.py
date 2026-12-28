"""The screen. It runs each step in order, shows what happened, and asks a human when unsure."""
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from datetime import datetime, timedelta, timezone
from pathlib import Path

import streamlit as st

from checks import (DOC_LABELS, HOLDER_TYPES, REVIEW_CHOICES, apply_review, check_documents, clean_id,
                    compare_documents, decide, open_questions, vendor_message)
from history import add_event, failed_run, is_replaced, summary, to_csv, why
from memory import complete, look_back, remember
from reader import ReadError, one_time_words, read_document
from rules import CONDITIONS, VENDOR_TYPES, Rule, apply_rules, facts_about, propose_conditions

HERE = Path(__file__).parent
SAMPLES = {
    "Scenario 1: All good (Kaveri Office Furniture)": "1_all_good",
    "Scenario 2: Account in the shop's name (Sharma Traders)": "2_shop_name",
    "Scenario 2, after learning: Another shop's name (Nair Stationery)": "2y_after_learning",
    "Scenario 2, after learning: A company's trade name (Godavari Foods)": "2y_company_trade_name",
    "Scenario 3: Company with a personal account (ABC Interiors)": "3_personal_account",
    "Scenario 4, first submission: Unclear certificate (Coral Printing)": "4a_first_submission",
    "Scenario 4, resubmission: Bank account quietly changed (Coral Printing)": "4b_quiet_change",
    "Extra test: Same surname, different person (Sharma Hardware)": "2x_same_surname",
    "Extra test: Nearly identical shop name (Mehta Electricals)": "2x_similar_shop",
    "Extra test: Cancelled GST registration (Deccan Paper)": "x_cancelled_gst",
}
FORM_FIELDS = {"legal_name": "Legal name", "pan": "PAN", "gstin": "GSTIN",
               "account_number": "Bank account number", "ifsc": "IFSC"}


INDIA = timezone(timedelta(hours=5, minutes=30))


def clock():
    return datetime.now(INDIA).strftime("%d %b, %H:%M:%S")


def ai_keys():
    try:
        return {"gemini": st.secrets.get("GEMINI_API_KEY"), "groq": st.secrets.get("GROQ_API_KEY")}
    except Exception:  # no secrets file at all
        return {}


# ---------- step 1: receive ----------
def forget_run():
    """A new submission must never show the previous vendor's result."""
    st.session_state.pop("run", None)


def receive():
    source = st.radio("Vendor submission", ["Use a sample vendor", "Upload my own"], horizontal=True,
                      on_change=forget_run, key="source")
    left, right = st.columns(2)
    files = {}
    if source == "Use a sample vendor":
        folder = HERE / "samples" / SAMPLES[left.selectbox("Sample", list(SAMPLES), on_change=forget_run, key="sample")]
        form = json.loads((folder / "form.json").read_text())
        files = {kind: (folder / f"{kind}.pdf").read_bytes() for kind in DOC_LABELS}
        left.table({"Form field": list(FORM_FIELDS.values()), "Vendor wrote": [form[k] for k in FORM_FIELDS]})
        right.write("Documents attached")
        for kind, label in DOC_LABELS.items():
            right.download_button(f"Open {label}", files[kind], f"{kind}.pdf", "application/pdf")
    else:
        form = {key: left.text_input(label, on_change=forget_run) for key, label in FORM_FIELDS.items()}
        for kind, label in DOC_LABELS.items():
            upload = right.file_uploader(f"{label} (PDF)", type="pdf", key=kind, on_change=forget_run)
            if upload:
                files[kind] = upload.getvalue()
    return form, files


# ---------- drawing, used both live and when the page refreshes ----------
def show_read(kind, item):
    st.write(f"**{DOC_LABELS[kind]}** ({item['seconds']:.1f}s, {item['model']})")
    st.json(item["fields"])


def show_checks(box, label, checks):
    for c in checks:
        icon = "✅" if c.passed else "⚠️"
        st.write(f"{icon} **{c.name}**")
        st.caption(c.detail.replace("$", r"\$"))
    passed = sum(c.passed for c in checks)
    box.update(label=f"{label}: {passed} of {len(checks)} passed", state="complete", expanded=passed < len(checks))


def show_rules_used(notes):
    """Only drawn when the agent had a question that a learned rule might answer."""
    if not notes:
        return
    used = any(outcome == "used" for outcome, _, _ in notes)
    label = "6. Learned rules: question answered" if used else "6. Learned rules: none apply, so ask a human"
    with st.status(label, state="complete", expanded=True):
        for outcome, _, words in notes:
            st.write(f"{'🧠' if outcome == 'used' else '➖'} {words}")


# ---------- steps 2 to 6: run the agent ----------
def run_agent(form, files):
    """Runs live. Returns everything that happened, or None if the AI could not read a document."""
    started = time.time()
    with st.status("1. Receive: submission received", state="complete"):
        st.write(f"Form and {len(files)} documents received")

    reads = {}
    with st.status("2. Read: AI is reading 3 documents", expanded=True) as box:
        keys = ai_keys()
        if not any(keys.values()):
            box.update(label="2. Read: failed", state="error")
            st.error("No AI key found in the app's secrets. No decision was made.")
            log_failure(form, "No AI key found")
            return None
        # Read all three at the same time. Each call still sees only its own document.
        with ThreadPoolExecutor(max_workers=len(DOC_LABELS)) as pool:
            jobs = {pool.submit(read_document, kind, files[kind], keys): kind for kind in DOC_LABELS}
            for job in as_completed(jobs):
                kind = jobs[job]
                try:
                    fields, model = job.result()
                except ReadError as problem:
                    box.update(label="2. Read: failed", state="error")
                    st.error(f"The AI could not read the {DOC_LABELS[kind]}, so no decision was made. "
                             f"Please run it again in a minute. ({problem})")
                    log_failure(form, f"The AI could not read the {DOC_LABELS[kind]}")
                    return None
                reads[kind] = {"fields": fields.model_dump(), "model": model, "seconds": time.time() - started}
                show_read(kind, reads[kind])
        read_seconds = time.time() - started
        box.update(label=f"2. Read: 3 documents read in {read_seconds:.1f}s", state="complete", expanded=False)

    docs = {kind: item["fields"] for kind, item in reads.items()}
    registry = json.loads((HERE / "mock_registry.json").read_text())
    with st.status("3. Check", expanded=True) as box:
        checked = check_documents(form, docs, registry)
        show_checks(box, "3. Check", checked)
    with st.status("4. Compare", expanded=True) as box:
        compared = compare_documents(form, docs)
        show_checks(box, "4. Compare", compared)

    vendor_id = clean_id(form["gstin"])
    earlier = st.session_state["submissions"].get(vendor_id)
    with st.status("5. Look back", expanded=True) as box:
        looked_back = [look_back(docs["bank_proof"], earlier)]
        show_checks(box, "5. Look back", looked_back)
    checks = checked + compared + looked_back

    facts = facts_about(docs, registry)
    notes = apply_rules(checks, facts, st.session_state["rules"])
    for outcome, rule, _ in notes:
        if outcome == "used":
            rule.used_for.append(form["legal_name"])
    show_rules_used(notes)

    run = {"id": str(started), "form": form, "reads": reads, "docs": docs, "checked": checked,
            "compared": compared, "looked_back": looked_back, "checks": checks, "vendor_id": vendor_id,
            "earlier": earlier, "facts": facts, "notes": notes, "lesson": None, "decision": decide(checks), "review": None,
            "read_seconds": read_seconds, "seconds": time.time() - started}
    remember_submission(run)
    run["log"] = []
    add_event(run, clock(), "Agent", f"{run['decision'].status}: {run['decision'].next_step}. {why(run)}")
    st.session_state["history"].append(run)
    return run


def log_failure(form, problem):
    """A run that didn't finish is history too."""
    st.session_state["history"].append(failed_run(form, clean_id(form["gstin"]), problem, clock()))


def remember_submission(run):
    """Keep the bank details for next time, but never replace them while a change is unresolved.
    Otherwise a fraudster could just submit twice."""
    unresolved = any(c.owner == "stop" for c in open_questions(run["checks"]))
    if unresolved or not complete(run["docs"]["bank_proof"]):
        return
    asked_for = " ".join(c.fix for c in run["checks"] if not c.passed and c.fix)
    st.session_state["submissions"][run["vendor_id"]] = remember(
        run["docs"]["bank_proof"], "the last submission", asked_for)


def redraw_run(run):
    """Shows a finished run again without calling the AI again."""
    with st.status("1. Receive: submission received", state="complete"):
        st.write("Form and 3 documents received")
    with st.status(f"2. Read: 3 documents read in {run['read_seconds']:.1f}s", state="complete"):
        for kind, item in run["reads"].items():
            show_read(kind, item)
    for label, key in (("3. Check", "checked"), ("4. Compare", "compared"), ("5. Look back", "looked_back")):
        with st.status(label) as box:
            show_checks(box, label, run[key])
    show_rules_used(run["notes"])


# ---------- step 7: ask a human ----------
def review_screen(run):
    st.subheader("Review needed")
    st.caption("In this demo, you play the reviewer.")
    docs = run["docs"]
    questions = open_questions(run["checks"])
    bank_changed = any(c.owner == "stop" for c in questions)
    for c in questions:
        st.info(f"**Why the agent stopped:** {c.question}")
    if bank_changed:
        bank, before = docs["bank_proof"], run["earlier"]["shown"]
        st.table({"Bank detail": ["Account number", "IFSC", "Account holder"],
                  "Before": [before["account_number"], before["ifsc"], before["account_holder"]],
                  "Now": ["ends in " + clean_id(bank["account_number"])[-4:], bank["ifsc"], bank["account_holder"]]})

    letter = clean_id(docs["pan"]["pan"])[3:4]
    st.table({
        "Where": ["PAN", "GST certificate: legal name", "GST certificate: trade name", "Bank account", "PAN holder type"],
        "What it says": [docs["pan"]["name"], docs["gst_certificate"]["legal_name"],
                         docs["gst_certificate"]["trade_name"] or "none", docs["bank_proof"]["account_holder"],
                         f"{letter}: {HOLDER_TYPES.get(letter, 'unknown')}"],
    })
    # The run id in each key gives every vendor a fresh, empty review.
    choice = st.selectbox("Your decision", list(REVIEW_CHOICES), index=None, placeholder="Choose a decision",
                          key=f"choice{run['id']}")
    reason = st.text_area("Note for the record (internal, the vendor won't see this)", key=f"reason{run['id']}")
    request = ""
    needs_request = choice == "Ask the vendor for something"
    if needs_request:
        request = st.text_input("What should we ask the vendor for? (the vendor will see this)", key=f"ask{run['id']}")
    called = True
    if bank_changed and choice == "Approve this vendor":
        called = st.checkbox("I called a number already on file and the vendor confirmed the new account",
                             key=f"called{run['id']}")
    if st.button("Submit decision", type="primary"):
        if not called:
            st.error("A changed bank account can only be approved after a call to a number already on file.")
        elif not choice or not reason.strip() or (needs_request and not request.strip()):
            st.error("Choose a decision and fill in every box before submitting.")
        else:
            run["review"] = {"choice": choice, "reason": reason.strip(), "request": request.strip()}
            run["decision"] = apply_review(choice, reason.strip(), run["checks"])
            called_note = " after calling a number on file" if bank_changed and choice == "Approve this vendor" else ""
            add_event(run, clock(), "Reviewer", f"{choice}{called_note}. Note: {reason.strip()}")
            on_file = st.session_state["submissions"].get(run["vendor_id"])
            if on_file and request:
                on_file["asked_for"] = request.strip()
            if choice == "Approve this vendor":
                remember_submission(run)  # a confirmed new account becomes the one on file
            if bank_changed:
                run["lesson"] = {"status": "Nothing learned. A changed bank account goes to a human every time."}
            elif run["decision"].status == "APPROVED" and all(c.learnable for c in questions):
                lesson = {"status": "open", "one_time": None, "note_checked": True}
                with st.spinner("Preparing what the agent can learn"):
                    try:
                        lesson["one_time"] = one_time_words(reason.strip(), ai_keys())
                    except ReadError:
                        lesson["note_checked"] = False
                run["lesson"] = lesson
            st.rerun()


# ---------- step 8: learn ----------
def learning_screen(run):
    """The decision teaches the agent. The human can loosen the rule, and must approve it."""
    lesson = run["lesson"]
    st.subheader("Teach the agent")
    if lesson["status"] != "open":
        st.info(lesson["status"])
        return
    if lesson["one_time"]:
        st.warning(f"You wrote \"{lesson['one_time']}\". That sounds like a one-time exception, "
                   "so you may not want to turn it into a rule.")
    if not lesson["note_checked"]:
        st.caption("The AI couldn't check your note for one-time exceptions. The rule below doesn't depend on it.")

    st.write("You approved this vendor, so the agent proposes a rule from the facts of this case. "
             "**It isn't used until you approve it.**")
    st.write("Next time, accept a bank account in the vendor's trade name **only if all of these are true:**")
    chosen = [name for name in propose_conditions(run["facts"])
              if st.checkbox(CONDITIONS[name], value=True, key=f"{name}{run['id']}")]
    st.caption("All of these were true for this vendor. Untick one only if it doesn't matter.")
    if chosen and not VENDOR_TYPES & set(chosen):
        st.warning("Without the vendor type, this rule would cover **people and companies alike**. "
                   "A company is legally separate from its owners.")

    left, right = st.columns(2)
    if left.button("Approve rule", type="primary", disabled=not chosen):
        rules = st.session_state["rules"]
        number = st.session_state["next_rule"]
        st.session_state["next_rule"] += 1
        rules.append(Rule(number, chosen, run["form"]["legal_name"], run["review"]["reason"]))
        add_event(run, clock(), "Reviewer", f"Approved Rule {number}")
        lesson["status"] = f"Rule {number} is active. Run another vendor to see the agent use it."
        st.rerun()
    if right.button("Don't learn from this"):
        lesson["status"] = "Nothing learned. The agent will ask again next time."
        st.rerun()


def rules_panel():
    with st.sidebar:
        st.header("What the agent has learned")
        rules = st.session_state["rules"]
        if not rules:
            st.write("Nothing yet. It asks a human when names don't match but might be fine.")
        for rule in list(rules):
            with st.container(border=True):
                st.write(f"**Rule {rule.number}**")
                st.write(rule.in_words() + ".")
                st.caption(f"Learned from the decision on {rule.learned_from}. Note: \"{rule.reason}\"")
                st.caption(f"Used for: {', '.join(rule.used_for) or 'no one yet'}")
                if st.button("Delete rule", key=f"delete{rule.number}"):
                    rules.remove(rule)
                    st.rerun()
        st.caption("Rules can only answer questions the agent would ask a human. They can't clear anything "
                   "the vendor must fix, a rejected vendor, or a changed bank account.")
        if st.button("Reset demo"):
            for key in ("rules", "next_rule", "run", "submissions", "history", "opened"):
                st.session_state.pop(key, None)
            st.rerun()
        st.caption("Rules and history last for this browser session only.")


# ---------- steps 6 and 9: decision and reply ----------
def show_result(run):
    decision, review = run["decision"], run["review"]
    st.subheader("Decision")
    text = f"**{decision.status}** · {decision.next_step}\n\n" + "\n".join(f"- {r}" for r in decision.reasons)
    {"APPROVED": st.success, "PENDING": st.warning, "REJECTED": st.error}[decision.status](text)
    if is_replaced(run, st.session_state["history"]):
        st.info("This vendor has sent a newer submission, so this one is closed. Open the newer one to act on it.")
        return
    if decision.next_step == "Waiting for our reviewer":
        review_screen(run)
    if run["lesson"]:
        learning_screen(run)

    st.subheader("Message to the vendor")
    st.caption("Draft only. This demo doesn't send emails.")
    message = vendor_message(run["form"]["legal_name"], decision, run["checks"],
                             review["request"] if review else "")
    st.code(message, language=None, wrap_lines=True)
    used_rule = any(outcome == "used" for outcome, _, _ in run["notes"])
    decided_by = "a human reviewer" if review else "fixed rules and a rule you approved" if used_rule else "fixed rules"
    st.caption(f"Agent finished in {run['seconds']:.1f} seconds. AI read the documents; {decided_by} made the decision.")


# ---------- the dashboard ----------
ICONS = {"APPROVED": "🟢", "PENDING": "🟡", "REJECTED": "🔴", "NOT DECIDED": "⚪"}


def open_run(run_id):
    st.session_state["opened"] = run_id


def dashboard():
    history = st.session_state["history"]
    opened = next((r for r in history if r["id"] == st.session_state.get("opened")), None)
    if opened:
        show_opened(opened)
        return
    if not history:
        st.info("No runs yet. Go to **Run agent**, pick a sample vendor and run it. Every run is recorded here.")
        return

    numbers = summary(history)
    st.subheader("Vendors")
    st.caption("Each vendor counts once, by their latest submission.")
    for column, (label, value) in zip(st.columns(4), numbers["vendors"].items()):
        column.metric(label, value, border=True)
    st.subheader("How the agent is doing")
    for column, (label, value) in zip(st.columns(4), numbers["agent"].items()):
        column.metric(label, value, border=True)

    st.subheader("All runs")
    show = st.selectbox("Show", ["Everything", "Waiting for our reviewer", "Waiting for the vendor",
                                 "APPROVED", "REJECTED", "NOT DECIDED"])
    widths = [1.3, 2, 2, 3.6, 0.9]
    for column, title in zip(st.columns(widths), ["Time", "Vendor", "Status", "Why", ""]):
        column.caption(title)
    shown = 0
    for run in reversed(history):
        replaced = is_replaced(run, history)
        next_step = "Replaced by a newer submission" if replaced else run["decision"].next_step
        if show not in ("Everything", next_step) and (replaced or show != run["decision"].status):
            continue
        shown += 1
        with st.container(border=True):
            when, vendor, status, reason, button = st.columns(widths, vertical_alignment="center")
            when.write(run["log"][0]["time"])
            vendor.write(f"**{run['form']['legal_name'] or 'No name given'}**")
            status.write(f"{ICONS[run['decision'].status]} **{run['decision'].status}**")
            status.caption(next_step)
            reason.write(why(run))
            button.button("Open", key=f"open{run['id']}", on_click=open_run, args=(run["id"],))
    if not shown:
        st.write("No runs match this filter.")
    st.download_button("Download history (CSV)", to_csv(history), "vendor_onboarding_history.csv", "text/csv")


def show_opened(run):
    st.button("← Back to all runs", on_click=open_run, args=(None,))
    st.header(run["form"]["legal_name"] or "No name given")
    st.subheader("Audit trail")
    st.table({"Time": [e["time"] for e in run["log"]], "Who": [e["who"] for e in run["log"]],
              "What happened": [e["what"] for e in run["log"]]})
    if run["decision"].status == "NOT DECIDED":
        st.error("This run stopped before a decision, so nothing was approved. Run the vendor again.")
        return
    st.subheader("What the agent did")
    redraw_run(run)
    show_result(run)


# ---------- the page ----------
def run_page():
    form, files = receive()
    ready = len(files) == len(DOC_LABELS)
    if not ready:
        st.info("Attach all three documents to run the agent.")
    if st.button("Run agent", type="primary", disabled=not ready):
        forget_run()
        st.subheader("Live run")
        run = run_agent(form, files)
        if run:
            st.session_state["run"] = run
            show_result(run)
    elif "run" in st.session_state:
        st.subheader("Live run")
        redraw_run(st.session_state["run"])
        show_result(st.session_state["run"])


st.set_page_config(page_title="PS-2 · Vendor Onboarding Agent", page_icon="🗂️", layout="wide")
st.title("PS-2 · Vendor Onboarding Agent")
st.write("Do all these documents belong to the same business?")
st.caption("Fictional vendors and specimen documents only. GSTINs are checked against a mock registry, "
           "not the real GST portal.")

st.session_state.setdefault("rules", [])
st.session_state.setdefault("next_rule", 1)
st.session_state.setdefault("history", [])
st.session_state.setdefault("submissions", json.loads((HERE / "earlier_submissions.json").read_text()))
for key in ("source", "sample"):  # keep the chosen vendor while the dashboard is open
    if key in st.session_state:
        st.session_state[key] = st.session_state[key]

page = st.radio("Page", ["Run agent", "Dashboard"], horizontal=True, label_visibility="collapsed", key="page",
                on_change=open_run, args=(None,))
st.divider()
if page == "Dashboard":
    dashboard()
else:
    run_page()

rules_panel()  # drawn last, so it shows what just happened
