from __future__ import annotations

from datetime import date
from decimal import Decimal
from typing import Literal
from pydantic import BaseModel, Field, model_validator


class SourceCitation(BaseModel):
    """Verbatim contract excerpt grounding an AI-extracted term."""

    field: str
    quote: str
    section: str | None = None


class PrincipalAgentAssessment(BaseModel):
    """ASC 606-10-55-36 through 55-40 control assessment for gross vs. net."""

    applicable: bool = False
    default_is_principal: bool | None = None
    gross_amount: Decimal = Decimal("0.00")
    partner_cost: Decimal = Decimal("0.00")
    primary_fulfillment_responsibility: bool = True
    inventory_risk: bool = True
    pricing_discretion: bool = True
    rationale: str = ""
    source_quote: str = ""

    @property
    def is_principal(self) -> bool:
        if not self.applicable:
            return True
        if self.default_is_principal is not None:
            return self.default_is_principal
        # Control-first fallback under ASC 606-10-55-37A (never a mechanical 2-of-3 count)
        return self.primary_fulfillment_responsibility

    @property
    def net_commission(self) -> Decimal:
        return (self.gross_amount - self.partner_cost).quantize(Decimal("0.01"))


class PerformanceObligation(BaseModel):
    """Extracted contract line item / performance obligation candidate."""

    id: str
    name: str
    pob_type: Literal["saas", "services", "hardware", "partner_hardware"]
    contract_price: Decimal = Field(ge=Decimal("0"))
    standalone_selling_price: Decimal | None = Field(default=None, ge=Decimal("0"))
    distinct: bool = True
    bundle_into_pob_id: str | None = None
    recognition_pattern: Literal["over_time", "point_in_time"]
    start_date: date
    end_date: date
    delivery_date: date | None = None
    principal_agent: PrincipalAgentAssessment = Field(default_factory=PrincipalAgentAssessment)
    source_quote: str = ""

    @model_validator(mode="after")
    def validate_dates(self) -> "PerformanceObligation":
        if self.end_date < self.start_date:
            raise ValueError(f"POB '{self.id}': end_date cannot precede start_date")
        if self.recognition_pattern == "point_in_time" and self.delivery_date is None:
            self.delivery_date = self.start_date
        return self


class BillingMilestone(BaseModel):
    """Scheduled customer invoice / billing event."""

    invoice_date: date
    amount: Decimal = Field(ge=Decimal("0"))
    description: str
    partner_passthrough_amount: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0"))
    source_quote: str = ""


class ContractAmendment(BaseModel):
    """ASC 606-10-25-10 through 25-13 contract modification details."""

    effective_date: date
    description: str
    target_pob_id: str
    adds_distinct_goods_or_services: bool
    priced_at_ssp: bool
    incremental_consideration: Decimal
    incremental_ssp: Decimal = Decimal("0.00")
    new_end_date: date
    billing_date: date
    source_quote: str = ""

    @property
    def default_treatment(self) -> Literal["separate_contract", "prospective", "cumulative_catch_up"]:
        if self.adds_distinct_goods_or_services and self.priced_at_ssp:
            return "separate_contract"
        if self.adds_distinct_goods_or_services and not self.priced_at_ssp:
            return "prospective"
        return "cumulative_catch_up"


class GaapFlag(BaseModel):
    """Automated Controller review / exception flag."""

    code: str
    severity: Literal["high", "medium", "info"]
    asc_reference: str
    title: str
    detail: str
    source_quote: str = ""
    requires_controller_signoff: bool = False


