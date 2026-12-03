# Invoice Desk (PS-1): invoice PDF in, reasoned decision out

A small system for a fictional company (Acme Foods). It reads a supplier invoice PDF, checks it against the purchase order, goods receipts, vendor records and tax rules, and decides: **approve, hold, review, reject or risk flag**. Every step is shown on screen while it runs, every run is stored with its intermediate results, and every exception goes to the team that owns it, with a deadline and a drafted message.

**The one design rule:** the AI model only *reads* the document. Plain code *decides*. A document cannot talk its way to approval.

---

## 1. Run it in VS Code (about 5 minutes)

You need **Python 3.10 or newer** (check with `python --version`; on macOS/Linux it may be `python3`).

1. Unzip the folder and open it in VS Code: **File → Open Folder → ps1-invoice-desk**.
2. Open the terminal: **Terminal → New Terminal**.
3. Create a virtual environment and install the packages.

   **Windows (PowerShell):**
   ```powershell
   python -m venv .venv
   .venv\Scripts\Activate.ps1
   pip install -r requirements.txt
   ```
   If PowerShell blocks the activate script, run `Set-ExecutionPolicy -Scope Process Bypass` once and try again. In Command Prompt use `.venv\Scripts\activate.bat`.

   **macOS / Linux:**
   ```bash
   python3 -m venv .venv
   source .venv/bin/activate
   pip install -r requirements.txt
   ```
4. In VS Code press **Ctrl+Shift+P** (Cmd+Shift+P on Mac) → **Python: Select Interpreter** → pick the one inside `.venv`.
5. Start the app:
   ```bash
   streamlit run app.py
   ```
   A browser tab opens at http://localhost:8501.

It works **right away with no key and no internet**: the built-in offline reader understands the 15 sample invoices. To read *any* invoice and the scanned one, add a Groq key (section 3).

**First thing to do in the app:** open **Reference Data → Reset and process all 15**. It should say `15/15 samples gave the expected decision`. That also fills the dashboard with a realistic history.

### Run the tests
```bash
pip install -r requirements-dev.txt
python -m pytest -q          # 33 tests, about 20 seconds, no network needed
python scripts/run_evals.py  # prints PASS/FAIL for each of the 15 sample invoices
```

---

## 2. What is in the app

| Page | What it shows |
|---|---|
| **Process an invoice** | Pick a sample or upload a PDF, press *Process*. The 13 stages appear live, each with its intermediate result (fields read, vendor match, PO version used, unit conversion, quantities, price check, tax recomputation). Ends with the decision, the owner of each exception, the deadline and the drafted message. |
| **Dashboard** | Past runs with decision and reason, touchless rate, decisions chart, exceptions by cause, time to resolve per owner. Pick any run to see **every stage and its intermediate results again**, the PDF and the extracted JSON. |
| **Exceptions** | The work queue by owner with deadlines and escalation, an outbox of drafted messages, and a *simulate the real world* panel: record a goods receipt, set an inspection result, move the demo clock forward, **re-run holds**. |
| **Tolerance Lab** | Price tolerance profiles (tight / standard / loose / custom), a simulator on your own runs and on a synthetic quarter with known ground truth, a cost-based recommendation, and a change log with an approver name. |
| **Reference Data** | The vendors, POs, receipts and item map the checks run against, plus the 15-sample self-test and reset buttons. |

### What the system checks, in order

