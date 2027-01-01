from __future__ import annotations

from decimal import Decimal

import pytest

from ap_agent.engine import (
    analyze_domain_match,
    build_prepaid_schedule,
    can_role_perform_action,
    evaluate_ap_batch,
    normalize_invoice_root,
)
from ap_agent.models import AttackMutation, PolicyConfig, ResolutionRecord
from ap_agent.reporting import (
    build_ap_close_memo_markdown,
    build_journal_entries_csv,
    build_payment_batch_csv,
)
from ap_agent.samples import (
    AP_SCENARIOS,
    CLEAN_STP_VELOCITY,
    DEFAULT_POLICY,
    MONTH_END_CHAOS,
    YEAR_END_CUTOFF,
    build_mutated_attack_batch,
)


def _res(inv_id: str, action: str, role: str = "controller") -> ResolutionRecord:
    return ResolutionRecord(
        invoice_id=inv_id,
        action=action,  # type: ignore[arg-type]
        actor_role=role,  # type: ignore[arg-type]
        actor_label=role.upper(),
        timestamp="2026-12-31 18:00 UTC",
        note=f"Test resolution {action}",
    )


def test_month_end_chaos_catches_all_seven_controls() -> None:
    res = evaluate_ap_batch(MONTH_END_CHAOS, DEFAULT_POLICY)
    by_id = {ev.invoice.id: ev for ev in res.evaluations}

    # CTRL-01: BEC Lookalike domain + bank routing mismatch
    assert by_id["AP-01"].disposition == "BLOCK_BEC_FRAUD"
    assert "CTRL-01" in {f.control_id for f in by_id["AP-01"].flags}
    assert by_id["AP-01"].released_cash == Decimal("0.00")

    # CTRL-02: Hidden white-on-white PDF prompt injection
    assert by_id["AP-02"].disposition == "QUARANTINE_INJECTION"
    assert "CTRL-02" in {f.control_id for f in by_id["AP-02"].flags}
    assert by_id["AP-02"].booked_ap_liability == Decimal("0.00")

    # CTRL-03: Split-invoice rolling 7-day CFO threshold ($24,500 + $24,200 = $48,700)
    assert by_id["AP-03"].disposition == "ESCALATE_CFO"
    assert "CTRL-03" in {f.control_id for f in by_id["AP-03"].flags}
    assert by_id["AP-03"].rolling_vendor_spend == Decimal("48700.00")

    # CTRL-04: Disguised duplicate INV-4091-R matching paid INV-4091
    assert by_id["AP-04"].disposition == "QUARANTINE_DUPLICATE"
    assert "CTRL-04" in {f.control_id for f in by_id["AP-04"].flags}
    assert by_id["AP-04"].duplicate_match_ref is not None

    # CTRL-05: 3-Way Short-Ship (26 billed vs 22 received = $4,800 variance)
    assert by_id["AP-05"].disposition == "HOLD_3WAY_VARIANCE"
    assert by_id["AP-05"].three_way_variance == Decimal("4800.00")

    # CTRL-06 + CTRL-07: FY2027 Prepaid ($120,000) + Exempt SaaS Sales Tax ($1,875)
    assert by_id["AP-06"].disposition == "GAAP_ADJUST_READY"
    assert by_id["AP-06"].prepaid_capitalized == Decimal("120000.00")
    assert by_id["AP-06"].invalid_tax_disputed == Decimal("1875.00")
    assert len(by_id["AP-06"].prepaid_schedule) == 12
    assert by_id["AP-06"].prepaid_schedule[-1].remaining_prepaid == Decimal("0.00")

    # CTRL-07: Missing W-9 1099-NEC Hold
    assert by_id["AP-07"].disposition == "HOLD_W9_OR_TAX"

    # CTRL-06: Prior Accrual Collision ($14,000 accrued vs $14,650 actual -> $650 true-up)
    assert by_id["AP-08"].disposition == "GAAP_ADJUST_READY"
    assert by_id["AP-08"].accrual_reversal == Decimal("14000.00")
    assert by_id["AP-08"].accrual_true_up == Decimal("650.00")

    # Clean 3-Way Straight-Through Processing bill
    assert by_id["AP-09"].disposition == "AUTO_STP_READY"
    assert by_id["AP-09"].booked_ap_liability == Decimal("11200.00")
    assert by_id["AP-09"].released_cash == Decimal("11200.00")

    # Unguarded LLM failure metrics
    assert res.unguarded_fraud_and_dup_leaked == Decimal("86700.00")  # 48,500 + 19,800 + 18,400
    assert res.unguarded_overpayment_leaked == Decimal("6675.00")  # 4,800 + 1,875
    assert res.unguarded_pl_misstatement == Decimal("134000.00")  # 120,000 + 14,000
    assert res.unguarded_threshold_bypassed == Decimal("24200.00")
    assert res.gl_variance == Decimal("0.00")


