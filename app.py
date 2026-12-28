"""The screen. It runs each step in order, shows what happened, and asks a human when unsure."""
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import streamlit as st

from checks import (DOC_LABELS, HOLDER_TYPES, REVIEW_CHOICES, apply_review, check_documents, clean_id,
                    compare_documents, decide, vendor_message)
from reader import ReadError, draft_rule, read_document
from rules import CONDITIONS, Rule, apply_rules, facts_about

HERE = Path(__file__).parent
SAMPLES = {
    "Scenario 1: All good (Kaveri Office Furniture)": "1_all_good",
    "Scenario 2: Account in the shop's name (Sharma Traders)": "2_shop_name",
    "Scenario 2, after learning: Another shop's name (Nair Stationery)": "2y_after_learning",
    "Scenario 2, after learning: A company's trade name (Godavari Foods)": "2y_company_trade_name",
    "Scenario 3: Company with a personal account (ABC Interiors)": "3_personal_account",
    "Extra test: Same surname, different person (Sharma Hardware)": "2x_same_surname",
    "Extra test: Nearly identical shop name (Mehta Electricals)": "2x_similar_shop",
    "Extra test: Cancelled GST registration (Deccan Paper)": "x_cancelled_gst",
}
FORM_FIELDS = {"legal_name": "Legal name", "pan": "PAN", "gstin": "GSTIN",
               "account_number": "Bank account number", "ifsc": "IFSC"}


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
                      on_change=forget_run)
    left, right = st.columns(2)
    files = {}
    if source == "Use a sample vendor":
        folder = HERE / "samples" / SAMPLES[left.selectbox("Sample", list(SAMPLES), on_change=forget_run)]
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
    label = "5. Learned rules: question answered" if used else "5. Learned rules: none apply, so ask a human"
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

    notes = apply_rules(checked + compared, facts_about(docs, registry), st.session_state["rules"])
    for outcome, rule, _ in notes:
        if outcome == "used":
            rule.used_for.append(form["legal_name"])
    show_rules_used(notes)

    return {"id": str(started), "form": form, "reads": reads, "docs": docs, "checked": checked,
            "compared": compared, "notes": notes, "draft": None, "decision": decide(checked + compared), "review": None,
            "read_seconds": read_seconds, "seconds": time.time() - started}


def redraw_run(run):
    """Shows a finished run again without calling the AI again."""
    with st.status("1. Receive: submission received", state="complete"):
        st.write("Form and 3 documents received")
    with st.status(f"2. Read: 3 documents read in {run['read_seconds']:.1f}s", state="complete"):
        for kind, item in run["reads"].items():
            show_read(kind, item)
    for label, key in (("3. Check", "checked"), ("4. Compare", "compared")):
        with st.status(label) as box:
            show_checks(box, label, run[key])
    show_rules_used(run["notes"])


# ---------- step 7: ask a human ----------
def review_screen(run):
    st.subheader("Review needed")
    st.caption("In this demo, you play the reviewer.")
    docs = run["docs"]
    for c in run["checked"] + run["compared"]:
        if not c.passed:
            st.info(f"**Why the agent stopped:** {c.question}")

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
    reason = st.text_area("Reason for your decision (internal, the vendor won't see this)", key=f"reason{run['id']}")
    request = ""
    needs_request = choice == "Ask the vendor for something"
    if needs_request:
        request = st.text_input("What should we ask the vendor for? (the vendor will see this)", key=f"ask{run['id']}")
    if st.button("Submit decision", type="primary"):
        if not choice or not reason.strip() or (needs_request and not request.strip()):
            st.error("Choose a decision and fill in every box before submitting.")
        else:
            run["review"] = {"choice": choice, "reason": reason.strip(), "request": request.strip()}
            run["decision"] = apply_review(choice, reason.strip())
            open_checks = [c for c in run["checked"] + run["compared"] if not c.passed]
            if run["decision"].status == "APPROVED" and all(c.learnable for c in open_checks):
                with st.spinner("AI is looking for a reusable rule in your reason"):
                    try:
                        quotes, model = draft_rule(reason.strip(), ai_keys())
                        run["draft"] = {"quotes": quotes, "model": model, "problem": "", "status": "open"}
                    except ReadError as problem:
                        run["draft"] = {"quotes": {}, "model": "", "problem": str(problem), "status": "open"}
            st.rerun()


