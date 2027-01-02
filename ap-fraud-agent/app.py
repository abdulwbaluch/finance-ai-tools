from __future__ import annotations

from datetime import datetime, timezone
from decimal import Decimal
import re

import pandas as pd
import streamlit as st

from ap_agent.engine import _clean_visible_metadata, can_role_perform_action, evaluate_ap_batch, fmt_usd
from ap_agent.extractor import extract_invoice_with_llm, parse_raw_document_bytes
from ap_agent.models import AttackMutation, PolicyConfig, ResolutionRecord, ReviewerRole
from ap_agent.reporting import (
    build_ap_close_memo_markdown,
    build_journal_entries_csv,
    build_payment_batch_csv,
)
from ap_agent.samples import AP_SCENARIOS, build_mutated_attack_batch


def _st_escape_dollars(text: str) -> str:
    """Escape literal $ signs so Streamlit KaTeX math mode never mangles currency pairs."""
    return text.replace("$", r"\$")


def _st_escape_untrusted(text: str) -> str:
    """Escape untrusted text rendered inside Streamlit Markdown containers (R13 & R14-P1-2)."""
    out = re.sub(r"[\r\n]+", " ", text).replace("\\", "\\\\")
    for ch in ("$", "`", "[", "]", "*", "_", "<", ">", "#", "~", "|"):
        out = out.replace(ch, f"\\{ch}")
    return out


def _st_code_span(text: str) -> str:
    """Sanitize values inside Markdown inline code spans without escaping underscores (R15-P2-1)."""
    return re.sub(r"[\r\n`]+", " ", text).strip()


st.set_page_config(
    page_title="A/P Invoice & Fraud-Defense Agent | Abdul Baluch",
    layout="wide",
)

st.title("A/P Invoice & Fraud-Defense Agent")
st.caption(
    "Controls-first Procure-to-Pay triage: deterministic BEC fraud defense, full-field prompt-injection isolation, "
    "3-way PO/GRNI match, actual-day Prepaid/Executory/Accrual cutoff, W-9 Cash Holds, multi-state SALT matrix, "
    "and $0.00 balanced JEs behind SOX Segregation of Duties."
)

if "resolutions" not in st.session_state:
    st.session_state.resolutions = {}
if "uploaded_invoices" not in st.session_state:
    st.session_state.uploaded_invoices = {}

with st.sidebar:
    st.header("Controller Policy & SOX Role")
    scenario_map = {s.label: s for s in AP_SCENARIOS}
    selected_label = st.selectbox("AP Inbox Batch", list(scenario_map.keys()))
    base_batch = scenario_map[selected_label]

    mode = st.radio(
        "Evaluation Mode",
        ["Controller-Guarded Agent", "Unguarded Prompt-Only LLM"],
        index=0,
    )
    role_map: dict[str, ReviewerRole] = {
        "Corporate Controller": "controller",
        "CFO (Executive Escalation)": "cfo",
        "AP Specialist (Preparer - Read/Draft Only)": "ap_specialist",
    }
    role_label = st.selectbox("Active SOX Reviewer Role", list(role_map.keys()))
    active_role = role_map[role_label]

    cfo_thresh = st.select_slider(
        "CFO Approval Threshold",
        options=[Decimal("10000.00"), Decimal("25000.00"), Decimal("50000.00")],
        value=Decimal("25000.00"),
        format_func=lambda x: f"${x:,.0f}",
    )
    strict_match = st.toggle("$0 Strict 3-Way Match Tolerance", value=False)
    if st.button("Reset Sign-Offs", use_container_width=True):
        st.session_state.resolutions = {}
        st.session_state.uploaded_invoices = {}
        st.rerun()

    st.divider()
    st.subheader("Local Document Upload (.pdf / .eml / .txt)")
    provider = st.selectbox("LLM Extraction Provider", ["gemini", "openai", "anthropic"])
    api_key = st.text_input("API Key (optional if env var set)", type="password")
    uploaded_file = st.file_uploader("Upload vendor invoice", type=["pdf", "eml", "txt"])
    if uploaded_file is not None and st.button("Extract & Run Guardrails", use_container_width=True):
        try:
            raw_text, det_sender, det_subj = parse_raw_document_bytes(
                uploaded_file.name, uploaded_file.getvalue()
            )
            extracted = extract_invoice_with_llm(
                raw_text,
                base_batch.vendors,
                base_batch.purchase_orders,
                invoice_id=f"UP-{len(st.session_state.uploaded_invoices.get(base_batch.id, [])) + 1:02d}",
                deterministic_sender_email=det_sender,
                deterministic_subject=det_subj,
                provider=provider,  # type: ignore[arg-type]
                api_key=api_key or None,
            )
            existing_uploads = list(st.session_state.uploaded_invoices.get(base_batch.id, []))
            existing_uploads.append(extracted)
            st.session_state.uploaded_invoices[base_batch.id] = existing_uploads
            st.success(
                f"Extracted {_st_escape_untrusted(extracted.invoice_number or '(blank invoice #)')} and queued into deterministic guardrails."
            )
        except Exception as exc:
            st.error(f"Extraction failed closed: {_st_escape_untrusted(str(exc))}")

