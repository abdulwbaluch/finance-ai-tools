from __future__ import annotations

from datetime import date
from decimal import Decimal
import pandas as pd
import streamlit as st

from recon import (
    SAMPLE_CLOSES,
    ReconciliationPolicy,
    run_reconciliation_engine,
)
from recon.csv_loader import dataset_to_sample_csvs, load_close_from_csvs
from recon.memo import generate_close_memo

st.set_page_config(
    page_title="Billing-to-Ledger Reconciliation Agent",
    page_icon="⚖️",
    layout="wide",
)

st.title("Billing-to-Ledger Reconciliation Agent")
st.caption(
    "Controls-first 3-way Order-to-Cash close engine: Chargebee Invoices ↔ Stripe Activity & Payouts ↔ ERP GL. "
    "Deterministic Decimal matching + AI triage strictly for unstructured wire memos behind a Controller approval gate."
)

with st.sidebar:
    st.header("1. Close Data Source")
    mode = st.radio("Mode", ["Demo Mode (3 Curated Closes)", "Upload Local CSV Exports"], index=0)

    dataset = None
    if mode.startswith("Demo"):
        label_map = {d.scenario_label: k for k, d in SAMPLE_CLOSES.items()}
        chosen = st.selectbox("Close Period", list(label_map.keys()))
        dataset = SAMPLE_CLOSES[label_map[chosen]]
    else:
        st.caption("Upload Chargebee, Stripe, and ERP GL CSV exports (processed locally - zero cloud upload).")
        p_label = st.text_input("Period Label", value="Custom Close")
        p_start = st.date_input("Period Start", value=date(2026, 1, 1))
        p_end = st.date_input("Period End", value=date(2026, 1, 31))
        cb_file = st.file_uploader("Chargebee Invoices CSV", type=["csv"])
        st_file = st.file_uploader("Stripe Transactions CSV", type=["csv"])
        gl_file = st.file_uploader("ERP GL Entries CSV", type=["csv"])

        cb_tpl, st_tpl, gl_tpl = dataset_to_sample_csvs(SAMPLE_CLOSES["jan-2026-messy"])
        with st.expander("Download sample CSV templates"):
            st.download_button("chargebee_sample.csv", cb_tpl.encode("utf-8"), "chargebee_sample.csv", "text/csv")
            st.download_button("stripe_sample.csv", st_tpl.encode("utf-8"), "stripe_sample.csv", "text/csv")
            st.download_button("erp_gl_sample.csv", gl_tpl.encode("utf-8"), "erp_gl_sample.csv", "text/csv")

        if cb_file and st_file and gl_file:
            try:
                dataset = load_close_from_csvs(
                    cb_file.getvalue(),
                    st_file.getvalue(),
                    gl_file.getvalue(),
                    period_label=p_label,
                    period_start=p_start,
                    period_end=p_end,
                )
            except Exception as exc:
                st.error(f"CSV validation error: {exc}")

    st.divider()
    st.header("2. Reconciliation Policy")
    tol_label = st.radio(
        "FX Rounding Dust Tolerance",
        ["$0.00 (Strict Exact)", "$5.00/item Auto-Clear ($25.00 period cap)"],
        index=0,
    )
    fx_tol = Decimal("5.00") if "5.00" in tol_label else Decimal("0.00")

if dataset is None:
    st.info("Upload all three CSV exports in the sidebar, or switch to Demo Mode.")
    st.stop()

state_key = f"approved_{dataset.close_id}"
if state_key not in st.session_state:
    st.session_state[state_key] = set()

approved_set: set[str] = st.session_state[state_key]

policy = ReconciliationPolicy(
    fx_dust_tolerance=fx_tol,
    approved_exception_ids=sorted(approved_set),
)
result = run_reconciliation_engine(dataset, policy)

# Top 4-Metric Financial Strip
c1, c2, c3, c4 = st.columns(4)
c1.metric("Chargebee Billed", f"${result.chargebee_total_billed:,.2f}")
c2.metric("Expected Cash Inflows", f"${result.stripe_and_wire_expected_cash:,.2f}")
c3.metric("ERP Cash (Post-Adj)", f"${result.erp_post_approval_cash:,.2f}")
c4.metric(
    "Open Variance",
    "$0.00 (RECONCILED)" if result.fully_reconciled else f"${result.remaining_open_variance:,.2f}",
    delta=f"{result.open_exception_count} open · {result.resolved_exception_count} resolved",
)

tab_exc, tab_je, tab_memo = st.tabs(["Exceptions Queue", "Adjusting JEs & GL Proof", "Close Sign-Off Memo"])

