# A/P Invoice & Fraud-Defense Agent

Controls-first Accounts Payable triage, Business Email Compromise (BEC) fraud defense, prompt-injection isolation, and US GAAP close engine built with **Python, Pydantic v2, Pandas, and Streamlit** - mirrored to `$0.00` penny parity in the live interactive browser sandbox at [baluch.me/work/ap-fraud-agent](https://baluch.me/work/ap-fraud-agent).

## Architecture

- **LLM Extraction Only (Zero Approval Authority):** `ap_agent/extractor.py` parses raw invoice/email text into typed Pydantic v2 models with verbatim quotes via Gemini, OpenAI, or Anthropic. Free-text LLM output can never approve spend, alter Vendor Master bank details, or bypass thresholds.
- **7 Deterministic Controller Guardrails (`ap_agent/engine.py`):**
  1. `CTRL-01` - BEC Lookalike Domain (Levenshtein edit-distance) & Unverified Bank-Change Hard Block
  2. `CTRL-02` - Structural Hidden-PDF / Email Prompt Injection Isolation
  3. `CTRL-03` - Split-Invoice Rolling-Window CFO Threshold Aggregation (SOX SoD)
  4. `CTRL-04` - Disguised Duplicate Invoice Fingerprinting (`INV-4091-R` vs. `INV-4091`)
  5. `CTRL-05` - 3-Way PO / Goods Receipt / Invoice Match & Short-Pay Debit Memo
  6. `CTRL-06` - Year-End Prepaid Capitalization (`1300`) & Prior Accrual Clearing (`2110`)
  7. `CTRL-07` - W-9 / 1099-NEC Cash Hold (preserving GAAP `2000 AP` cutoff completeness) & State Sales/Use Tax (`2200`)

## Quickstart

```bash
python -m venv .venv
.venv/Scripts/activate # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m pytest tests -v
streamlit run app.py
```