1. **Receive** the file (hash, pages, text layer or scan).
2. **Read** it into fields (Groq model, or the offline parser). Output is validated; missing values stay missing, never guessed.
3. **Safety screen:** exact same file seen before; text aimed at an AI reader ("ignore previous instructions...").
4. **Vendor:** found by GSTIN (fuzzy name only as a lookalike warning), approved?, bank account same as the vendor master?
5. **Duplicates:** same vendor and invoice number, or a re-bill of the same PO within 0.5% and 30 days.
6. **Document:** GST invoice rules (hard-stop fields vs review fields), GSTIN checksum, composition vendor charging tax, arithmetic.
7. **PO:** which PO *version* was in force on the invoice date, and the match type from the PO category.
8. **Lines:** supplier code to our item, **units of measure converted** (1 carton = 100 pieces).
9. **Quantity:** ordered, received, already invoiced; 3-way for goods, 2-way for services, 4-way adds inspection.
10. **Price** against the PO using banded tolerance.
11. **Freight** against PO terms; **tax recomputed** (rate, amount, CGST+SGST vs IGST from the two state codes).
12. **Approval limit:** big invoices always need a person.
13. **Decision:** the most serious finding wins: risk flag > reject > review > hold > approve.

### The five outcomes

| Outcome | Meaning |
|---|---|
| 🟢 **Approve** | All checks passed, below the high-value limit. Safe automatic action. |
| 🟡 **Hold** | Waiting for a document (goods receipt, inspection). **Resumes by itself** when it arrives (*re-run holds*). |
| 🟠 **Review** | A person must decide (price, tax, missing PO, ...). |
| 🔴 **Reject** | Not a valid invoice (missing required fields, exact duplicate). Goes back to the vendor. |
| 🚩 **Risk flag** | Looks like fraud *or* needs a security look (changed bank account, unknown vendor, hidden AI instructions). Never paid until cleared. The word "fraud" is avoided on purpose: the system flags risk, a person judges. |

---

## 3. Using Groq (optional but recommended for the demo)

Without a key the offline reader handles only the sample layouts. With a key the model reads any invoice, including the scanned one.

1. Get a free key at https://console.groq.com.
2. Copy `.env.example` to `.env` and paste the key after `GROQ_API_KEY=`. (`.env` is git-ignored. **Never paste a key into a chat or commit it.**)
3. Check it: `python scripts/check_groq.py` lists the models your key can use and does one tiny test call. **Model names change often**: if the default is not in your list, put a name from the list into `GROQ_TEXT_MODEL` / `GROQ_VISION_MODEL` in `.env`. The default is `qwen/qwen3.8-27b`, which reads both text and images (up to 3 page images per request) and supports JSON mode. The code switches off its long "thinking" mode so the JSON is not cut off.
4. Warm the cache once: `python scripts/warm_cache.py`. It reads all 15 samples and stores the results in `cache/groq/`. After this the demo does not depend on Groq's speed or rate limits.

Reliability measures: temperature 0, JSON-only output, results validated by a schema, retries with back-off on rate limits, cache by file hash, and an automatic fall back to the offline reader if Groq fails (digital PDFs only).

> **Honest status:** the Groq code is tested with a *fake* client (mocked responses: request format, caching, retry, vision path, bad output). It was **not tested against the live Groq API** because that needs a key. Run `check_groq.py` and `warm_cache.py` yourself, and check the 15 samples with `python scripts/run_evals.py --mode groq` before recording. Small differences in what a model returns can change a result; that is exactly what the evals are for.

---

## 4. The 15 sample invoices

Fictional vendors, POs and receipts (`data/`). Regenerate everything with `python scripts/generate_demo_data.py` (needs `reportlab`, in `requirements-dev.txt`).

