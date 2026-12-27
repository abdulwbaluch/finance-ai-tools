from __future__ import annotations

import os
from decimal import Decimal

from .models import CashFlowResult, CashFlowScenario


def _fmt(val: Decimal) -> str:
    neg = val < Decimal("0")
    s = f"${abs(val):,.2f}"
    return f"({s})" if neg else s


def generate_liquidity_memo(scenario: CashFlowScenario, result: CashFlowResult) -> str:
    kpis = result.kpis
    ind = result.indirect
    tie = result.tie_out
    var = result.variance

    covenant = (
        f"PASS (Min cash {_fmt(kpis.min_cash)} in W{kpis.min_cash_week} vs. {_fmt(kpis.covenant_min_cash)} floor)"
        if not kpis.covenant_breach_weeks
        else f"BREACH IN {', '.join(f'W{w}' for w in kpis.covenant_breach_weeks)} "
        f"(Trough {_fmt(kpis.min_cash)} in W{kpis.min_cash_week} vs. {_fmt(kpis.covenant_min_cash)} floor)"
    )

    return "\n".join(
        [
            "# 13-Week Direct & Indirect Cash Flow Controller Memorandum",
            "",
            f"**Entity / Scenario:** {scenario.name}  ",
            f"**Direct <-> Indirect <-> Balance Sheet Tie-Out:** {'PASS ($0.00 variance)' if tie.passed else 'FAIL'}  ",
            "",
            "## Executive Liquidity Summary",
            f"- **Opening Cash:** {_fmt(kpis.starting_cash)}",
            f"- **Week 13 Ending Cash:** {_fmt(kpis.ending_cash)}",
            f"- **Minimum Cash Trough:** {_fmt(kpis.min_cash)} (Week {kpis.min_cash_week})",
            f"- **Covenant Status:** {covenant}",
            f"- **Operating Cash Flow:** {_fmt(kpis.total_operating_cf)} vs. **GAAP Net Income:** {_fmt(kpis.gaap_net_income)} (Gap: {_fmt(kpis.cash_vs_gaap_gap)})",
            "",
            "## Direct vs. Indirect Reconciliation (ASC 230)",
            f"- Operating CF: Direct {_fmt(result.totals.operating_cash_flow)} vs. Indirect {_fmt(ind.operating_cash_flow)} (Diff: {_fmt(tie.operating_diff)})",
            f"- Investing CF: Direct {_fmt(result.totals.investing_cash_flow)} vs. Indirect {_fmt(ind.investing_cash_flow)} (Diff: {_fmt(tie.investing_diff)})",
            f"- Financing CF: Direct {_fmt(result.totals.financing_cash_flow)} vs. Indirect {_fmt(ind.financing_cash_flow)} (Diff: {_fmt(tie.financing_diff)})",
            f"- Ending Cash: Direct {_fmt(result.totals.ending_cash)} vs. Indirect {_fmt(ind.ending_cash)} (Diff: {_fmt(tie.ending_cash_diff)})",
            "",
            "## Weeks 1-2 Actuals vs. Forecast Variance",
            f"- Timing Variance (Self-Reversing): {_fmt(var.timing_variance)}",
            f"- Permanent Variance (Runway Impact): {_fmt(var.permanent_variance)}",
            f"- Forecast Accuracy: {var.forecast_accuracy_pct:.1f}%",
        ]
    )


def draft_board_commentary_optional(
    scenario: CashFlowScenario,
    result: CashFlowResult,
    provider: str = "none",
) -> str:
    """Optional provider-agnostic Board liquidity narrative strictly reading tied JSON output.

    Zero LLM arithmetic: the model receives only verified Decimal totals from run_cash_flow_model().
    """
    if provider == "none":
        return (
            "Deterministic Controller Summary (LLM disabled): "
            f"{scenario.name} finishes Week 13 at {_fmt(result.kpis.ending_cash)} "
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
