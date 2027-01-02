from decimal import Decimal
import pytest

from asc606 import SAMPLE_CONTRACTS, ControllerOverrides, run_asc606_engine
from asc606.memo import generate_technical_memo


@pytest.mark.parametrize("contract_id", list(SAMPLE_CONTRACTS.keys()))
@pytest.mark.parametrize("proration", ["exact_daily", "equal_monthly"])
def test_all_sample_contracts_tie_out_to_zero_variance(contract_id: str, proration: str):
    contract = SAMPLE_CONTRACTS[contract_id]
    result = run_asc606_engine(contract, ControllerOverrides(proration_method=proration))

    assert result.tie_out.passed is True
    assert result.tie_out.revenue_variance == Decimal("0.00")
    assert result.tie_out.je_variance == Decimal("0.00")
    assert result.tie_out.final_ending_net_balance == Decimal("0.00")
    assert result.tie_out.total_recognized_revenue == result.effective_transaction_price


def test_hybrid_bundle_ssp_allocation_and_distinct_override():
    contract = SAMPLE_CONTRACTS["hybrid-bundle"]

    # Default: onboarding is non-distinct -> bundled with SaaS ($102k price, $120k SSP) vs Hardware ($18k price, $24k SSP)
    # Total SSP = $144k -> SaaS+Onboarding gets 120/144 * $120k = $100,000.00; Hardware gets 24/144 * $120k = $20,000.00
    default_res = run_asc606_engine(contract)
    alloc_map = {a.id: a for a in default_res.allocated_obligations}
    assert len(alloc_map) == 2
    assert alloc_map["saas"].allocated_price == Decimal("100000.00")
    assert alloc_map["hardware"].allocated_price == Decimal("20000.00")

    # Hardware recognizes point-in-time in 2026-02
    feb_row = next(r for r in default_res.waterfall if r.period == "2026-02")
    assert feb_row.recognized_by_pob["hardware"] == Decimal("20000.00")

    # Override onboarding to Distinct -> 3 POBs: SaaS 108/144*120k=$90k, Hardware 24/144*120k=$20k, Onboarding 12/144*120k=$10k
    distinct_res = run_asc606_engine(
        contract,
        ControllerOverrides(pob_distinct_overrides={"onboarding": True}),
    )
    alloc_distinct = {a.id: a for a in distinct_res.allocated_obligations}
    assert len(alloc_distinct) == 3
    assert alloc_distinct["saas"].allocated_price == Decimal("90000.00")
    assert alloc_distinct["hardware"].allocated_price == Decimal("20000.00")
    assert alloc_distinct["onboarding"].allocated_price == Decimal("10000.00")
    assert distinct_res.tie_out.passed is True
    assert any("overrode" in line.lower() for line in distinct_res.audit_trail)


def test_enterprise_ramp_default_enforces_tfc_zero_contract_asset():
    contract = SAMPLE_CONTRACTS["enterprise-ramp"]
    # Default enforce_tfc=True: ASC 606-10-25-3 blocks cross-year ramp straight-lining ($0.00 Contract Asset)
    result = run_asc606_engine(contract, ControllerOverrides(proration_method="equal_monthly"))

    assert result.tfc_enforced is True
    dec_2026 = next(r for r in result.waterfall if r.period == "2026-12")
    assert dec_2026.total_recognized == Decimal("5000.00")
    assert dec_2026.ending_contract_asset == Decimal("0.00")
    assert all(r.ending_contract_asset == Decimal("0.00") for r in result.waterfall)

    jan_2027 = next(r for r in result.waterfall if r.period == "2027-01")
    assert jan_2027.total_recognized == Decimal("10000.00")
    assert jan_2027.ending_contract_liability == Decimal("110000.00")

    flag_codes = {f.code for f in result.flags}
    assert "TERM_FOR_CONVENIENCE" in flag_codes
    assert "MATERIAL_RIGHT_RENEWAL" in flag_codes
    assert result.tie_out.passed is True