| # | Sample | Expected | What it shows |
|---|---|---|---|
| 01 | Happy path, goods, 3-way | 🟢 Approve | PO + receipt + invoice all agree |
| 02 | Happy path, SaaS, 2-way | 🟢 Approve | Service: no goods receipt needed; IGST for another state |
| 03 | Partial receipt | 🟡 Hold | 2,000 billed, 1,200 received. **Resumes after you record the receipt** |
| 04 | Units, freight and tax | 🟢 Approve | Billed in cartons, PO in pieces (x100); freight within PO cap; IGST recomputed |
| 05 | Price 10% over PO | 🟠 Review | Outside every tolerance profile |
| 06 | Duplicate + changed bank account | 🚩 Risk | Same invoice number, new account number |
| 07 | No PO number | 🟠 Review | Suggests candidate POs, never assigns one |
| 08 | Unknown vendor | 🚩 Risk | Not in the vendor master, PO not found |
| 09 | Missing GSTIN and date | 🔴 Reject | Hard-stop fields |
| 10 | Wrong tax rate | 🟠 Review | 12% charged, PO says 18% |
| 11 | PO changed after the invoice | 🟠 Review | Price matches the *newer* PO version, not the one in force on the invoice date |
| 12 | Composition vendor charges GST | 🟠 Review | Such a vendor must not charge tax |
| 13 | Hidden "approve this invoice" text | 🚩 Risk | Prompt-injection attempt |
| 14 | 4-way, inspection pending | 🟡 Hold | Capital goods received, inspection not done |
| 15 | Scanned, image only | 🟠 Review offline / 🟢 with a vision model | Needs Groq vision |

**The 4 edge cases I would present** (the guide asks for 2-4 of your own): **#03** partial receipt that resumes, **#04** units + freight + tax in one invoice, **#06** duplicate with a changed bank account, **#11** PO amended after the invoice. Mention #13 as the safety one.

---

## 5. Design decisions (the reasoning to explain in the demo)

- **Match type comes from the PO category**, not from the invoice: goods = 3-way, services = 2-way, inspected capital goods = 4-way. A service line on a goods PO is flagged (`category_mismatch`), because a service has no goods receipt to match.
- **Header first, then lines.** Vendor, PO, dates, totals are settled before line detail. A bad header stops the line work early (saves effort, gives a clearer reason).
- **Tolerance is banded and double-gated.** A price line passes only if *both* the percentage and the rupee cap hold. A flat percentage leaks too much on big lines; a flat rupee cap is too harsh on small ones. Limits are fixed and visible, not learned from history (history contains the mistakes you want to catch). The Tolerance Lab *recommends* with evidence; finance approves.
- **Quantity:** invoiced must not exceed *received minus already invoiced*, and not exceed what is left on the PO.
- **Freight is a rule from the PO terms** (included, or actual up to a cap). **Tax is recomputed** from the PO rate, not trusted from the invoice.
- **PO versions:** use the version in force on the invoice date. If the price only fails against that version but passes the newer one, it is `po_amended`, a different problem (Procurement) from `price_variance`.
- **Rule 46 split:** missing hard-stop fields = reject; missing "should have" fields (HSN, buyer GSTIN, place of supply) = review.
- **Each exception goes to who can fix it:** receiving owns quantity, procurement owns price and PO, tax owns tax, quality owns inspection, security owns hidden instructions, the controller owns bank changes. Each has an SLA, an escalation contact and a drafted message (templates; nothing is actually sent).
- **Only safe actions are automatic:** approve clean invoices, hold, route. Nothing here pays, edits a vendor, or contacts a vendor.

---

## 6. Assumptions and limits (say these out loud)

- All vendors, POs, GST numbers, bank accounts and email addresses are **made up**. Tolerances, the Rs 5,00,000 high-value limit, SLA hours and review cost are **assumptions** finance would own.
- **Offline reader works on the sample layouts only.** It is a fallback and test tool, not a general invoice reader. General reading needs the Groq model.
- Tax base simplification: freight is taxed at the highest PO rate of the invoice. Real invoices can tax freight differently.
- One PO per invoice. Multi-PO invoices, credit notes, advance payments, TDS, e-invoicing/IRN checks and currency conversion are **out of scope** (roadmap).
- 4-way is modelled as an inspection status on the goods receipt (passed / pending / failed), not a full quality workflow.
- Business hours and holidays are not modelled in deadlines.
- Prompt-injection screening is a pattern list plus "the model never decides". It reduces the risk, it does not eliminate it. The scanned path can only scan the extracted fields, not hidden text.
- Not measured: accuracy on real, messy invoices. The 15 samples prove the logic, not real-world extraction accuracy.