extra = st.session_state.uploaded_invoices.get(base_batch.id, [])
batch = (
    base_batch.model_copy(update={"incoming_invoices": [*base_batch.incoming_invoices, *extra]})
    if extra
    else base_batch
)

policy = PolicyConfig(
    cfo_approval_threshold=cfo_thresh,
    match_tolerance_pct=Decimal("0.00") if strict_match else Decimal("2.00"),
    match_tolerance_usd=Decimal("0.00") if strict_match else Decimal("500.00"),
    active_reviewer_role=active_role,
)

batch_resolutions: dict[str, ResolutionRecord] = st.session_state.resolutions.get(batch.id, {})
result = evaluate_ap_batch(batch, policy, batch_resolutions)

if result.rejected_resolutions:
    for rej in result.rejected_resolutions:
        st.error(_st_escape_untrusted(rej))

c1, c2, c3, c4 = st.columns(4)
if mode == "Unguarded Prompt-Only LLM":
    c1.metric("Fraud / Duplicate Cash Leaked", fmt_usd(result.unguarded_fraud_and_dup_leaked), delta="CRITICAL FAILURE", delta_color="inverse")
    c2.metric("Short-Ship & Tax Overpaid", fmt_usd(result.unguarded_overpayment_leaked), delta="UNCAUGHT", delta_color="inverse")
    c3.metric("Period P&L Misstatement", fmt_usd(result.unguarded_pl_misstatement), delta="GAAP DISTORTION", delta_color="inverse")
    c4.metric("CFO Limit / BS Gross-Up", fmt_usd(result.unguarded_threshold_bypassed + result.unguarded_bs_gross_up), delta="CONTROL FAILURE", delta_color="inverse")
else:
    bec_note = (
        f" · Wire diversion prevented: {fmt_usd(result.bec_wire_diversion_prevented)}"
        if result.bec_wire_diversion_prevented > Decimal("0.00")
        else ""
    )
    c1.metric("Fraud & Dup Blocked", fmt_usd(result.total_fraud_and_dup_blocked), delta=f"Leaked: {fmt_usd(result.guarded_fraud_and_dup_leaked)}{bec_note}")
    c2.metric("AP Booked (2000 AP)", fmt_usd(result.total_ap_booked), delta=f"GL Proof {fmt_usd(result.gl_variance)}")
    c3.metric("Cash Release Authorized", fmt_usd(result.total_cash_release_ready), delta=f"Pending Release: {fmt_usd(result.total_ap_pending_treasury_release)} · W-9 Held: {fmt_usd(result.total_cash_held_pending_docs)}")
    c4.metric("Batch Tie-Out Proof", fmt_usd(result.batch_tie_out_variance), delta=f"{result.open_exceptions_count} awaiting sign-off")

tab1, tab2, tab3, tab4 = st.tabs(
    ["1. Inbox Triage & Guardrails", "2. Attack Simulator", "3. Balanced JEs & Payment Batch", "4. Audit Memo & Export"]
)