def test_enterprise_ramp_pro_forma_creates_1260_contract_asset_and_gaap_hold():
    contract = SAMPLE_CONTRACTS["enterprise-ramp"]
    # Pro Forma mode (enforce_tfc=False): illustrates 1260 Contract Asset under GAAP Hold
    result = run_asc606_engine(
        contract, ControllerOverrides(proration_method="equal_monthly", enforce_tfc=False)
    )

    assert result.tfc_enforced is False
    assert any("25-3" in reason for reason in result.gaap_hold_reasons)

    # $180k / 24 months = $7,500/mo. Year 1 billed $60k -> by Dec 2026 recognized $90k -> $30k 1260 Contract Asset
    dec_2026 = next(r for r in result.waterfall if r.period == "2026-12")
    assert dec_2026.ending_contract_asset == Decimal("30000.00")
    assert dec_2026.ending_contract_liability == Decimal("0.00")
    assert any(j.account_code == "1260" and "45-3" in j.account_name for j in result.journal_entries)
    assert not any(j.account_code == "1250" for j in result.journal_entries)

    # Jan 2027 bills $120k -> clears $30k 1260 Contract Asset and leaves Deferred Revenue ($90k - $7.5k = $82.5k)
    jan_2027 = next(r for r in result.waterfall if r.period == "2027-01")
    assert jan_2027.ending_contract_asset == Decimal("0.00")
    assert jan_2027.ending_contract_liability == Decimal("82500.00")
    assert result.tie_out.passed is True


def test_principal_vs_agent_does_not_use_mechanical_two_of_three_vote():
    contract = SAMPLE_CONTRACTS["principal-agent"]
    # Toggling 2 of 3 qualitative 55-39 indicators alone must NOT mechanically flip Agent -> Principal
    res = run_asc606_engine(
        contract,
        ControllerOverrides(
            principal_indicator_overrides={
                "oem_scanners": {
                    "primary_fulfillment_responsibility": True,
                    "inventory_risk": True,
                    "pricing_discretion": False,
                }
            }
        ),
    )
    assert res.effective_transaction_price == Decimal("80000.00")
    assert res.partner_passthrough_total == Decimal("32000.00")
    assert any("holistically" in line.lower() for line in res.audit_trail)
    assert res.tie_out.passed is True


def test_principal_vs_agent_gross_vs_net_toggle():
    contract = SAMPLE_CONTRACTS["principal-agent"]

    # Default: Agent (0/3 indicators) -> Net $8,000 commission + $72,000 SaaS = $80,000 revenue; $32,000 Partner Payable
    agent_res = run_asc606_engine(contract)
    assert agent_res.effective_transaction_price == Decimal("80000.00")
    assert agent_res.partner_passthrough_total == Decimal("32000.00")
    assert any(j.account_code == "2150" and j.credit == Decimal("32000.00") for j in agent_res.journal_entries)
    assert any(j.account_code == "4300" and j.credit == Decimal("8000.00") for j in agent_res.journal_entries)
    assert agent_res.tie_out.passed is True

    # Flip to Principal (Gross) -> $72k SaaS + $40k Hardware = $112k revenue AND $32k COGS / OEM AP -> identical $8k margin!
    principal_res = run_asc606_engine(
        contract,
        ControllerOverrides(
            principal_override={"oem_scanners": True},
            principal_indicator_overrides={
                "oem_scanners": {
                    "primary_fulfillment_responsibility": True,
                    "inventory_risk": True,
                    "pricing_discretion": False,
                }
            },
        ),
    )
    assert principal_res.effective_transaction_price == Decimal("112000.00")
    assert principal_res.partner_passthrough_total == Decimal("0.00")
    assert principal_res.principal_cogs_total == Decimal("32000.00")
    assert any(j.account_code == "4200" and j.credit == Decimal("40000.00") for j in principal_res.journal_entries)
    assert any(j.account_code == "5100" and j.debit == Decimal("32000.00") for j in principal_res.journal_entries)
    assert any(j.account_code == "2000" and j.credit == Decimal("32000.00") for j in principal_res.journal_entries)
    # Gross margin must be identical under Agent ($80k - $0 = $80k) and Principal ($112k - $32k = $80k)
    assert (principal_res.effective_transaction_price - principal_res.principal_cogs_total) == agent_res.effective_transaction_price
    assert principal_res.tie_out.passed is True


