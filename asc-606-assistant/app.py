from __future__ import annotations

from datetime import date, timedelta
from decimal import Decimal
import os
import pandas as pd
import streamlit as st

from asc606 import (
    SAMPLE_CONTRACTS,
    BillingMilestone,
    ContractExtraction,
    ControllerOverrides,
    PerformanceObligation,
    PrincipalAgentAssessment,
    run_asc606_engine,
)
from asc606.extractor import extract_contract_with_llm, extract_text_from_pdf_bytes
from asc606.memo import generate_technical_memo

st.set_page_config(
    page_title="ASC 606 Contract-to-Revenue Assistant",
    page_icon="📊",
    layout="wide",
)

st.title("ASC 606 Contract-to-Revenue Assistant")
st.caption(
    "Controls-first finance architecture: LLM extracts unstructured terms with verbatim quotes into strict Pydantic models; "
    "deterministic Decimal math computes SSP allocation, Principal vs. Agent gross/net + COGS, Amendments, Net Contract Asset/Liability, and ERP Journal Entries."
)

# Sidebar - Mode & Input Selection
with st.sidebar:
    st.header("1. Contract Source")
    mode = st.radio(
        "Mode",
        [
            "Demo Mode (4 Curated Contracts)",
            "Templated Contract Builder",
            "Live LLM Extraction (PDF / Text)",
        ],
        index=0,
    )

    contract = None
    if mode.startswith("Demo"):
        options = {v.scenario_label: k for k, v in SAMPLE_CONTRACTS.items()}
        chosen_label = st.selectbox("Select Synthetic Contract", list(options.keys()))
        contract = SAMPLE_CONTRACTS[options[chosen_label]]

    elif mode.startswith("Templated"):
        st.caption("Fill in the structured template below - deterministic engine recalculates live.")
        cust_name = st.text_input("Customer Name", value="Vertex Cloud Corp.")
        c_start = st.date_input("Contract Start", value=date(2026, 1, 1))
        c_end = st.date_input("Contract End", value=date(2026, 12, 31))

        st.subheader("SaaS Subscription")
        saas_price = Decimal(str(st.number_input("SaaS Contract Price ($)", value=100000.0, step=1000.0, min_value=0.0)))
        saas_ssp = Decimal(str(st.number_input("SaaS SSP ($)", value=110000.0, step=1000.0, min_value=0.0)))

        include_impl = st.checkbox("Include Onboarding / Implementation", value=True)
        impl_price = Decimal("0")
        impl_ssp = Decimal("0")
        impl_distinct = False
        if include_impl:
            impl_price = Decimal(str(st.number_input("Onboarding Price ($)", value=10000.0, step=500.0, min_value=0.0)))
            impl_ssp = Decimal(str(st.number_input("Onboarding SSP ($)", value=15000.0, step=500.0, min_value=0.0)))
            impl_distinct = st.checkbox("Onboarding is Distinct POB", value=False)

        include_hw = st.checkbox("Include Hardware / Third-Party OEM", value=False)
        hw_price = Decimal("0")
        hw_ssp = Decimal("0")
        hw_oem_cost = Decimal("0")
        hw_is_oem = False
        hw_delivery = c_start
        if include_hw:
            hw_price = Decimal(str(st.number_input("Hardware Price ($)", value=25000.0, step=500.0, min_value=0.0)))
            hw_ssp = Decimal(str(st.number_input("Hardware SSP ($)", value=25000.0, step=500.0, min_value=0.0)))
            hw_delivery = st.date_input("Hardware Delivery Date", value=c_start)
            hw_is_oem = st.checkbox("Third-Party OEM Drop-Ship (Principal vs. Agent)", value=True)
            if hw_is_oem:
                hw_oem_cost = Decimal(str(st.number_input("OEM Vendor Cost ($)", value=20000.0, step=500.0, min_value=0.0)))

        term_conv = st.checkbox("Termination for Convenience (30d pro-rata)", value=False)
        ren_disc = st.number_input("Renewal Discount % (0 = none)", value=0, min_value=0, max_value=90)

        pobs = [
            PerformanceObligation(
                id="saas",
                name="Core SaaS Subscription",
                pob_type="saas",
                contract_price=saas_price,
                standalone_selling_price=saas_ssp,
                distinct=True,
                recognition_pattern="over_time",
                start_date=c_start,
                end_date=c_end,
                source_quote=f"SaaS Subscription ({c_start} to {c_end}): ${saas_price:,.2f}",
            )
        ]
        if include_impl and impl_price > 0:
            pobs.append(
                PerformanceObligation(
                    id="onboarding",
                    name="Implementation & Onboarding",
                    pob_type="services",
                    contract_price=impl_price,
                    standalone_selling_price=impl_ssp,
                    distinct=impl_distinct,
                    bundle_into_pob_id="saas",
                    recognition_pattern="over_time",
                    start_date=c_start,
                    end_date=min(c_end, c_start + timedelta(days=44)),
                    source_quote=f"Implementation & Onboarding: ${impl_price:,.2f}",
                )
            )
        if include_hw and hw_price > 0:
            pobs.append(
                PerformanceObligation(
                    id="hardware",
                    name="Third-Party OEM Hardware" if hw_is_oem else "Hardware Kit",
                    pob_type="partner_hardware" if hw_is_oem else "hardware",
                    contract_price=hw_price,
                    standalone_selling_price=hw_ssp,
                    distinct=True,
                    recognition_pattern="point_in_time",
                    start_date=hw_delivery,
                    end_date=hw_delivery,
                    delivery_date=hw_delivery,
                    principal_agent=PrincipalAgentAssessment(
                        applicable=hw_is_oem,
                        gross_amount=hw_price,
                        partner_cost=hw_oem_cost,
                        primary_fulfillment_responsibility=not hw_is_oem,
                        inventory_risk=not hw_is_oem,
                        pricing_discretion=not hw_is_oem,
                        source_quote=f"Hardware ${hw_price:,.2f}; OEM Cost ${hw_oem_cost:,.2f}" if hw_is_oem else "",
                    ),
                    source_quote=f"Hardware delivery {hw_delivery}: ${hw_price:,.2f}",
                )
            )

        total_bill = saas_price + (impl_price if include_impl else Decimal("0")) + (hw_price if include_hw else Decimal("0"))
        contract = ContractExtraction(
            contract_id="custom-template",
            scenario_label="Custom Contract Template",
            customer_name=cust_name,
            contract_title=f"Custom Order Form - {cust_name}",
            execution_date=c_start,
            contract_start=c_start,
            contract_end=c_end,
            payment_terms="Net 30 upfront",
            raw_contract_text=f"STRUCTURED TEMPLATE INPUT\nCustomer: {cust_name}\nTerm: {c_start} to {c_end}\nTotal Billed: ${total_bill:,.2f}",
            performance_obligations=pobs,
            billing_schedule=[
                BillingMilestone(
                    invoice_date=c_start,
                    amount=total_bill,
                    partner_passthrough_amount=hw_oem_cost if (include_hw and hw_is_oem) else Decimal("0"),
                    description="Upfront contract invoice",
                )
            ],
            termination_for_convenience=term_conv,
            termination_notice_days=30 if term_conv else None,
            termination_refund_pro_rata=term_conv,
            renewal_discount_pct=Decimal(str(ren_disc)) if ren_disc > 0 else None,
        )

    else:
        provider = st.selectbox("LLM Provider", ["gemini", "openai", "anthropic"])
        env_var = {"gemini": "GEMINI_API_KEY", "openai": "OPENAI_API_KEY", "anthropic": "ANTHROPIC_API_KEY"}[provider]
        api_key = st.text_input(f"{env_var} (optional if set in env)", type="password", value=os.environ.get(env_var, ""))
        uploaded = st.file_uploader("Upload Contract PDF or TXT", type=["pdf", "txt"])
        pasted = st.text_area("Or paste contract text", height=160)

        if st.button("Extract Contract Terms", type="primary"):
            raw_text = pasted.strip()
            if uploaded is not None:
                raw_bytes = uploaded.read()
                raw_text = (
                    extract_text_from_pdf_bytes(raw_bytes)
                    if uploaded.name.lower().endswith(".pdf")
                    else raw_bytes.decode("utf-8", errors="ignore")
                )
            if not raw_text:
                st.error("Upload a PDF/TXT or paste contract text first.")
            else:
                with st.spinner(f"Extracting structured Pydantic schema via {provider}..."):
                    try:
                        st.session_state["extracted_contract"] = extract_contract_with_llm(
                            raw_text, provider=provider, api_key=api_key
                        )
                        st.success("Extraction validated against Pydantic schema.")
                    except Exception as exc:
                        st.error(f"Extraction failed: {exc}")

        contract = st.session_state.get("extracted_contract")

    st.divider()
    st.header("2. Controller Policy & Overrides")
    proration_label = st.radio("Proration Convention", ["Exact Daily", "Equal Monthly"], index=0)
    proration_method = "exact_daily" if proration_label == "Exact Daily" else "equal_monthly"

