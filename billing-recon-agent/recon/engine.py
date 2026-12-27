from __future__ import annotations

from collections import defaultdict
from decimal import Decimal, ROUND_HALF_UP
from itertools import combinations
import re

from .models import (
    AiTriageSuggestion,
    ChargebeeInvoice,
    CloseDataset,
    ErpGlEntry,
    GlAccountTieOut,
    JournalEntryLine,
    ReconciliationException,
    ReconciliationPolicy,
    ReconciliationResult,
    StripeTransaction,
    ThreeWayEvidence,
)

PENNY = Decimal("0.01")
ZERO = Decimal("0.00")
FX_DUST_CEILING = Decimal("5.00")
FX_DUST_AGGREGATE_CAP = Decimal("25.00")

ACCOUNT_NAMES: dict[str, str] = {
    "1000": "Operating Cash (Bank)",
    "1050": "Stripe Clearing (Undeposited Funds)",
    "1200": "Accounts Receivable (Cleared Billings)",
    "2200": "Unapplied Customer Cash",
    "4900": "Refunds & Chargebacks",
    "5200": "Payment Processing Fees",
    "5210": "Chargeback & Dispute Fees",
    "6900": "Foreign Exchange Gain / Loss",
}


def q(val: Decimal) -> Decimal:
    return val.quantize(PENNY, rounding=ROUND_HALF_UP)


def _norm_tokens(text: str) -> set[str]:
    return {t for t in re.findall(r"[a-z0-9]+", text.lower()) if len(t) >= 3}


def _find_exact_invoice_subset(
    target: Decimal,
    memo: str,
    open_invoices: list[ChargebeeInvoice],
) -> tuple[list[ChargebeeInvoice], int, bool, int] | None:
    """Deterministic subset-sum verification for messy unapplied wire memos with ambiguity guard."""
    memo_lower = memo.lower()
    memo_tokens = _norm_tokens(memo)

    # First check direct invoice numeric suffixes mentioned in the bank memo
    mentioned = [
        inv
        for inv in open_invoices
        if inv.invoice_id.lower() in memo_lower
        or (inv.invoice_id.split("-")[-1] in memo_lower and len(inv.invoice_id.split("-")[-1]) >= 4)
    ]
    if mentioned and q(sum((i.invoice_amount for i in mentioned), ZERO)) == q(target):
        return mentioned, 96, False, 1

    # Next group open invoices by customer with token overlap and verify exact penny sum
    by_customer: dict[str, list[ChargebeeInvoice]] = defaultdict(list)
    for inv in open_invoices:
        by_customer[inv.customer_name].append(inv)

    for customer, invs in by_customer.items():
        cust_tokens = _norm_tokens(customer)
        overlap = len(cust_tokens & memo_tokens)
        if overlap == 0:
            continue
        matches: list[list[ChargebeeInvoice]] = []
        for r in range(1, min(len(invs), 4) + 1):
            for combo in combinations(invs, r):
                if q(sum((i.invoice_amount for i in combo), ZERO)) == q(target):
                    matches.append(list(combo))
        if len(matches) == 1:
            return matches[0], 94, False, 1
        if len(matches) > 1:
            return matches[0], 55, True, len(matches)

    return None


def _apply_status(
    exc: ReconciliationException,
    policy: ReconciliationPolicy,
    audit_trail: list[str],
    auto_clear: bool = False,
) -> ReconciliationException:
    if auto_clear:
        exc.status = "auto_cleared"
        for line in exc.proposed_je:
            line.status = "auto_cleared"
        audit_trail.append(
            f"Auto-cleared '{exc.title}' (${exc.variance_impact:,.2f}) within ${policy.fx_dust_tolerance:,.2f} FX dust tolerance."
        )
    elif exc.id in policy.approved_exception_ids:
        exc.status = "approved"
        for line in exc.proposed_je:
            line.status = "posted"
        audit_trail.append(
            f"Controller approved & posted JE for '{exc.title}' (${exc.variance_impact:,.2f})."
        )
    elif exc.id in policy.dismissed_exception_ids:
        exc.status = "dismissed"
        for line in exc.proposed_je:
            line.status = "pending"
        audit_trail.append(f"Controller deferred/dismissed '{exc.title}' for follow-up.")
    return exc