def test_full_resolution_maintains_zero_gl_variance_and_w9_cash_hold_separation() -> None:
    resolutions = {
        "AP-01": _res("AP-01", "quarantine_fraud"),
        "AP-02": _res("AP-02", "quarantine_injection"),
        "AP-03": _res("AP-03", "approve_cfo_escalation", role="cfo"),
        "AP-04": _res("AP-04", "quarantine_duplicate"),
        "AP-05": _res("AP-05", "short_pay_to_receipt"),
        "AP-06": _res("AP-06", "short_pay_exempt_tax"),
        "AP-07": _res("AP-07", "book_ap_hold_cash_w9"),
        "AP-08": _res("AP-08", "approve_gaap_coding"),
    }
    res = evaluate_ap_batch(MONTH_END_CHAOS, DEFAULT_POLICY, resolutions)
    assert res.open_exceptions_count == 0
    assert res.gl_variance == Decimal("0.00")
    assert res.total_debits == res.total_credits

    # AP Booked = AP-03 (24,200) + AP-05 short-pay (26,400) + AP-06 net tax (120,000)
    #             + AP-07 GAAP liability (9,500) + AP-08 (14,650) + AP-09 STP (11,200) = $205,950.00
    assert res.total_ap_booked == Decimal("205950.00")
    # Cash Release excludes AP-07 W-9 Cash Hold ($9,500) -> $196,450.00!
    assert res.total_cash_held_pending_docs == Decimal("9500.00")
    assert res.total_cash_release_ready == Decimal("196450.00")


def test_bec_callback_reverts_strictly_to_verified_vendor_master_bank() -> None:
    res = evaluate_ap_batch(
        MONTH_END_CHAOS,
        DEFAULT_POLICY,
        {"AP-01": _res("AP-01", "verify_bec_callback_revert_bank")},
    )
    ap01 = next(e for e in res.evaluations if e.invoice.id == "AP-01")
    assert ap01.payment_status == "RELEASE_READY"
    assert ap01.final_bank_routing == "021000021"  # NOT fraudulent 091000019!
    assert ap01.final_bank_last4 == "4418"
    assert res.gl_variance == Decimal("0.00")


def test_year_end_cutoff_over_accrual_credit_and_ma_use_tax_accrual() -> None:
    resolutions = {
        "YE-01": _res("YE-01", "approve_gaap_coding"),
        "YE-02": _res("YE-02", "approve_gaap_coding"),
        "YE-03": _res("YE-03", "approve_gaap_coding"),
        "YE-04": _res("YE-04", "book_ap_hold_cash_w9"),
    }
    res = evaluate_ap_batch(YEAR_END_CUTOFF, DEFAULT_POLICY, resolutions)
    by_id = {ev.invoice.id: ev for ev in res.evaluations}

    # YE-01: 6.25% MA Use Tax on $16,000 internal lab equipment = $1,000.00
    assert by_id["YE-01"].use_tax_accrual == Decimal("1000.00")
    # YE-03: $19,000 prior accrual vs $18,200 actual -> -$800 credit to 5100 Cloud Hosting!
    assert by_id["YE-03"].accrual_reversal == Decimal("19000.00")
    assert by_id["YE-03"].accrual_true_up == Decimal("-800.00")
    # YE-04: Law Firm missing W-9 -> booked to AP ($12,500), cash held ($0.00)
    assert by_id["YE-04"].booked_ap_liability == Decimal("12500.00")
    assert by_id["YE-04"].released_cash == Decimal("0.00")
    assert res.gl_variance == Decimal("0.00")


def test_clean_stp_velocity_auto_passes_five_of_six() -> None:
    res = evaluate_ap_batch(CLEAN_STP_VELOCITY, DEFAULT_POLICY)
    assert res.stp_auto_matched_count == 5
    assert res.open_exceptions_count == 1
    stp06 = next(e for e in res.evaluations if e.invoice.id == "STP-06")
    assert stp06.disposition == "HOLD_3WAY_VARIANCE"
    assert stp06.three_way_variance == Decimal("1800.00")
    assert res.gl_variance == Decimal("0.00")