if contract is None:
    st.info("Upload or paste a contract in the sidebar and click **Extract Contract Terms**, or switch to Demo / Template Mode.")
    st.stop()

# Dynamic Controller Judgment Overrides in Sidebar
pob_distinct_overrides: dict[str, bool] = {}
principal_override: dict[str, bool] = {}
principal_indicator_overrides: dict[str, dict[str, bool]] = {}
amendment_override = None
enforce_tfc = True

with st.sidebar:
    if contract.termination_for_convenience and contract.termination_refund_pro_rata:
        st.subheader("Enforceable Term (ASC 606-10-25-3)")
        tfc_choice = st.radio(
            "30-Day TFC with Pro-Rata Refund",
            ["Enforce 30-Day TFC (GAAP · $0 Asset)", "Pro Forma 24-Mo Ramp (GAAP Hold)"],
            index=0,
            key=f"tfc_{contract.contract_id}",
        )
        enforce_tfc = tfc_choice.startswith("Enforce")

    for pob in contract.performance_obligations:
        if pob.bundle_into_pob_id:
            st.subheader(f"Distinctness: {pob.name}")
            distinct_val = st.checkbox(
                "Treat as Distinct POB (uncheck to bundle into SaaS)",
                value=pob.distinct,
                key=f"distinct_{contract.contract_id}_{pob.id}",
            )
            pob_distinct_overrides[pob.id] = distinct_val

        if pob.principal_agent.applicable:
            st.subheader(f"Principal vs. Agent (ASC 606-10-55-37): {pob.name}")
            pa = pob.principal_agent
            role_choice = st.radio(
                "Controller Control Conclusion (55-37)",
                ["Agent (Net Commission)", "Principal (Gross + COGS)"],
                index=1 if pa.is_principal else 0,
                horizontal=True,
                key=f"pa_role_{contract.contract_id}_{pob.id}",
            )
            principal_override[pob.id] = role_choice.startswith("Principal")
            st.caption("Qualitative evidence factors (ASC 606-10-55-39) - evaluated holistically, never by 2-of-3 vote:")
            p1 = (
                st.radio(
                    "1. Who handles fulfillment?",
                    ["In-house", "Contracted out (OEM)"],
                    index=0 if pa.primary_fulfillment_responsibility else 1,
                    horizontal=True,
                    key=f"pa1_{contract.contract_id}_{pob.id}",
                )
                == "In-house"
            )
            p2 = (
                st.radio(
                    "2. Do we hold inventory or return risk?",
                    ["Yes", "No"],
                    index=0 if pa.inventory_risk else 1,
                    horizontal=True,
                    key=f"pa2_{contract.contract_id}_{pob.id}",
                )
                == "Yes"
            )
            p3 = (
                st.radio(
                    "3. Do we freely set customer price?",
                    ["Yes", "OEM sets MSRP"],
                    index=0 if pa.pricing_discretion else 1,
                    horizontal=True,
                    key=f"pa3_{contract.contract_id}_{pob.id}",
                )
                == "Yes"
            )
            principal_indicator_overrides[pob.id] = {
                "primary_fulfillment_responsibility": p1,
                "inventory_risk": p2,
                "pricing_discretion": p3,
            }

    if contract.amendment:
        st.subheader("Amendment Treatment (ASC 606-10-25)")
        treatment_map = {
            "Prospective (25-13(a))": "prospective",
            "Separate Contract (25-12)": "separate_contract",
            "Cumulative Catch-Up (25-13(b))": "cumulative_catch_up",
        }
        inv_map = {v: k for k, v in treatment_map.items()}
        default_label = inv_map[contract.amendment.default_treatment]
        chosen_treat = st.selectbox(
            "Modification Treatment",
            list(treatment_map.keys()),
            index=list(treatment_map.keys()).index(default_label),
            key=f"amend_{contract.contract_id}",
        )
        amendment_override = treatment_map[chosen_treat]