def run_reconciliation_engine(
    dataset: CloseDataset,
    policy: ReconciliationPolicy | None = None,
) -> ReconciliationResult:
    policy = policy or ReconciliationPolicy()
    audit_trail: list[str] = [
        f"Close period: {dataset.period_label} ({dataset.period_start} to {dataset.period_end}).",
        f"FX rounding dust tolerance: ${q(policy.fx_dust_tolerance):,.2f}.",
    ]

    invoices_by_id = {inv.invoice_id: inv for inv in dataset.invoices}
    invoices_by_charge = {
        inv.stripe_charge_id: inv for inv in dataset.invoices if inv.stripe_charge_id
    }

    settled_txns: list[StripeTransaction] = []
    in_transit_txns: list[StripeTransaction] = []
    for txn in dataset.stripe_transactions:
        if txn.created_date <= dataset.period_end:
            if txn.payout_date is not None and txn.payout_date <= dataset.period_end:
                settled_txns.append(txn)
            else:
                in_transit_txns.append(txn)

    exceptions: list[ReconciliationException] = []
    matched_sync_gap_invoice_ids: set[str] = set()

    # ------------------------------------------------------------------
    # 1. Duplicate ERP Payout Posting Detection
    # ------------------------------------------------------------------
    stripe_payout_nets: dict[str, Decimal] = defaultdict(lambda: ZERO)
    for txn in settled_txns:
        if txn.payout_id:
            stripe_payout_nets[txn.payout_id] = q(stripe_payout_nets[txn.payout_id] + txn.net_amount)

    erp_cash_by_ref: dict[str, list[ErpGlEntry]] = defaultdict(list)
    for e in dataset.erp_entries:
        if e.account_code == "1000" and e.debit > ZERO:
            erp_cash_by_ref[e.reference_id].append(e)

    for payout_id, expected_net in sorted(stripe_payout_nets.items()):
        posted_entries = erp_cash_by_ref.get(payout_id, [])
        posted_sum = q(sum((e.debit for e in posted_entries), ZERO))
        excess = q(posted_sum - expected_net)
        if len(posted_entries) > 1 and excess > ZERO:
            je_ids = ", ".join(e.entry_id for e in posted_entries)
            exc_id = f"dup-{payout_id}"
            exc = ReconciliationException(
                id=exc_id,
                category="duplicate_gl_posting",
                severity="high",
                title=f"Duplicate Payout Posted in ERP ({payout_id})",
                summary=(
                    f"Stripe settled payout {payout_id} once for ${expected_net:,.2f}, "
                    f"but ERP posted {len(posted_entries)} cash entries ({je_ids}) totaling ${posted_sum:,.2f}."
                ),
                variance_impact=excess,
                action_note="Reverse duplicate bank-feed/webhook entry and disable duplicate payout import rule.",
                evidence=ThreeWayEvidence(
                    chargebee="Underlying customer invoices billed and closed once.",
                    stripe=f"Payout {payout_id} settled once for ${expected_net:,.2f}.",
                    erp_gl=f"Posted {len(posted_entries)}× to 1000 Cash ({je_ids}) = ${posted_sum:,.2f} (+${excess:,.2f} overstatement).",
                ),
                proposed_je=[
                    JournalEntryLine(
                        exception_id=exc_id,
                        entry_label="Reverse Duplicate Payout",
                        posting_date=dataset.period_end,
                        account_code="1050",
                        account_name=ACCOUNT_NAMES["1050"],
                        debit=excess,
                        credit=ZERO,
                        memo=f"Reverse duplicate ERP posting for Stripe payout {payout_id} ({je_ids})",
                    ),
                    JournalEntryLine(
                        exception_id=exc_id,
                        entry_label="Reverse Duplicate Payout",
                        posting_date=dataset.period_end,
                        account_code="1000",
                        account_name=ACCOUNT_NAMES["1000"],
                        debit=ZERO,
                        credit=excess,
                        memo=f"Reverse duplicate ERP posting for Stripe payout {payout_id} ({je_ids})",
                    ),
                ],
            )
            exceptions.append(_apply_status(exc, policy, audit_trail))
        elif expected_net > ZERO and posted_sum < expected_net:
            shortfall = q(expected_net - posted_sum)
            exc_id = f"missing-payout-{payout_id}"
            exc = ReconciliationException(
                id=exc_id,
                category="unposted_settled_payout",
                severity="high",
                title=f"Unposted Settled Stripe Payout ({payout_id})",
                summary=(
                    f"Stripe settled payout {payout_id} for ${expected_net:,.2f} within the close period, "
                    f"but ERP recorded ${posted_sum:,.2f} in 1000 Cash (missing ${shortfall:,.2f})."
                ),
                variance_impact=shortfall,
                action_note=f"Post settled bank payout deposit for {payout_id} to reconcile 1000 Operating Cash and 1050 Clearing.",
                evidence=ThreeWayEvidence(
                    chargebee="Underlying customer invoices billed and closed.",
                    stripe=f"Payout {payout_id} settled into bank for ${expected_net:,.2f} before {dataset.period_end}.",
                    erp_gl=f"Posted ${posted_sum:,.2f} to 1000 Operating Cash (shortfall: ${shortfall:,.2f}).",
                ),
                proposed_je=[
                    JournalEntryLine(
                        exception_id=exc_id,
                        entry_label="Record Missing Payout",
                        posting_date=dataset.period_end,
                        account_code="1000",
                        account_name=ACCOUNT_NAMES["1000"],
                        debit=shortfall,
                        credit=ZERO,
                        memo=f"Record unposted settled Stripe payout {payout_id} into Operating Cash",
                    ),
                    JournalEntryLine(
                        exception_id=exc_id,
                        entry_label="Record Missing Payout",
                        posting_date=dataset.period_end,
                        account_code="1050",
                        account_name=ACCOUNT_NAMES["1050"],
                        debit=ZERO,
                        credit=shortfall,
                        memo=f"Clear settled Stripe payout {payout_id} from 1050 Stripe Clearing",
                    ),
                ],
            )
            exceptions.append(_apply_status(exc, policy, audit_trail))

    # ------------------------------------------------------------------
    # 2. Period-End Payout in Transit / Cutoff
    # ------------------------------------------------------------------
    in_transit_by_payout: dict[str, list[StripeTransaction]] = defaultdict(list)
    for txn in in_transit_txns:
        key = txn.payout_id or "pending-payout"
        in_transit_by_payout[key].append(txn)

    erp_ar_refs = {e.reference_id for e in dataset.erp_entries if e.account_code == "1200" and e.credit > ZERO}

    expected_in_transit_clearing = ZERO
    for payout_key, txns in sorted(in_transit_by_payout.items()):
        gross_sum = q(sum((t.gross_amount for t in txns), ZERO))
        fee_sum = q(sum((t.processing_fee for t in txns), ZERO))
        fx_sum = q(sum((t.fx_fee_or_spread for t in txns), ZERO))
        net_sum = q(sum((t.net_amount for t in txns), ZERO))
        expected_in_transit_clearing = q(expected_in_transit_clearing + net_sum)

        # Check if ERP already posted the clearing / A/R settlement for these in-transit txns
        unbooked = [
            t for t in txns
            if (t.invoice_id not in erp_ar_refs) and (t.txn_id not in erp_ar_refs) and (payout_key not in erp_ar_refs)
        ]
        if unbooked:
            u_gross = q(sum((t.gross_amount for t in unbooked), ZERO))
            u_fee = q(sum((t.processing_fee for t in unbooked), ZERO))
            u_fx = q(sum((t.fx_fee_or_spread for t in unbooked), ZERO))
            u_net = q(sum((t.net_amount for t in unbooked), ZERO))
            inv_list = ", ".join(t.invoice_id or t.txn_id for t in unbooked)
            settle_str = str(unbooked[0].payout_date) if unbooked[0].payout_date else "next month"
            exc_id = f"cutoff-{payout_key}"
            je_lines = [
                JournalEntryLine(
                    exception_id=exc_id,
                    entry_label="Period-End Payout Cutoff",
                    posting_date=dataset.period_end,
                    account_code="1050",
                    account_name=ACCOUNT_NAMES["1050"],
                    debit=u_net,
                    credit=ZERO,
                    memo=f"Accrue in-transit Stripe payout {payout_key} settling {settle_str} ({inv_list})",
                ),
            ]
            if u_fee > ZERO:
                je_lines.append(
                    JournalEntryLine(
                        exception_id=exc_id,
                        entry_label="Period-End Payout Cutoff",
                        posting_date=dataset.period_end,
                        account_code="5200",
                        account_name=ACCOUNT_NAMES["5200"],
                        debit=u_fee,
                        credit=ZERO,
                        memo=f"Accrue processing fee on period-end Stripe settlement {payout_key}",
                    )
                )
            if u_fx > ZERO:
                je_lines.append(
                    JournalEntryLine(
                        exception_id=exc_id,
                        entry_label="Period-End Payout Cutoff",
                        posting_date=dataset.period_end,
                        account_code="6900",
                        account_name=ACCOUNT_NAMES["6900"],
                        debit=u_fx,
                        credit=ZERO,
                        memo=f"Accrue FX spread on period-end Stripe settlement {payout_key}",
                    )
                )
            je_lines.append(
                JournalEntryLine(
                    exception_id=exc_id,
                    entry_label="Period-End Payout Cutoff",
                    posting_date=dataset.period_end,
                    account_code="1200",
                    account_name=ACCOUNT_NAMES["1200"],
                    debit=ZERO,
                    credit=u_gross,
                    memo=f"Clear A/R for customer charge paid via Stripe on {unbooked[0].created_date} ({inv_list})",
                )
            )
            exc = ReconciliationException(
                id=exc_id,
                category="payout_in_transit",
                severity="medium",
                is_timing_item=True,
                title=f"Period-End Payout in Transit ({payout_key})",
                summary=(
                    f"Customer paid ${u_gross:,.2f} via Stripe before month-end (fee ${u_fee:,.2f}), "
                    f"settling into Operating Cash on {settle_str} for ${u_net:,.2f}. "
                    f"Accrue into 1050 Stripe Clearing so period-end A/R and fees cut off cleanly."
                ),
                variance_impact=u_gross,
                action_note=f"Auto-clears from 1050 Stripe Clearing when {payout_key} hits Operating Cash on {settle_str}.",
                evidence=ThreeWayEvidence(
                    chargebee=f"Invoice(s) {inv_list} marked paid on {unbooked[0].created_date} (${u_gross:,.2f}).",
                    stripe=f"Settled gross ${u_gross:,.2f} - fee ${u_fee:,.2f} = ${u_net:,.2f} in-transit ({payout_key}, bank date {settle_str}).",
                    erp_gl="No period-end clearing accrual posted; A/R overstated until bank feed lands next month.",
                ),
                proposed_je=je_lines,
            )
            exceptions.append(_apply_status(exc, policy, audit_trail))

    # ------------------------------------------------------------------
    # 3. Chargebee <-> Stripe Sync Gap
    # ------------------------------------------------------------------
    for txn in settled_txns:
        if txn.txn_type != "charge":
            continue
        inv = invoices_by_id.get(txn.invoice_id or "") or invoices_by_charge.get(txn.txn_id)
        if inv and inv.status == "open" and inv.invoice_id not in erp_ar_refs:
            matched_sync_gap_invoice_ids.add(inv.invoice_id)
            exc_id = f"sync-{inv.invoice_id}"
            exc = ReconciliationException(
                id=exc_id,
                category="billing_processor_sync_gap",
                severity="high",
                title=f"Chargebee ↔ Stripe Sync Gap ({inv.invoice_id})",
                summary=(
                    f"{inv.customer_name} paid ${txn.gross_amount:,.2f} via Stripe ({txn.txn_id} in {txn.payout_id}), "
                    f"but Chargebee webhook dropped - leaving {inv.invoice_id} Open and A/R unrelieved."
                ),
                variance_impact=txn.gross_amount,
                action_note=f"Post clearing JE and mark Chargebee invoice {inv.invoice_id} paid against {txn.txn_id}.",
                evidence=ThreeWayEvidence(
                    chargebee=f"{inv.invoice_id} ({inv.customer_name}) still shows OPEN for ${inv.invoice_amount:,.2f}.",
                    stripe=f"Charge {txn.txn_id} succeeded (${txn.gross_amount:,.2f} gross) and settled in {txn.payout_id}.",
                    erp_gl=f"Bank payout {txn.payout_id} credited 1050 Clearing, but no CR 1200 A/R posted for {inv.invoice_id}.",
                ),
                proposed_je=[
                    JournalEntryLine(
                        exception_id=exc_id,
                        entry_label="Resolve Billing Sync Gap",
                        posting_date=dataset.period_end,
                        account_code="1050",
                        account_name=ACCOUNT_NAMES["1050"],
                        debit=txn.gross_amount,
                        credit=ZERO,
                        memo=f"Record missing Chargebee->Stripe clearing for {inv.invoice_id} ({txn.txn_id})",
                    ),
                    JournalEntryLine(
                        exception_id=exc_id,
                        entry_label="Resolve Billing Sync Gap",
                        posting_date=dataset.period_end,
                        account_code="1200",
                        account_name=ACCOUNT_NAMES["1200"],
                        debit=ZERO,
                        credit=txn.gross_amount,
                        memo=f"Relieve A/R for {inv.invoice_id} paid via Stripe {txn.txn_id}",
                    ),
                ],
            )
            exceptions.append(_apply_status(exc, policy, audit_trail))

    # ------------------------------------------------------------------
    # 4. Unrecorded Refunds & Chargeback Disputes
    # ------------------------------------------------------------------
    erp_refund_refs = {e.reference_id for e in dataset.erp_entries if e.account_code == "4900" and e.debit > ZERO}
    for txn in settled_txns:
        if txn.txn_type not in ("refund", "dispute"):
            continue
        if txn.txn_id in erp_refund_refs or (txn.invoice_id and txn.invoice_id in erp_refund_refs):
            continue
        principal = q(abs(txn.gross_amount))
        fee = q(txn.processing_fee)
        total_deducted = q(principal + fee)
        kind_label = "Chargeback Dispute" if txn.txn_type == "dispute" else "Customer Refund"
        exc_id = f"refund-{txn.txn_id}"
        je_lines = [
            JournalEntryLine(
                exception_id=exc_id,
                entry_label=f"Record {kind_label}",
                posting_date=dataset.period_end,
                account_code="4900",
                account_name=ACCOUNT_NAMES["4900"],
                debit=principal,
                credit=ZERO,
                memo=f"Record unposted Stripe {txn.txn_type} {txn.txn_id} ({txn.customer_name})",
            ),
        ]
        if fee > ZERO:
            je_lines.append(
                JournalEntryLine(
                    exception_id=exc_id,
                    entry_label=f"Record {kind_label}",
                    posting_date=dataset.period_end,
                    account_code="5210",
                    account_name=ACCOUNT_NAMES["5210"],
                    debit=fee,
                    credit=ZERO,
                    memo=f"Stripe dispute fee on {txn.txn_id} ({txn.customer_name})",
                )
            )
        je_lines.append(
            JournalEntryLine(
                exception_id=exc_id,
                entry_label=f"Record {kind_label}",
                posting_date=dataset.period_end,
                account_code="1050",
                account_name=ACCOUNT_NAMES["1050"],
                debit=ZERO,
                credit=total_deducted,
                memo=f"Offset Stripe clearing deduction in payout {txn.payout_id} ({txn.txn_id})",
            )
        )
        exc = ReconciliationException(
            id=exc_id,
            category="unrecorded_refund_dispute",
            severity="high",
            title=f"Unrecorded {kind_label} ({txn.customer_name})",
            summary=(
                f"Stripe deducted ${principal:,.2f}"
                + (f" + ${fee:,.2f} dispute fee" if fee > ZERO else "")
                + f" in payout {txn.payout_id} ({txn.txn_id}), but no credit memo or GL entry exists in ERP."
            ),
            variance_impact=total_deducted,
            action_note=(
                "Post contra-revenue & dispute fee JE and issue matching credit note in Chargebee "
                "(assumes prior revenue earned; if unearned, reclassify debit to 2300 Deferred Revenue)."
            ),
            evidence=ThreeWayEvidence(
                chargebee=f"No credit note issued for {txn.customer_name} ({txn.invoice_id or 'prior period invoice'}).",
                stripe=f"{kind_label} {txn.txn_id}: -${principal:,.2f} principal, ${fee:,.2f} fee deducted from {txn.payout_id}.",
                erp_gl="Zero posting in 4900 Refunds & Chargebacks or 5210 Dispute Fees.",
            ),
            proposed_je=je_lines,
        )
        exceptions.append(_apply_status(exc, policy, audit_trail))

    # ------------------------------------------------------------------
    # 5. Unrecorded Processing Fees, Material FX Spread & FX Dust Tolerance
    # ------------------------------------------------------------------
    expected_settled_fees = q(
        sum((t.processing_fee for t in settled_txns if t.txn_type == "charge"), ZERO)
    )
    posted_fees = q(
        sum((e.debit - e.credit for e in dataset.erp_entries if e.account_code == "5200"), ZERO)
    )
    unrecorded_fees = q(expected_settled_fees - posted_fees)

    material_fx_txns = [t for t in settled_txns if abs(t.fx_fee_or_spread) > FX_DUST_CEILING]
    dust_fx_txns = [t for t in settled_txns if ZERO < abs(t.fx_fee_or_spread) <= FX_DUST_CEILING]

    expected_material_fx = q(sum((t.fx_fee_or_spread for t in material_fx_txns), ZERO))
    posted_fx = q(
        sum((e.debit - e.credit for e in dataset.erp_entries if e.account_code == "6900"), ZERO)
    )
    unrecorded_material_fx = q(expected_material_fx - posted_fx)

    if unrecorded_fees > ZERO or unrecorded_material_fx != ZERO:
        exc_id = "fees-fx-settled"
        total_clearing_cr = q(unrecorded_fees + unrecorded_material_fx)
        je_lines: list[JournalEntryLine] = []
        if unrecorded_fees > ZERO:
            je_lines.append(
                JournalEntryLine(
                    exception_id=exc_id,
                    entry_label="Accrue Stripe Fees & FX",
                    posting_date=dataset.period_end,
                    account_code="5200",
                    account_name=ACCOUNT_NAMES["5200"],
                    debit=unrecorded_fees,
                    credit=ZERO,
                    memo="Record unbooked Stripe card processing fees deducted from settled payouts",
                )
            )
        if unrecorded_material_fx > ZERO:
            je_lines.append(
                JournalEntryLine(
                    exception_id=exc_id,
                    entry_label="Accrue Stripe Fees & FX",
                    posting_date=dataset.period_end,
                    account_code="6900",
                    account_name=ACCOUNT_NAMES["6900"],
                    debit=unrecorded_material_fx,
                    credit=ZERO,
                    memo="Record EUR/GBP settlement FX conversion spread deducted by Stripe",
                )
            )
        elif unrecorded_material_fx < ZERO:
            je_lines.append(
                JournalEntryLine(
                    exception_id=exc_id,
                    entry_label="Accrue Stripe Fees & FX",
                    posting_date=dataset.period_end,
                    account_code="6900",
                    account_name=ACCOUNT_NAMES["6900"],
                    debit=ZERO,
                    credit=abs(unrecorded_material_fx),
                    memo="Record settlement FX gain on international Stripe payouts",
                )
            )

        if total_clearing_cr > ZERO:
            je_lines.append(
                JournalEntryLine(
                    exception_id=exc_id,
                    entry_label="Accrue Stripe Fees & FX",
                    posting_date=dataset.period_end,
                    account_code="1050",
                    account_name=ACCOUNT_NAMES["1050"],
                    debit=ZERO,
                    credit=total_clearing_cr,
                    memo="Clear Stripe processing fees & FX spread out of 1050 Stripe Clearing",
                )
            )
        else:
            je_lines.append(
                JournalEntryLine(
                    exception_id=exc_id,
                    entry_label="Accrue Stripe Fees & FX",
                    posting_date=dataset.period_end,
                    account_code="1050",
                    account_name=ACCOUNT_NAMES["1050"],
                    debit=abs(total_clearing_cr),
                    credit=ZERO,
                    memo="Clear net FX gain adjustment in 1050 Stripe Clearing",
                )
            )

        parts: list[str] = []
        if unrecorded_fees > ZERO:
            parts.append(f"${unrecorded_fees:,.2f} processing fees")
        if unrecorded_material_fx != ZERO:
            parts.append(f"${unrecorded_material_fx:,.2f} FX spread")
        title_str = (
            "Unrecorded Stripe Fees & FX Spread"
            if (unrecorded_fees > ZERO and unrecorded_material_fx != ZERO)
            else "Unrecorded Stripe Processing Fees"
        )
        exc = ReconciliationException(
            id=exc_id,
            category="fee_and_fx_drift",
            severity="medium",
            title=title_str,
            summary=(
                f"ERP posted net bank payouts without expensing {' and '.join(parts)}, "
                f"leaving ${abs(total_clearing_cr):,.2f} stranded in 1050 Stripe Clearing."
            ),
            variance_impact=abs(total_clearing_cr),
            action_note="Book fee & FX settlement JE to align 5200 Processing Fees, 6900 FX, and 1050 Clearing.",
            evidence=ThreeWayEvidence(
                chargebee="Invoices billed gross in customer billing currency.",
                stripe=f"Settled payouts deducted ${expected_settled_fees:,.2f} total fees + ${expected_material_fx:,.2f} material FX spread.",
                erp_gl=f"ERP booked ${posted_fees:,.2f} to 5200 Fees and ${posted_fx:,.2f} to 6900 FX (gap: ${abs(total_clearing_cr):,.2f}).",
            ),
            proposed_je=je_lines,
        )
        exceptions.append(_apply_status(exc, policy, audit_trail))

    # Minor FX Rounding Dust (controlled by policy.fx_dust_tolerance AND aggregate period materiality cap)
    total_period_dust = q(sum((abs(t.fx_fee_or_spread) for t in dust_fx_txns), ZERO))
    aggregate_cap_exceeded = total_period_dust > FX_DUST_AGGREGATE_CAP
    if aggregate_cap_exceeded and policy.fx_dust_tolerance > ZERO:
        audit_trail.append(
            f"Aggregate period FX dust (${total_period_dust:,.2f}) exceeds ${FX_DUST_AGGREGATE_CAP:,.2f} "
            f"period materiality cap - auto-clear disabled; escalated to Controller review."
        )

    for txn in dust_fx_txns:
        dust_amt = q(txn.fx_fee_or_spread)
        abs_dust = abs(dust_amt)
        exc_id = f"fxdust-{txn.txn_id}"
        je_lines = [
            JournalEntryLine(
                exception_id=exc_id,
                entry_label="Clear FX Rounding Dust",
                posting_date=dataset.period_end,
                account_code="6900",
                account_name=ACCOUNT_NAMES["6900"],
                debit=abs_dust if dust_amt > ZERO else ZERO,
                credit=ZERO if dust_amt > ZERO else abs_dust,
                memo=f"FX settlement rounding dust on {txn.currency} invoice {txn.invoice_id or txn.txn_id}",
            ),
            JournalEntryLine(
                exception_id=exc_id,
                entry_label="Clear FX Rounding Dust",
                posting_date=dataset.period_end,
                account_code="1050",
                account_name=ACCOUNT_NAMES["1050"],
                debit=ZERO if dust_amt > ZERO else abs_dust,
                credit=abs_dust if dust_amt > ZERO else ZERO,
                memo=f"Clear FX rounding dust on {txn.invoice_id or txn.txn_id} from 1050 Clearing",
            ),
        ]
        should_auto_clear = (
            policy.fx_dust_tolerance >= abs_dust
            and policy.fx_dust_tolerance > ZERO
            and not aggregate_cap_exceeded
        )
        exc = ReconciliationException(
            id=exc_id,
            category="fx_rounding_dust",
            severity="medium" if aggregate_cap_exceeded else "low",
            title=f"Minor {txn.currency} FX Rounding Drift (${abs_dust:,.2f})",
            summary=(
                f"Stripe settled {txn.customer_name} ({txn.invoice_id}) with a ${abs_dust:,.2f} {txn.currency} spot-rate rounding drift."
                + (
                    f" Auto-cleared under ${policy.fx_dust_tolerance:,.2f} per-item / ${FX_DUST_AGGREGATE_CAP:,.2f} period cap."
                    if should_auto_clear
                    else (
                        f" Escalated for manual approval - cumulative period FX dust (${total_period_dust:,.2f}) exceeds ${FX_DUST_AGGREGATE_CAP:,.2f} cap."
                        if aggregate_cap_exceeded and policy.fx_dust_tolerance >= abs_dust
                        else " Enable $5.00 FX dust tolerance in Options to auto-clear minor rounding (subject to $25.00 period cap)."
                    )
                )
            ),
            variance_impact=abs_dust,
            action_note="Auto-clears to 6900 FX Gain/Loss when within per-item tolerance and $25.00 aggregate period cap.",
            evidence=ThreeWayEvidence(
                chargebee=f"{txn.invoice_id} ({txn.currency}) booked at invoice-date spot rate.",
                stripe=f"Settled in {txn.payout_id} with ${abs_dust:,.2f} FX rounding delta ({txn.txn_id}).",
                erp_gl=f"${abs_dust:,.2f} residual left in 1050 Stripe Clearing.",
            ),
            proposed_je=je_lines,
        )
        exceptions.append(_apply_status(exc, policy, audit_trail, auto_clear=should_auto_clear))

    # ------------------------------------------------------------------
    # 6. Unapplied Customer Cash / Bundled Wire (AI Exception Triage)
    # ------------------------------------------------------------------
    unapplied_entries = [e for e in dataset.erp_entries if e.account_code == "2200" and e.credit > ZERO]
    remaining_open_invoices = [
        inv
        for inv in dataset.invoices
        if inv.status == "open" and inv.invoice_id not in matched_sync_gap_invoice_ids
    ]
    matched_unapplied_wire_invoice_ids: set[str] = set()

    for ue in unapplied_entries:
        match = _find_exact_invoice_subset(ue.credit, ue.memo, remaining_open_invoices)
        exc_id = f"unapplied-{ue.reference_id}"
        if match:
            matched_invs, conf, is_ambiguous, cand_count = match
            inv_ids = [i.invoice_id for i in matched_invs]
            matched_unapplied_wire_invoice_ids.update(inv_ids)
            inv_breakdown = " + ".join(f"{i.invoice_id} (${i.invoice_amount:,.2f})" for i in matched_invs)
            customer = matched_invs[0].customer_name
            ai_info = AiTriageSuggestion(
                suggested_by_ai=True,
                confidence_pct=conf,
                matched_invoice_ids=inv_ids,
                deterministic_sum_verified=not is_ambiguous,
                bank_memo_quote=ue.memo,
                reasoning=(
                    f"Ambiguity guard triggered: {cand_count} different invoice combinations for {customer} "
                    f"sum to ${ue.credit:,.2f}. Blocked high-confidence auto-suggestion pending remittance verification."
                    if is_ambiguous
                    else (
                        f"Parsed customer & invoice references from unstructured wire memo; "
                        f"deterministic Decimal check verified {inv_breakdown} = ${ue.credit:,.2f} ($0.00 diff)."
                    )
                ),
            )
            exc = ReconciliationException(
                id=exc_id,
                category="unapplied_cash_ai_match",
                severity="high" if is_ambiguous else "medium",
                title=(
                    f"Unapplied Wire - Ambiguous Multi-Subset Match ({customer})"
                    if is_ambiguous
                    else f"Unapplied Bundled Wire - Matched ({customer})"
                ),
                summary=(
                    f"Bank received ${ue.credit:,.2f} ({ue.reference_id}) parked in 2200 Unapplied Cash. "
                    f"Found {cand_count} distinct open-invoice combinations summing to ${ue.credit:,.2f} - manual customer remittance verification required before posting."
                    if is_ambiguous
                    else (
                        f"Bank received ${ue.credit:,.2f} ({ue.reference_id}) parked in 2200 Unapplied Cash. "
                        f"Memo triage matched {inv_breakdown} to the exact penny - awaiting Controller approval."
                    )
                ),
                variance_impact=ue.credit,
                action_note=(
                    f"Confirm remittance advice with {customer} before applying cash (multiple invoice subsets sum to ${ue.credit:,.2f})."
                    if is_ambiguous
                    else f"Apply cash to {', '.join(inv_ids)} in Chargebee and post cash application JE."
                ),
                evidence=ThreeWayEvidence(
                    chargebee=f"Open invoices: {inv_breakdown} for {customer}.",
                    stripe="Not applicable (settled via direct bank ACH/wire).",
                    erp_gl=f"{ue.entry_id} parked ${ue.credit:,.2f} in 2200 Unapplied Cash - memo: \"{ue.memo}\".",
                ),
                ai_triage=ai_info,
                proposed_je=[
                    JournalEntryLine(
                        exception_id=exc_id,
                        entry_label="Apply Unapplied Wire",
                        posting_date=dataset.period_end,
                        account_code="2200",
                        account_name=ACCOUNT_NAMES["2200"],
                        debit=ue.credit,
                        credit=ZERO,
                        memo=f"Apply wire {ue.reference_id} ({customer}) to {', '.join(inv_ids)}",
                    ),
                    JournalEntryLine(
                        exception_id=exc_id,
                        entry_label="Apply Unapplied Wire",
                        posting_date=dataset.period_end,
                        account_code="1200",
                        account_name=ACCOUNT_NAMES["1200"],
                        debit=ZERO,
                        credit=ue.credit,
                        memo=f"Relieve A/R for {', '.join(inv_ids)} via wire {ue.reference_id}",
                    ),
                ],
            )
            exceptions.append(_apply_status(exc, policy, audit_trail))

    # ------------------------------------------------------------------
    # 7. GL Account Tie-Out Proof & Summary Metrics
    # ------------------------------------------------------------------
    all_proposed_je_lines = [line for exc in exceptions for line in exc.proposed_je]
    posted_je_lines = [
        line
        for exc in exceptions
        if exc.status in ("approved", "auto_cleared")
        for line in exc.proposed_je
    ]

    je_total_debits = q(sum((l.debit for l in posted_je_lines), ZERO))
    je_total_credits = q(sum((l.credit for l in posted_je_lines), ZERO))
    je_variance = q(je_total_debits - je_total_credits)

    def net_dr_minus_cr(code: str, include_posted: bool) -> Decimal:
        base = sum((e.debit - e.credit for e in dataset.erp_entries if e.account_code == code), ZERO)
        if include_posted:
            base += sum((l.debit - l.credit for l in posted_je_lines if l.account_code == code), ZERO)
        return q(base)

    def net_cr_minus_dr(code: str, include_posted: bool) -> Decimal:
        return q(-net_dr_minus_cr(code, include_posted))

    # Legitimate current open Net-30 A/R (not yet due at period end) is excluded from expected current-month collections
    normal_open_ar_invoices = [
        inv
        for inv in dataset.invoices
        if inv.status == "open"
        and inv.due_date is not None
        and inv.due_date > dataset.period_end
        and inv.invoice_id not in matched_sync_gap_invoice_ids
        and inv.invoice_id not in matched_unapplied_wire_invoice_ids
    ]
    normal_open_ar_ids = {inv.invoice_id for inv in normal_open_ar_invoices}
    normal_open_ar = q(sum((inv.invoice_amount for inv in normal_open_ar_invoices), ZERO))
    if normal_open_ar > ZERO:
        audit_trail.append(
            f"Excluded {len(normal_open_ar_invoices)} current Net-30 open A/R invoice(s) "
            f"(${normal_open_ar:,.2f}, not yet due) from current-month expected cash & A/R collections."
        )

    chargebee_total_billed = q(sum((inv.invoice_amount for inv in dataset.invoices), ZERO))
    direct_wire_cash = q(
        sum(
            (
                inv.invoice_amount
                for inv in dataset.invoices
                if inv.payment_channel in ("wire", "ach") and inv.invoice_id not in normal_open_ar_ids
            ),
            ZERO,
        )
    )
    expected_cash = q(sum(stripe_payout_nets.values(), ZERO) + direct_wire_cash)
    expected_ar_cleared = q(
        sum((inv.invoice_amount for inv in dataset.invoices if inv.invoice_id not in normal_open_ar_ids), ZERO)
    )
    expected_all_fees = q(
        sum((t.processing_fee for t in dataset.stripe_transactions if t.txn_type == "charge"), ZERO)
    )
    expected_dispute_fees = q(
        sum((t.processing_fee for t in dataset.stripe_transactions if t.txn_type == "dispute"), ZERO)
    )
    expected_all_fx = q(sum((t.fx_fee_or_spread for t in dataset.stripe_transactions), ZERO))
    expected_refunds = q(
        sum((abs(t.gross_amount) for t in dataset.stripe_transactions if t.txn_type in ("refund", "dispute")), ZERO)
    )

    gl_specs: list[tuple[str, Decimal, bool]] = [
        ("1000", expected_cash, True),
        ("1050", expected_in_transit_clearing, True),
        ("1200", expected_ar_cleared, False),  # CR collections cleared
        ("2200", ZERO, False),
        ("4900", expected_refunds, True),
        ("5200", expected_all_fees, True),
        ("5210", expected_dispute_fees, True),
        ("6900", expected_all_fx, True),
    ]

    gl_tie_outs: list[GlAccountTieOut] = []
    for code, expected_val, is_debit_normal in gl_specs:
        pre_val = net_dr_minus_cr(code, False) if is_debit_normal else net_cr_minus_dr(code, False)
        post_val = net_dr_minus_cr(code, True) if is_debit_normal else net_cr_minus_dr(code, True)
        rem_var = q(post_val - expected_val)
        gl_tie_outs.append(
            GlAccountTieOut(
                account_code=code,
                account_name=ACCOUNT_NAMES[code],
                expected_balance=expected_val,
                pre_approval_balance=pre_val,
                post_approval_balance=post_val,
                remaining_variance=rem_var,
            )
        )

    total_detected_variance = q(sum((e.variance_impact for e in exceptions), ZERO))
    resolved_variance = q(
        sum((e.variance_impact for e in exceptions if e.status in ("approved", "auto_cleared")), ZERO)
    )
    remaining_open_variance = q(
        sum((e.variance_impact for e in exceptions if e.status in ("open", "dismissed")), ZERO)
    )
    open_count = sum(1 for e in exceptions if e.status in ("open", "dismissed"))
    resolved_count = sum(1 for e in exceptions if e.status in ("approved", "auto_cleared"))
    auto_cleared_count = sum(1 for e in exceptions if e.status == "auto_cleared")

    all_gl_tied = all(g.remaining_variance == ZERO for g in gl_tie_outs)
    fully_reconciled = (remaining_open_variance == ZERO) and (je_variance == ZERO) and all_gl_tied

    # Clean transactions matched automatically without exceptions
    exception_txn_count = len(exceptions)
    matched_count = max(0, len(dataset.invoices) + len(dataset.stripe_transactions) - exception_txn_count)

    return ReconciliationResult(
        close_id=dataset.close_id,
        period_label=dataset.period_label,
        period_end=dataset.period_end,
        fx_dust_tolerance=q(policy.fx_dust_tolerance),
        chargebee_total_billed=chargebee_total_billed,
        normal_open_ar=normal_open_ar,
        stripe_and_wire_expected_cash=expected_cash,
        expected_in_transit_clearing=expected_in_transit_clearing,
        erp_pre_approval_cash=net_dr_minus_cr("1000", False),
        erp_post_approval_cash=net_dr_minus_cr("1000", True),
        total_detected_variance=total_detected_variance,
        resolved_variance=resolved_variance,
        remaining_open_variance=remaining_open_variance,
        open_exception_count=open_count,
        resolved_exception_count=resolved_count,
        auto_cleared_count=auto_cleared_count,
        matched_transaction_count=matched_count,
        exceptions=exceptions,
        all_proposed_je_lines=all_proposed_je_lines,
        posted_je_lines=posted_je_lines,
        je_total_debits=je_total_debits,
        je_total_credits=je_total_credits,
        je_variance=je_variance,
        gl_tie_outs=gl_tie_outs,
        fully_reconciled=fully_reconciled,
        audit_trail=audit_trail,
    )