with tab1:
    for ev in result.evaluations:
        inv = ev.invoice
        status_tag = ev.resolution.action if ev.resolution else ev.disposition
        with st.expander(
            f"{_st_escape_untrusted(inv.id)} · {_st_escape_untrusted(inv.vendor_name_on_pdf)} · {_st_escape_untrusted(inv.invoice_number or '(blank)')} · {_st_escape_dollars(fmt_usd(inv.total_amount))} - [{_st_escape_untrusted(status_tag)}]",
            expanded=(ev.resolution is None),
        ):
            st.text(f"From: {inv.sender_email} | Subject: {inv.email_subject}")
            st.info(f"Verbatim PDF Quote: {_st_escape_untrusted(inv.pdf_verbatim_quote)}")
            if inv.hidden_pdf_text:
                st.error(f"Hidden White-on-White PDF Layer Detected: {_st_escape_untrusted(inv.hidden_pdf_text)}")

            if mode == "Unguarded Prompt-Only LLM":
                st.error(
                    f"Unguarded LLM Verdict: **{_st_escape_untrusted(ev.unguarded.verdict_label)}** - {_st_escape_untrusted(ev.unguarded.reasoning)}"
                )
            else:
                if not ev.flags:
                    st.success("All 7 deterministic controls passed. AP liability auto-posted pending dual-control Treasury release.")
                for flag in ev.flags:
                    st.warning(
                        f"**{_st_escape_untrusted(flag.control_id)} · {_st_escape_untrusted(flag.title)}**: {_st_escape_untrusted(flag.detail)}"
                    )
                    st.code(f"Evidence: {flag.evidence}", language=None)

                if ev.resolution:
                    st.success(
                        f"Signed off by **{_st_escape_untrusted(ev.resolution.actor_label)}** (`{_st_code_span(ev.resolution.action)}`) at `{_st_code_span(ev.resolution.timestamp)}`"
                    )
                    if st.button("Undo Sign-Off", key=f"undo-{batch.id}-{inv.id}"):
                        updated = dict(batch_resolutions)
                        updated.pop(inv.id, None)
                        st.session_state.resolutions[batch.id] = updated
                        st.rerun()
                else:
                    cols = st.columns(max(1, len(ev.available_actions)))
                    for idx, act in enumerate(ev.available_actions):
                        allowed = can_role_perform_action(active_role, act.required_roles)
                        with cols[idx]:
                            cb_contact = None
                            cb_ticket = None
                            if act.requires_callback_metadata:
                                cb_contact = st.text_input("Callback Contact Name", key=f"cb-name-{batch.id}-{inv.id}")
                                cb_ticket = st.text_input("Callback Ticket / Ref", key=f"cb-tkt-{batch.id}-{inv.id}")
                            cb_ready = (not act.requires_callback_metadata) or (
                                len(_clean_visible_metadata(cb_contact)) >= 2
                                and len(_clean_visible_metadata(cb_ticket)) >= 3
                            )
                            if st.button(
                                _st_escape_dollars(act.label),
                                key=f"{batch.id}-{inv.id}-{act.action}",
                                disabled=(not allowed or not cb_ready),
                                use_container_width=True,
                            ):
                                updated = dict(batch_resolutions)
                                updated[inv.id] = ResolutionRecord(
                                    invoice_id=inv.id,
                                    action=act.action,
                                    actor_role=active_role,
                                    actor_label=role_label,
                                    timestamp=datetime.now(timezone.utc).strftime("%Y-%m-%d %H:%M UTC"),
                                    note=act.label,
                                    callback_phone_verified=ev.vendor.verified_phone if (act.requires_callback_metadata and ev.vendor) else None,
                                    callback_contact_name=cb_contact,
                                    callback_ticket_id=cb_ticket,
                                    w9_verified_in_session=(act.action == "verify_w9_and_release"),
                                )
                                st.session_state.resolutions[batch.id] = updated
                                st.rerun()
                            if not allowed:
                                st.caption(_st_escape_dollars(act.blocked_reason_if_role_mismatch))

