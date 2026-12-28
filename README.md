# PS-2 · Vendor Onboarding Agent

**Do all these documents belong to the same business?**

Before a company pays a new vendor, someone has to check that the business is real and that the bank account belongs to it. Different names don't always mean fraud, and matching names don't always mean it's safe. This agent reads a vendor's documents, decides **approved, pending or rejected** with reasons, asks a human when it's unsure, and learns from the answer.

**Live app: https://udish-zamp-ps2.streamlit.app**

Built by Udish as a candidate submission for the Zamp AI Solutions Analyst case study. This is not an official Zamp product.

## How it works

**AI reads. Rules decide. Humans handle the unclear cases.**

| Step | What happens | Who |
| --- | --- | --- |
| 1. Receive | Form, GST certificate, PAN and bank proof | Code |
| 2. Read | Extract the names and numbers, one document at a time | **AI** |
| 3. Check | Is everything there and valid? Is the GSTIN active? | Code |
| 4. Compare | Do the documents describe the same business? | Code |
| 5. Look back | Has the bank account changed since last time? | Code |
| 6. Learned rules | Has a human already answered this kind of question? | Code |
| 7. Decide | Approved, pending or rejected, with reasons | Code |
| 8. Ask and learn | Review the unclear case, then approve a rule for next time | **Human** |
| 9. Reply | Draft a message telling the vendor exactly what to fix | Code |

## Try it

Open the [live app](https://udish-zamp-ps2.streamlit.app), pick a sample vendor and click **Run agent**. Run them in this order, without refreshing the page:

| Sample | What it shows | Result |
| --- | --- | --- |
| Kaveri Office Furniture | Everything matches | Approved |
| Sharma Traders | Names differ, but the GST certificate links them | Asks you. Approve it, then approve the rule |
| Nair Stationery | Same pattern, different vendor | Approved by the rule you just taught it |
| Godavari Foods | Looks similar, but it's a company | Still asks you, because the rule doesn't stretch |
| ABC Interiors | A company giving a person's bank account | Pending, the vendor must fix it |
| Coral Printing (resubmission) | Perfect documents, but the bank account quietly changed | Stops for a human |

Then open the **Dashboard** for the history, the review queue and each case's audit trail. You can also upload your own documents.

## Decisions I made, and why

- **The AI never decides.** The same details always give the same decision, and every decision can be explained.
- **The AI reads each document separately.** If it saw all three together, it might "fix" a name to make them match.
- **It learns from the decision, not the comment.** Busy reviewers write "ok". So the agent proposes the strictest rule that fits the case, and a human approves it before it's used.
- **Learned rules have limits.** They can only answer a question the agent would have asked a human. They can't clear something the vendor must fix, a rejected vendor, or a changed bank account.
- **A changed bank account always goes to a human,** who must confirm it by calling a number already on file.
- **Pending says who acts next.** If the vendor can fix it, ask the vendor. If it needs judgment, ask a human.
- **If the AI fails, nothing is decided.** Reading falls back across two AI companies. If they all fail, the run stops with a clear error.

## Assumptions and limits

- All vendors are fictional and all documents are marked SPECIMEN.
- GSTINs are checked against a **mock registry**, not the real GST portal.
- Every vendor is assumed to have a GST registration.
- A sole proprietor may use an account in their own name or their shop's name, if the GST certificate links the two.
- Vendor messages are drafted, not sent.
- History and learned rules last for one browser session.
- Scanned documents depend on Gemini being available, because the backup model reads text only.

**What I'd build next:** real GST and PAN lookups, a small test deposit to confirm the account holder, a database for history and rules, and a check for one bank account shared by several vendors.

## The code

| File | Job |
| --- | --- |
| `app.py` | The screens |
| `reader.py` | The only file that uses AI |
| `checks.py` | Check, compare, decide and reply |
| `memory.py` | Spots a changed bank account using SHA-256 fingerprints |
| `rules.py` | Learned rules |
| `history.py` | Dashboard numbers and audit trail |
| `make_samples.py` | Creates the specimen documents |

To run it yourself, add `GEMINI_API_KEY` or `GROQ_API_KEY` (or both) to `.streamlit/secrets.toml`, then:

```
pip install -r requirements.txt
streamlit run app.py
```
