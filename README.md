# Finance AI Tools

Controls-first accounting and close automation tools built by **Abdul W. Baluch** ([baluch.me](https://baluch.me)).

Every tool in this repository follows the same architecture: **LLMs handle unstructured language extraction and exception triage; deterministic Python `Decimal` engines handle 100% of accounting math, GL tie-outs, and balanced journal entries behind a Controller review gate.**

## Projects

| Tool | What It Solves | Stack | Live Interactive Sandbox |
| --- | --- | --- | --- |
| [**ASC 606 Contract-to-Revenue Assistant**](./asc-606-assistant/) | Extracts commercial terms & verbatim quotes from contracts; computes Relative SSP allocation, Principal vs. Agent (Gross + COGS vs. Net), contract amendments (`25-12` / `25-13`), Net Contract Asset/Liability waterfall, ERP JEs, and a 5-Step Audit Memo to `$0.00` variance. | Python, Pydantic v2, Pandas, Streamlit, `pytest`, Docker | [baluch.me/projects/asc-606-assistant](https://baluch.me/projects/asc-606-assistant) |
| [**Billing-to-Ledger Reconciliation Agent**](./billing-recon-agent/) | Reconciles 3-way Order-to-Cash data (`Chargebee Invoices ↔ Stripe Payouts/Fees/Disputes ↔ ERP GL`); detects duplicates, period-end payouts in transit, sync gaps, unrecorded disputes, fee/FX drift, and AI-triaged bundled wires; ties all 8 O2C accounts to `$0.00`. | Python, Pydantic v2, Pandas, Streamlit, `pytest`, Docker | [baluch.me/projects/billing-recon-agent](https://baluch.me/projects/billing-recon-agent) |

## Quickstart

Each tool is self-contained with its own `requirements.txt`, `Dockerfile`, and `pytest` suite:

```bash
cd asc-606-assistant   # or billing-recon-agent
python -m venv .venv
.venv/Scripts/activate # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m pytest tests -v
streamlit run app.py
```

## Contact

- Website: [baluch.me](https://baluch.me)
- Email: `abdul@baluch.me`
- LinkedIn: [linkedin.com/in/abdulbaluch](https://www.linkedin.com/in/abdulbaluch/)
