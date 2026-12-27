from __future__ import annotations

from collections import defaultdict
from decimal import Decimal
import pytest

from cashflow import CURATED_SCENARIOS, StressLevers, get_scenario, run_cash_flow_model
from cashflow.engine import format_breach_runs
from cashflow.memo import generate_liquidity_memo

ZERO = Decimal("0.00")


@pytest.mark.parametrize("scenario", CURATED_SCENARIOS, ids=[s.id for s in CURATED_SCENARIOS])
def test_base_case_ties_direct_indirect_restricted_and_balance_sheet(scenario):
    res = run_cash_flow_model(scenario)
    assert res.tie_out.passed is True
    assert res.tie_out.operating_diff == ZERO
    assert res.tie_out.investing_diff == ZERO
    assert res.tie_out.financing_diff == ZERO
    assert res.tie_out.ending_cash_diff == ZERO
    assert res.tie_out.opening_bs_diff == ZERO
    assert res.tie_out.ending_bs_diff == ZERO
    # ASC 230-10-45-4 Cash + Restricted Cash tie-out
    assert res.indirect.ending_cash + res.indirect.restricted_cash == res.indirect.ending_cash_and_restricted
    assert res.ending_bs.total_cash_and_restricted == res.indirect.ending_cash_and_restricted
    # Gross Financing parity (ASC 230-10-45-7)
    assert res.indirect.revolver_draw - res.indirect.debt_principal_repaid == res.indirect.financing_cash_flow
    assert len(res.weeks) == 13
    assert res.weeks[0].is_actual is True
    assert res.weeks[1].is_actual is True
    assert all(not w.is_actual for w in res.weeks[2:])


@pytest.mark.parametrize("scenario", CURATED_SCENARIOS, ids=[s.id for s in CURATED_SCENARIOS])
def test_variance_items_actuals_tie_to_direct_w1_w2_rows(scenario):
    res = run_cash_flow_model(scenario)
    grouped: dict[tuple[int, str], Decimal] = defaultdict(lambda: ZERO)
    for item in scenario.variance_items:
        grouped[(item.week, item.direct_key)] += item.actual

    for (week, key), actual_sum in grouped.items():
        direct_row = res.weeks[week - 1]
        assert direct_row.is_actual is True
        assert getattr(direct_row, key) == actual_sum

    # Verify full W1-W2 Operating CF reconciliation
    assert (
        res.variance.total_w1_w2_forecast_op_cf + res.variance.net_variance
        == res.variance.total_w1_w2_actual_op_cf
    )


def test_series_b_timing_nets_to_zero_and_permanent_accuracy_is_realistic():
    res = run_cash_flow_model(get_scenario("series-b-saas"))
    assert res.variance.timing_variance == ZERO
    # 1 - ($38K + $24K + $3K) / $1,030K W1-W2 gross forecast cash volume = 93.7%
    assert res.variance.permanent_accuracy_pct == 93.7
    assert res.variance.total_w1_w2_gross_accuracy_pct == 93.7

    vc = run_cash_flow_model(get_scenario("covenant-stress"))
    assert vc.variance.permanent_accuracy_pct == 98.3
    assert vc.variance.total_w1_w2_gross_accuracy_pct == 88.7

    hh = run_cash_flow_model(get_scenario("hybrid-hardware"))
    assert hh.variance.permanent_accuracy_pct == 99.2
    assert hh.variance.total_w1_w2_gross_accuracy_pct == 96.0


@pytest.mark.parametrize("scenario_id", ["series-b-saas", "covenant-stress", "hybrid-hardware"])
@pytest.mark.parametrize("ar_slip", [0, 2, 4, 6])
@pytest.mark.parametrize("shock_pct", [-30, 0, 20])
@pytest.mark.parametrize("spend_mode", ["normal", "defer_ap_2w", "freeze_hiring_cut_cloud"])
@pytest.mark.parametrize("draw", [Decimal("0.00"), Decimal("500000.00"), Decimal("1000000.00")])
def test_exhaustive_stress_matrix_zero_variance(scenario_id, ar_slip, shock_pct, spend_mode, draw):
    scenario = get_scenario(scenario_id)
    levers = StressLevers(
        ar_slip_weeks=ar_slip,
        billings_shock_pct=shock_pct,
        spend_mode=spend_mode,
        revolver_draw=draw,
    )
    res = run_cash_flow_model(scenario, levers)
    assert res.tie_out.passed is True
    assert res.tie_out.operating_diff == ZERO
    assert res.tie_out.financing_diff == ZERO
    assert res.tie_out.ending_cash_diff == ZERO
    assert res.tie_out.ending_bs_diff == ZERO