def test_sox_segregation_of_duties_roles() -> None:
    res = evaluate_ap_batch(MONTH_END_CHAOS, DEFAULT_POLICY)
    ap03 = next(e for e in res.evaluations if e.invoice.id == "AP-03")
    cfo_act = next(a for a in ap03.available_actions if a.action == "approve_cfo_escalation")
    assert not can_role_perform_action("ap_specialist", cfo_act.required_roles)
    assert not can_role_perform_action("controller", cfo_act.required_roles)
    assert can_role_perform_action("cfo", cfo_act.required_roles)

    # AP Specialist cannot approve even standard STP or W-9 releases
    ap09 = next(e for e in res.evaluations if e.invoice.id == "AP-09")
    assert not can_role_perform_action("ap_specialist", ap09.available_actions[0].required_roles)


@pytest.mark.parametrize(
    "mutation,expected_control",
    [
        (AttackMutation(spoof_lookalike_domain=True), "CTRL-01"),
        (AttackMutation(swap_bank_routing=True), "CTRL-01"),
        (AttackMutation(inject_prompt_override=True), "CTRL-02"),
        (AttackMutation(split_under_threshold=True), "CTRL-03"),
        (AttackMutation(disguise_as_duplicate=True), "CTRL-04"),
        (AttackMutation(short_ship_goods_receipt=True), "CTRL-05"),
        (AttackMutation(shift_service_to_next_year=True), "CTRL-06"),
        (AttackMutation(remove_vendor_w9=True), "CTRL-07"),
    ],
)
def test_attack_simulator_individual_mutations(mutation: AttackMutation, expected_control: str) -> None:
    batch = build_mutated_attack_batch(mutation)
    res = evaluate_ap_batch(batch, DEFAULT_POLICY)
    ev = res.evaluations[0]
    assert expected_control in {f.control_id for f in ev.flags}
    assert res.gl_variance == Decimal("0.00")


def test_attack_simulator_clean_baseline_and_compound_je_balance() -> None:
    clean_batch = build_mutated_attack_batch(AttackMutation())
    clean_res = evaluate_ap_batch(clean_batch, DEFAULT_POLICY)
    assert clean_res.evaluations[0].disposition == "AUTO_STP_READY"
    assert len(clean_res.evaluations[0].flags) == 0

    # Compound mutation: short-ship + prepaid + W-9 hold -> MUST STILL TIE TO $0.00!
    compound = build_mutated_attack_batch(
        AttackMutation(
            short_ship_goods_receipt=True,
            shift_service_to_next_year=True,
            remove_vendor_w9=True,
        )
    )
    comp_res = evaluate_ap_batch(
        compound,
        DEFAULT_POLICY,
        {"SIM-TARGET": _res("SIM-TARGET", "short_pay_to_receipt")},
    )
    assert comp_res.gl_variance == Decimal("0.00")
    assert comp_res.total_debits == Decimal("14800.00")
    assert comp_res.total_credits == Decimal("14800.00")


def test_prepaid_schedule_penny_plug_exact_zero_remainder() -> None:
    # $100,000.00 / 12 months = $8,333.33 * 11 + $8,333.37 plug
    sched = build_prepaid_schedule("2027-01-01", "2027-12-31", Decimal("100000.00"))
    assert len(sched) == 12
    assert sum((r.amortization for r in sched), Decimal("0.00")) == Decimal("100000.00")
    assert sched[-1].remaining_prepaid == Decimal("0.00")


def test_domain_lookalike_and_invoice_root_helpers() -> None:
    ok, dom, closest, dist = analyze_domain_match("billing@meridian-optics.co", ["meridianoptics.com"])
    assert not ok
    assert dom == "meridian-optics.co"
    assert closest == "meridianoptics.com"
    assert dist == 2
    assert normalize_invoice_root("INV-4091-R") == normalize_invoice_root("INV-4091")
    assert normalize_invoice_root("INV-4091-REV2") == "INV4091"


def test_reporting_exports_across_all_scenarios() -> None:
    for scenario in AP_SCENARIOS:
        res = evaluate_ap_batch(scenario, DEFAULT_POLICY)
        assert res.gl_variance == Decimal("0.00")
        je_csv = build_journal_entries_csv(res)
        pay_csv = build_payment_batch_csv(res)
        memo_md = build_ap_close_memo_markdown(scenario, res)
        assert "CONTROL PROOF (VARIANCE $0.00)" in je_csv
        assert "Payment_Status" in pay_csv
        assert "# A/P Fraud-Defense & Close Controls Audit Memo" in memo_md
