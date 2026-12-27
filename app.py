"""The screen. It runs each step in order and shows what happened."""
import json
import time
from concurrent.futures import ThreadPoolExecutor, as_completed
from pathlib import Path

import streamlit as st

from checks import DOC_LABELS, check_documents, compare_documents, decide, vendor_message
from reader import ReadError, read_document

HERE = Path(__file__).parent
SAMPLES = {
    "Scenario 1: All good (Kaveri Office Furniture)": HERE / "samples" / "1_all_good",
    "Scenario 3: Company with a personal account (ABC Interiors)": HERE / "samples" / "3_personal_account",
    "Extra test: Cancelled GST registration (Deccan Paper)": HERE / "samples" / "x_cancelled_gst",
}
FORM_FIELDS = {"legal_name": "Legal name", "pan": "PAN", "gstin": "GSTIN",
               "account_number": "Bank account number", "ifsc": "IFSC"}

st.set_page_config(page_title="PS-2 · Vendor Onboarding Agent", page_icon="🗂️", layout="wide")
st.title("PS-2 · Vendor Onboarding Agent")
st.write("Do all these documents belong to the same business?")
st.caption("Fictional vendors and specimen documents only. GSTINs are checked against a mock registry, "
           "not the real GST portal.")

# ---------- step 1: receive ----------
source = st.radio("Vendor submission", ["Use a sample vendor", "Upload my own"], horizontal=True)
left, right = st.columns(2)
files = {}
if source == "Use a sample vendor":
    folder = SAMPLES[left.selectbox("Sample", list(SAMPLES))]
    form = json.loads((folder / "form.json").read_text())
    files = {kind: (folder / f"{kind}.pdf").read_bytes() for kind in DOC_LABELS}
    left.table({"Form field": list(FORM_FIELDS.values()), "Vendor wrote": [form[k] for k in FORM_FIELDS]})
    right.write("Documents attached")
    for kind, label in DOC_LABELS.items():
        right.download_button(f"Open {label}", files[kind], f"{kind}.pdf", "application/pdf")
else:
    form = {key: left.text_input(label) for key, label in FORM_FIELDS.items()}
    for kind, label in DOC_LABELS.items():
        upload = right.file_uploader(f"{label} (PDF)", type="pdf", key=kind)
        if upload:
            files[kind] = upload.getvalue()

ready = len(files) == len(DOC_LABELS)
if not ready:
    st.info("Attach all three documents to run the agent.")
if not st.button("Run agent", type="primary", disabled=not ready):
    st.stop()


def show(checks):
    for c in checks:
        st.write(f"{'✅' if c.passed else '⚠️'} **{c.name}**")
        st.caption(c.detail.replace("$", r"\$"))


started = time.time()
st.subheader("Live run")
with st.status("1. Receive", expanded=False) as box:
    st.write(f"Form and {len(files)} documents received")
    box.update(label="1. Receive: submission received", state="complete")

# ---------- step 2: read ----------
docs = {}
with st.status("2. Read: AI is reading 3 documents", expanded=True) as box:
    try:
        keys = {"gemini": st.secrets.get("GEMINI_API_KEY"), "groq": st.secrets.get("GROQ_API_KEY")}
    except Exception:  # no secrets file at all
        keys = {}
    if not any(keys.values()):
        box.update(label="2. Read: failed", state="error")
        st.error("No AI key found in the app's secrets. No decision was made.")
        st.stop()
    # Read all three at the same time. Each call still sees only its own document.
    read_started = time.time()
    with ThreadPoolExecutor(max_workers=len(DOC_LABELS)) as pool:
        jobs = {pool.submit(read_document, kind, files[kind], keys): kind for kind in DOC_LABELS}
        for job in as_completed(jobs):
            kind = jobs[job]
            try:
                result, model = job.result()
            except ReadError as problem:
                box.update(label="2. Read: failed", state="error")
                st.error(f"The AI could not read the {DOC_LABELS[kind]}, "
                         f"so no decision was made. Please run it again in a minute. ({problem})")
                st.stop()
            docs[kind] = result.model_dump()
            st.write(f"**{DOC_LABELS[kind]}** ({time.time() - read_started:.1f}s, {model})")
            st.json(docs[kind])
    box.update(label=f"2. Read: 3 documents read in {time.time() - read_started:.1f}s", state="complete", expanded=False)

# ---------- step 3: check ----------
registry = json.loads((HERE / "mock_registry.json").read_text())
with st.status("3. Check", expanded=True) as box:
    first = check_documents(form, docs, registry)
    show(first)
    box.update(label=f"3. Check: {sum(c.passed for c in first)} of {len(first)} passed", state="complete",
               expanded=not all(c.passed for c in first))

# ---------- step 4: compare ----------
with st.status("4. Compare", expanded=True) as box:
    second = compare_documents(form, docs)
    show(second)
    box.update(label=f"4. Compare: {sum(c.passed for c in second)} of {len(second)} passed", state="complete",
               expanded=not all(c.passed for c in second))

# ---------- step 6: decide ----------
decision = decide(first + second)
st.subheader("Decision")
text = f"**{decision.status}** · {decision.next_step}\n\n" + "\n".join(f"- {r}" for r in decision.reasons)
{"APPROVED": st.success, "PENDING": st.warning, "REJECTED": st.error}[decision.status](text)

# ---------- step 9: reply ----------
st.subheader("Message to the vendor")
st.caption("Draft only. This demo doesn't send emails.")
st.code(vendor_message(form["legal_name"], decision, first + second), language=None, wrap_lines=True)
st.caption(f"Finished in {time.time() - started:.1f} seconds. AI read the documents; fixed rules made the decision.")
