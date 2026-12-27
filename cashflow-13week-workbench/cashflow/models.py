from __future__ import annotations

from decimal import Decimal
from typing import Literal, Optional

from pydantic import BaseModel, Field

SpendMode = Literal["normal", "defer_ap_2w", "freeze_hiring_cut_cloud"]
DirectMetricKey = Literal[
    "enterprise_receipts",
    "smb_stripe_receipts",
    "payroll_disb",
    "critical_vendor_disb",
    "discretionary_ap_disb",
    "oem_inventory_disb",
]


class StressLevers(BaseModel):
    ar_slip_weeks: Literal[0, 2, 4, 6] = 0
    billings_shock_pct: int = Field(default=0, ge=-30, le=20)
    spend_mode: SpendMode = "normal"
    revolver_draw: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))


class OpeningBalanceSheet(BaseModel):
    cash: Decimal
    restricted_cash: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    gross_ar: Decimal
    allowance: Decimal = Field(default=Decimal("0.00"), ge=Decimal("0.00"))
    unbilled_ar: Decimal = Decimal("0.00")
    inventory: Decimal = Decimal("0.00")
    prepaid: Decimal = Decimal("0.00")
    fixed_assets_net: Decimal = Decimal("0.00")
    ap: Decimal = Decimal("0.00")
    accrued_payroll: Decimal = Decimal("0.00")
    deferred_rev: Decimal = Decimal("0.00")
    debt: Decimal = Decimal("0.00")
    apic: Decimal = Decimal("0.00")
    retained_earnings: Decimal = Decimal("0.00")


class WeeklyEventInput(BaseModel):
    week: int = Field(ge=1, le=13)
    week_ending: str
    is_actual: bool = False
    recognized_saas_rev: Decimal = Decimal("0.00")
    recognized_hardware_rev: Decimal = Decimal("0.00")
    hardware_cogs: Decimal = Decimal("0.00")
    new_billings_to_deferred: Decimal = Decimal("0.00")
    unbilled_accrued: Decimal = Decimal("0.00")
    unbilled_billed: Decimal = Decimal("0.00")
    enterprise_ar_collected: Decimal = Decimal("0.00")
    smb_stripe_collected: Decimal = Decimal("0.00")
    bad_debt_provision: Decimal = Decimal("0.00")
    payroll_expense: Decimal = Decimal("0.00")
    payroll_cash_paid: Decimal = Decimal("0.00")
    critical_vendor_expense: Decimal = Decimal("0.00")
    critical_vendor_ap_paid: Decimal = Decimal("0.00")
    discretionary_vendor_expense: Decimal = Decimal("0.00")
    discretionary_vendor_ap_paid: Decimal = Decimal("0.00")
    inventory_purchased: Decimal = Decimal("0.00")
    oem_ap_paid: Decimal = Decimal("0.00")
    prepaid_cash_paid: Decimal = Decimal("0.00")
    prepaid_amortized: Decimal = Decimal("0.00")
    interest_cash_paid: Decimal = Decimal("0.00")
    depreciation_amort: Decimal = Decimal("0.00")
    sbc_expense: Decimal = Decimal("0.00")
    capex_cash_paid: Decimal = Decimal("0.00")
    debt_principal_repaid: Decimal = Decimal("0.00")


class VarianceLineItem(BaseModel):
    week: int
    category: Literal["Receipts", "Disbursements"]
    direct_key: DirectMetricKey
    line_item: str
    forecast: Decimal
    actual: Decimal
    variance_type: Literal["timing", "permanent"]
    reverses_in_week: Optional[int] = None
    controller_note: str


class CashFlowScenario(BaseModel):
    id: str
    name: str
    short_label: str
    company_profile: str
    covenant_min_cash: Decimal
    revolver_capacity: Decimal
    revolver_annual_rate_bps: int = 900
    covenant_note: str
    restricted_cash_note: str
    opening_bs: OpeningBalanceSheet
    weeks: list[WeeklyEventInput]
    variance_items: list[VarianceLineItem]


