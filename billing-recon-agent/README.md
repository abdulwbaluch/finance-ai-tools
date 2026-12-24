# Billing-to-Ledger Reconciliation Agent

Controls-first **3-Way Order-to-Cash Reconciliation** engine (`Chargebee Invoices ↔ Stripe Activity & Payouts ↔ ERP GL`) built by Abdul W. Baluch.

## Architecture

1. **Deterministic 3-Way Matching (`recon/engine.py`)**: Exact `Decimal` penny math detects duplicate payout postings, period-end payouts in transit (cutoff), Chargebee↔Stripe sync gaps, unrecorded refunds/chargebacks, unbooked Stripe processing fees & FX conversion spreads, and optional `$5.00` FX rounding dust auto-clearance (capped at `$25.00` aggregate per close period).
2. **AI Exception Triage (`recon/triage.py`)**: Isolated strictly to unstructured unmatched bank/wire memos - proposes open invoice combinations behind a mandatory deterministic `Decimal` sum check (`$0.00` variance), duplicate-subset ambiguity guard, and Controller approval gate.
3. **Full GL Account Proof & Adjusting JE Export (`recon/memo.py`)**: Reconciles all 8 O2C accounts (`1000`, `1050`, `1200`, `2200`, `4900`, `5200`, `5210`, `6900`) to `$0.00` variance and exports balanced ERP Journal Entries CSV + Markdown Close Sign-Off Memo.

## Quickstart

```bash
python -m venv .venv
.venv/Scripts/activate   # or source .venv/bin/activate
pip install -r requirements.txt
python -m pytest tests -v
streamlit run app.py
```