def test_locked_actual_weeks_never_mutated_by_stress_levers():
    scenario = get_scenario("series-b-saas")
    base = run_cash_flow_model(scenario)
    stressed = run_cash_flow_model(
        scenario,
        StressLevers(
            ar_slip_weeks=6,
            billings_shock_pct=-30,
            spend_mode="freeze_hiring_cut_cloud",
            revolver_draw=Decimal("750000.00"),
        ),
    )
    assert stressed.weeks[0] == base.weeks[0]
    assert stressed.weeks[1] == base.weeks[1]


def test_covenant_stress_triggers_asc470_asc205_and_cures_with_revolver():
    scenario = get_scenario("covenant-stress")
    base = run_cash_flow_model(scenario)
    assert len(base.kpis.covenant_breach_weeks) > 0
    assert base.kpis.asc470_current_reclass_alert is True
    assert base.kpis.asc205_going_concern_alert is True

    cured = run_cash_flow_model(scenario, StressLevers(revolver_draw=Decimal("400000.00")))
    assert cured.kpis.covenant_breach_weeks == []
    assert cured.kpis.asc470_current_reclass_alert is False
    assert cured.tie_out.passed is True


def test_billings_shock_hits_w7_enterprise_cash_and_ramps_saas_rev_gradually():
    scenario = get_scenario("series-b-saas")
    base = run_cash_flow_model(scenario)
    shocked = run_cash_flow_model(scenario, StressLevers(billings_shock_pct=-30))
    # W3-W6 enterprise collections unchanged (prior-period A/R); W7-W13 enterprise collections drop
    for i in range(2, 6):
        assert shocked.weeks[i].enterprise_receipts == base.weeks[i].enterprise_receipts
    assert shocked.weeks[6].enterprise_receipts < base.weeks[6].enterprise_receipts
    # Gradual SaaS revenue ramp: total Q1 rev drops less than 4% (not -7% on Day 1)
    rev_drop_pct = (base.indirect.total_revenue - shocked.indirect.total_revenue) / base.indirect.total_revenue
    assert Decimal("0.01") < rev_drop_pct < Decimal("0.04")
    assert shocked.tie_out.passed is True


def test_hiring_freeze_phases_payroll_w7_and_ap_cash_w6():
    scenario = get_scenario("covenant-stress")
    base = run_cash_flow_model(scenario)
    frozen = run_cash_flow_model(scenario, StressLevers(spend_mode="freeze_hiring_cut_cloud"))
    # W4 payroll untouched (open-req freeze, not instant RIF); W8 payroll reduced -8%
    assert frozen.weeks[3].payroll_disb == base.weeks[3].payroll_disb
    assert frozen.weeks[7].payroll_disb < base.weeks[7].payroll_disb
    # W3-W5 vendor AP cash untouched (honoring Net-30 Opening AP); W6+ reduced
    assert frozen.weeks[2].critical_vendor_disb == base.weeks[2].critical_vendor_disb
    assert frozen.weeks[5].critical_vendor_disb < base.weeks[5].critical_vendor_disb
    assert frozen.tie_out.passed is True


def test_revolver_interest_classified_as_operating_and_gross_financing_shown():
    scenario = get_scenario("series-b-saas")
    base = run_cash_flow_model(scenario)
    drawn = run_cash_flow_model(scenario, StressLevers(revolver_draw=Decimal("600000.00")))
    expected_inc_interest = Decimal("9000.00")
    assert drawn.totals.interest_disb - base.totals.interest_disb == expected_inc_interest
    assert drawn.indirect.cash_paid_interest == drawn.totals.interest_disb
    assert drawn.indirect.revolver_draw == Decimal("600000.00")
    assert drawn.indirect.debt_principal_repaid == Decimal("45000.00")
    assert drawn.indirect.financing_cash_flow == Decimal("555000.00")
    assert drawn.tie_out.passed is True


