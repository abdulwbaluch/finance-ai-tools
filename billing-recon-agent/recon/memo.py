from __future__ import annotations

from .models import CloseDataset, ReconciliationResult


def generate_close_memo(dataset: CloseDataset, result: ReconciliationResult) -> str:
    status_str = (
        "RECONCILED ($0.00 variance)"
        if result.fully_reconciled
        else f"OPEN - ${result.remaining_open_variance:,.2f} remaining ({result.open_exception_count} open)"
    )
    lines = [
        f"# Month-End Order-to-Cash Reconciliation Sign-Off - {dataset.period_label}",
        "",
        f"**Close Period:** {dataset.period_start} to {dataset.period_end}  ",
        f"**Reconciliation Status:** {status_str}  ",
        f"**FX Dust Tolerance Policy:** ${result.fx_dust_tolerance:,.2f}  ",
        f"**Adjusting JE Balance Check:** Debits ${result.je_total_debits:,.2f} = Credits ${result.je_total_credits:,.2f} (Variance: ${result.je_variance:,.2f})  ",
        "",
        "---",
        "",
        "## 1. Executive Summary",
        "",
        f"- **Chargebee Total Billed:** ${result.chargebee_total_billed:,.2f}",
        f"- **Current Open Net-30 A/R (Not Yet Due):** ${result.normal_open_ar:,.2f}",
        f"- **Expected Settled Cash Inflows (Stripe Payouts + Wires):** ${result.stripe_and_wire_expected_cash:,.2f}",
        f"- **Verified Ending 1050 Stripe Clearing (Payouts in Transit):** ${result.expected_in_transit_clearing:,.2f}",
        f"- **ERP Cash Posted (Pre-Adj → Post-Adj):** ${result.erp_pre_approval_cash:,.2f} → ${result.erp_post_approval_cash:,.2f}",
        f"- **Exceptions Resolved / Total:** {result.resolved_exception_count} / {len(result.exceptions)} ({result.auto_cleared_count} auto-cleared)",
        "",
        "## 2. General Ledger 3-Way Account Tie-Out",
        "",
        "| Account | Expected | Pre-Adj ERP | Post-Adj ERP | Variance |",
        "| --- | ---: | ---: | ---: | ---: |",
    ]
    for row in result.gl_tie_outs:
        lines.append(
            f"| {row.account_code} · {row.account_name} | ${row.expected_balance:,.2f} | "
            f"${row.pre_approval_balance:,.2f} | ${row.post_approval_balance:,.2f} | ${row.remaining_variance:,.2f} |"
        )

    lines.extend(["", "## 3. Exception Disposition Log", ""])
    if not result.exceptions:
        lines.append("- Zero exceptions detected across Chargebee, Stripe, and ERP GL.")
    else:
        for exc in result.exceptions:
            badge = exc.status.upper()
            ai_tag = (
                f" [AI Match {exc.ai_triage.confidence_pct}% · Verified]"
                if (exc.ai_triage and exc.ai_triage.deterministic_sum_verified)
                else (
                    f" [AI Match {exc.ai_triage.confidence_pct}% · Ambiguous - Manual Review]"
                    if exc.ai_triage
                    else ""
                )
            )
            lines.append(f"- **[{badge}] {exc.title}** (${exc.variance_impact:,.2f}){ai_tag}: {exc.summary}")
            lines.append(f"  - *Chargebee:* {exc.evidence.chargebee}")
            lines.append(f"  - *Stripe:* {exc.evidence.stripe}")
            lines.append(f"  - *ERP GL:* {exc.evidence.erp_gl}")

    lines.extend(["", "## 4. Controller Audit Trail", ""])
    for item in result.audit_trail:
        lines.append(f"- {item}")

    return "\n".join(lines)