class DirectWeekRow(BaseModel):
    week: int
    week_ending: str
    is_actual: bool
    opening_cash: Decimal
    enterprise_receipts: Decimal
    smb_stripe_receipts: Decimal
    total_receipts: Decimal
    payroll_disb: Decimal
    critical_vendor_disb: Decimal
    discretionary_ap_disb: Decimal
    oem_inventory_disb: Decimal
    prepaid_disb: Decimal
    interest_disb: Decimal
    total_operating_disb: Decimal
    operating_cash_flow: Decimal
    investing_cash_flow: Decimal
    revolver_draw: Decimal
    debt_principal: Decimal
    financing_cash_flow: Decimal
    net_cash_change: Decimal
    ending_cash: Decimal
    covenant_headroom: Decimal
    is_covenant_breach: bool


class IndirectCashFlow(BaseModel):
    total_revenue: Decimal
    total_cogs: Decimal
    gross_profit: Decimal
    total_opex: Decimal
    interest_expense: Decimal
    gaap_net_income: Decimal
    depreciation_amort: Decimal
    sbc_expense: Decimal
    bad_debt_provision: Decimal
    total_non_cash: Decimal
    wc_gross_ar: Decimal
    wc_unbilled_ar: Decimal
    wc_inventory: Decimal
    wc_prepaid: Decimal
    wc_ap: Decimal
    wc_accrued_payroll: Decimal
    wc_deferred_rev: Decimal
    total_working_capital: Decimal
    operating_cash_flow: Decimal
    capex_cash_paid: Decimal
    investing_cash_flow: Decimal
    revolver_draw: Decimal
    debt_principal_repaid: Decimal
    financing_cash_flow: Decimal
    net_cash_change: Decimal
    opening_cash: Decimal
    ending_cash: Decimal
    restricted_cash: Decimal
    opening_cash_and_restricted: Decimal
    ending_cash_and_restricted: Decimal
    cash_paid_interest: Decimal
    cash_paid_taxes: Decimal
    non_cash_capex_in_ap: Decimal


class BalanceSheetSnapshot(OpeningBalanceSheet):
    net_ar: Decimal
    total_cash_and_restricted: Decimal
    total_assets: Decimal
    total_liabilities: Decimal
    total_equity: Decimal
    balance_diff: Decimal


class CashFlowTieOut(BaseModel):
    operating_diff: Decimal
    investing_diff: Decimal
    financing_diff: Decimal
    ending_cash_diff: Decimal
    opening_bs_diff: Decimal
    ending_bs_diff: Decimal
    passed: bool


class VarianceSummaryItem(VarianceLineItem):
    variance: Decimal


class VarianceSummary(BaseModel):
    items: list[VarianceSummaryItem]
    total_w1_w2_actual_op_cf: Decimal
    total_w1_w2_forecast_op_cf: Decimal
    total_w1_w2_forecast_gross_volume: Decimal
    net_variance: Decimal
    timing_variance: Decimal
    permanent_variance: Decimal
    permanent_accuracy_pct: float
    total_w1_w2_gross_accuracy_pct: float


class LiquidityKpis(BaseModel):
    starting_cash: Decimal
    ending_cash: Decimal
    restricted_cash: Decimal
    min_cash: Decimal
    min_cash_week: int
    covenant_min_cash: Decimal
    covenant_breach_weeks: list[int]
    pre_default_draw_blocked: bool
    asc470_current_reclass_alert: bool
    asc205_going_concern_alert: bool
    total_operating_cf: Decimal
    pre_financing_fcf: Decimal
    gaap_net_income: Decimal
    cash_vs_gaap_gap: Decimal
    avg_weekly_net_burn: Decimal
    implied_runway_weeks: Optional[int]
    total_runway_from_w0_weeks: Optional[int]


class CashFlowResult(BaseModel):
    scenario_id: str
    levers: StressLevers
    weeks: list[DirectWeekRow]
    totals: DirectWeekRow
    indirect: IndirectCashFlow
    opening_bs: BalanceSheetSnapshot
    ending_bs: BalanceSheetSnapshot
    tie_out: CashFlowTieOut
    variance: VarianceSummary
    kpis: LiquidityKpis