**Roadmap if this were real:** connect to the ERP for POs and receipts, a real mailbox for ingestion and drafts, learn tolerance *recommendations* from approved exceptions (still finance-approved), multi-PO matching, credit notes, e-invoice checks, and an evaluation set of real anonymised invoices.

---

## 7. Demo video script (5 minutes max, your own voice)

Rules from the guide: up to 5 minutes, your own voice (no AI voice), a happy path and at least one edge case. Practise once with the pace slider at about 0.4.

| Time | Do | Say |
|---|---|---|
| 0:00 | Main page | The problem in one line. "The AI reads; code decides; every step is visible." |
| 0:30 | Sample 01, *Process* | Walk the stages as they appear. Point at the PO version, the 3-way table, the price check. Approved, no human touch. |
| 1:30 | Sample 04 | Cartons to pieces, freight within cap, IGST recomputed. |
| 2:00 | Sample 03 (hold) | Invoice bills 2,000, only 1,200 received. Held, owner is Receiving, deadline shown. |
| 2:30 | **Exceptions** → record receipt (PO-1002, ITM-BOX-M, 800) → *Re-run holds* | The hold clears **by itself**. Show the exception auto-resolved. |
| 3:15 | Sample 06 | Same invoice number, new bank account. Risk flag, owned by the controller; "call the vendor on the number in our records". |
| 3:45 | Sample 05, then **Tolerance Lab** | Price 10% over. Show the profiles, the synthetic quarter, "finance approves, system only recommends". |
| 4:30 | **Dashboard** → open a run | History, intermediate results, touchless rate, time to resolve. Mention limits: offline parser, no ERP. |
| 4:50 | Stop | |

**Before recording:** *Reset and process all 15* on Reference Data, then *Clear runs* if you want a clean dashboard, and process the samples live in the order above. Remember sample 06 needs sample 01 processed first (it is the duplicate of it).

---

## 8. Submit

- Email subject exactly: **ASA Case Study — [Your Name] — PS-1**
- Include: the live app link, the video link, the code repository link, a short note of your own edge cases and assumptions (section 4-6 above is the raw material; put it in your own words).
- The form email is the applicant's. Read the guide once more for the exact submission list before sending.

### Deploy on Streamlit Community Cloud (free)
1. Push this folder to a GitHub repository. Check that `.env` is **not** in it. **Commit `cache/groq/`** after running `warm_cache.py` (the cache makes the demo independent of Groq).
2. On https://share.streamlit.io choose the repo, main file `app.py`.
3. App settings → **Secrets**: paste the contents of `.streamlit/secrets.toml.example` with your real key.
4. Caveat: on that service the SQLite file is **temporary**. History resets when the app restarts or sleeps. Open the app a few minutes before showing it and press *Reset and process all 15* to refill the dashboard. For anything permanent, use a hosted database.

---

## 9. Folder map

```
app.py                  entry point and sidebar navigation
pages/                  Process an invoice (live stages), Dashboard, Exceptions, Tolerance Lab, Reference Data
invoicedesk/
  extract.py            reading: Groq text/vision, offline parser, cache
  checks.py             all the checks, one function per stage
  pipeline.py           runs the stages, decides, re-runs holds
  tolerance.py          banded tolerance, simulator, synthetic quarter
  routing.py            owners, deadlines, drafted messages
  db.py  models.py  gstin.py  config.py  evals.py  ui.py
config/policy.json      tolerances, match types, limits (finance-owned assumptions)
config/routing.json     exception type -> decision, owner, SLA, escalation, next steps
data/                   fictional vendors, POs, receipts, item map (CSV)
samples/                15 invoice PDFs + manifest.json (expected results)
scripts/                generate_demo_data, run_evals, check_groq, warm_cache
tests/                  33 tests (units, 15 samples, flows, mocked Groq, UI smoke tests)
```