@pytest.mark.parametrize("treatment", ["prospective", "separate_contract", "cumulative_catch_up"])
def test_midterm_amendment_all_three_gaap_treatments(treatment: str):
    contract = SAMPLE_CONTRACTS["midterm-amendment"]
    res = run_asc606_engine(
        contract,
        ControllerOverrides(proration_method="equal_monthly", amendment_treatment_override=treatment),
    )

    assert res.amendment_treatment_applied == treatment
    assert res.effective_transaction_price == Decimal("180000.00")
    assert res.tie_out.passed is True

    jul_2026 = next(r for r in res.waterfall if r.period == "2026-07")
    if treatment == "prospective":
        # First 6 mos recognized 6 * $8,333.33 = $49,999.98 -> remaining $50,000.02 + $80,000 = $130,000.02 / 12 = $10,833.34
        assert jul_2026.total_recognized == Decimal("10833.34")
    elif treatment == "separate_contract":
        # Old $8,333.33 + New $80,000/12 ($6,666.67) = $15,000.00 in Jul-Dec 2026
        assert jul_2026.total_recognized == Decimal("15000.00")
    elif treatment == "cumulative_catch_up":
        # Updated $180k / 18 = $10,000/mo -> first 6 mos should be $60k vs $49,999.98 recognized -> +$10,000.02 catch-up + $10,000 Jul = $20,000.02
        assert jul_2026.catch_up_adjustment == Decimal("10000.02")
        assert jul_2026.total_recognized == Decimal("20000.02")


def test_technical_memo_renders_all_sections():
    contract = SAMPLE_CONTRACTS["principal-agent"]
    res = run_asc606_engine(contract)
    memo = generate_technical_memo(contract, res)
    assert "Step 1: Identify the Contract" in memo
    assert "Principal vs. Agent Assessment" in memo
    assert "PASS" in memo


def test_negative_cumulative_catchup_posts_balanced_reversal_je():
    from datetime import date

    base = SAMPLE_CONTRACTS["midterm-amendment"]
    # Downward price concession (negative incremental consideration) triggering a negative cumulative catch-up month
    downward_am = base.amendment.model_copy(
        update={
            "incremental_consideration": Decimal("-40000.00"),
            "incremental_ssp": Decimal("-40000.00"),
            "adds_distinct_goods_or_services": False,
            "priced_at_ssp": False,
            "new_end_date": date(2026, 12, 31),
        }
    )
    downward_contract = base.model_copy(update={"amendment": downward_am})
    res = run_asc606_engine(
        downward_contract,
        ControllerOverrides(proration_method="equal_monthly", amendment_treatment_override="cumulative_catch_up"),
    )
    jul_2026 = next(r for r in res.waterfall if r.period == "2026-07")
    assert jul_2026.total_recognized < Decimal("0.00")
    assert any(j.period == "2026-07" and j.account_code == "4000" and j.debit > Decimal("0.00") for j in res.journal_entries)
    assert res.tie_out.passed is True
    assert res.tie_out.je_variance == Decimal("0.00")
    assert res.tie_out.revenue_variance == Decimal("0.00")


def test_mid_month_amendment_daily_proration_ties_to_zero():
    from datetime import date

    base = SAMPLE_CONTRACTS["midterm-amendment"]
    mid_month_am = base.amendment.model_copy(update={"effective_date": date(2026, 7, 15)})
    mid_month_contract = base.model_copy(update={"amendment": mid_month_am})
    for treatment in ("prospective", "cumulative_catch_up", "separate_contract"):
        res = run_asc606_engine(
            mid_month_contract,
            ControllerOverrides(proration_method="exact_daily", amendment_treatment_override=treatment),
        )
        assert res.tie_out.passed is True
        assert res.tie_out.revenue_variance == Decimal("0.00")
        assert res.tie_out.je_variance == Decimal("0.00")