overrides = ControllerOverrides(
    proration_method=proration_method,
    enforce_tfc=enforce_tfc,
    pob_distinct_overrides=pob_distinct_overrides,
    principal_override=principal_override,
    principal_indicator_overrides=principal_indicator_overrides,
    amendment_treatment_override=amendment_override,
)

result = run_asc606_engine(contract, overrides)
memo_md = generate_technical_memo(contract, result)

# Top Audit KPI Row
c1, c2, c3, c4 = st.columns(4)
c1.metric("Gross Customer Billings", f"${result.gross_customer_billings:,.2f}")
c2.metric("Net Allocated Revenue", f"${result.effective_transaction_price:,.2f}")
if result.principal_cogs_total > 0:
    c3.metric("Hardware COGS (Principal)", f"${result.principal_cogs_total:,.2f}", delta=f"Gross Margin ${(result.effective_transaction_price - result.principal_cogs_total):,.2f}")
else:
    c3.metric("Partner Payable (Agent)", f"${result.partner_passthrough_total:,.2f}")
c4.metric(
    "Audit Tie-Out Check",
    "PASS ($0.00)" if result.tie_out.passed else "FAIL",
    delta=f"Rev var ${result.tie_out.revenue_variance:,.2f} | JE var ${result.tie_out.je_variance:,.2f}",
)