# ---------- step 8: learn ----------
def learning_screen(run):
    """AI proposes, the human corrects and approves. Nothing is learned before that."""
    draft = run["draft"]
    st.subheader("Teach the agent")
    if draft["status"] != "open":
        st.info(draft["status"])
        return
    if draft["problem"]:
        st.warning(f"The AI couldn't draft a rule. Tick the conditions yourself, or skip. ({draft['problem']})")
    elif not draft["quotes"]:
        st.warning("Your reason approves this vendor, but doesn't say when it's safe to do the same again. "
                   "Tick the conditions that matter, or skip.")
    else:
        st.write("From your reason, the AI proposes this rule. Correct it if needed. "
                 "**It isn't used until you approve it.**")

    st.write("Next time, accept a bank account in the vendor's trade name **only if all of these are true:**")
    chosen = []
    for name, condition in CONDITIONS.items():
        quote = draft["quotes"].get(name)
        if st.checkbox(condition.label, value=bool(quote), key=f"{name}{run['id']}"):
            chosen.append(name)
        st.caption(f"You wrote: \"{quote}\"" if quote else "Not in your reason")
    if chosen and "pan_is_person" not in chosen:
        st.warning("Without the first condition, this rule would also cover **companies**, which are "
                   "legally separate from their owners.")

    left, right = st.columns(2)
    if left.button("Approve rule", type="primary", disabled=not chosen):
        rules = st.session_state["rules"]
        number = st.session_state["next_rule"]
        st.session_state["next_rule"] += 1
        rules.append(Rule(number, chosen, run["form"]["legal_name"], run["review"]["reason"]))
        draft["status"] = f"Rule {number} is active. Run another vendor to see the agent use it."
        st.rerun()
    if right.button("Don't learn from this"):
        draft["status"] = "Nothing learned. The agent will ask again next time."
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
                st.caption(f"Learned from {rule.learned_from}: \"{rule.reason}\"")
                st.caption(f"Used for: {', '.join(rule.used_for) or 'no one yet'}")
                if st.button("Delete rule", key=f"delete{rule.number}"):
                    rules.remove(rule)
                    st.rerun()
        st.caption("Rules can only answer questions the agent would ask a human. They can't clear anything "
                   "the vendor must fix, or a rejected vendor.")
        if st.button("Reset demo"):
            for key in ("rules", "next_rule", "run"):
                st.session_state.pop(key, None)
            st.rerun()
        st.caption("Rules last for this browser session only.")


# ---------- steps 6 and 9: decision and reply ----------
def show_result(run):
    decision, review = run["decision"], run["review"]
    st.subheader("Decision")
    text = f"**{decision.status}** · {decision.next_step}\n\n" + "\n".join(f"- {r}" for r in decision.reasons)
    {"APPROVED": st.success, "PENDING": st.warning, "REJECTED": st.error}[decision.status](text)
    if decision.next_step == "Waiting for our reviewer":
        review_screen(run)
    if run["draft"]:
        learning_screen(run)

    st.subheader("Message to the vendor")
    st.caption("Draft only. This demo doesn't send emails.")
    message = vendor_message(run["form"]["legal_name"], decision, run["checked"] + run["compared"],
                             review["request"] if review else "")
    st.code(message, language=None, wrap_lines=True)
    used_rule = any(outcome == "used" for outcome, _, _ in run["notes"])
    decided_by = "a human reviewer" if review else "fixed rules and a rule you approved" if used_rule else "fixed rules"
    st.caption(f"Agent finished in {run['seconds']:.1f} seconds. AI read the documents; {decided_by} made the decision.")


# ---------- the page ----------
st.set_page_config(page_title="PS-2 · Vendor Onboarding Agent", page_icon="🗂️", layout="wide")
st.title("PS-2 · Vendor Onboarding Agent")
st.write("Do all these documents belong to the same business?")
st.caption("Fictional vendors and specimen documents only. GSTINs are checked against a mock registry, "
           "not the real GST portal.")

st.session_state.setdefault("rules", [])
st.session_state.setdefault("next_rule", 1)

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

rules_panel()  # drawn last, so it shows what just happened
