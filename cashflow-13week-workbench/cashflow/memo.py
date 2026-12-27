from __future__ import annotations

import os
from decimal import Decimal

from .engine import format_breach_runs
from .models import CashFlowResult, CashFlowScenario

SPEND_LABELS = {
    "normal": "Normal Operating Cadence",
    "defer_ap_2w": "Defer Non-Critical AP (+2 wks)",
    "freeze_hiring_cut_cloud": "Freeze Hiring (W7+) & Cut OpEx (-15%, W6+ AP)",
}

SLIP_LABELS = {0: "0d (0w)", 2: "+14d (+2w)", 4: "+28d (+4w)", 6: "+42d (+6w)"}


def _fmt(val: Decimal) -> str:
    neg = val < Decimal("0")
    s = f"${abs(val):,.2f}"
    return f"({s})" if neg else s


def generate_liquidity_memo(scenario: CashFlowScenario, result: CashFlowResult) -> str:
    kpis = result.kpis
    ind = result.indirect
    tie = result.tie_out
    var = result.variance
    lv = result.levers

    covenant = (
        f"PASS (Min unrestricted cash {_fmt(kpis.min_cash)} in W{kpis.min_cash_week} vs. {_fmt(kpis.covenant_min_cash)} floor)"
        if not kpis.covenant_breach_weeks
        else f"BREACH IN {format_breach_runs(kpis.covenant_breach_weeks)} "
        f"(Trough {_fmt(kpis.min_cash)} in W{kpis.min_cash_week} vs. {_fmt(kpis.covenant_min_cash)} floor)"
    )

    alerts: list[str] = []
    if kpis.asc470_current_reclass_alert:
        alerts.append(
            f"- **ASC 470-10-45-11 Debt Classification Alert:** An unwaived continuous-covenant breach existing at the balance sheet date makes the entire {_fmt(result.ending_bs.debt)} debt facility callable and requires Current Liability reclassification absent a written lender waiver covering >12 months from the balance sheet date."
        )
    if kpis.asc205_going_concern_alert:
        alerts.append(
            "- **ASC 205-40 Going Concern Evaluation Triggered:** Covenant breach and/or <12 months projected runway beyond W13 requires formal evaluation of substantial doubt over the 12 months post-issuance (crediting only probable, committed plans)."
        )
    if kpis.pre_default_draw_blocked:
        pre_w4_label = format_breach_runs([w for w in kpis.covenant_breach_weeks if w <= 3]) or "W0"
        alerts.append(
            f"- **Event of Default Draw Restriction ({pre_w4_label}):** Requested W4 revolver draw ({_fmt(lv.revolver_draw)}) is held at $0.00 funded; lender waiver and No-Default certification required before revolver funding."
        )
    if kpis.min_cash < Decimal("0.00"):
        alerts.append(
            f"- **Unfunded Liquidity Deficit / Bank Overdraft (ASC 210-10):** Projected unrestricted bank cash falls below $0 (trough {_fmt(kpis.min_cash)} in W{kpis.min_cash_week}); operating overdrafts are presented as Current Liabilities under ASC 210-10 and cannot be offset against Restricted Cash."
        )

    lines = [
        "# 13-Week Direct & Indirect Cash Flow Controller Memorandum",
        "",
        f"**Entity / Scenario:** {scenario.name}  ",
        f"**Active Stress Levers:** A/R Slip {SLIP_LABELS[lv.ar_slip_weeks]} | Billings Shock {lv.billings_shock_pct:+d}% | Spend: {SPEND_LABELS[lv.spend_mode]} | Revolver Draw: {_fmt(lv.revolver_draw)}  ",
        f"**Direct <-> Indirect <-> Balance Sheet Tie-Out:** {'PASS ($0.00 variance across all 6 checks)' if tie.passed else 'FAIL'}  ",
        "",
    ]

    if alerts:
        lines.extend(["## Technical Accounting & Covenant Alerts", "", *alerts, ""])

    lines.extend(
        [
            "## Executive Liquidity Summary",
            f"- **Opening Unrestricted Cash (W0):** {_fmt(kpis.starting_cash)} (plus {_fmt(kpis.restricted_cash)} Restricted Cash excluded from covenants)",
            f"- **Week 13 Ending Unrestricted Cash:** {_fmt(kpis.ending_cash)}",
            f"- **Minimum Cash Trough:** {_fmt(kpis.min_cash)} (Week {kpis.min_cash_week})",
            f"- **Covenant Status:** {covenant}",
            f"- **Operating Cash Flow:** {_fmt(kpis.total_operating_cf)} | **Pre-Financing FCF:** {_fmt(kpis.pre_financing_fcf)} | **GAAP Pre-Tax Income:** {_fmt(kpis.gaap_net_income)}",
            "",
            "## Direct vs. Indirect Reconciliation (ASC 230)",
            f"- Operating CF: Direct {_fmt(result.totals.operating_cash_flow)} vs. Indirect {_fmt(ind.operating_cash_flow)} (Diff: {_fmt(tie.operating_diff)})",
            f"- Investing CF (Gross CapEx): Direct {_fmt(result.totals.investing_cash_flow)} vs. Indirect {_fmt(ind.investing_cash_flow)} (Diff: {_fmt(tie.investing_diff)})",
            f"- Financing CF (Gross Proceeds {_fmt(ind.revolver_draw)} / Principal {_fmt(-ind.debt_principal_repaid)}): Direct {_fmt(result.totals.financing_cash_flow)} vs. Indirect {_fmt(ind.financing_cash_flow)} (Diff: {_fmt(tie.financing_diff)})",
            f"- Opening Cash & Restricted Cash (W0): {_fmt(ind.opening_cash_and_restricted)}",
            f"- Ending Cash & Restricted Cash (W13 · ASC 230-10-45-4): {_fmt(ind.ending_cash_and_restricted)} (Diff: {_fmt(tie.ending_cash_diff)})",
            f"- Composition (ASC 230-10-50-8): 1000 Unrestricted Cash {_fmt(ind.ending_cash)} + 1010 Restricted Cash {_fmt(ind.restricted_cash)}",
            "",
            "## Supplemental Disclosures (ASC 230-10-50-2 & 50-3)",
            f"- Cash Paid for Interest (Operating per ASC 230-10-45-17(d)): {_fmt(ind.cash_paid_interest)} (W4/W8/W12 quarterly cash-settled coupon; $0 W13 stub accrual modeled)",
            f"- Cash Paid for Income Taxes: {_fmt(ind.cash_paid_taxes)} (pre-tax basis / $0 tax modeled; production applies ASC 740 & IRC Sec. 172 NOL caps)",
            f"- Non-Cash CapEx in A/P (ASC 230-10-50-3): {_fmt(ind.non_cash_capex_in_ap)}",
            "",
            "## Weeks 1-2 Actuals vs. Forecast Variance",
            f"- W1-W2 Prior Forecast OpCF {_fmt(var.total_w1_w2_forecast_op_cf)} -> Actual OpCF {_fmt(var.total_w1_w2_actual_op_cf)} (Net: {_fmt(var.net_variance)})",
            f"- Timing Variance: {_fmt(var.timing_variance)} | Permanent Variance: {_fmt(var.permanent_variance)}",
            f"- Ex-Timing (Permanent) Accuracy: {var.permanent_accuracy_pct:.1f}% | Total Gross Accuracy: {var.total_w1_w2_gross_accuracy_pct:.1f}%",
            "",
            "## Balance Sheet & Technical Controls Proof",
            f"- Opening Assets = Liab + Equity: {_fmt(result.opening_bs.total_assets)} (Diff: {_fmt(tie.opening_bs_diff)})",
            f"- Ending Assets = Liab + Equity: {_fmt(result.ending_bs.total_assets)} (Diff: {_fmt(tie.ending_bs_diff)})",
            "- Account 1250 tracks unconditional Unbilled Receivables (ASC 606-10-45-4); ASC 326 Credit Loss Provision paired against Gross A/R excluding non-cash write-offs (zero write-offs modeled).",
        ]
    )
    return "\n".join(lines)