# Output Tabs
tab_waterfall, tab_je, tab_flags, tab_memo, tab_raw = st.tabs(
    ["Monthly Waterfall", "ERP Journal Entries", "GAAP Flags & Citations", "5-Step Audit Memo", "Source Contract"]
)

with tab_waterfall:
    st.subheader("Step 4: Relative SSP Allocation")
    alloc_df = pd.DataFrame(
        [
            {
                "Performance Obligation": a.name,
                "Pattern": "Over Time" if a.recognition_pattern == "over_time" else "Point in Time",
                "Presentation": "Principal (Gross)" if a.is_principal else "Agent (Net)",
                "Contract Basis": (
                    f"${a.gross_billed:,.2f} gross -> ${a.contract_price:,.2f} net"
                    if (a.pob_type == "partner_hardware" and not a.is_principal)
                    else f"${a.contract_price:,.2f}"
                ),
                "SSP": float(a.ssp),
                "SSP Weight %": float(a.ssp_weight_pct),
                "Allocated Revenue": float(a.allocated_price),
            }
            for a in result.allocated_obligations
        ]
    )
    st.dataframe(alloc_df, use_container_width=True, hide_index=True)

    st.subheader("Step 5: Monthly Revenue & Net Contract Asset / Liability Waterfall")
    wf_rows = []
    for row in result.waterfall:
        rec = {
            "Period": row.period,
            "Opening Net Bal": float(row.opening_net_balance),
            "Gross Billed": float(row.billings_recognized_base + row.partner_passthrough_billed),
            "OEM Pass-Through": float(-row.partner_passthrough_billed) if row.partner_passthrough_billed > 0 else 0.0,
            "Rev-Eligible Billings": float(row.billings_recognized_base),
        }
        for a in result.allocated_obligations:
            rec[a.name] = float(row.recognized_by_pob.get(a.id, 0))
        rec["Total Recognized"] = float(row.total_recognized)
        rec["Ending Contract Asset (1260)"] = float(row.ending_contract_asset)
        rec["Ending Deferred Rev (Liability)"] = float(row.ending_contract_liability)
        wf_rows.append(rec)

    wf_df = pd.DataFrame(wf_rows)
    st.dataframe(wf_df, use_container_width=True, hide_index=True)
    st.download_button(
        "Download Waterfall CSV",
        data=wf_df.to_csv(index=False).encode("utf-8"),
        file_name=f"{contract.contract_id}_waterfall.csv",
        mime="text/csv",
    )

