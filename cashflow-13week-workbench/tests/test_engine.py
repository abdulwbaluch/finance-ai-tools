from __future__ import annotations

from decimal import Decimal
import pytest

from cashflow import CURATED_SCENARIOS, StressLevers, get_scenario, run_cash_flow_model
from cashflow.memo import generate_liquidity_memo

ZERO = Decimal("0.00")


@pytest.mark.parametrize("scenario", CURATED_SCENARIOS, ids=[s.id for s in CURATED_SCENARIOS])
def test_base_case_ties_direct_indirect_and_balance_sheet(scenario):
    res = run_cash_flow_model(scenario)
    assert res.tie_out.passed is True
    assert res.tie_out.operating_diff == ZERO
    assert res.tie_out.investing_diff == ZERO
    assert res.tie_out.financing_diff == ZERO
    assert res.tie_out.ending_cash_diff == ZERO
    assert res.tie_out.opening_bs_diff == ZERO
    assert res.tie_out.ending_bs_diff == ZERO
    assert len(res.weeks) == 13
    assert res.weeks[0].is_actual is True
    assert res.weeks[1].is_actual is True
    assert all(not w.is_actual for w in res.weeks[2:])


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


def test_covenant_stress_breaches_base_and_cures_with_revolver():
    scenario = get_scenario("covenant-stress")
    base = run_cash_flow_model(scenario)
    assert len(base.kpis.covenant_breach_weeks) > 0
    assert base.kpis.min_cash < scenario.covenant_min_cash

    cured = run_cash_flow_model(
        scenario,
        StressLevers(revolver_draw=Decimal("500000.00")),
    )
    assert cured.kpis.covenant_breach_weeks == []
    assert cured.kpis.min_cash >= scenario.covenant_min_cash
    assert cured.tie_out.passed is True


def test_revolver_interest_classified_as_operating_cash_flow_under_asc_230():
    scenario = get_scenario("series-b-saas")
    base = run_cash_flow_model(scenario)
    drawn = run_cash_flow_model(scenario, StressLevers(revolver_draw=Decimal("600000.00")))
    # $600K at 9.00% annual = $4,500/mo paid in W8 & W12 = $9,000 incremental operating cash outflow
    expected_inc_interest = Decimal("9000.00")
    assert drawn.totals.interest_disb - base.totals.interest_disb == expected_inc_interest
    assert drawn.totals.operating_cash_flow - base.totals.operating_cash_flow == -expected_inc_interest
    assert drawn.totals.financing_cash_flow - base.totals.financing_cash_flow == Decimal("600000.00")
    assert drawn.tie_out.passed is True


def test_hybrid_hardware_shows_positive_gaap_net_income_with_negative_operating_cash_flow():
    scenario = get_scenario("hybrid-hardware")
    res = run_cash_flow_model(scenario)
    assert res.kpis.gaap_net_income > ZERO
    assert res.kpis.total_operating_cf < ZERO
    assert res.indirect.wc_inventory < ZERO
    assert res.indirect.wc_gross_ar < ZERO
    assert res.tie_out.passed is True


def test_ar_slip_reduces_direct_cash_and_widens_indirect_ar_delta_identically():
    scenario = get_scenario("series-b-saas")
    base = run_cash_flow_model(scenario)
    slipped = run_cash_flow_model(scenario, StressLevers(ar_slip_weeks=4))
    cash_delta = slipped.totals.ending_cash - base.totals.ending_cash
    ar_wc_delta = slipped.indirect.wc_gross_ar - base.indirect.wc_gross_ar
    assert cash_delta < ZERO
    assert cash_delta == ar_wc_delta
    assert slipped.tie_out.passed is True


def test_variance_and_memo_generation():
    scenario = get_scenario("series-b-saas")
    res = run_cash_flow_model(scenario)
    assert res.variance.timing_variance != ZERO or res.variance.permanent_variance != ZERO
    memo = generate_liquidity_memo(scenario, res)
    assert "PASS ($0.00 variance)" in memo
    assert "Northstar AI" in memo
