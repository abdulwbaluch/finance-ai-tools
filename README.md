# Finance AI Tools

Controls-first accounting and close automation tools built by **Abdul W. Baluch** ([baluch.me](https://baluch.me)).

Every tool in this repository follows the same architecture: **LLMs handle unstructured language extraction and exception triage; deterministic Python `Decimal` engines handle 100% of accounting math, GL tie-outs, and balanced journal entries behind a Controller review gate.**

## Projects

| Tool | What It Solves | Stack | Live Interactive Sandbox |
| --- | --- | --- | --- |
| [**A/P Invoice & Fraud-Defense Agent**](./ap-fraud-agent/) | Triages AP inbox `.eml` emails & `.pdf` invoices behind 7 composable deterministic Controller guardrails (BEC lookalike/homoglyph/ABA & voice-callback block, full-field prompt-injection shield, split-invoice rolling-window CFO gate, disguised duplicate fingerprinting, 3-way PO/receipt/footing match, actual-day `1300`/`1800` Prepaids + executory deferral + `2120 GRNI` + single-use `2110` Accruals, W-9 / `1099-NEC` `IRC § 6041A`/`3406` cash hold, and multi-state SALT / capitalized PP&E Use Tax) - with backend SOX SoD, dual-control STP release, live Attack Simulator, and automated `$0.00` TS/Python parity. | Python, Pydantic v2, Pandas, `pypdf`, Streamlit, `pytest`, Docker | [baluch.me/work/ap-fraud-agent](https://baluch.me/work/ap-fraud-agent) |
| [**ASC 606 Contract-to-Revenue Assistant**](./asc-606-assistant/) | Extracts commercial terms & verbatim quotes from contracts; computes Relative SSP allocation, Principal vs. Agent (Gross + COGS vs. Net), contract amendments (`25-12` / `25-13`), Net Contract Asset/Liability waterfall, ERP JEs, and a 5-Step Audit Memo to `$0.00` variance. | Python, Pydantic v2, Pandas, Streamlit, `pytest`, Docker | [baluch.me/work/asc-606-assistant](https://baluch.me/work/asc-606-assistant) |
| [**Billing-to-Ledger Reconciliation Agent**](./billing-recon-agent/) | Reconciles 3-way Order-to-Cash data (`Chargebee Invoices ↔ Stripe Payouts/Fees/Disputes ↔ ERP GL`); detects duplicates, period-end payouts in transit, sync gaps, unrecorded disputes, fee/FX drift, and AI-triaged bundled wires; ties all 8 O2C accounts to `$0.00`. | Python, Pydantic v2, Pandas, Streamlit, `pytest`, Docker | [baluch.me/work/billing-recon-agent](https://baluch.me/work/billing-recon-agent) |
| [**13-Week Direct & Indirect Cash Flow Workbench**](./cashflow-13week-workbench/) | Reconciles a 13-week Direct weekly bank forecast against an Indirect `ASC 230` GAAP Cash Flow Statement (gross Financing/Investing, Restricted Cash, `50-2`/`50-3` disclosures) and Opening-to-Ending Balance Sheets to `$0.00` variance across A/R slip, Net-30 lagged billings shock, phased spend conservation, and revolver stress levers - plus `ASC 470`/`205-40` alerts and W1-W2 Timing vs. Permanent variance analysis. | Python, Pydantic v2, Pandas, Streamlit, `pytest` (`341` checks), Docker | [baluch.me/work/cash-liquidity-playbook](https://baluch.me/work/cash-liquidity-playbook) |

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