def test_hybrid_hardware_positive_gaap_negative_operating_cf():
    res = run_cash_flow_model(get_scenario("hybrid-hardware"))
    assert res.kpis.gaap_net_income > ZERO
    assert res.kpis.total_operating_cf < ZERO
    assert res.indirect.wc_inventory < ZERO
    assert res.indirect.wc_gross_ar < ZERO
    assert res.tie_out.passed is True


def test_format_breach_runs_handles_non_contiguous_weeks():
    assert format_breach_runs([8, 9, 10, 12]) == "W8-W10, W12"
    assert format_breach_runs([6, 7, 8]) == "W6-W8"
    assert format_breach_runs([10]) == "W10"
    assert format_breach_runs([]) == ""


def test_memo_includes_asc470_asc205_and_50_2_disclosures():
    res = run_cash_flow_model(get_scenario("covenant-stress"))
    memo = generate_liquidity_memo(get_scenario("covenant-stress"), res)
    assert "PASS ($0.00 variance across all 6 checks)" in memo
    assert "ASC 470-10-45-11" in memo
    assert "ASC 205-40" in memo
    assert "ASC 230-10-50-2" in memo
    assert "ASC 230-10-50-8" in memo
    assert "ASC 606-10-45-4" in memo


def test_pre_default_draw_is_blocked_on_w0_and_w1_to_w3_breach():
    # Case A: W0-only breach (recovers W1) — must block W4 draw and avoid empty "()"
    base_sb = get_scenario("series-b-saas")
    delta_a = Decimal("1450000.00") - base_sb.opening_bs.cash
    sc_w0 = base_sb.model_copy(
        update={
            "opening_bs": base_sb.opening_bs.model_copy(
                update={"cash": Decimal("1450000.00"), "apic": base_sb.opening_bs.apic + delta_a}
            )
        }
    )
    res_w0 = run_cash_flow_model(sc_w0, StressLevers(revolver_draw=Decimal("500000.00")))
    assert res_w0.kpis.pre_default_draw_blocked is True
    assert res_w0.totals.revolver_draw == ZERO
    assert res_w0.indirect.revolver_draw == ZERO
    assert res_w0.tie_out.passed is True
    memo_w0 = generate_liquidity_memo(sc_w0, res_w0)
    assert "(W0)" in memo_w0
    assert "()" not in memo_w0

    # Case B: W1-W3 breach — must hold W4 revolver draw at $0 funded
    base_vc = get_scenario("covenant-stress")
    delta_b = Decimal("1400000.00") - base_vc.opening_bs.cash
    sc_w13 = base_vc.model_copy(
        update={
            "opening_bs": base_vc.opening_bs.model_copy(
                update={"cash": Decimal("1400000.00"), "apic": base_vc.opening_bs.apic + delta_b}
            )
        }
    )
    res_w13 = run_cash_flow_model(sc_w13, StressLevers(revolver_draw=Decimal("1000000.00")))
    assert res_w13.kpis.pre_default_draw_blocked is True
    assert res_w13.totals.revolver_draw == ZERO
    assert res_w13.indirect.revolver_draw == ZERO
    assert res_w13.tie_out.passed is True


def test_asc205_evaluates_52_week_forward_horizon_beyond_w13():
    # Meridian Diagnostics base has 31w beyond W13 (< 52w) -> triggers ASC 205-40
    res = run_cash_flow_model(get_scenario("hybrid-hardware"))
    assert res.kpis.implied_runway_weeks is not None
    assert res.kpis.implied_runway_weeks < 52
    assert res.kpis.asc205_going_concern_alert is True

    # Raising opening cash so post-W13 runway >= 52 weeks clears ASC 205-40
    base_hh = get_scenario("hybrid-hardware")
    extra = Decimal("3000000.00")
    sc_rich = base_hh.model_copy(
        update={
            "opening_bs": base_hh.opening_bs.model_copy(
                update={"cash": base_hh.opening_bs.cash + extra, "apic": base_hh.opening_bs.apic + extra}
            )
        }
    )
    res_rich = run_cash_flow_model(sc_rich)
    assert res_rich.kpis.implied_runway_weeks is not None
    assert res_rich.kpis.implied_runway_weeks >= 52
    assert res_rich.kpis.asc205_going_concern_alert is False
