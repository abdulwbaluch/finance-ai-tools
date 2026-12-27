from __future__ import annotations

from decimal import Decimal, ROUND_HALF_UP

from .models import (
    BalanceSheetSnapshot,
    CashFlowResult,
    CashFlowScenario,
    CashFlowTieOut,
    DirectWeekRow,
    IndirectCashFlow,
    LiquidityKpis,
    OpeningBalanceSheet,
    StressLevers,
    VarianceSummary,
    VarianceSummaryItem,
    WeeklyEventInput,
)

PENNY = Decimal("0.01")
ZERO = Decimal("0.00")


def _q(val: Decimal) -> Decimal:
    return val.quantize(PENNY, rounding=ROUND_HALF_UP)


def scale_half_up(amount: Decimal, numerator: int, denominator: int) -> Decimal:
    if amount == ZERO or numerator == 0:
        return ZERO
    return _q((amount * Decimal(numerator)) / Decimal(denominator))


def format_breach_runs(weeks: list[int]) -> str:
    if not weeks:
        return ""
    runs: list[str] = []
    start = prev = weeks[0]
    for w in weeks[1:]:
        if w == prev + 1:
            prev = w
        else:
            runs.append(f"W{start}" if start == prev else f"W{start}-W{prev}")
            start = prev = w
    runs.append(f"W{start}" if start == prev else f"W{start}-W{prev}")
    return ", ".join(runs)


def _build_bs_snapshot(bs: OpeningBalanceSheet) -> BalanceSheetSnapshot:
    net_ar = bs.gross_ar - bs.allowance
    total_cash_and_restricted = bs.cash + bs.restricted_cash
    total_assets = (
        total_cash_and_restricted
        + net_ar
        + bs.unbilled_ar
        + bs.inventory
        + bs.prepaid
        + bs.fixed_assets_net
    )
    total_liabilities = bs.ap + bs.accrued_payroll + bs.deferred_rev + bs.debt
    total_equity = bs.apic + bs.retained_earnings
    balance_diff = total_assets - (total_liabilities + total_equity)
    return BalanceSheetSnapshot(
        **bs.model_dump(),
        net_ar=net_ar,
        total_cash_and_restricted=total_cash_and_restricted,
        total_assets=total_assets,
        total_liabilities=total_liabilities,
        total_equity=total_equity,
        balance_diff=balance_diff,
    )


def _compute_variance(
    scenario: CashFlowScenario,
    direct_weeks: list[DirectWeekRow],
) -> VarianceSummary:
    actual_weeks = [w for w in direct_weeks if w.is_actual]
    w1_w2_actual_receipts = sum((w.total_receipts for w in actual_weeks), ZERO)
    w1_w2_actual_disb = sum((w.total_operating_disb for w in actual_weeks), ZERO)
    w1_w2_actual_op_cf = w1_w2_actual_receipts - w1_w2_actual_disb

    items: list[VarianceSummaryItem] = []
    timing_variance = ZERO
    permanent_variance = ZERO
    sum_abs_perm = ZERO
    receipt_fcst_adj = ZERO
    disb_fcst_adj = ZERO

    for item in scenario.variance_items:
        raw_diff = item.actual - item.forecast
        var = raw_diff if item.category == "Receipts" else -raw_diff
        items.append(VarianceSummaryItem(**item.model_dump(), variance=var))
        if item.variance_type == "timing":
            timing_variance += var
        else:
            permanent_variance += var
            sum_abs_perm += abs(var)
        if item.category == "Receipts":
            receipt_fcst_adj += item.forecast - item.actual
        else:
            disb_fcst_adj += item.forecast - item.actual

    net_variance = timing_variance + permanent_variance
    w1_w2_fcst_op_cf = w1_w2_actual_op_cf - net_variance
    w1_w2_fcst_gross = abs(w1_w2_actual_receipts + receipt_fcst_adj) + abs(
        w1_w2_actual_disb + disb_fcst_adj
    )

    if w1_w2_fcst_gross > ZERO:
        perm_acc = float((Decimal("1") - (sum_abs_perm / w1_w2_fcst_gross)) * Decimal("100"))
        gross_acc = float(
            (Decimal("1") - ((abs(timing_variance) + sum_abs_perm) / w1_w2_fcst_gross))
            * Decimal("100")
        )
        perm_pct = max(0.0, min(100.0, round(perm_acc, 1)))
        gross_pct = max(0.0, min(100.0, round(gross_acc, 1)))
    else:
        perm_pct = 100.0
        gross_pct = 100.0

    return VarianceSummary(
        items=items,
        total_w1_w2_actual_op_cf=w1_w2_actual_op_cf,
        total_w1_w2_forecast_op_cf=w1_w2_fcst_op_cf,
        total_w1_w2_forecast_gross_volume=w1_w2_fcst_gross,
        net_variance=net_variance,
        timing_variance=timing_variance,
        permanent_variance=permanent_variance,
        permanent_accuracy_pct=perm_pct,
        total_w1_w2_gross_accuracy_pct=gross_pct,
    )


