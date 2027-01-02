# A/P Invoice & Fraud-Defense Agent

Controls-first Accounts Payable triage, Business Email Compromise (BEC) fraud defense, prompt-injection isolation, and US GAAP close engine built with **Python, Pydantic v2, Pandas, `pypdf`, and Streamlit** - backed by **33 `pytest` suites** proving `$0.00` GL and batch tie-out across every control and compound attack.

## Architecture

- **Fail-Closed LLM Extraction Only (Zero Approval Authority):** `ap_agent/extractor.py` parses real local `.pdf` (`pypdf`), `.eml` (stdlib `email.parser`), and `.txt` invoices into strict Pydantic v2 models with verbatim quotes via Gemini, OpenAI, or Anthropic while preserving `raw_document_text` for deterministic injection scanning. Unknown vendors or missing bank fields fail closed (never falling back to verified Vendor Master data).
- **7 Composable Deterministic Controller Guardrails (`ap_agent/engine.py`):**
  1. `CTRL-01` - BEC Lookalike Domain (RFC 5322 parsing, punycode/non-ASCII homoglyphs, Levenshtein edit-distance), ABA 9-digit routing checksum, PDF vendor-name check, structured voice-callback metadata gate, and perpetual inventory `2120 GRNI` retention
  2. `CTRL-02` - Full-Field NFKC Structural Prompt-Injection Isolation across raw bytes, email headers/bodies, PDF quotes, and hidden text layers
  3. `CTRL-03` - Split-Invoice Rolling-Window CFO Threshold Aggregation with typed `approved_by_role == "cfo"` PO ceiling validation and backend SOX role enforcement
  4. `CTRL-04` - Disguised Duplicate Invoice Fingerprinting (leading-zero & separator-aware suffix normalization with batch-poisoning immunity)
  5. `CTRL-05` - 3-Way PO / Goods Receipt / Invoice Match, line-footing & positive-amount math gate, cross-vendor PO hijack block, mandatory `$5K` PO floor, over-receipt block, and partial-underbill handling
  6. `CTRL-06` - Actual-Day Calendar-Month Prepaid Schedule (`1300` Current / `1800` Non-Current under `ASC 210-10-45`), Unpaid Future-Period Executory Deferral (`FASB CON 8` / `ASC 405`), Perpetual Inventory `2120 GRNI` clearing, and Single-Use `2110 Accrued Expenses` tracking
  7. `CTRL-07` - W-9 / `1099-NEC` Cash Release Hold (`IRC § 6041A(a)` / `Treas. Reg. § 1.6041-3(p)(1)`, cash-basis tax year, `24%` `IRC § 3406` backup withholding) & Multi-State SALT Matrix (CA CDTFA Reg. 1502 SaaS exemption, MA `830 CMR 64H.1.3(3)(a)` SaaS taxability vs. MA DOR Letter Ruling 12-8 / `830 CMR 64H.1.3(14)` IaaS exemption, resale exemption, and `ASC 360-10-30-1` capitalized Use Tax into `1500 PP&E`)
- **Dual-Control Treasury Release & `$0.00` Reconciliation Proofs:** Clean STP bills auto-post `2000 AP` but hold cash at `$0.00` until explicit Controller/CFO release; both GL Debits = Credits and Batch Reconciliation (`Submitted = Booked + Disputed + Deferred + Quarantined + Pending`) tie to `$0.00`; CSV and Markdown exports neutralize spreadsheet formula injection (`=`, `+`, `-`, `@`, `|`, leading whitespace/tabs/newlines) and report markup injection.

## Quickstart

```bash
python -m venv .venv
.venv/Scripts/activate # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m pytest tests -v
streamlit run app.py
```
