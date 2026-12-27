# 13-Week Direct & Indirect Cash Flow Workbench

Deterministic 13-week treasury liquidity and US GAAP (`ASC 230`) cash flow workbench built with Python, Pydantic v2, Pandas, and Streamlit.

## What It Proves
- **Direct 13-Week Cash Flow:** Weekly unrestricted bank receipts, bi-weekly payroll, cloud/vendor A/P, OEM hardware inventory, prepaids, US GAAP cash interest (`ASC 230-10-45-17(d)`), gross CapEx, gross revolver draws & principal repayments, and minimum cash covenant headroom (with Pre-Financing FCF runway and `ASC 470-10-45-11` / `ASC 205-40` alerts).
- **Indirect GAAP Bridge (`ASC 230`):** Reconciles 13-week GAAP Pre-Tax Net Income, non-cash add-backs (`D&A`, `ASC 718` SBC, `ASC 326` Credit Loss Provision paired against Gross A/R excluding write-offs), all 7 working capital movements, gross Investing/Financing (`45-7`, `45-14`, `45-15`), Restricted Cash (`45-4`), and supplemental disclosures (`50-2`, `50-3`) to `$0.00` variance.
- **Closed-Loop Balance Sheet Proof:** Opening and Week 13 Ending Balance Sheets (`Assets = Liabilities + Equity`, including segregated `1010 Restricted Cash` and `1250 Unbilled Receivables (ASC 606-10-45-4)`) balance to `$0.00` across all `339` `pytest` checks and every stress lever combination.
- **Weeks 1-2 Actuals vs. Forecast Control:** Separates self-reversing Timing variances from Permanent runway burn over total W1-W2 gross cash volume while locking actual weeks against stress-lever mutation.
- **Zero LLM Math:** All arithmetic runs in deterministic Python `Decimal`; optional LLM commentary strictly summarizes verified JSON totals.

## Quickstart

```bash
python -m venv .venv
.venv/Scripts/activate  # macOS/Linux: source .venv/bin/activate
pip install -r requirements.txt
python -m pytest tests -v
streamlit run app.py
```

Live interactive playbook & sandbox: [baluch.me/work/cash-liquidity-playbook](https://baluch.me/work/cash-liquidity-playbook)