def draft_board_commentary_optional(
    scenario: CashFlowScenario,
    result: CashFlowResult,
    provider: str = "none",
) -> str:
    """Optional provider-agnostic Board liquidity narrative strictly reading tied JSON output."""
    if provider == "none":
        return (
            "Deterministic Controller Summary (LLM disabled): "
            f"{scenario.name} finishes Week 13 at {_fmt(result.kpis.ending_cash)} unrestricted cash "
            f"(trough {_fmt(result.kpis.min_cash)} in W{result.kpis.min_cash_week}). "
            f"Direct and Indirect (ASC 230) cash flows tie to {_fmt(result.tie_out.ending_cash_diff)} variance."
        )

    prompt = (
        "You are a Corporate Controller drafting a concise 4-bullet Board liquidity update. "
        "Do NOT compute any new math - cite ONLY the verified numbers below:\n\n"
        + generate_liquidity_memo(scenario, result)
    )

    if provider == "gemini" and os.getenv("GEMINI_API_KEY"):
        from google import genai  # type: ignore

        client = genai.Client()
        resp = client.models.generate_content(model="gemini-2.5-flash", contents=prompt)
        return resp.text or ""
    if provider == "openai" and os.getenv("OPENAI_API_KEY"):
        from openai import OpenAI  # type: ignore

        client = OpenAI()
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            messages=[{"role": "user", "content": prompt}],
            temperature=0.2,
        )
        return resp.choices[0].message.content or ""
    if provider == "anthropic" and os.getenv("ANTHROPIC_API_KEY"):
        import anthropic  # type: ignore

        client = anthropic.Anthropic()
        msg = client.messages.create(
            model="claude-3-5-haiku-latest",
            max_tokens=500,
            messages=[{"role": "user", "content": prompt}],
        )
        return msg.content[0].text if msg.content else ""

    return (
        f"API key for '{provider}' not configured in environment. "
        "Falling back to deterministic Controller summary:\n\n"
        + generate_liquidity_memo(scenario, result)
    )
