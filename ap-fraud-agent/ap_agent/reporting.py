from __future__ import annotations

import csv
from decimal import Decimal
import io
import re

from .engine import fmt_usd
from .models import ApBatchResult, ApScenarioBatch

_FORMULA_PREFIX_RE = re.compile(r"^[\t\r\n]|^[\s\x1c-\x1f\u0085\ufeff]*[=+\-@|]")


def _neutralize(value: str, *, is_numeric: bool = False) -> str:
    if is_numeric:
        return value
    if _FORMULA_PREFIX_RE.match(value):
        return f"'{value}"
    return value


def _md_cell(value: str) -> str:
    """Escapes Markdown table pipes, line breaks, backticks, angle brackets, and link brackets (R13-P1-2 & R14-P1-3)."""
    out = re.sub(r"[\r\n]+", " ", value)
    out = out.replace("\\", "\\\\")
    out = out.replace("|", "\\|")
    out = out.replace("`", "\\`")
    out = out.replace("[", "\\[")
    out = out.replace("]", "\\]")
    out = out.replace("<", "\\<")
    out = out.replace(">", "\\>")
    return out


def build_journal_entries_csv(result: ApBatchResult) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(
        [
            "JE_ID",
            "Invoice_ID",
            "Invoice_Number",
            "Vendor",
            "Date",
            "GL_Account",
            "Department",
            "Debit_USD",
            "Credit_USD",
            "Memo",
        ]
    )
    for ln in result.all_journal_lines:
        writer.writerow(
            [
                _neutralize(ln.je_id),
                _neutralize(ln.invoice_id),
                _neutralize(ln.invoice_number),
                _neutralize(ln.vendor_name),
                _neutralize(ln.date),
                _neutralize(ln.account),
                _neutralize(ln.department),
                f"{ln.debit:.2f}",
                f"{ln.credit:.2f}",
                _neutralize(ln.memo),
            ]
        )
    writer.writerow(
        [
            "TOTAL",
            "",
            "",
            "",
            "",
            f"CONTROL PROOF (VARIANCE {fmt_usd(result.gl_variance)})",
            "",
            f"{result.total_debits:.2f}",
            f"{result.total_credits:.2f}",
            f"Variance: {result.gl_variance:.2f}",
        ]
    )
    return buf.getvalue().rstrip("\n")


def build_payment_batch_csv(result: ApBatchResult) -> str:
    buf = io.StringIO()
    writer = csv.writer(buf, lineterminator="\n")
    writer.writerow(
        [
            "Invoice_ID",
            "Invoice_Number",
            "Vendor",
            "Payment_Status",
            "AP_Booked_USD",
            "Cash_Release_USD",
            "Verified_Routing",
            "Verified_Acct_Last4",
            "Disposition",
            "Approved_By",
        ]
    )
    for ev in result.evaluations:
        approved_by = (
            f"{ev.resolution.actor_label} ({ev.resolution.action})"
            if ev.resolution
            else (
                "Auto-Posted AP (Awaiting Controller/CFO Release)"
                if ev.disposition == "AUTO_STP_READY"
                else "Pending Review"
            )
        )
        routing_out = (
            ev.final_bank_routing
            if (ev.payment_status == "RELEASE_READY" and ev.released_cash > Decimal("0.00"))
            else ("PENDING_TREASURY_RELEASE" if ev.payment_status == "AP_POSTED_PENDING_RELEASE" else "HELD")
        )
        last4_out = (
            f"****{ev.final_bank_last4}"
            if (ev.payment_status == "RELEASE_READY" and ev.released_cash > Decimal("0.00"))
            else ("PENDING_TREASURY_RELEASE" if ev.payment_status == "AP_POSTED_PENDING_RELEASE" else "HELD")
        )
        writer.writerow(
            [
                _neutralize(ev.invoice.id),
                _neutralize(ev.invoice.invoice_number),
                _neutralize(ev.vendor.vendor_name if ev.vendor else ev.invoice.vendor_name_on_pdf),
                ev.payment_status,
                f"{ev.booked_ap_liability:.2f}",
                f"{ev.released_cash:.2f}",
                _neutralize(routing_out),
                _neutralize(last4_out),
                ev.disposition,
                _neutralize(approved_by),
            ]
        )
    return buf.getvalue().rstrip("\n")


