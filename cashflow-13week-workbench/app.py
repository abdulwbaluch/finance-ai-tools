from __future__ import annotations

from decimal import Decimal

import pandas as pd
import streamlit as st

from cashflow import CURATED_SCENARIOS, StressLevers, get_scenario, run_cash_flow_model
from cashflow.engine import format_breach_runs
from cashflow.memo import draft_board_commentary_optional, generate_liquidity_memo

st.set_page_config(page_title="13-Week Direct & Indirect Cash Flow Workbench", layout="wide")
st.title("13-Week Direct & Indirect Cash Flow Workbench")
st.caption(
    "Zero LLM math - deterministic Decimal engine tying Direct weekly bank liquidity, "
    "Indirect ASC 230 GAAP cash flow (gross Financing/Investing + 50-2 disclosures), "
    "and Opening-to-Ending Balance Sheets to $0.00."
)

scenario_map = {s.name: s.id for s in CURATED_SCENARIOS}
selected_name = st.sidebar.selectbox("Company Scenario", list(scenario_map.keys()))
scenario = get_scenario(scenario_map[selected_name])

st.sidebar.subheader("Executive Stress Levers (W3-W13)")
ar_slip = st.sidebar.select_slider("Enterprise A/R Collection Slip (Weeks)", options=[0, 2, 4, 6], value=0)
billings_shock = st.sidebar.slider("New Billings & Stripe Shock (%)", min_value=-30, max_value=20, value=0, step=5)
spend_mode = st.sidebar.selectbox(
    "Spend & AP Conservation",
    options=["normal", "defer_ap_2w", "freeze_hiring_cut_cloud"],
    format_func=lambda m: {
        "normal": "Normal Operating Cadence",
        "defer_ap_2w": "Defer Non-Critical AP (+2 wks)",
        "freeze_hiring_cut_cloud": "Freeze Hiring (W7+) & Cut OpEx (-15%, W6+ AP)",
    }[m],
)
revolver_k = st.sidebar.slider("Revolving Credit Draw ($K in W4)", min_value=0, max_value=1000, value=0, step=100)
llm_provider = st.sidebar.selectbox("Optional Board Commentary LLM", ["none", "gemini", "openai", "anthropic"])

levers = StressLevers(
    ar_slip_weeks=ar_slip,
    billings_shock_pct=billings_shock,
    spend_mode=spend_mode,
    revolver_draw=Decimal(revolver_k * 1000),
)
result = run_cash_flow_model(scenario, levers)

c1, c2, c3, c4 = st.columns(4)
c1.metric("Ending Unrestricted Cash (W13)", f"${result.kpis.ending_cash:,.0f}")
c2.metric("13-Wk Cash Trough", f"${result.kpis.min_cash:,.0f}", f"Week {result.kpis.min_cash_week}")
c3.metric("Operating Cash Flow", f"${result.kpis.total_operating_cf:,.0f}", f"Pre-Tax NI: ${result.kpis.gaap_net_income:,.0f}")
c4.metric(
    "Direct <-> Indirect Tie-Out",
    "PASS ($0.00)" if result.tie_out.passed else "FAIL",
    "Covenant OK" if not result.kpis.covenant_breach_weeks else f"BREACH {format_breach_runs(result.kpis.covenant_breach_weeks)}",
)

tab1, tab2, tab3, tab4 = st.tabs(
    ["Direct 13-Week Forecast", "Indirect GAAP Bridge (ASC 230)", "W1-W2 Variance", "Balance Sheet & Memo"]
)

with tab1:
    df_direct = pd.DataFrame([r.model_dump() for r in result.weeks + [result.totals]])
    st.line_chart(
        pd.DataFrame(
            {
                "Ending Unrestricted Cash": [float(r.ending_cash) for r in result.weeks],
                "Covenant Floor": [float(scenario.covenant_min_cash)] * 13,
            },
            index=[f"W{r.week}" for r in result.weeks],
        )
    )
    st.dataframe(df_direct, use_container_width=True)
    st.download_button("Download Direct 13-Week CSV", df_direct.to_csv(index=False), "cashflow_13week.csv", "text/csv")

with tab2:
    ind = result.indirect
    st.table(
        pd.DataFrame(
            [
                ("GAAP Pre-Tax Income (Net Income; $0 tax modeled)", float(ind.gaap_net_income)),
                ("Depreciation & Amortization", float(ind.depreciation_amort)),
                ("Stock-Based Compensation (ASC 718)", float(ind.sbc_expense)),
                ("Credit Loss Provision (ASC 326; excl. write-offs)", float(ind.bad_debt_provision)),
                ("Change in Gross A/R", float(ind.wc_gross_ar)),
                ("Change in Unbilled Receivables (ASC 606-10-45-4)", float(ind.wc_unbilled_ar)),
                ("Change in Inventory", float(ind.wc_inventory)),
                ("Change in Prepaid Expenses", float(ind.wc_prepaid)),
                ("Change in Accounts Payable", float(ind.wc_ap)),
                ("Change in Accrued Payroll & Taxes", float(ind.wc_accrued_payroll)),
                ("Change in Deferred Revenue", float(ind.wc_deferred_rev)),
                ("Net Cash Provided by (Used in) Operating Activities", float(ind.operating_cash_flow)),
                ("Capital Expenditures (PP&E & ASC 350-40 Cap Software)", float(-ind.capex_cash_paid)),
                ("Net Cash Used in Investing Activities", float(ind.investing_cash_flow)),
                ("Proceeds from Revolving Credit Facility (Gross, ASC 230-10-45-14)", float(ind.revolver_draw)),
                ("Repayments of Venture Debt Principal (Gross, ASC 230-10-45-15)", float(-ind.debt_principal_repaid)),
                ("Net Cash Provided by (Used in) Financing Activities", float(ind.financing_cash_flow)),
                ("Net Change in Cash, Cash Equivalents & Restricted Cash", float(ind.net_cash_change)),
                ("Opening Cash & Restricted Cash (Week 0)", float(ind.opening_cash_and_restricted)),
                ("Ending Cash & Restricted Cash (Week 13 · ASC 230-10-45-4)", float(ind.ending_cash_and_restricted)),
                ("  - Composition (ASC 230-10-50-8): 1000 Unrestricted Cash", float(ind.ending_cash)),
                ("  - Composition (ASC 230-10-50-8): 1010 Restricted Cash (Ex-Covenant)", float(ind.restricted_cash)),
            ],
            columns=["ASC 230 Line Item", "13-Week Amount ($)"],
        )
    )
    st.caption(
        f"ASC 230-10-50-2 Supplemental Disclosures: Cash Paid for Interest = ${ind.cash_paid_interest:,.2f} "
        f"(Operating per 45-17(d)); Cash Paid for Income Taxes = ${ind.cash_paid_taxes:,.2f} (pre-tax basis); "
        f"Non-Cash CapEx in A/P (50-3) = ${ind.non_cash_capex_in_ap:,.2f}."
    )

with tab3:
    st.metric("Ex-Timing (Permanent) Accuracy", f"{result.variance.permanent_accuracy_pct:.1f}%")
    st.dataframe(pd.DataFrame([i.model_dump() for i in result.variance.items]), use_container_width=True)

with tab4:
    memo = generate_liquidity_memo(scenario, result)
    st.markdown(memo)
    if llm_provider != "none":
        st.subheader("Board Narrative Draft (Zero LLM Math)")
        st.write(draft_board_commentary_optional(scenario, result, provider=llm_provider))
    st.download_button("Download Controller Memo (.md)", memo, "liquidity_memo.md", "text/markdown")
