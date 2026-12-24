# ASC 606 Contract-to-Revenue Assistant

A controls-first accounting automation tool built for 0-to-1 finance teams.

**Design Principle:** LLMs extract unstructured contract terms and verbatim source quotes into strict **Pydantic** schemas. **100% of ASC 606 math, Relative SSP allocation, Principal vs. Agent gross/net presentation, Contract Modifications, Net Contract Asset/Liability waterfalls, and Journal Entries run in deterministic `Decimal` Python code** - zero LLM arithmetic.

## Capabilities

- **Hybrid Multi-Element Bundles:** Relative SSP allocation across SaaS, point-in-time Hardware, and distinct vs. non-distinct Implementation/Onboarding (`ASC 606-10-25-21`, `32-28`).
- **Principal vs. Agent (Gross vs. Net):** Interactive evaluation of `ASC 606-10-55-39` control indicators (fulfillment, inventory risk, pricing discretion) splitting Agent net commission revenue from third-party partner payables.
- **Contract Amendments:** Automatic classification and math for Separate Contract (`25-12`), Prospective (`25-13(a)`), and Cumulative Catch-Up (`25-13(b)`).
- **Balance-Sheet Mechanics:** Exact daily or equal-monthly proration with net **Contract Asset (Unbilled A/R)** and **Contract Liability (Deferred Revenue)** tracking (`ASC 606-10-45`) and automatic `$0.00` tie-out audit checks.
- **Audit Package Exports:** 5-Step Technical Accounting Memo (`.md`), Monthly Waterfall (`.csv`), and Universal ERP Journal Entries (`.csv`).
- **Provider-Agnostic LLM Extraction:** Supports **Gemini** (`GEMINI_API_KEY`), **OpenAI** (`OPENAI_API_KEY`), or **Anthropic** (`ANTHROPIC_API_KEY`) for real PDF/TXT contracts, plus a built-in offline **Demo Mode**.

## Run Locally

```bash
python -m venv .venv
.venv\Scripts\activate
pip install -r requirements.txt
pytest
streamlit run app.py
```

## Run with Docker

```bash
docker build -t asc606-assistant .
docker run -p 8501:8501 asc606-assistant
```
