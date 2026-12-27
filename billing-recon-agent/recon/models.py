from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal

from pydantic import BaseModel, Field, model_validator

ExceptionCategory = Literal[
    "duplicate_gl_posting",
    "unposted_settled_payout",
    "payout_in_transit",
    "billing_processor_sync_gap",
    "unrecorded_refund_dispute",
    "fee_and_fx_drift",
    "fx_rounding_dust",
    "unapplied_cash_ai_match",
]

ExceptionSeverity = Literal["high", "medium", "low"]
ExceptionStatus = Literal["open", "approved", "auto_cleared", "dismissed"]


class ChargebeeInvoice(BaseModel):
    invoice_id: str
    customer_name: str
    invoice_date: date
    due_date: date | None = None
    currency: str = "USD"
    invoice_amount: Decimal = Field(..., description="USD equivalent invoice amount")
    status: Literal["paid", "open", "refunded", "voided"] = "paid"
    payment_channel: Literal["stripe", "wire", "ach"] = "stripe"
    stripe_charge_id: str | None = None


class StripeTransaction(BaseModel):
    txn_id: str
    txn_type: Literal["charge", "refund", "dispute"] = "charge"
    created_date: date
    customer_name: str
    invoice_id: str | None = None
    payout_id: str | None = None
    payout_date: date | None = None
    currency: str = "USD"
    gross_amount: Decimal = Field(..., description="Positive for charge; negative for refund/dispute")
    processing_fee: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    fx_fee_or_spread: Decimal = Field(default=Decimal("0.00"))
    net_amount: Decimal
    description: str = ""

    @model_validator(mode="after")
    def validate_net_amount(self) -> StripeTransaction:
        expected = (self.gross_amount - self.processing_fee - self.fx_fee_or_spread).quantize(Decimal("0.01"))
        actual = self.net_amount.quantize(Decimal("0.01"))
        if expected != actual:
            raise ValueError(
                f"Stripe txn {self.txn_id} net_amount {actual} != gross - fee - fx ({expected})"
            )
        return self


class ErpGlEntry(BaseModel):
    entry_id: str
    posting_date: date
    account_code: str
    account_name: str
    reference_id: str
    memo: str = ""
    debit: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    credit: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))


class CloseDataset(BaseModel):
    close_id: str
    period_label: str
    scenario_label: str
    description: str
    period_start: date
    period_end: date
    invoices: list[ChargebeeInvoice]
    stripe_transactions: list[StripeTransaction]
    erp_entries: list[ErpGlEntry]


class ReconciliationPolicy(BaseModel):
    fx_dust_tolerance: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    approved_exception_ids: list[str] = Field(default_factory=list)
    dismissed_exception_ids: list[str] = Field(default_factory=list)


class ThreeWayEvidence(BaseModel):
    chargebee: str
    stripe: str
    erp_gl: str


class AiTriageSuggestion(BaseModel):
    suggested_by_ai: bool = True
    confidence_pct: int
    matched_invoice_ids: list[str]
    deterministic_sum_verified: bool = True
    bank_memo_quote: str
    reasoning: str


class JournalEntryLine(BaseModel):
    exception_id: str
    entry_label: str
    posting_date: date
    account_code: str
    account_name: str
    debit: Decimal = Field(default=Decimal("0.00"))
    credit: Decimal = Field(default=Decimal("0.00"))
    memo: str
    status: Literal["posted", "auto_cleared", "pending"] = "pending"


class ReconciliationException(BaseModel):
    id: str
    category: ExceptionCategory
    severity: ExceptionSeverity
    title: str
    summary: str
    variance_impact: Decimal
    status: ExceptionStatus = "open"
    is_timing_item: bool = False
    action_note: str = ""
    evidence: ThreeWayEvidence
    ai_triage: AiTriageSuggestion | None = None
    proposed_je: list[JournalEntryLine] = Field(default_factory=list)


class GlAccountTieOut(BaseModel):
    account_code: str
    account_name: str
    expected_balance: Decimal
    pre_approval_balance: Decimal
    post_approval_balance: Decimal
    remaining_variance: Decimal


class ReconciliationResult(BaseModel):
    close_id: str
    period_label: str
    period_end: date
    fx_dust_tolerance: Decimal
    chargebee_total_billed: Decimal
    normal_open_ar: Decimal = Decimal("0.00")
    stripe_and_wire_expected_cash: Decimal
    expected_in_transit_clearing: Decimal
    erp_pre_approval_cash: Decimal
    erp_post_approval_cash: Decimal
    total_detected_variance: Decimal
    resolved_variance: Decimal
    remaining_open_variance: Decimal
    open_exception_count: int
    resolved_exception_count: int
    auto_cleared_count: int
    matched_transaction_count: int
    exceptions: list[ReconciliationException]
    all_proposed_je_lines: list[JournalEntryLine]
    posted_je_lines: list[JournalEntryLine]
    je_total_debits: Decimal
    je_total_credits: Decimal
    je_variance: Decimal
    gl_tie_outs: list[GlAccountTieOut]
    fully_reconciled: bool
    audit_trail: list[str]
