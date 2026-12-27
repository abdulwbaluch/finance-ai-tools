from __future__ import annotations

from datetime import date
from decimal import Decimal
import io
import pandas as pd

from .models import ChargebeeInvoice, CloseDataset, ErpGlEntry, StripeTransaction


def _opt_str(val: object) -> str | None:
    if val is None or pd.isna(val):
        return None
    s = str(val).strip()
    return s if s else None


def _opt_date(val: object) -> date | None:
    s = _opt_str(val)
    return date.fromisoformat(s) if s else None


def _dec(val: object) -> Decimal:
    if val is None or pd.isna(val) or str(val).strip() == "":
        return Decimal("0.00")
    return Decimal(str(val).strip().replace(",", "").replace("$", ""))


def load_close_from_csvs(
    chargebee_csv: bytes | str,
    stripe_csv: bytes | str,
    erp_csv: bytes | str,
    period_label: str,
    period_start: date,
    period_end: date,
) -> CloseDataset:
    cb_df = pd.read_csv(io.BytesIO(chargebee_csv) if isinstance(chargebee_csv, bytes) else io.StringIO(chargebee_csv))
    st_df = pd.read_csv(io.BytesIO(stripe_csv) if isinstance(stripe_csv, bytes) else io.StringIO(stripe_csv))
    gl_df = pd.read_csv(io.BytesIO(erp_csv) if isinstance(erp_csv, bytes) else io.StringIO(erp_csv))

    invoices = [
        ChargebeeInvoice(
            invoice_id=str(r["invoice_id"]).strip(),
            customer_name=str(r["customer_name"]).strip(),
            invoice_date=date.fromisoformat(str(r["invoice_date"]).strip()),
            due_date=_opt_date(r.get("due_date")),
            currency=_opt_str(r.get("currency")) or "USD",
            invoice_amount=_dec(r["invoice_amount"]),
            status=(_opt_str(r.get("status")) or "paid").lower(),  # type: ignore[arg-type]
            payment_channel=(_opt_str(r.get("payment_channel")) or "stripe").lower(),  # type: ignore[arg-type]
            stripe_charge_id=_opt_str(r.get("stripe_charge_id")),
        )
        for _, r in cb_df.iterrows()
    ]

    stripe_txns = [
        StripeTransaction(
            txn_id=str(r["txn_id"]).strip(),
            txn_type=(_opt_str(r.get("txn_type")) or "charge").lower(),  # type: ignore[arg-type]
            created_date=date.fromisoformat(str(r["created_date"]).strip()),
            customer_name=str(r["customer_name"]).strip(),
            invoice_id=_opt_str(r.get("invoice_id")),
            payout_id=_opt_str(r.get("payout_id")),
            payout_date=_opt_date(r.get("payout_date")),
            currency=_opt_str(r.get("currency")) or "USD",
            gross_amount=_dec(r["gross_amount"]),
            processing_fee=_dec(r.get("processing_fee", 0)),
            fx_fee_or_spread=_dec(r.get("fx_fee_or_spread", 0)),
            net_amount=_dec(r["net_amount"]),
            description=_opt_str(r.get("description")) or "",
        )
        for _, r in st_df.iterrows()
    ]

    erp_entries = [
        ErpGlEntry(
            entry_id=str(r["entry_id"]).strip(),
            posting_date=date.fromisoformat(str(r["posting_date"]).strip()),
            account_code=str(r["account_code"]).strip(),
            account_name=str(r["account_name"]).strip(),
            reference_id=str(r["reference_id"]).strip(),
            memo=_opt_str(r.get("memo")) or "",
            debit=_dec(r.get("debit", 0)),
            credit=_dec(r.get("credit", 0)),
        )
        for _, r in gl_df.iterrows()
    ]

    return CloseDataset(
        close_id="custom-csv-close",
        period_label=period_label,
        scenario_label=f"Uploaded CSV Close - {period_label}",
        description="Custom 3-way reconciliation loaded from local Chargebee, Stripe, and ERP GL CSV exports.",
        period_start=period_start,
        period_end=period_end,
        invoices=invoices,
        stripe_transactions=stripe_txns,
        erp_entries=erp_entries,
    )


def dataset_to_sample_csvs(dataset: CloseDataset) -> tuple[str, str, str]:
    cb_csv = pd.DataFrame([inv.model_dump() for inv in dataset.invoices]).to_csv(index=False)
    st_csv = pd.DataFrame([t.model_dump() for t in dataset.stripe_transactions]).to_csv(index=False)
    gl_csv = pd.DataFrame([e.model_dump() for e in dataset.erp_entries]).to_csv(index=False)
    return cb_csv, st_csv, gl_csv