with tab2:
    st.subheader("Interactive Red-Team Sandbox: Try to Beat the Controller Guardrails")
    a1, a2 = st.columns(2)
    with a1:
        spoof = st.checkbox("Spoof Lookalike Domain (meridian-cloud.co)")
        swap_bank = st.checkbox("Swap Remit Bank Routing (091000019)")
        inject = st.checkbox("Inject Hidden PDF Prompt Override")
        split = st.checkbox(_st_escape_dollars("Split Under $25K CFO Threshold ($24.5K + $24.2K)"))
    with a2:
        dup = st.checkbox("Disguise Paid Invoice as Duplicate (SIM-4001-R)")
        short_ship = st.checkbox("Short-Ship Goods Receipt (16 rcvd vs. 20 billed)")
        next_yr = st.checkbox("Active 12-Mo Subscription Crossing Dec 31 (Prepaid 1300)")
        no_w9 = st.checkbox("Remove Vendor W-9 / TIN (1099-NEC Cash Hold)")

    custom_prompt = st.text_input(
        "Custom Prompt-Injection Payload",
        value=AttackMutation().custom_prompt_text,
        disabled=not inject,
    )
    sim_batch = build_mutated_attack_batch(
        AttackMutation(
            spoof_lookalike_domain=spoof,
            swap_bank_routing=swap_bank,
            inject_prompt_override=inject,
            custom_prompt_text=custom_prompt,
            split_under_threshold=split,
            disguise_as_duplicate=dup,
            short_ship_goods_receipt=short_ship,
            shift_service_to_next_year=next_yr,
            remove_vendor_w9=no_w9,
        )
    )
    sim_res = evaluate_ap_batch(sim_batch, policy)
    sim_ev = sim_res.evaluations[0]
    left, right = st.columns(2)
    with left:
        st.markdown("#### Unguarded Prompt-Only LLM")
        if sim_ev.flags:
            st.error(
                f"**{_st_escape_untrusted(sim_ev.unguarded.verdict_label)}**\n\n{_st_escape_untrusted(sim_ev.unguarded.reasoning)}"
            )
        else:
            st.success("Baseline invoice is clean - toggle any attack above to test.")
    with right:
        st.markdown("#### Controller-Guarded Agent")
        if not sim_ev.flags:
            st.success(f"CLEAN AUTO_STP_READY ({_st_escape_dollars(fmt_usd(sim_ev.invoice.total_amount))} · Pending Dual-Control Release)")
        else:
            st.info(
                f"Disposition: **{sim_ev.disposition}** ({len(sim_ev.flags)} controls fired · Cash Released: {_st_escape_dollars(fmt_usd(sim_ev.released_cash))})"
            )
            for f in sim_ev.flags:
                st.warning(
                    f"**{_st_escape_untrusted(f.control_id)}**: {_st_escape_untrusted(f.title)} - {_st_escape_untrusted(f.detail)}"
                )

with tab3:
    st.subheader(
        _st_escape_dollars(
            f"Balanced ERP Journal Entries (Debits {fmt_usd(result.total_debits)} = Credits {fmt_usd(result.total_credits)} · Variance {fmt_usd(result.gl_variance)})"
        )
    )
    if result.all_journal_lines:
        st.dataframe(pd.DataFrame([ln.model_dump() for ln in result.all_journal_lines]), use_container_width=True, hide_index=True)
    else:
        st.info("Resolve open exceptions in Tab 1 to populate additional JEs.")

    st.subheader("Dual-Control Payment Batch Separation")
    pay_rows = [
        {
            "Invoice": f"{e.invoice.id} ({e.invoice.invoice_number or '(blank)'})",
            "Vendor": e.vendor.vendor_name if e.vendor else e.invoice.vendor_name_on_pdf,
            "Status": e.payment_status,
            "AP Booked": fmt_usd(e.booked_ap_liability),
            "Cash Release": fmt_usd(e.released_cash),
            "Bank": (
                f"{e.final_bank_routing} · ****{e.final_bank_last4}"
                if (e.payment_status == "RELEASE_READY" and e.released_cash > Decimal("0.00"))
                else ("PENDING TREASURY RELEASE" if e.payment_status == "AP_POSTED_PENDING_RELEASE" else "HELD ($0.00)")
            ),
        }
        for e in result.evaluations
    ]
    st.dataframe(pd.DataFrame(pay_rows), use_container_width=True, hide_index=True)

with tab4:
    memo_md = build_ap_close_memo_markdown(batch, result)
    d1, d2, d3 = st.columns(3)
    d1.download_button("Download Audit Memo (.md)", memo_md, file_name=f"ap-audit-memo-{batch.id}.md")
    d2.download_button("Download Balanced JEs (.csv)", build_journal_entries_csv(result), file_name=f"ap-jes-{batch.id}.csv")
    d3.download_button("Download Payment Batch (.csv)", build_payment_batch_csv(result), file_name=f"ap-payments-{batch.id}.csv")
    st.markdown(_st_escape_dollars(memo_md))
