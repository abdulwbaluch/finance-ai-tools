from __future__ import annotations

from datetime import date

from .models import Asc606Result, ContractExtraction


def generate_technical_memo(contract: ContractExtraction, result: Asc606Result) -> str:
    """Generate an audit-ready 5-Step ASC 606 Technical Accounting Memorandum in Markdown."""
    amendment_labels = {
        "separate_contract": "Separate Contract (ASC 606-10-25-12)",
        "prospective": "Prospective - Termination of Old Contract & Creation of New Contract (ASC 606-10-25-13(a))",
        "cumulative_catch_up": "Cumulative Catch-Up Adjustment (ASC 606-10-25-13(b))",
    }

    term_months = max(
        1,
        (contract.contract_end.year - contract.contract_start.year) * 12
        + (contract.contract_end.month - contract.contract_start.month)
        + 1,
    )
    lines: list[str] = [
        f"# ASC 606 Technical Accounting Memorandum",
        "",
        f"**Customer:** {contract.customer_name}  ",
        f"**Contract:** {contract.contract_title}  ",
        f"**Contract Term:** {contract.contract_start.isoformat()} to {contract.contract_end.isoformat()}  ",
        f"**Payment Terms:** {contract.payment_terms}  ",
        f"**Proration Policy:** {'Exact Daily' if result.proration_method == 'exact_daily' else 'Equal Monthly'}  ",
        f"**Prepared:** {date.today().isoformat()} (Automated Extraction + Deterministic Engine; Pending Controller Sign-Off)",
        "",
        "---",
        "",
        "## Executive Summary",
        "",
        f"- **Gross Customer Billings:** `${result.gross_customer_billings:,.2f}`",
        f"- **Third-Party Partner Pass-Through (Agent Payable):** `${result.partner_passthrough_total:,.2f}`",
        f"- **Principal Hardware COGS (OEM Vendor Cost):** `${result.principal_cogs_total:,.2f}`",
        f"- **Net Effective Transaction Price (ASC 606 Revenue):** `${result.effective_transaction_price:,.2f}`",
        f"- **Audit Tie-Out Status:** `{'PASS' if result.tie_out.passed else 'FAIL'}` "
        f"(Revenue Variance: `${result.tie_out.revenue_variance:,.2f}` | JE Variance: `${result.tie_out.je_variance:,.2f}`)"
        + (
            f" · **GAAP HOLD ({len(result.gaap_hold_reasons)} open judgment(s)):** {'; '.join(result.gaap_hold_reasons)}"
            if result.gaap_hold_reasons
            else ""
        ),
        "",
        "---",
        "",
        "## 5-Step ASC 606 Evaluation",
        "",
        "### Step 1: Identify the Contract with a Customer (ASC 606-10-25-1)",
        (
            (
                f"Executed Order Form / MSA with **{contract.customer_name}** dated {contract.execution_date.isoformat()} "
                f"includes a {contract.termination_notice_days or 30}-day termination-for-convenience clause with pro-rata refund "
                f"and no substantive penalty. Under **ASC 606-10-25-3 / 25-4**, enforceable rights do not span the stated {term_months}-month term; "
                "revenue is capped per enforceable billing tranche ($0.00 Contract Asset), and prepaid balances beyond the notice window "
                "represent refundable customer deposits (ASC 606-10-45-2 / 25-7 / 25-8)."
                if result.tfc_enforced
                else f"**GAAP HOLD (ASC 606-10-25-3 / 25-4):** Executed Order Form / MSA with **{contract.customer_name}** dated "
                f"{contract.execution_date.isoformat()} contains an unresolved {contract.termination_notice_days or 30}-day "
                f"termination-for-convenience clause with pro-rata refund. This pro-forma {term_months}-month schedule is strictly illustrative "
                "assuming Legal excises the TFC clause or adds a substantive penalty prior to posting."
            )
            if (contract.termination_for_convenience and contract.termination_refund_pro_rata)
            else f"Executed Order Form / MSA with **{contract.customer_name}** dated {contract.execution_date.isoformat()} establishes enforceable rights, commercial substance, and explicit payment terms ({contract.payment_terms})."
        ),
    ]

    if contract.termination_for_convenience and not contract.termination_refund_pro_rata:
        lines.append(
            f"- **Enforceable Term Caution (ASC 606-10-25-3 / 25-4):** Termination-for-convenience clause detected "
            f"({contract.termination_notice_days or 'notice'} days"
            + (", pro-rata refund" if contract.termination_refund_pro_rata else "")
            + "). Controller sign-off required to confirm enforceable duration."
        )

    lines.extend(
        [
            "",
            "### Step 2: Identify Performance Obligations (ASC 606-10-25-14)",
            "After evaluating distinctness (capable of being distinct + distinct within the context of the contract):",
            "",
        ]
    )

    for alloc in result.allocated_obligations:
        pattern_label = (
            f"Over Time ({alloc.start_date.isoformat()} to {alloc.end_date.isoformat()})"
            if alloc.recognition_pattern == "over_time"
            else f"Point in Time (Delivery: {(alloc.delivery_date or alloc.start_date).isoformat()})"
        )
        bundled_note = (
            f" - includes non-distinct bundled item(s): {', '.join(alloc.bundled_member_names)}"
            if alloc.bundled_member_names
            else ""
        )
        pa_note = ""
        if alloc.pob_type == "partner_hardware":
            pa_note = (
                " - **Principal (Gross)**"
                if alloc.is_principal
                else f" - **Agent (Net Commission; ${alloc.partner_payable:,.2f} remitted to OEM)**"
            )
        lines.append(f"- **{alloc.name}** - {pattern_label}{bundled_note}{pa_note}")

    lines.extend(
        [
            "",
            "### Step 3: Determine the Transaction Price (ASC 606-10-32-2)",
            f"Total net transaction price allocated to revenue is **${result.effective_transaction_price:,.2f}** "
            f"(out of ${result.gross_customer_billings:,.2f} total customer billings).",
        ]
    )

    if contract.sla_credit_cap_pct:
        lines.append(
            f"- **Variable Consideration (ASC 606-10-32-5):** SLA credit cap of {contract.sla_credit_cap_pct}% noted; "
            "constrained at $0.00 assuming historical uptime exceeds threshold."
        )
    if contract.renewal_discount_pct:
        lines.append(
            f"- **Material Right Assessment (ASC 606-10-55-42):** {contract.renewal_discount_pct}% renewal discount flagged for Controller evaluation."
        )

    lines.extend(
        [
            "",
            "### Step 4: Allocate Transaction Price via Relative SSP (ASC 606-10-32-28)",
            "",
            "| Performance Obligation | Contract Price | Standalone Selling Price (SSP) | SSP Weight | Allocated Revenue | Pattern |",
            "| --- | ---: | ---: | ---: | ---: | --- |",
        ]
    )

    for alloc in result.allocated_obligations:
        contract_col = (
            f"${alloc.gross_billed:,.2f} gross -> ${alloc.contract_price:,.2f} net"
            if (alloc.pob_type == "partner_hardware" and not alloc.is_principal)
            else f"${alloc.contract_price:,.2f}"
        )
        lines.append(
            f"| {alloc.name} | {contract_col} | ${alloc.ssp:,.2f} | "
            f"{alloc.ssp_weight_pct:.2f}% | **${alloc.allocated_price:,.2f}** | "
            f"{'Over Time' if alloc.recognition_pattern == 'over_time' else 'Point in Time'} |"
        )

    lines.extend(
        [
            "",
            "### Step 5: Recognize Revenue & Balance Sheet Presentation (ASC 606-10-45)",
            f"- Over-time obligations are recognized ratably using **{'exact daily' if result.proration_method == 'exact_daily' else 'equal monthly'}** proration with exact penny residual absorbed in the final period.",
            "- Point-in-time hardware obligations recognize upon transfer of control (FOB Shipping Point / delivery date).",
            "- Contract Assets (**1260 Contract Asset · ASC 606-10-45-3**) and Contract Liabilities (**2300 Deferred Revenue**) are presented **net at the contract level** per period (distinct from unconditional **1250 Unbilled Receivables** under ASC 606-10-45-4).",
        ]
    )

    if contract.amendment and result.amendment_treatment_applied:
        am = contract.amendment
        lines.extend(
            [
                "",
                "### Contract Modification Analysis (ASC 606-10-25-10 through 25-13)",
                f"- **Effective Date:** {am.effective_date.isoformat()}",
                f"- **Scope:** {am.description}",
                f"- **Incremental Consideration vs. SSP:** ${am.incremental_consideration:,.2f} vs. ${am.incremental_ssp:,.2f} SSP",
                f"- **Treatment Applied:** **{amendment_labels[result.amendment_treatment_applied]}**",
            ]
        )

    # Principal vs Agent section if applicable
    pa_pobs = [p for p in contract.performance_obligations if p.principal_agent.applicable]
    if pa_pobs:
        lines.extend(["", "### Principal vs. Agent Assessment (ASC 606-10-55-36 through 55-40)", ""])
        for p in pa_pobs:
            alloc = next((a for a in result.allocated_obligations if a.id == p.id), None)
            pa = p.principal_agent
            lines.extend(
                [
                    f"- **Item:** {p.name}",
                    f"  - Primary Fulfillment Responsibility: `{'Yes' if pa.primary_fulfillment_responsibility else 'No'}`",
                    f"  - Inventory Risk Before Transfer: `{'Yes' if pa.inventory_risk else 'No'}`",
                    f"  - Pricing Discretion: `{'Yes' if pa.pricing_discretion else 'No'}`",
                    "  - *Method:* Indicators evaluated holistically under ASC 606-10-55-37 (control governs; no mechanical 2-of-3 count).",
                    f"  - **Conclusion Applied:** `{'Principal (Gross)' if (alloc and alloc.is_principal) else 'Agent (Net)'}`",
                ]
            )

    if result.flags:
        lines.extend(["", "---", "", "## Controller Review & GAAP Flags", ""])
        for flag in result.flags:
            signoff = " *(Controller sign-off required)*" if flag.requires_controller_signoff else ""
            lines.append(f"- **[{flag.severity.upper()}] {flag.title}** (`{flag.asc_reference}`){signoff}")
            lines.append(f"  - {flag.detail}")
            if flag.source_quote:
                lines.append(f'  - > *"{flag.source_quote}"*')

    if contract.citations:
        lines.extend(["", "---", "", "## Verbatim Contract Citations", ""])
        for c in contract.citations:
            sec = f" ({c.section})" if c.section else ""
            lines.append(f'- **{c.field}{sec}:** *"{c.quote}"*')

    lines.extend(["", "---", "", "## Controller Audit Trail & Overrides", ""])
    for entry in result.audit_trail:
        lines.append(f"- {entry}")

    lines.append("")
    return "\n".join(lines)