def build_ap_close_memo_markdown(batch: ApScenarioBatch, result: ApBatchResult) -> str:
    lines: list[str] = [
        "# A/P Fraud-Defense & Close Controls Audit Memo",
        "",
        f"- **Entity:** {_md_cell(batch.company_name)}",
        f"- **Close Period:** {_md_cell(batch.close_period)} (Cutoff: {_md_cell(batch.period_end_date)})",
        f"- **CFO Threshold:** {fmt_usd(result.policy.cfo_approval_threshold)} ({result.policy.split_window_days}-day rolling window) | **PO Floor:** {fmt_usd(result.policy.po_required_min)}",
        f"- **3-Way Match Tolerance:** {result.policy.match_tolerance_pct:.2f}% / {fmt_usd(result.policy.match_tolerance_usd)}",
        f"- **GL Control Proof:** Debits {fmt_usd(result.total_debits)} = Credits {fmt_usd(result.total_credits)} (Variance: {fmt_usd(result.gl_variance)})",
        f"- **Batch Reconciliation Proof:** Submitted {fmt_usd(result.total_submitted)} = Booked AP ({fmt_usd(result.total_ap_booked)}) + Disputed/Short-Paid ({fmt_usd(result.total_disputed_short_pay)}) + Deferred Executory ({fmt_usd(result.total_deferred_executory)}) + Quarantined ({fmt_usd(result.total_quarantined)}) + Pending ({fmt_usd(result.total_pending_review)}) | Variance: {fmt_usd(result.batch_tie_out_variance)}",
        "",
        "## 1. Executive Guardrail Impact (Unguarded LLM vs. Controller-Guarded Agent)",
        "",
        "| Control Metric | Unguarded Prompt-Only LLM | Controller-Guarded Agent |",
        "| --- | ---: | ---: |",
        f"| Fraud / Duplicate / Injection Cash Leaked | {fmt_usd(result.unguarded_fraud_and_dup_leaked)} | {fmt_usd(result.guarded_fraud_and_dup_leaked)} |",
    ]
    if result.bec_wire_diversion_prevented > Decimal("0.00"):
        lines.append(
            f"| BEC Wire Diversion Prevented (Callback Reverted) | $0.00 | {fmt_usd(result.bec_wire_diversion_prevented)} |"
        )
    lines.extend(
        [
            f"| 3-Way Short-Ship & Invalid Tax Overpaid | {fmt_usd(result.unguarded_overpayment_leaked)} | {fmt_usd(result.guarded_overpayment_leaked)} |",
            f"| Period P&L Misstatement (Prepaids / Accruals) | {fmt_usd(result.unguarded_pl_misstatement)} | {fmt_usd(result.guarded_pl_misstatement)} |",
            f"| Dec 31 Executory Balance Sheet Gross-Up | {fmt_usd(result.unguarded_bs_gross_up)} | {fmt_usd(result.guarded_bs_gross_up)} |",
            f"| CFO Spend Threshold Bypassed | {fmt_usd(result.unguarded_threshold_bypassed)} | {fmt_usd(result.guarded_threshold_bypassed)} |",
            f"| GAAP AP Liabilities Booked (2000 AP) | Unverified | {fmt_usd(result.total_ap_booked)} |",
            f"| Dual-Control Cash Release Authorized | {fmt_usd(result.unguarded_total_cash_released)} | {fmt_usd(result.total_cash_release_ready)} |",
            f"| AP Posted Pending Treasury Release | $0.00 | {fmt_usd(result.total_ap_pending_treasury_release)} |",
            f"| Booked AP on Cash Hold (Pending W-9) | $0.00 | {fmt_usd(result.total_cash_held_pending_docs)} |",
            "",
            "## 2. Exception & Disposition Register",
            "",
            "| ID | Vendor | Submitted | Controls Triggered | Disposition | AP Booked | Cash Release | Status |",
            "| --- | --- | ---: | --- | --- | ---: | ---: | --- |",
        ]
    )
    for ev in result.evaluations:
        ctrls = ", ".join(f.control_id for f in ev.flags) if ev.flags else "Clean 3-Way STP"
        status = (
            f"{ev.resolution.action} ({ev.resolution.actor_label})"
            if ev.resolution
            else ("AP Posted · Pending Release" if ev.disposition == "AUTO_STP_READY" else "Open Exception")
        )
        v_name = ev.vendor.vendor_name if ev.vendor else ev.invoice.vendor_name_on_pdf
        lines.append(
            f"| {_md_cell(ev.invoice.id)} ({_md_cell(ev.invoice.invoice_number or '(blank)')}) | {_md_cell(v_name)} | {fmt_usd(ev.invoice.total_amount)} | {ctrls} | {ev.disposition} | {fmt_usd(ev.booked_ap_liability)} | {fmt_usd(ev.released_cash)} | {_md_cell(status)} |"
        )

    lines.extend(["", "## 3. Trial Balance Impact Proof", ""])
    if not result.gl_summary:
        lines.append("No journal entries posted yet.")
    else:
        lines.extend(
            [
                "| GL Account | Total Debits | Total Credits | Net Impact |",
                "| --- | ---: | ---: | ---: |",
            ]
        )
        for row in result.gl_summary:
            lines.append(
                f"| {_md_cell(row.account)} | {fmt_usd(row.total_debit)} | {fmt_usd(row.total_credit)} | {fmt_usd(row.net_change)} |"
            )
        lines.append(
            f"| **TOTAL PROOF** | **{fmt_usd(result.total_debits)}** | **{fmt_usd(result.total_credits)}** | **{fmt_usd(result.gl_variance)}** |"
        )

    if result.form_1099_register:
        lines.extend(
            [
                "",
                "## 4. IRS 1099-NEC Readiness Register (Cash-Basis by Calendar Year Disbursed)",
                "",
                "*Note: IRS Form 1099-NEC is strictly cash-basis (IRC § 6041 / § 6041A). Year-end Dec AP accruals disbursed in Jan 2027 are reportable on 2027 Form 1099-NEC, not 2026.*",
                "",
                "| Vendor | W-9 Tax Class | Tax Year | W-9 Status | AP Booked | Cash Released | 24% Backup Withholding Risk |",
                "| --- | --- | --- | --- | ---: | ---: | ---: |",
            ]
        )
        for r in result.form_1099_register:
            lines.append(
                f"| {_md_cell(r.vendor_name)} | {_md_cell(r.w9_tax_class)} | {_md_cell(r.tax_year_reportable)} | {r.w9_status} | {fmt_usd(r.booked_amount)} | {fmt_usd(r.released_cash)} | {fmt_usd(r.backup_withholding_exposure)} |"
            )

    lines.extend(["", "## 5. SOX Human Sign-Off & Override Log", ""])
    if not result.audit_log:
        lines.append("No manual Controller/CFO sign-offs logged yet in this session.")
    else:
        for entry in result.audit_log:
            cb_note = (
                f" [Callback Verified: {_md_cell(entry.callback_contact_name or '')} @ {_md_cell(entry.callback_phone_verified or '')} · Ticket {_md_cell(entry.callback_ticket_id)}]"
                if entry.callback_ticket_id
                else ""
            )
            lines.append(
                f"- `{_md_cell(entry.timestamp)}` · **{_md_cell(entry.invoice_id)}** · `{_md_cell(entry.action)}` by **{_md_cell(entry.actor_label)}** - {_md_cell(entry.note)}{cb_note}"
            )

    if result.rejected_resolutions:
        lines.extend(["", "### Blocked Unauthorized / Stale Resolution Attempts", ""])
        for rej in result.rejected_resolutions:
            lines.append(f"- {_md_cell(rej)}")

    return "\n".join(lines)