with tab_je:
    st.subheader("Universal ERP Journal Entries")
    je_df = pd.DataFrame(
        [
            {
                "Period": j.period,
                "Entry Type": j.entry_type,
                "Account Code": j.account_code,
                "Account Name": j.account_name,
                "Debit": float(j.debit),
                "Credit": float(j.credit),
                "Memo": j.memo,
            }
            for j in result.journal_entries
        ]
    )
    st.dataframe(je_df, use_container_width=True, hide_index=True)
    st.caption(
        f"Total Debits: **${result.tie_out.journal_total_debits:,.2f}** · "
        f"Total Credits: **${result.tie_out.journal_total_credits:,.2f}** · "
        f"Variance: **${result.tie_out.je_variance:,.2f}**"
    )
    st.download_button(
        "Download Journal Entries CSV",
        data=je_df.to_csv(index=False).encode("utf-8"),
        file_name=f"{contract.contract_id}_journal_entries.csv",
        mime="text/csv",
    )

with tab_flags:
    st.subheader("Controller Review & GAAP Flags")
    high_review_flags = [f for f in result.flags if f.severity == "high" and f.requires_controller_signoff]
    ack_checked = False
    if high_review_flags:
        ack_checked = st.checkbox(
            f"Controller GAAP review logged for {len(high_review_flags)} high-severity judgment(s) before audit sign-off",
            key=f"ack_gaap_{contract.contract_id}",
        )
    if contract.termination_for_convenience and contract.termination_refund_pro_rata:
        notice = contract.termination_notice_days or 30
        st.warning(
            f"**Enforceable Term Check (ASC 606-10-25-3 / 25-4):** Because this contract includes a "
            f"{notice}-day termination-for-convenience clause with pro-rata refund and no substantive penalty, "
            f"the enforceable contract term under US GAAP truncates and **1260 Contract Asset (ASC 606-10-45-3)** "
            "cannot be recorded across unbilled ramp years. Use the sidebar toggle to compare GAAP TFC enforcement "
            "($0.00 Contract Asset) against the Pro Forma 24-month ramp (GAAP Hold)."
        )
    if not result.flags:
        st.success("No exceptions flagged.")
    for flag in result.flags:
        box = st.error if flag.severity == "high" else (st.warning if flag.severity == "medium" else st.info)
        with box(f"**{flag.title}** (`{flag.asc_reference}`)\n\n{flag.detail}"):
            if flag.source_quote:
                st.caption(f'Source quote: "{flag.source_quote}"')

    st.subheader("Audit Trail & Policy Log")
    trail_lines = list(result.audit_trail)
    if ack_checked and high_review_flags:
        trail_lines.append(
            f"Controller acknowledged {len(high_review_flags)} high-severity GAAP judgment(s) for audit file."
        )
    for line in trail_lines:
        st.markdown(f"- {line}")

with tab_memo:
    st.markdown(memo_md)
    st.download_button(
        "Download 5-Step Audit Memo (.md)",
        data=memo_md.encode("utf-8"),
        file_name=f"{contract.contract_id}_asc606_memo.md",
        mime="text/markdown",
    )

with tab_raw:
    st.subheader(contract.contract_title)
    st.code(contract.raw_contract_text or "(No raw contract text attached)", language="text")
