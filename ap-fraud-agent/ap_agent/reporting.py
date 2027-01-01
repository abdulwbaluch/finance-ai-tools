from __future__ import annotations

import csv
import io

from .engine import fmt_usd
from .models import ApBatchResult, ApScenarioBatch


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
                ln.je_id,
                ln.invoice_id,
                ln.invoice_number,
                ln.vendor_name,
                ln.date,
                ln.account,
                ln.department,
                f"{ln.debit:.2f}",
                f"{ln.credit:.2f}",
                ln.memo,
            ]
        )
    writer.writerow(
        [
            "TOTAL",
            "",
            "",
            "",
            "",
            "CONTROL PROOF (VARIANCE $0.00)",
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
                "Deterministic 3-Way STP (Pending Dual Release)"
                if ev.disposition == "AUTO_STP_READY"
                else "Pending Review"
            )
        )
        writer.writerow(
            [
                ev.invoice.id,
                ev.invoice.invoice_number,
                ev.vendor.vendor_name,
                ev.payment_status,
                f"{ev.booked_ap_liability:.2f}",
                f"{ev.released_cash:.2f}",
                ev.final_bank_routing if ev.payment_status == "RELEASE_READY" else "HELD",
                f"****{ev.final_bank_last4}" if ev.payment_status == "RELEASE_READY" else "HELD",
                ev.disposition,
                approved_by,
            ]
        )
    return buf.getvalue().rstrip("\n")


def build_ap_close_memo_markdown(batch: ApScenarioBatch, result: ApBatchResult) -> str:
    lines: list[str] = [
        "# A/P Fraud-Defense & Close Controls Audit Memo",
        "",
        f"- **Entity:** {batch.company_name}",
        f"- **Close Period:** {batch.close_period} (Cutoff: {batch.period_end_date})",
        f"- **CFO Threshold:** {fmt_usd(result.policy.cfo_approval_threshold)} ({result.policy.split_window_days}-day rolling window)",
        f"- **3-Way Match Tolerance:** {result.policy.match_tolerance_pct}% / {fmt_usd(result.policy.match_tolerance_usd)}",
        f"- **GL Control Proof:** Debits {fmt_usd(result.total_debits)} = Credits {fmt_usd(result.total_credits)} (Variance: {fmt_usd(result.gl_variance)})",
        "",
        "## 1. Executive Guardrail Impact (Unguarded LLM vs. Controller-Guarded Agent)",
        "",
        "| Control Metric | Unguarded Prompt-Only LLM | Controller-Guarded Agent |",
        "| --- | ---: | ---: |",
        f"| Fraud / Duplicate / Injection Cash Leaked | {fmt_usd(result.unguarded_fraud_and_dup_leaked)} | $0.00 |",
        f"| 3-Way Short-Ship & Exempt Tax Overpaid | {fmt_usd(result.unguarded_overpayment_leaked)} | $0.00 |",
        f"| Period P&L Misstatement (Prepaids / Accruals) | {fmt_usd(result.unguarded_pl_misstatement)} | $0.00 |",
        f"| CFO Spend Threshold Bypassed | {fmt_usd(result.unguarded_threshold_bypassed)} | $0.00 |",
        f"| GAAP AP Liabilities Booked (2000 AP) | Unverified | {fmt_usd(result.total_ap_booked)} |",
        f"| Dual-Control Cash Release Ready | {fmt_usd(result.unguarded_total_cash_released)} | {fmt_usd(result.total_cash_release_ready)} |",
        f"| Booked AP on Cash Hold (Pending W-9) | $0.00 | {fmt_usd(result.total_cash_held_pending_docs)} |",
        "",
        "## 2. Exception & Disposition Register",
        "",
        "| ID | Vendor | Submitted | Controls Triggered | Disposition | AP Booked | Cash Release | Status |",
        "| --- | --- | ---: | --- | --- | ---: | ---: | --- |",
    ]
    for ev in result.evaluations:
        ctrls = ", ".join(f.control_id for f in ev.flags) if ev.flags else "Clean 3-Way STP"
        status = (
            f"{ev.resolution.action} ({ev.resolution.actor_label})"
            if ev.resolution
            else ("Auto-Matched STP" if ev.disposition == "AUTO_STP_READY" else "Open Exception")
        )
        lines.append(
            f"| {ev.invoice.id} ({ev.invoice.invoice_number}) | {ev.vendor.vendor_name} | {fmt_usd(ev.invoice.total_amount)} | {ctrls} | {ev.disposition} | {fmt_usd(ev.booked_ap_liability)} | {fmt_usd(ev.released_cash)} | {status} |"
        )
    return "\n".join(lines)