with tab_exc:
    col_l, col_r = st.columns([3, 1])
    with col_r:
        b1, b2 = st.columns(2)
        if b1.button("Approve All", use_container_width=True):
            for e in result.exceptions:
                if e.status != "auto_cleared":
                    approved_set.add(e.id)
            st.rerun()
        if b2.button("Reset", use_container_width=True):
            approved_set.clear()
            st.rerun()

    if not result.exceptions:
        st.success("Zero exceptions detected - Chargebee, Stripe, and ERP GL tie cleanly to $0.00.")
    else:
        for exc in result.exceptions:
            status_tag = exc.status.upper()
            if exc.ai_triage:
                ai_suffix = (
                    f" · AI Match {exc.ai_triage.confidence_pct}%"
                    if exc.ai_triage.deterministic_sum_verified
                    else " · Ambiguous - Manual Review"
                )
            else:
                ai_suffix = ""
            header = f"[{status_tag}] {exc.title} - ${exc.variance_impact:,.2f}{ai_suffix}"
            with st.expander(header, expanded=(exc.status == "open")):
                st.write(exc.summary)
                e1, e2, e3 = st.columns(3)
                e1.markdown(f"**Chargebee**\n\n{exc.evidence.chargebee}")
                e2.markdown(f"**Stripe**\n\n{exc.evidence.stripe}")
                e3.markdown(f"**ERP GL**\n\n{exc.evidence.erp_gl}")

                if exc.ai_triage:
                    if exc.ai_triage.deterministic_sum_verified:
                        st.info(
                            f"**AI Triage ({exc.ai_triage.confidence_pct}% · Deterministic Sum Verified):** "
                            f"{exc.ai_triage.reasoning}\n\nBank memo: `\"{exc.ai_triage.bank_memo_quote}\"`"
                        )
                    else:
                        st.warning(
                            f"**AI Triage ({exc.ai_triage.confidence_pct}% · Ambiguity Guard - Manual Review Required):** "
                            f"{exc.ai_triage.reasoning}\n\nBank memo: `\"{exc.ai_triage.bank_memo_quote}\"`"
                        )

                je_preview = pd.DataFrame(
                    [
                        {
                            "Account": f"{l.account_code} · {l.account_name}",
                            "Debit": float(l.debit),
                            "Credit": float(l.credit),
                            "Memo": l.memo,
                        }
                        for l in exc.proposed_je
                    ]
                )
                st.dataframe(je_preview, use_container_width=True, hide_index=True)

                if exc.status == "auto_cleared":
                    st.caption("Auto-cleared under current FX dust tolerance policy.")
                elif exc.id in approved_set:
                    if st.button("Undo Approval", key=f"undo_{dataset.close_id}_{exc.id}"):
                        approved_set.discard(exc.id)
                        st.rerun()
                else:
                    if st.button("Approve & Post JE", type="primary", key=f"approve_{dataset.close_id}_{exc.id}"):
                        approved_set.add(exc.id)
                        st.rerun()

with tab_je:
    st.subheader("3-Way GL Account Tie-Out Proof")
    gl_df = pd.DataFrame(
        [
            {
                "Account": f"{g.account_code} · {g.account_name}",
                "Expected": float(g.expected_balance),
                "Pre-Adj ERP": float(g.pre_approval_balance),
                "Post-Adj ERP": float(g.post_approval_balance),
                "Remaining Variance": float(g.remaining_variance),
            }
            for g in result.gl_tie_outs
        ]
    )
    st.dataframe(gl_df, use_container_width=True, hide_index=True)

    st.subheader(f"Adjusting Journal Entries ({len(result.posted_je_lines)} posted / {len(result.all_proposed_je_lines)} proposed)")
    je_df = pd.DataFrame(
        [
            {
                "Status": l.status.upper(),
                "Date": str(l.posting_date),
                "Entry": l.entry_label,
                "Account Code": l.account_code,
                "Account Name": l.account_name,
                "Debit": float(l.debit),
                "Credit": float(l.credit),
                "Memo": l.memo,
            }
            for l in result.all_proposed_je_lines
        ]
    )
    st.dataframe(je_df, use_container_width=True, hide_index=True)
    st.caption(
        f"Posted Debits **${result.je_total_debits:,.2f}** = Credits **${result.je_total_credits:,.2f}** "
        f"(Variance: **${result.je_variance:,.2f}**)"
    )
    st.download_button(
        "Download Adjusting JEs (.csv)",
        data=je_df.to_csv(index=False).encode("utf-8"),
        file_name=f"{dataset.close_id}_adjusting_jes.csv",
        mime="text/csv",
    )

with tab_memo:
    memo_md = generate_close_memo(dataset, result)
    st.markdown(memo_md)
    st.download_button(
        "Download Close Sign-Off Memo (.md)",
        data=memo_md.encode("utf-8"),
        file_name=f"{dataset.close_id}_close_memo.md",
        mime="text/markdown",
    )
