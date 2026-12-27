from __future__ import annotations

from decimal import Decimal

from .models import (
    CashFlowScenario,
    OpeningBalanceSheet,
    StressLevers,
    VarianceLineItem,
    WeeklyEventInput,
)

WEEK_DATES = [
    "2026-01-09",
    "2026-01-16",
    "2026-01-23",
    "2026-01-30",
    "2026-02-06",
    "2026-02-13",
    "2026-02-20",
    "2026-02-27",
    "2026-03-06",
    "2026-03-13",
    "2026-03-20",
    "2026-03-27",
    "2026-04-03",
]


def _d(val: int | float | str) -> Decimal:
    return Decimal(str(val)).quantize(Decimal("0.01"))


def _build_series_b_weeks() -> list[WeeklyEventInput]:
    enterprise_receipts = [
        145000, 395000, 165000, 290000, 175000, 240000, 180000, 310000, 170000, 255000, 195000, 340000, 210000,
    ]
    smb_receipts = [
        46000, 48000, 49000, 50000, 51000, 52000, 52000, 53000, 54000, 55000, 55000, 56000, 57000,
    ]
    new_billings = [
        220000, 310000, 240000, 325000, 235000, 295000, 245000, 340000, 250000, 305000, 260000, 365000, 270000,
    ]
    critical_vendor_pay = [
        42000, 74000, 40000, 82000, 42000, 78000, 41000, 84000, 42000, 79000, 43000, 86000, 44000,
    ]
    discretionary_pay = [
        28000, 32000, 30000, 44000, 29000, 34000, 31000, 46000, 30000, 35000, 32000, 48000, 31000,
    ]

    weeks: list[WeeklyEventInput] = []
    for idx, week_ending in enumerate(WEEK_DATES):
        week = idx + 1
        weeks.append(
            WeeklyEventInput(
                week=week,
                week_ending=week_ending,
                is_actual=week <= 2,
                recognized_saas_rev=_d(242000 + idx * 2000),
                new_billings_to_deferred=_d(new_billings[idx]),
                unbilled_accrued=_d(18000),
                unbilled_billed=_d(72000) if week % 4 == 0 else _d(0),
                enterprise_ar_collected=_d(enterprise_receipts[idx]),
                smb_stripe_collected=_d(smb_receipts[idx]),
                bad_debt_provision=_d(3500),
                payroll_expense=_d(142500),
                payroll_cash_paid=_d(285000) if week % 2 == 0 else _d(0),
                critical_vendor_expense=_d(60000),
                critical_vendor_ap_paid=_d(critical_vendor_pay[idx]),
                discretionary_vendor_expense=_d(35000),
                discretionary_vendor_ap_paid=_d(discretionary_pay[idx]),
                prepaid_cash_paid=_d(140000) if week == 6 else _d(0),
                prepaid_amortized=_d(11500),
                interest_cash_paid=_d(11250) if week in (4, 8, 12) else _d(0),
                depreciation_amort=_d(12000),
                sbc_expense=_d(28000),
                capex_cash_paid=_d(18000) if week in (3, 9) else _d(0),
                debt_principal_repaid=_d(45000) if week == 12 else _d(0),
            )
        )
    return weeks


def _build_covenant_stress_weeks() -> list[WeeklyEventInput]:
    enterprise_receipts = [
        125000, 140000, 95000, 110000, 90000, 105000, 85000, 115000, 155000, 210000, 260000, 320000, 245000,
    ]
    smb_receipts = [
        36000, 35000, 35000, 34000, 34000, 34000, 35000, 35000, 36000, 36000, 37000, 38000, 38000,
    ]
    new_billings = [
        170000, 185000, 155000, 165000, 150000, 175000, 160000, 195000, 215000, 245000, 260000, 290000, 255000,
    ]
    critical_vendor_pay = [
        52000, 72000, 50000, 74000, 51000, 75000, 52000, 76000, 50000, 73000, 51000, 74000, 52000,
    ]
    discretionary_pay = [
        38000, 42000, 40000, 48000, 39000, 45000, 41000, 49000, 38000, 42000, 39000, 46000, 38000,
    ]

    weeks: list[WeeklyEventInput] = []
    for idx, week_ending in enumerate(WEEK_DATES):
        week = idx + 1
        weeks.append(
            WeeklyEventInput(
                week=week,
                week_ending=week_ending,
                is_actual=week <= 2,
                recognized_saas_rev=_d(198000),
                new_billings_to_deferred=_d(new_billings[idx]),
                unbilled_accrued=_d(14000),
                unbilled_billed=_d(56000) if week % 4 == 0 else _d(0),
                enterprise_ar_collected=_d(enterprise_receipts[idx]),
                smb_stripe_collected=_d(smb_receipts[idx]),
                bad_debt_provision=_d(4500),
                payroll_expense=_d(155000),
                payroll_cash_paid=_d(310000) if week % 2 == 0 else _d(0),
                critical_vendor_expense=_d(62000),
                critical_vendor_ap_paid=_d(critical_vendor_pay[idx]),
                discretionary_vendor_expense=_d(42000),
                discretionary_vendor_ap_paid=_d(discretionary_pay[idx]),
                prepaid_cash_paid=_d(165000) if week == 6 else _d(0),
                prepaid_amortized=_d(12500),
                interest_cash_paid=_d(18750) if week in (4, 8, 12) else _d(0),
                depreciation_amort=_d(14000),
                sbc_expense=_d(24000),
                capex_cash_paid=_d(22000) if week == 5 else _d(0),
                debt_principal_repaid=_d(65000) if week == 12 else _d(0),
            )
        )
    return weeks