def run_cash_flow_model(
    scenario: CashFlowScenario,
    levers: StressLevers | None = None,
) -> CashFlowResult:
    """Deterministic 13-week Direct & Indirect (ASC 230) cash flow engine.

    Matches the browser TypeScript engine to 0.00 cents across every scenario
    and stress lever combination.
    """
    active_levers = levers or StressLevers()
    shock_delta = max(-30, min(20, int(active_levers.billings_shock_pct)))
    shock_factor = 100 + shock_delta
    slip = active_levers.ar_slip_weeks
    draw = min(scenario.revolver_capacity, max(ZERO, _q(active_levers.revolver_draw)))

    stressed: list[WeeklyEventInput] = [w.model_copy(deep=True) for w in scenario.weeks]

    # 1a. Billings shock % on forecast weeks (W3..W13):
    # - New billings & monthly Stripe scale W3..W13
    # - Enterprise A/R receipts scale W7..W13 (Net-30 lag)
    # - In-quarter SaaS revenue ramps gradually (0% at idx=1 -> 20% of shock by W13)
    if shock_delta != 0:
        for i, w in enumerate(stressed):
            if w.is_actual:
                continue
            w.new_billings_to_deferred = scale_half_up(w.new_billings_to_deferred, shock_factor, 100)
            w.smb_stripe_collected = scale_half_up(w.smb_stripe_collected, shock_factor, 100)
            if w.week >= 7:
                w.enterprise_ar_collected = scale_half_up(w.enterprise_ar_collected, shock_factor, 100)
            rev_delta_pct = int((shock_delta * (i - 1) * 20) / 1100)
            if rev_delta_pct != 0:
                w.recognized_saas_rev = scale_half_up(w.recognized_saas_rev, 100 + rev_delta_pct, 100)

    # 1b. Enterprise A/R collection slip on forecast weeks (W3..W13)
    if slip > 0:
        shifted_ent = [ZERO] * 13
        for i, w in enumerate(stressed):
            if w.is_actual:
                shifted_ent[i] = w.enterprise_ar_collected
            else:
                target = i + slip
                if target < 13:
                    shifted_ent[target] += w.enterprise_ar_collected
        for i, w in enumerate(stressed):
            if not w.is_actual:
                w.enterprise_ar_collected = shifted_ent[i]

    # 1c. Spend & AP conservation on forecast weeks
    if active_levers.spend_mode == "defer_ap_2w":
        shifted_disc = [ZERO] * 13
        for i, w in enumerate(stressed):
            if w.is_actual:
                shifted_disc[i] = w.discretionary_vendor_ap_paid
            else:
                target = i + 2
                if target < 13:
                    shifted_disc[target] += w.discretionary_vendor_ap_paid
        for i, w in enumerate(stressed):
            if not w.is_actual:
                w.discretionary_vendor_ap_paid = shifted_disc[i]
    elif active_levers.spend_mode == "freeze_hiring_cut_cloud":
        for w in stressed:
            if w.is_actual:
                continue
            if w.week >= 7:
                w.payroll_expense = scale_half_up(w.payroll_expense, 92, 100)
                w.payroll_cash_paid = scale_half_up(w.payroll_cash_paid, 92, 100)
            w.critical_vendor_expense = scale_half_up(w.critical_vendor_expense, 85, 100)
            w.discretionary_vendor_expense = scale_half_up(w.discretionary_vendor_expense, 85, 100)
            if w.week >= 6:
                w.critical_vendor_ap_paid = scale_half_up(w.critical_vendor_ap_paid, 85, 100)
                w.discretionary_vendor_ap_paid = scale_half_up(
                    w.discretionary_vendor_ap_paid, 85, 100
                )

    opening_bs = _build_bs_snapshot(scenario.opening_bs)
    cur_cash = opening_bs.cash
    cur_restricted = opening_bs.restricted_cash
    cur_gross_ar = opening_bs.gross_ar
    cur_allowance = opening_bs.allowance
    cur_unbilled = opening_bs.unbilled_ar
    cur_inventory = opening_bs.inventory
    cur_prepaid = opening_bs.prepaid
    cur_fixed_assets = opening_bs.fixed_assets_net
    cur_ap = opening_bs.ap
    cur_accrued_payroll = opening_bs.accrued_payroll
    cur_deferred_rev = opening_bs.deferred_rev
    cur_debt = opening_bs.debt
    cur_apic = opening_bs.apic
    cur_retained_earnings = opening_bs.retained_earnings

    total_rev = ZERO
    total_cogs = ZERO
    total_opex = ZERO
    total_interest_exp = ZERO
    total_da = ZERO
    total_sbc = ZERO
    total_bad_debt = ZERO

    pre_w4_breach = opening_bs.cash < scenario.covenant_min_cash
    pre_default_blocked = False
    effective_draw = ZERO
    monthly_revolver_interest = ZERO

    direct_weeks: list[DirectWeekRow] = []

    for w in stressed:
        open_cash = cur_cash
        if w.week == 4 and draw > ZERO:
            if pre_w4_breach:
                pre_default_blocked = True
                effective_draw = ZERO
                monthly_revolver_interest = ZERO
            else:
                effective_draw = draw
                monthly_revolver_interest = scale_half_up(
                    effective_draw, scenario.revolver_annual_rate_bps, 120_000
                )

        revolver_draw_week = effective_draw if w.week == 4 else ZERO
        inc_interest = monthly_revolver_interest if w.week in (8, 12) else ZERO
        cash_interest_week = w.interest_cash_paid + inc_interest

        total_receipts = w.enterprise_ar_collected + w.smb_stripe_collected
        total_op_disb = (
            w.payroll_cash_paid
            + w.critical_vendor_ap_paid
            + w.discretionary_vendor_ap_paid
            + w.oem_ap_paid
            + w.prepaid_cash_paid
            + cash_interest_week
        )
        op_cf = total_receipts - total_op_disb
        inv_cf = -w.capex_cash_paid
        fin_cf = revolver_draw_week - w.debt_principal_repaid
        net_change = op_cf + inv_cf + fin_cf
        end_cash = open_cash + net_change
        headroom = end_cash - scenario.covenant_min_cash
        if w.week <= 3 and end_cash < scenario.covenant_min_cash:
            pre_w4_breach = True

        direct_weeks.append(
            DirectWeekRow(
                week=w.week,
                week_ending=w.week_ending,
                is_actual=w.is_actual,
                opening_cash=open_cash,
                enterprise_receipts=w.enterprise_ar_collected,
                smb_stripe_receipts=w.smb_stripe_collected,
                total_receipts=total_receipts,
                payroll_disb=w.payroll_cash_paid,
                critical_vendor_disb=w.critical_vendor_ap_paid,
                discretionary_ap_disb=w.discretionary_vendor_ap_paid,
                oem_inventory_disb=w.oem_ap_paid,
                prepaid_disb=w.prepaid_cash_paid,
                interest_disb=cash_interest_week,
                total_operating_disb=total_op_disb,
                operating_cash_flow=op_cf,
                investing_cash_flow=inv_cf,
                revolver_draw=revolver_draw_week,
                debt_principal=w.debt_principal_repaid,
                financing_cash_flow=fin_cf,
                net_cash_change=net_change,
                ending_cash=end_cash,
                covenant_headroom=headroom,
                is_covenant_breach=end_cash < scenario.covenant_min_cash,
            )
        )

        week_rev = w.recognized_saas_rev + w.recognized_hardware_rev + w.unbilled_accrued
        week_cogs = w.hardware_cogs
        week_opex = (
            w.payroll_expense
            + w.critical_vendor_expense
            + w.discretionary_vendor_expense
            + w.prepaid_amortized
            + w.depreciation_amort
            + w.sbc_expense
            + w.bad_debt_provision
        )
        week_ni = week_rev - week_cogs - week_opex - cash_interest_week

        total_rev += week_rev
        total_cogs += week_cogs
        total_opex += week_opex
        total_interest_exp += cash_interest_week
        total_da += w.depreciation_amort
        total_sbc += w.sbc_expense
        total_bad_debt += w.bad_debt_provision

        cur_cash = end_cash
        cur_gross_ar += (
            w.new_billings_to_deferred + w.recognized_hardware_rev + w.unbilled_billed - total_receipts
        )
        cur_allowance += w.bad_debt_provision
        cur_unbilled += w.unbilled_accrued - w.unbilled_billed
        cur_inventory += w.inventory_purchased - w.hardware_cogs
        cur_prepaid += w.prepaid_cash_paid - w.prepaid_amortized
        cur_fixed_assets += w.capex_cash_paid - w.depreciation_amort

        cur_ap += (
            w.critical_vendor_expense
            + w.discretionary_vendor_expense
            + w.inventory_purchased
            - (w.critical_vendor_ap_paid + w.discretionary_vendor_ap_paid + w.oem_ap_paid)
        )
        cur_accrued_payroll += w.payroll_expense - w.payroll_cash_paid
        cur_deferred_rev += w.new_billings_to_deferred - w.recognized_saas_rev
        cur_debt += revolver_draw_week - w.debt_principal_repaid

        cur_apic += w.sbc_expense
        cur_retained_earnings += week_ni

    ending_bs = _build_bs_snapshot(
        OpeningBalanceSheet(
            cash=cur_cash,
            restricted_cash=cur_restricted,
            gross_ar=cur_gross_ar,
            allowance=cur_allowance,
            unbilled_ar=cur_unbilled,
            inventory=cur_inventory,
            prepaid=cur_prepaid,
            fixed_assets_net=cur_fixed_assets,
            ap=cur_ap,
            accrued_payroll=cur_accrued_payroll,
            deferred_rev=cur_deferred_rev,
            debt=cur_debt,
            apic=cur_apic,
            retained_earnings=cur_retained_earnings,
        )
    )

    last_w = direct_weeks[-1]
    totals = DirectWeekRow(
        week=0,
        week_ending="13-Wk Total",
        is_actual=False,
        opening_cash=opening_bs.cash,
        enterprise_receipts=sum((r.enterprise_receipts for r in direct_weeks), ZERO),
        smb_stripe_receipts=sum((r.smb_stripe_receipts for r in direct_weeks), ZERO),
        total_receipts=sum((r.total_receipts for r in direct_weeks), ZERO),
        payroll_disb=sum((r.payroll_disb for r in direct_weeks), ZERO),
        critical_vendor_disb=sum((r.critical_vendor_disb for r in direct_weeks), ZERO),
        discretionary_ap_disb=sum((r.discretionary_ap_disb for r in direct_weeks), ZERO),
        oem_inventory_disb=sum((r.oem_inventory_disb for r in direct_weeks), ZERO),
        prepaid_disb=sum((r.prepaid_disb for r in direct_weeks), ZERO),
        interest_disb=sum((r.interest_disb for r in direct_weeks), ZERO),
        total_operating_disb=sum((r.total_operating_disb for r in direct_weeks), ZERO),
        operating_cash_flow=sum((r.operating_cash_flow for r in direct_weeks), ZERO),
        investing_cash_flow=sum((r.investing_cash_flow for r in direct_weeks), ZERO),
        revolver_draw=sum((r.revolver_draw for r in direct_weeks), ZERO),
        debt_principal=sum((r.debt_principal for r in direct_weeks), ZERO),
        financing_cash_flow=sum((r.financing_cash_flow for r in direct_weeks), ZERO),
        net_cash_change=sum((r.net_cash_change for r in direct_weeks), ZERO),
        ending_cash=last_w.ending_cash,
        covenant_headroom=last_w.covenant_headroom,
        is_covenant_breach=last_w.is_covenant_breach,
    )

    # Independent Indirect Statement of Cash Flows (ASC 230) with gross Investing & Financing
    gross_profit = total_rev - total_cogs
    gaap_ni = gross_profit - total_opex - total_interest_exp
    total_non_cash = total_da + total_sbc + total_bad_debt

    wc_gross_ar = -(ending_bs.gross_ar - opening_bs.gross_ar)
    wc_unbilled_ar = -(ending_bs.unbilled_ar - opening_bs.unbilled_ar)
    wc_inventory = -(ending_bs.inventory - opening_bs.inventory)
    wc_prepaid = -(ending_bs.prepaid - opening_bs.prepaid)
    wc_ap = ending_bs.ap - opening_bs.ap
    wc_accrued_payroll = ending_bs.accrued_payroll - opening_bs.accrued_payroll
    wc_deferred_rev = ending_bs.deferred_rev - opening_bs.deferred_rev
    total_wc = (
        wc_gross_ar
        + wc_unbilled_ar
        + wc_inventory
        + wc_prepaid
        + wc_ap
        + wc_accrued_payroll
        + wc_deferred_rev
    )

    ind_op = gaap_ni + total_non_cash + total_wc
    capex_paid = ending_bs.fixed_assets_net - opening_bs.fixed_assets_net + total_da
    ind_inv = -capex_paid
    ind_fin = ending_bs.debt - opening_bs.debt
    gross_fin_diff = (totals.revolver_draw - totals.debt_principal) - ind_fin
    ind_net = ind_op + ind_inv + ind_fin
    ind_end_cash = opening_bs.cash + ind_net

    indirect = IndirectCashFlow(
        total_revenue=total_rev,
        total_cogs=total_cogs,
        gross_profit=gross_profit,
        total_opex=total_opex,
        interest_expense=total_interest_exp,
        gaap_net_income=gaap_ni,
        depreciation_amort=total_da,
        sbc_expense=total_sbc,
        bad_debt_provision=total_bad_debt,
        total_non_cash=total_non_cash,
        wc_gross_ar=wc_gross_ar,
        wc_unbilled_ar=wc_unbilled_ar,
        wc_inventory=wc_inventory,
        wc_prepaid=wc_prepaid,
        wc_ap=wc_ap,
        wc_accrued_payroll=wc_accrued_payroll,
        wc_deferred_rev=wc_deferred_rev,
        total_working_capital=total_wc,
        operating_cash_flow=ind_op,
        capex_cash_paid=capex_paid,
        investing_cash_flow=ind_inv,
        revolver_draw=totals.revolver_draw,
        debt_principal_repaid=totals.debt_principal,
        financing_cash_flow=ind_fin,
        net_cash_change=ind_net,
        opening_cash=opening_bs.cash,
        ending_cash=ind_end_cash,
        restricted_cash=cur_restricted,
        opening_cash_and_restricted=opening_bs.total_cash_and_restricted,
        ending_cash_and_restricted=ending_bs.total_cash_and_restricted,
        cash_paid_interest=totals.interest_disb,
        cash_paid_taxes=ZERO,
        non_cash_capex_in_ap=ZERO,
    )

    op_diff = totals.operating_cash_flow - indirect.operating_cash_flow
    inv_diff = totals.investing_cash_flow - indirect.investing_cash_flow
    fin_diff = (totals.financing_cash_flow - indirect.financing_cash_flow) + gross_fin_diff
    end_diff = totals.ending_cash - indirect.ending_cash
    tie_out = CashFlowTieOut(
        operating_diff=op_diff,
        investing_diff=inv_diff,
        financing_diff=fin_diff,
        ending_cash_diff=end_diff,
        opening_bs_diff=opening_bs.balance_diff,
        ending_bs_diff=ending_bs.balance_diff,
        passed=(
            op_diff == ZERO
            and inv_diff == ZERO
            and fin_diff == ZERO
            and end_diff == ZERO
            and opening_bs.balance_diff == ZERO
            and ending_bs.balance_diff == ZERO
        ),
    )

    min_row = min(direct_weeks, key=lambda r: r.ending_cash)
    breach_weeks = [r.week for r in direct_weeks if r.is_covenant_breach]

    pre_fin_fcf = totals.operating_cash_flow + totals.investing_cash_flow - totals.debt_principal
    avg_weekly_burn = _q(pre_fin_fcf / Decimal("13"))
    runway_weeks = (
        max(0, int((last_w.ending_cash / abs(avg_weekly_burn)).to_integral_value(rounding=ROUND_HALF_UP)))
        if avg_weekly_burn < ZERO
        else None
    )
    total_runway_w0 = None if runway_weeks is None else 13 + runway_weeks

    asc470_alert = len(breach_weeks) > 0 and ending_bs.debt > ZERO
    # ASC 205-40-50-1 evaluates >= 12 months forward from issuance (post-W13 runway < 52 wks)
    asc205_alert = asc470_alert or (runway_weeks is not None and runway_weeks < 52)

    return CashFlowResult(
        scenario_id=scenario.id,
        levers=StressLevers(
            ar_slip_weeks=active_levers.ar_slip_weeks,
            billings_shock_pct=shock_delta,
            spend_mode=active_levers.spend_mode,
            revolver_draw=draw,
        ),
        weeks=direct_weeks,
        totals=totals,
        indirect=indirect,
        opening_bs=opening_bs,
        ending_bs=ending_bs,
        tie_out=tie_out,
        variance=_compute_variance(scenario, direct_weeks),
        kpis=LiquidityKpis(
            starting_cash=opening_bs.cash,
            ending_cash=last_w.ending_cash,
            restricted_cash=cur_restricted,
            min_cash=min_row.ending_cash,
            min_cash_week=min_row.week,
            covenant_min_cash=scenario.covenant_min_cash,
            covenant_breach_weeks=breach_weeks,
            pre_default_draw_blocked=pre_default_blocked,
            asc470_current_reclass_alert=asc470_alert,
            asc205_going_concern_alert=asc205_alert,
            total_operating_cf=totals.operating_cash_flow,
            pre_financing_fcf=pre_fin_fcf,
            gaap_net_income=gaap_ni,
            cash_vs_gaap_gap=totals.operating_cash_flow - gaap_ni,
            avg_weekly_net_burn=avg_weekly_burn,
            implied_runway_weeks=runway_weeks,
            total_runway_from_w0_weeks=total_runway_w0,
        ),
    )