def test_multi_pob_tfc_ramp_enforces_zero_contract_asset():
    from datetime import date
    from asc606.models import BillingMilestone, ContractExtraction, PerformanceObligation

    contract = ContractExtraction(
        contract_id="multi-pob-tfc-ramp",
        scenario_label="Multi-POB TFC Ramp",
        customer_name="Acme Corp",
        contract_title="24-Month SaaS + Hardware + Onboarding (30-Day TFC)",
        execution_date=date(2025, 12, 20),
        contract_start=date(2026, 1, 1),
        contract_end=date(2027, 12, 31),
        payment_terms="Annual upfront per tranche",
        termination_for_convenience=True,
        termination_notice_days=30,
        termination_refund_pro_rata=True,
        performance_obligations=[
            PerformanceObligation(
                id="saas",
                name="Enterprise SaaS",
                pob_type="saas",
                distinct=True,
                recognition_pattern="over_time",
                contract_price=Decimal("150000.00"),
                standalone_selling_price=Decimal("150000.00"),
                start_date=date(2026, 1, 1),
                end_date=date(2027, 12, 31),
            ),
            PerformanceObligation(
                id="hardware",
                name="Edge Hardware",
                pob_type="hardware",
                distinct=True,
                recognition_pattern="point_in_time",
                contract_price=Decimal("20000.00"),
                standalone_selling_price=Decimal("20000.00"),
                start_date=date(2026, 2, 1),
                end_date=date(2026, 2, 1),
                delivery_date=date(2026, 2, 1),
            ),
            PerformanceObligation(
                id="onboarding",
                name="Onboarding Services",
                pob_type="services",
                distinct=True,
                recognition_pattern="over_time",
                contract_price=Decimal("10000.00"),
                standalone_selling_price=Decimal("10000.00"),
                start_date=date(2026, 1, 1),
                end_date=date(2026, 2, 15),
            ),
        ],
        billing_schedule=[
            BillingMilestone(invoice_date=date(2026, 1, 1), amount=Decimal("60000.00"), description="Year 1"),
            BillingMilestone(invoice_date=date(2027, 1, 1), amount=Decimal("120000.00"), description="Year 2"),
        ],
    )
    res = run_asc606_engine(contract, ControllerOverrides(proration_method="equal_monthly", enforce_tfc=True))
    assert res.tfc_enforced is True
    assert res.tie_out.passed is True
    assert all(r.ending_contract_asset == Decimal("0.00") for r in res.waterfall)
    # Year 1 total recognized must equal $60k enforceable billing ($20k HW + $10k Onboarding + $30k SaaS)
    y1_rec = sum((r.total_recognized for r in res.waterfall if r.period.startswith("2026-")), Decimal("0.00"))
    assert y1_rec == Decimal("60000.00")


def test_multi_pob_tfc_low_year1_billing_caps_early_pobs_zero_contract_asset():
    from datetime import date
    from asc606.models import BillingMilestone, ContractExtraction, PerformanceObligation

    contract = ContractExtraction(
        contract_id="multi-pob-tfc-low-y1",
        scenario_label="Multi-POB TFC Low Y1 Billing",
        customer_name="Beta Corp",
        contract_title="24-Month Under-Billed Y1 TFC Ramp",
        execution_date=date(2025, 12, 20),
        contract_start=date(2026, 1, 1),
        contract_end=date(2027, 12, 31),
        payment_terms="Annual upfront per tranche",
        termination_for_convenience=True,
        termination_notice_days=30,
        termination_refund_pro_rata=True,
        performance_obligations=[
            PerformanceObligation(
                id="saas",
                name="Enterprise SaaS",
                pob_type="saas",
                distinct=True,
                recognition_pattern="over_time",
                contract_price=Decimal("145000.00"),
                standalone_selling_price=Decimal("145000.00"),
                start_date=date(2026, 1, 1),
                end_date=date(2027, 12, 31),
            ),
            PerformanceObligation(
                id="hardware",
                name="Edge Hardware",
                pob_type="hardware",
                distinct=True,
                recognition_pattern="point_in_time",
                contract_price=Decimal("25000.00"),
                standalone_selling_price=Decimal("25000.00"),
                start_date=date(2026, 2, 1),
                end_date=date(2026, 2, 1),
                delivery_date=date(2026, 2, 1),
            ),
            PerformanceObligation(
                id="onboarding",
                name="Onboarding Services",
                pob_type="services",
                distinct=True,
                recognition_pattern="over_time",
                contract_price=Decimal("10000.00"),
                standalone_selling_price=Decimal("10000.00"),
                start_date=date(2026, 1, 1),
                end_date=date(2026, 2, 15),
            ),
        ],
        billing_schedule=[
            BillingMilestone(invoice_date=date(2026, 1, 1), amount=Decimal("20000.00"), description="Year 1"),
            BillingMilestone(invoice_date=date(2027, 1, 1), amount=Decimal("160000.00"), description="Year 2"),
        ],
    )
    res = run_asc606_engine(contract, ControllerOverrides(proration_method="equal_monthly", enforce_tfc=True))
    assert res.tfc_enforced is True
    assert res.tie_out.passed is True
    assert res.tie_out.revenue_variance == Decimal("0.00")
    assert res.tie_out.je_variance == Decimal("0.00")
    assert all(r.ending_contract_asset == Decimal("0.00") for r in res.waterfall)
    y1_rec = sum((r.total_recognized for r in res.waterfall if r.period.startswith("2026-")), Decimal("0.00"))
    assert y1_rec == Decimal("20000.00")
    assert any("deferred" in line.lower() for line in res.audit_trail)
    memo = generate_technical_memo(contract, res)
    assert "25-7 / 25-8" in memo
    assert "32-10" not in memo