def _build_hybrid_hardware_weeks() -> list[WeeklyEventInput]:
    enterprise_receipts = [
        180000, 210000, 175000, 225000, 185000, 230000, 190000, 240000, 200000, 245000, 215000, 265000, 220000,
    ]
    smb_receipts = [
        34000, 35000, 35000, 36000, 36000, 37000, 37000, 38000, 38000, 39000, 39000, 40000, 40000,
    ]
    new_billings = [
        190000, 215000, 195000, 225000, 205000, 235000, 210000, 245000, 220000, 250000, 225000, 260000, 230000,
    ]
    hardware_rev = [
        95000, 110000, 105000, 125000, 115000, 130000, 120000, 135000, 125000, 140000, 130000, 145000, 135000,
    ]
    inventory_purchased = [
        60000, 60000, 195000, 120000, 195000, 120000, 185000, 125000, 190000, 110000, 125000, 110000, 115000,
    ]
    oem_paid = [
        55000, 65000, 165000, 135000, 175000, 140000, 165000, 145000, 175000, 125000, 120000, 115000, 115000,
    ]
    critical_vendor_pay = [
        36000, 56000, 36000, 58000, 37000, 58000, 37000, 60000, 38000, 58000, 38000, 60000, 38000,
    ]
    discretionary_pay = [
        22000, 26000, 24000, 30000, 23000, 28000, 24000, 30000, 24000, 28000, 25000, 30000, 25000,
    ]

    weeks: list[WeeklyEventInput] = []
    for idx, week_ending in enumerate(WEEK_DATES):
        week = idx + 1
        hw_rev = hardware_rev[idx]
        hw_cogs = int(round(hw_rev * 0.56))
        weeks.append(
            WeeklyEventInput(
                week=week,
                week_ending=week_ending,
                is_actual=week <= 2,
                recognized_saas_rev=_d(195000 + idx * 1500),
                recognized_hardware_rev=_d(hw_rev),
                hardware_cogs=_d(hw_cogs),
                new_billings_to_deferred=_d(new_billings[idx]),
                unbilled_accrued=_d(12000),
                unbilled_billed=_d(48000) if week % 4 == 0 else _d(0),
                enterprise_ar_collected=_d(enterprise_receipts[idx]),
                smb_stripe_collected=_d(smb_receipts[idx]),
                bad_debt_provision=_d(3000),
                payroll_expense=_d(122500),
                payroll_cash_paid=_d(245000) if week % 2 == 0 else _d(0),
                critical_vendor_expense=_d(47000),
                critical_vendor_ap_paid=_d(critical_vendor_pay[idx]),
                discretionary_vendor_expense=_d(26000),
                discretionary_vendor_ap_paid=_d(discretionary_pay[idx]),
                inventory_purchased=_d(inventory_purchased[idx]),
                oem_ap_paid=_d(oem_paid[idx]),
                prepaid_cash_paid=_d(95000) if week == 7 else _d(0),
                prepaid_amortized=_d(8500),
                interest_cash_paid=_d(9000) if week in (4, 8, 12) else _d(0),
                depreciation_amort=_d(15000),
                sbc_expense=_d(18000),
                capex_cash_paid=_d(28000) if week in (4, 10) else _d(0),
                debt_principal_repaid=_d(40000) if week == 12 else _d(0),
            )
        )
    return weeks