class ContractExtraction(BaseModel):
    """Strictly validated Pydantic payload emitted by LLM extraction or Demo fixtures."""

    contract_id: str
    scenario_label: str
    customer_name: str
    contract_title: str
    currency: str = "USD"
    execution_date: date
    contract_start: date
    contract_end: date
    payment_terms: str = "Net 30"
    raw_contract_text: str = ""
    performance_obligations: list[PerformanceObligation]
    billing_schedule: list[BillingMilestone]
    amendment: ContractAmendment | None = None
    termination_for_convenience: bool = False
    termination_notice_days: int | None = None
    termination_refund_pro_rata: bool = False
    termination_quote: str = ""
    renewal_discount_pct: Decimal | None = None
    renewal_discount_quote: str = ""
    sla_credit_cap_pct: Decimal | None = None
    sla_quote: str = ""
    citations: list[SourceCitation] = Field(default_factory=list)


class ControllerOverrides(BaseModel):
    """Explicit human-in-the-loop Controller policy & judgment overrides (logged in audit trail)."""

    proration_method: Literal["exact_daily", "equal_monthly"] = "exact_daily"
    enforce_tfc: bool = True
    pob_distinct_overrides: dict[str, bool] = Field(default_factory=dict)
    principal_override: dict[str, bool] = Field(default_factory=dict)
    principal_indicator_overrides: dict[str, dict[str, bool]] = Field(default_factory=dict)
    amendment_treatment_override: Literal["separate_contract", "prospective", "cumulative_catch_up"] | None = None
    override_notes: list[str] = Field(default_factory=list)


class AllocatedObligation(BaseModel):
    """Result of Step 4 Relative SSP allocation (after non-distinct bundling & gross/net adjustment)."""

    id: str
    name: str
    pob_type: Literal["saas", "services", "hardware", "partner_hardware"]
    recognition_pattern: Literal["over_time", "point_in_time"]
    start_date: date
    end_date: date
    delivery_date: date | None = None
    bundled_member_names: list[str] = Field(default_factory=list)
    contract_price: Decimal
    ssp: Decimal
    ssp_weight_pct: Decimal
    allocated_price: Decimal
    is_principal: bool = True
    gross_billed: Decimal = Decimal("0.00")
    partner_payable: Decimal = Decimal("0.00")
    partner_cost: Decimal = Decimal("0.00")


class MonthlyWaterfallRow(BaseModel):
    """Period-level revenue & net Contract Asset / Liability waterfall (ASC 606-10-45)."""

    period: str  # YYYY-MM
    opening_net_balance: Decimal  # positive = Deferred Revenue (Liability), negative = Unbilled A/R (Asset)
    billings_recognized_base: Decimal  # Revenue-eligible billings (excludes agent pass-through payable)
    partner_passthrough_billed: Decimal = Decimal("0.00")
    recognized_by_pob: dict[str, Decimal]
    total_recognized: Decimal
    catch_up_adjustment: Decimal = Decimal("0.00")
    ending_net_balance: Decimal
    ending_contract_asset: Decimal  # Unbilled A/R >= 0
    ending_contract_liability: Decimal  # Deferred Revenue >= 0


class JournalEntryLine(BaseModel):
    period: str
    entry_type: str
    account_code: str
    account_name: str
    debit: Decimal
    credit: Decimal
    memo: str


class TieOutCheck(BaseModel):
    total_allocated_revenue: Decimal
    total_recognized_revenue: Decimal
    total_revenue_billings: Decimal
    final_ending_net_balance: Decimal
    journal_total_debits: Decimal
    journal_total_credits: Decimal
    revenue_variance: Decimal
    je_variance: Decimal
    passed: bool


class Asc606Result(BaseModel):
    contract_id: str
    customer_name: str
    contract_title: str
    proration_method: Literal["exact_daily", "equal_monthly"]
    tfc_enforced: bool = False
    gaap_hold_reasons: list[str] = Field(default_factory=list)
    effective_transaction_price: Decimal
    gross_customer_billings: Decimal
    partner_passthrough_total: Decimal
    principal_cogs_total: Decimal = Decimal("0.00")
    amendment_treatment_applied: str | None = None
    allocated_obligations: list[AllocatedObligation]
    waterfall: list[MonthlyWaterfallRow]
    journal_entries: list[JournalEntryLine]
    flags: list[GaapFlag]
    audit_trail: list[str]
    tie_out: TieOutCheck
