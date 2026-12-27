# 13-Week Direct & Indirect Cash Flow Workbench

Deterministic 13-week treasury liquidity and US GAAP (`ASC 230`) cash flow workbench built with Python, Pydantic v2, Pandas, and Streamlit.

## What It Proves
- **Direct 13-Week Cash Flow:** Weekly bank receipts, bi-weekly payroll, cloud/vendor A/P, OEM hardware inventory, prepaids, US GAAP cash interest (`ASC 230-10-45-17`), CapEx, revolver draws, and minimum cash covenant headroom.
- **Indirect GAAP Bridge (`ASC 230`):** Reconciles 13-week GAAP Net Income, non-cash add-backs (`D&A`, `ASC 718` SBC, `ASC 326` Credit Loss Provision paired against Gross A/R to prevent double counting), and all 7 working capital movements to the exact penny (`$0.00` variance) against Direct Operating, Investing, Financing, and Ending Cash.
- **Closed-Loop Balance Sheet Proof:** Opening and Week 13 Ending Balance Sheets (`Assets = Liabilities + Equity`) balance to `$0.00` across every stress lever combination.
- **Weeks 1-2 Actuals vs. Forecast Control:** Separates self-reversing Timing variances from Permanent runway burn while locking actual weeks against stress-lever mutation.
- **Zero LLM Math:** All arithmetic runs in deterministic Python `Decimal`; optional LLM commentary strictly summarizes verified JSON totals.

## Quickstart

```bash
python -m venv .venv
.venv/Scripts/activate  # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m pytest tests -v
streamlit run app.py
```

Live interactive browser sandbox: [baluch.me/work/cashflow-13week-workbench](https://baluch.me/work/cashflow-13week-workbench)