CURATED_SCENARIOS: list[CashFlowScenario] = [
    CashFlowScenario(
        id="series-b-saas",
        name="Northstar AI · Series B SaaS",
        short_label="Series B SaaS & AI",
        company_profile="$14M ARR · Annual enterprise + monthly Stripe · W1-W2 Actuals locked",
        covenant_min_cash=_d(1500000),
        revolver_capacity=_d(1000000),
        revolver_annual_rate_bps=900,
        covenant_note=(
            "$1.50M continuous minimum liquidity covenant on unrestricted DACA cash "
            "(monitored weekly, certified monthly at W4 / W8 / W12; excludes $250K restricted lease LOC)."
        ),
        restricted_cash_note=(
            "$250K office-lease Letter of Credit (included in ASC 230-10-45-4 reconciliation, "
            "excluded from lender covenant cash)."
        ),
        opening_bs=OpeningBalanceSheet(
            cash=_d(4850000),
            restricted_cash=_d(250000),
            gross_ar=_d(1680000),
            allowance=_d(65000),
            unbilled_ar=_d(195000),
            inventory=_d(0),
            prepaid=_d(340000),
            fixed_assets_net=_d(620000),
            ap=_d(410000),
            accrued_payroll=_d(145000),
            deferred_rev=_d(3420000),
            debt=_d(1500000),
            apic=_d(6450000),
            retained_earnings=_d(-4055000),
        ),
        weeks=_build_series_b_weeks(),
        variance_items=[
            VarianceLineItem(
                week=1,
                category="Receipts",
                direct_key="enterprise_receipts",
                line_item="Enterprise A/R Collections (Kestrel $185K Wire Slipped to W2)",
                forecast=_d(330000),
                actual=_d(145000),
                variance_type="timing",
                reverses_in_week=2,
                controller_note="$185K enterprise ACH cleared Monday morning of Week 2 instead of Friday Week 1 - pure 1-day cutoff timing.",
            ),
            VarianceLineItem(
                week=2,
                category="Receipts",
                direct_key="enterprise_receipts",
                line_item="Enterprise A/R Collections (W1 Kestrel Rollover Cleared)",
                forecast=_d(172000),
                actual=_d(357000),
                variance_type="timing",
                controller_note="+$185K Week 1 rollover cleared Monday morning, netting cumulative W1-W2 timing variance to $0.",
            ),
            VarianceLineItem(
                week=2,
                category="Receipts",
                direct_key="enterprise_receipts",
                line_item="Enterprise A/R Collections (Unforecasted Mid-Term Expansion)",
                forecast=_d(0),
                actual=_d(38000),
                variance_type="permanent",
                controller_note="+$38K early enterprise seat expansion closed and wired in Week 2 (permanent upside; W2 total Enterprise A/R = $395K).",
            ),
            VarianceLineItem(
                week=2,
                category="Disbursements",
                direct_key="critical_vendor_disb",
                line_item="Cloud & Critical Vendors AP (+$24K Inference Compute Surge)",
                forecast=_d(50000),
                actual=_d(74000),
                variance_type="permanent",
                controller_note="+$24K unbudgeted LLM inference token spike from enterprise pilot launch - permanent runway burn; flagged for Engineering.",
            ),
            VarianceLineItem(
                week=2,
                category="Disbursements",
                direct_key="payroll_disb",
                line_item="Bi-Weekly Payroll, Employer Taxes & 401(k)",
                forecast=_d(282000),
                actual=_d(285000),
                variance_type="permanent",
                controller_note="+$3K employer payroll tax reset variance in first January payroll run (FICA/FUTA wage-base restart).",
            ),
        ],
    ),
    CashFlowScenario(
        id="covenant-stress",
        name="Vanguard Cloud · Covenant Watch",
        short_label="Covenant Breach Stress",
        company_profile="$10M ARR · Back-loaded renewals · Breaches $1.5M covenant starting W6 (trough W10)",
        covenant_min_cash=_d(1500000),
        revolver_capacity=_d(1000000),
        revolver_annual_rate_bps=900,
        covenant_note=(
            "$1.50M continuous minimum liquidity covenant on $2.50M venture facility "
            "(monitored weekly, certified monthly at W4 / W8 / W12; excludes $250K restricted lease LOC)."
        ),
        restricted_cash_note=(
            "$250K office-lease Letter of Credit (included in ASC 230-10-45-4 reconciliation, "
            "excluded from lender covenant cash)."
        ),
        opening_bs=OpeningBalanceSheet(
            cash=_d(2350000),
            restricted_cash=_d(250000),
            gross_ar=_d(1450000),
            allowance=_d(80000),
            unbilled_ar=_d(160000),
            inventory=_d(0),
            prepaid=_d(280000),
            fixed_assets_net=_d(540000),
            ap=_d(490000),
            accrued_payroll=_d(160000),
            deferred_rev=_d(2650000),
            debt=_d(2500000),
            apic=_d(5350000),
            retained_earnings=_d(-6200000),
        ),
        weeks=_build_covenant_stress_weeks(),
        variance_items=[
            VarianceLineItem(
                week=1,
                category="Receipts",
                direct_key="enterprise_receipts",
                line_item="Enterprise A/R Collections ($90K Renewal Slipped to W9)",
                forecast=_d(215000),
                actual=_d(125000),
                variance_type="timing",
                reverses_in_week=9,
                controller_note="$90K across two enterprise accounts delayed in customer procurement queues - re-forecast into Week 9 collections.",
            ),
            VarianceLineItem(
                week=2,
                category="Receipts",
                direct_key="smb_stripe_receipts",
                line_item="SMB Monthly Stripe Receipts (Net Churn Drift)",
                forecast=_d(43000),
                actual=_d(35000),
                variance_type="permanent",
                controller_note="-$8K/wk recurring SMB contraction - carried forward across Weeks 3-13 forecast baseline.",
            ),
            VarianceLineItem(
                week=2,
                category="Disbursements",
                direct_key="discretionary_ap_disb",
                line_item="Discretionary Marketing & Contractor AP Run",
                forecast=_d(34000),
                actual=_d(42000),
                variance_type="permanent",
                controller_note="+$8K legacy agency invoice missed prior accrual cutoff - tightened PO approval threshold for W3+.",
            ),
        ],
    ),
    CashFlowScenario(
        id="hybrid-hardware",
        name="Meridian Diagnostics · Hardware + SaaS",
        short_label="Hardware + SaaS Cash Drag",
        company_profile="$17M Run-Rate · Profitable GAAP P&L · OEM inventory build & Net-60 A/R drain cash",
        covenant_min_cash=_d(1250000),
        revolver_capacity=_d(1000000),
        revolver_annual_rate_bps=900,
        covenant_note=(
            "$1.25M continuous minimum liquidity covenant "
            "(monitored weekly, certified monthly at W4 / W8 / W12; excludes $150K restricted card/customs collateral)."
        ),
        restricted_cash_note=(
            "$150K customs & corporate card collateral (included in ASC 230-10-45-4 reconciliation, "
            "excluded from lender covenant cash)."
        ),
        opening_bs=OpeningBalanceSheet(
            cash=_d(3600000),
            restricted_cash=_d(150000),
            gross_ar=_d(1820000),
            allowance=_d(50000),
            unbilled_ar=_d(140000),
            inventory=_d(680000),
            prepaid=_d(260000),
            fixed_assets_net=_d(890000),
            ap=_d(560000),
            accrued_payroll=_d(130000),
            deferred_rev=_d(2410000),
            debt=_d(1200000),
            apic=_d(4950000),
            retained_earnings=_d(-1760000),
        ),
        weeks=_build_hybrid_hardware_weeks(),
        variance_items=[
            VarianceLineItem(
                week=1,
                category="Disbursements",
                direct_key="oem_inventory_disb",
                line_item="OEM Hardware AP (Accelerated Manufacturing Batch Settlement)",
                forecast=_d(40000),
                actual=_d(55000),
                variance_type="timing",
                reverses_in_week=4,
                controller_note="OEM pulled +$15K of invoice settlement forward to lock Q1 manufacturing slot - reduces Week 4 payable wire dollar-for-dollar.",
            ),
            VarianceLineItem(
                week=2,
                category="Receipts",
                direct_key="enterprise_receipts",
                line_item="Enterprise Hardware + SaaS Collections (POD Hold)",
                forecast=_d(225000),
                actual=_d(210000),
                variance_type="timing",
                reverses_in_week=3,
                controller_note="$15K partial wire held pending carrier Proof of Delivery (POD) confirmation - expected Week 3.",
            ),
            VarianceLineItem(
                week=2,
                category="Disbursements",
                direct_key="critical_vendor_disb",
                line_item="Critical Ops & Freight AP (+$8K Expedited Air Freight)",
                forecast=_d(48000),
                actual=_d(56000),
                variance_type="permanent",
                controller_note="+$8K expedited freight surcharge on rush enterprise deployment - permanent gross-margin drag.",
            ),
        ],
    ),
]

DEFAULT_LEVERS = StressLevers()


def get_scenario(scenario_id: str) -> CashFlowScenario:
    for s in CURATED_SCENARIOS:
        if s.id == scenario_id:
            return s
    raise KeyError(f"Unknown scenario id: {scenario_id}")
