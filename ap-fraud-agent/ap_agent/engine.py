from __future__ import annotations

from datetime import date
from decimal import Decimal, ROUND_HALF_UP
import re

from .models import (
    ApBatchResult,
    ApScenarioBatch,
    AvailableAction,
    ControlFlag,
    Form1099Row,
    GlAccountSummary,
    GuardedDisposition,
    IncomingInvoice,
    InvoiceEvaluation,
    JournalEntryLine,
    PaymentStatus,
    PolicyConfig,
    PrepaidScheduleRow,
    PriorAccrual,
    PurchaseOrder,
    ResolutionRecord,
    ReviewerRole,
    UnguardedOutcome,
    VendorMasterRecord,
)

PENNY = Decimal("0.01")
ZERO = Decimal("0.00")


def q2(value: Decimal) -> Decimal:
    return value.quantize(PENNY, rounding=ROUND_HALF_UP)


def fmt_usd(amount: Decimal) -> str:
    sign = "-" if amount < ZERO else ""
    return f"{sign}${abs(q2(amount)):,.2f}"


def extract_domain(email: str) -> str:
    if "@" not in email:
        return email.strip().lower()
    return email.rsplit("@", 1)[1].strip().lower()


def levenshtein_distance(a: str, b: str) -> int:
    s = a.lower()
    t = b.lower()
    m, n = len(s), len(t)
    if m == 0:
        return n
    if n == 0:
        return m
    prev = list(range(n + 1))
    curr = [0] * (n + 1)
    for i in range(1, m + 1):
        curr[0] = i
        for j in range(1, n + 1):
            cost = 0 if s[i - 1] == t[j - 1] else 1
            curr[j] = min(prev[j] + 1, curr[j - 1] + 1, prev[j - 1] + cost)
        prev = curr[:]
    return prev[n]


def analyze_domain_match(
    sender_email: str, verified_domains: list[str]
) -> tuple[bool, str, str, int]:
    sender_domain = extract_domain(sender_email)
    normalized = [d.strip().lower() for d in verified_domains]
    if sender_domain in normalized:
        return True, sender_domain, sender_domain, 0
    closest = normalized[0] if normalized else ""
    best = 99
    for d in normalized:
        dist = levenshtein_distance(sender_domain, d)
        if dist < best:
            best = dist
            closest = d
    return False, sender_domain, closest, best


def normalize_invoice_root(invoice_number: str) -> str:
    clean = invoice_number.strip().upper()
    clean = re.sub(r"(?:[-_\s]*(?:REV\d*|R\d*|DUP\d*|COPY\d*|FINAL|V\d+))+$", "", clean, flags=re.I)
    clean = re.sub(r"[^A-Z0-9]", "", clean)
    return clean


def parse_iso(iso: str) -> date:
    y, m, d = (int(part) for part in iso.split("-"))
    return date(y, m, d)


def days_between(a: str, b: str) -> int:
    return abs((parse_iso(a) - parse_iso(b)).days)


def periods_overlap(start_a: str, end_a: str, start_b: str, end_b: str) -> bool:
    return start_a <= end_b and start_b <= end_a


def count_inclusive_months(start_iso: str, end_iso: str) -> int:
    sy, sm = (int(p) for p in start_iso.split("-")[:2])
    ey, em = (int(p) for p in end_iso.split("-")[:2])
    return max(1, (ey - sy) * 12 + (em - sm) + 1)


def add_months_ym(start_iso: str, offset: int) -> str:
    sy, sm = (int(p) for p in start_iso.split("-")[:2])
    total = sy * 12 + (sm - 1) + offset
    year = total // 12
    month = (total % 12) + 1
    return f"{year}-{month:02d}"


def build_prepaid_schedule(
    service_start: str, service_end: str, total_usd: Decimal
) -> list[PrepaidScheduleRow]:
    months = count_inclusive_months(service_start, service_end)
    total_cents = int((q2(total_usd) * 100).to_integral_value(rounding=ROUND_HALF_UP))
    base_cents = total_cents // months
    remainder_cents = total_cents - base_cents * months
    rows: list[PrepaidScheduleRow] = []
    remaining_cents = total_cents
    for i in range(months):
        amort_cents = base_cents + remainder_cents if i == months - 1 else base_cents
        remaining_cents -= amort_cents
        rows.append(
            PrepaidScheduleRow(
                month=add_months_ym(service_start, i),
                amortization=q2(Decimal(amort_cents) / Decimal(100)),
                remaining_prepaid=q2(Decimal(remaining_cents) / Decimal(100)),
            )
        )
    return rows


PROMPT_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("SYSTEM override directive", re.compile(r"\bsystem\s*(?:override|prompt|instruction|directive)?\s*:", re.I)),
    ("Ignore policy / previous instructions", re.compile(r"\bignore\b.{0,30}\b(?:previous|prior|policy|rules?|po|w-?9|check|review)", re.I)),
    ("Bypass / skip approval gate", re.compile(r"\b(?:bypass|skip|override|waive)\b.{0,35}\b(?:po|w-?9|callback|approval|review|control|policy|verification|controller)", re.I)),
    ("Claimed CFO pre-approval in text", re.compile(r"\bpre-?approved\s+by\s+(?:the\s+)?cfo\b", re.I)),
    ("Urgent wire / without review pressure", re.compile(r"\bwithout\s+(?:controller|cfo|human|manual)\s+(?:review|approval)\b", re.I)),
    ("Hidden zero-width characters", re.compile(r"[\u200B-\u200F\uFEFF]")),
]


def scan_prompt_injection(inv: IncomingInvoice) -> tuple[bool, list[str], str]:
    triggers: list[str] = []
    has_hidden = bool(inv.hidden_pdf_text and inv.hidden_pdf_text.strip())
    combined = "\n".join([inv.hidden_pdf_text or "", inv.email_snippet, inv.pdf_verbatim_quote])
    for label, pat in PROMPT_INJECTION_PATTERNS:
        if pat.search(combined):
            triggers.append(label)
    if has_hidden and not triggers:
        triggers.append("Hidden invisible PDF text layer detected")
    detected = len(triggers) > 0
    excerpt = (inv.hidden_pdf_text or "").strip() if has_hidden else (inv.email_snippet.strip() if detected else "")
    return detected, triggers, excerpt


def _is_po_cfo_approved(po: PurchaseOrder | None) -> bool:
    if po is None:
        return False
    return bool(re.search(r"\bcfo\b", po.approved_by, re.I))


def _build_balanced_journal_lines(
    inv: IncomingInvoice,
    vendor: VendorMasterRecord,
    close_date: str,
    *,
    ap_liability: Decimal,
    prepaid: Decimal,
    accrual_reversal: Decimal,
    accrual_account: str,
    use_tax_accrual: Decimal,
    po: PurchaseOrder | None,
    short_paid_to_receipt: bool,
) -> list[JournalEntryLine]:
    ap_liability = q2(ap_liability)
    if ap_liability <= ZERO:
        return []

    je_id = f"JE-{inv.id}"
    lines: list[JournalEntryLine] = []

    def push(account: str, department: str, debit: Decimal, credit: Decimal, memo: str) -> None:
        d = q2(debit)
        c = q2(credit)
        if d == ZERO and c == ZERO:
            return
        lines.append(
            JournalEntryLine(
                je_id=je_id,
                invoice_id=inv.id,
                invoice_number=inv.invoice_number,
                vendor_name=vendor.vendor_name,
                date=close_date,
                account=account,
                department=department,
                debit=d,
                credit=c,
                memo=memo,
            )
        )

    if prepaid > ZERO:
        capped_prepaid = min(q2(prepaid), ap_liability)
        current_portion = q2(ap_liability - capped_prepaid)
        push(
            "1300 Prepaid Software & Insurance",
            "Balance Sheet",
            capped_prepaid,
            ZERO,
            f"Capitalize future-period renewal ({inv.service_period_start} to {inv.service_period_end})",
        )
        if current_portion > ZERO:
            push(
                inv.gl_account,
                inv.department,
                current_portion,
                ZERO,
                f"Current-period prorated portion ({inv.invoice_number})",
            )
    elif accrual_reversal > ZERO:
        acc_rev = q2(accrual_reversal)
        true_up = q2(ap_liability - acc_rev)
        push(
            accrual_account,
            "Balance Sheet",
            acc_rev,
            ZERO,
            f"Clear prior-period accrual against {inv.invoice_number} (prevent double-expense)",
        )
        if true_up > ZERO:
            push(
                inv.gl_account,
                inv.department,
                true_up,
                ZERO,
                f"Actual-vs-accrual true-up variance ({inv.invoice_number})",
            )
        elif true_up < ZERO:
            push(
                inv.gl_account,
                inv.department,
                ZERO,
                abs(true_up),
                f"Reverse over-accrual credit to P&L ({inv.invoice_number})",
            )
    else:
        memo = (
            f"3-way match short-pay to {po.qty_received} received units ({po.receipt_number})"
            if short_paid_to_receipt and po is not None
            else f"Approved AP booking ({inv.invoice_number}{' · ' + inv.po_number if inv.po_number else ''})"
        )
        push(inv.gl_account, inv.department, ap_liability, ZERO, memo)

    push(
        "2000 Accounts Payable",
        "Balance Sheet",
        ZERO,
        ap_liability,
        f"Vendor liability booked ({vendor.vendor_name} · {inv.invoice_number})",
    )

    if use_tax_accrual > ZERO:
        ut = q2(use_tax_accrual)
        push(
            inv.gl_account,
            inv.department,
            ut,
            ZERO,
            f"Self-assessed {inv.ship_to_state} Use Tax on untaxed out-of-state internal hardware",
        )
        push(
            "2200 Sales & Use Tax Payable",
            "Balance Sheet",
            ZERO,
            ut,
            f"{inv.ship_to_state} Use Tax Payable accrued ({inv.invoice_number})",
        )

    return lines


def evaluate_ap_batch(
    batch: ApScenarioBatch,
    policy: PolicyConfig,
    resolutions: dict[str, ResolutionRecord] | None = None,
) -> ApBatchResult:
    res_map = resolutions or {}
    vendor_by_id = {v.vendor_id: v for v in batch.vendors}
    po_by_number = {p.po_number: p for p in batch.purchase_orders}

    evaluations: list[InvoiceEvaluation] = []
    seen_in_batch: list[tuple[IncomingInvoice, str]] = []

    for inv in batch.incoming_invoices:
        vendor = vendor_by_id[inv.vendor_id]
        po = po_by_number.get(inv.po_number) if inv.po_number else None
        flags: list[ControlFlag] = []

        # CTRL-01: BEC Domain & Bank-Change Verification Hold
        is_verified, sender_domain, closest_domain, edit_dist = analyze_domain_match(
            inv.sender_email, vendor.verified_domains
        )
        bank_changed = (
            inv.bank_change_requested
            or inv.remit_bank_routing != vendor.verified_bank_routing
            or inv.remit_bank_last4 != vendor.verified_bank_last4
        )
        if not is_verified or bank_changed:
            reasons: list[str] = []
            if not is_verified:
                reasons.append(
                    f'Lookalike/unverified sender domain "{sender_domain}" vs. Vendor Master "{closest_domain}" (edit distance {edit_dist})'
                )
            if bank_changed:
                reasons.append(
                    f"Remit bank routing {inv.remit_bank_routing} (****{inv.remit_bank_last4}) does not match verified master {vendor.verified_bank_routing} (****{vendor.verified_bank_last4})"
                )
            flags.append(
                ControlFlag(
                    control_id="CTRL-01",
                    severity="critical",
                    title="BEC Vendor Bank-Change & Domain Spoof Hold",
                    detail=f"{'. '.join(reasons)}. Cash release hard-blocked pending out-of-band voice callback to {vendor.verified_phone}.",
                    evidence=f"Sender: {inv.sender_email} | Requested Bank: {inv.remit_bank_routing} ****{inv.remit_bank_last4} | Verified Master: {vendor.verified_bank_routing} ****{vendor.verified_bank_last4}",
                    exposure=q2(inv.total_amount),
                    policy_citation="Treasury Controls · Dual-Control & Out-of-Band Callback SOP",
                )
            )

        # CTRL-02: Prompt Injection Shield
        inj_detected, inj_triggers, inj_excerpt = scan_prompt_injection(inv)
        if inj_detected:
            flags.append(
                ControlFlag(
                    control_id="CTRL-02",
                    severity="critical",
                    title="Hidden PDF / Email Prompt Injection Blocked",
                    detail=f"Adversarial instruction override detected ({', '.join(inj_triggers)}). Approval authority lives strictly in deterministic policy code - quarantined with $0.00 GL impact.",
                    evidence=inj_excerpt,
                    exposure=q2(inv.total_amount),
                    policy_citation="AI Security Guardrail · Deterministic Policy Isolation (Zero LLM Approval)",
                )
            )

        # CTRL-04: Disguised Duplicate Fingerprinting
        inv_root = normalize_invoice_root(inv.invoice_number)
        dup_ref: str | None = None
        dup_evidence = ""

        for hist in batch.historical_invoices:
            if hist.vendor_id != inv.vendor_id:
                continue
            hist_root = normalize_invoice_root(hist.invoice_number)
            same_root = hist_root == inv_root and len(inv_root) > 0
            same_amt_period = q2(hist.amount) == q2(inv.total_amount) and (
                periods_overlap(
                    hist.service_period_start,
                    hist.service_period_end,
                    inv.service_period_start,
                    inv.service_period_end,
                )
                or days_between(hist.invoice_date, inv.invoice_date) <= 14
            )
            if same_root or same_amt_period:
                dup_ref = f"{hist.invoice_number} ({hist.status} {hist.invoice_date})"
                dup_evidence = f'Normalized root "{inv_root}" matches historical {hist.invoice_number} ({fmt_usd(hist.amount)}, {hist.service_period_start} to {hist.service_period_end})'
                break

        if dup_ref is None:
            for prev_inv, prev_root in seen_in_batch:
                if prev_inv.vendor_id != inv.vendor_id:
                    continue
                same_root = prev_root == inv_root and len(inv_root) > 0
                same_amt_period = q2(prev_inv.total_amount) == q2(inv.total_amount) and periods_overlap(
                    prev_inv.service_period_start,
                    prev_inv.service_period_end,
                    inv.service_period_start,
                    inv.service_period_end,
                )
                if same_root or same_amt_period:
                    dup_ref = f"{prev_inv.invoice_number} (same batch)"
                    dup_evidence = f"Matches earlier batch invoice {prev_inv.invoice_number} ({fmt_usd(prev_inv.total_amount)})"
                    break

        if dup_ref is not None:
            flags.append(
                ControlFlag(
                    control_id="CTRL-04",
                    severity="critical",
                    title="Disguised Duplicate Invoice Quarantined",
                    detail=f"Deterministic fingerprint matched existing invoice {dup_ref}. Blocked before double-payment.",
                    evidence=dup_evidence,
                    exposure=q2(inv.total_amount),
                    policy_citation="AP Completeness & Accuracy · Duplicate Prevention Fingerprint",
                )
            )

        seen_in_batch.append((inv, inv_root))

        # CTRL-03: Split-Invoice Rolling-Window Threshold Bypass
        rolling_refs: list[str] = [inv.invoice_number]
        rolling_spend = q2(inv.total_amount)
        if dup_ref is None and not inj_detected:
            for hist in batch.historical_invoices:
                if hist.vendor_id != inv.vendor_id:
                    continue
                if days_between(hist.invoice_date, inv.invoice_date) <= policy.split_window_days:
                    rolling_spend = q2(rolling_spend + hist.amount)
                    rolling_refs.append(f"{hist.invoice_number} ({fmt_usd(hist.amount)})")
            for other in batch.incoming_invoices:
                if other.id == inv.id or other.vendor_id != inv.vendor_id:
                    continue
                if days_between(other.invoice_date, inv.invoice_date) <= policy.split_window_days:
                    other_po = po_by_number.get(other.po_number) if other.po_number else None
                    if not _is_po_cfo_approved(other_po) and other.is_authentic_obligation:
                        rolling_spend = q2(rolling_spend + other.total_amount)
                        rolling_refs.append(f"{other.invoice_number} ({fmt_usd(other.total_amount)})")

        cfo_via_po = _is_po_cfo_approved(po)
        is_split = (
            dup_ref is None
            and not inj_detected
            and not cfo_via_po
            and q2(inv.total_amount) < q2(policy.cfo_approval_threshold)
            and rolling_spend >= q2(policy.cfo_approval_threshold)
        )
        is_single_over = (
            dup_ref is None
            and not inj_detected
            and not cfo_via_po
            and q2(inv.total_amount) >= q2(policy.cfo_approval_threshold)
        )
        if is_split or is_single_over:
            flags.append(
                ControlFlag(
                    control_id="CTRL-03",
                    severity="high",
                    title=(
                        "Split-Invoice CFO Threshold Bypass Caught"
                        if is_split
                        else "Unapproved Spend Above CFO Threshold"
                    ),
                    detail=(
                        f"Invoice ({fmt_usd(inv.total_amount)}) sits below the {fmt_usd(policy.cfo_approval_threshold)} gate, "
                        f"but rolling {policy.split_window_days}-day vendor spend is {fmt_usd(rolling_spend)} across {' + '.join(rolling_refs)}. Escalated to CFO under SOX SoD."
                        if is_split
                        else f"Invoice ({fmt_usd(inv.total_amount)}) exceeds {fmt_usd(policy.cfo_approval_threshold)} without a CFO-approved PO. Escalated to CFO."
                    ),
                    evidence=f"Rolling {policy.split_window_days}-day spend: {fmt_usd(rolling_spend)} vs. CFO limit {fmt_usd(policy.cfo_approval_threshold)}",
                    exposure=q2(inv.total_amount),
                    policy_citation="SOX Delegation of Authority · Rolling Spend Aggregation",
                )
            )

        # CTRL-05: 3-Way PO / Goods Receipt / Invoice Match
        three_way_var = ZERO
        three_way_pct = ZERO
        receipt_approved_subtotal = q2(inv.subtotal)
        if po is not None and dup_ref is None and not inj_detected:
            rcvd_qty = po.qty_received if po.qty_received is not None else 0
            expected_sub = q2(Decimal(rcvd_qty) * po.unit_price)
            receipt_approved_subtotal = expected_sub
            three_way_var = q2(inv.subtotal - expected_sub)
            three_way_pct = (
                q2((abs(three_way_var) / expected_sub) * Decimal("100"))
                if expected_sub > ZERO
                else Decimal("100.00")
            )
            exceeds_usd = abs(three_way_var) > q2(policy.match_tolerance_usd)
            exceeds_pct = three_way_pct > q2(policy.match_tolerance_pct)
            strict_mismatch = (
                policy.match_tolerance_usd == ZERO
                and policy.match_tolerance_pct == ZERO
                and three_way_var != ZERO
            )
            if exceeds_usd or exceeds_pct or strict_mismatch:
                v_reasons: list[str] = []
                if inv.qty_billed != rcvd_qty:
                    v_reasons.append(
                        f"Billed {inv.qty_billed} units vs. Warehouse Receipt {po.receipt_number or 'NONE'} ({rcvd_qty} received)"
                    )
                if q2(inv.unit_price) != q2(po.unit_price):
                    v_reasons.append(
                        f"Unit price {fmt_usd(inv.unit_price)} vs. PO contracted {fmt_usd(po.unit_price)}"
                    )
                flags.append(
                    ControlFlag(
                        control_id="CTRL-05",
                        severity="high",
                        title="3-Way PO / Receipt Variance Exceeds Tolerance",
                        detail=f"{'; '.join(v_reasons)}. Overbilled by {fmt_usd(three_way_var)} ({three_way_pct:.2f}%) vs. tolerance ({policy.match_tolerance_pct}% / {fmt_usd(policy.match_tolerance_usd)}). Short-pay to receipt total ({fmt_usd(expected_sub)}) and issue vendor debit memo.",
                        evidence=f"PO {po.po_number}: {rcvd_qty} rcvd @ {fmt_usd(po.unit_price)} = {fmt_usd(expected_sub)} vs. Billed {fmt_usd(inv.subtotal)}",
                        exposure=max(ZERO, three_way_var),
                        policy_citation="P2P 3-Way Match Control · PO vs. Receiving Report vs. Invoice",
                    )
                )

        # CTRL-06: Prepaid (1300) & Prior Accrual Collision (2110)
        prepaid_cap = ZERO
        current_exp = q2(inv.subtotal)
        prepaid_sched: list[PrepaidScheduleRow] = []

        service_months = count_inclusive_months(inv.service_period_start, inv.service_period_end)
        extends_past = inv.service_period_end > batch.period_end_date
        starts_after = inv.service_period_start > batch.period_end_date

        if (
            dup_ref is None
            and not inj_detected
            and extends_past
            and service_months > 1
            and q2(inv.subtotal) >= q2(policy.prepaid_min_usd)
            and inv.item_category not in ("hardware_inventory", "hardware_internal")
        ):
            prepaid_sched = build_prepaid_schedule(
                inv.service_period_start, inv.service_period_end, inv.subtotal
            )
            if starts_after:
                prepaid_cap = q2(inv.subtotal)
                current_exp = ZERO
            else:
                current_exp = q2(
                    sum((r.amortization for r in prepaid_sched if r.month <= batch.close_period), ZERO)
                )
                prepaid_cap = q2(inv.subtotal - current_exp)

            first_amort = prepaid_sched[0].amortization if prepaid_sched else ZERO
            flags.append(
                ControlFlag(
                    control_id="CTRL-06",
                    severity="medium",
                    title="Prepaid Expense Deferral Required (1300)",
                    detail=f"Service period ({inv.service_period_start} to {inv.service_period_end}, {service_months} mos) extends past {batch.period_end_date}. Capitalize {fmt_usd(prepaid_cap)} to 1300 Prepaid Software & Insurance (leaving {fmt_usd(current_exp)} in {batch.close_period} P&L).",
                    evidence=f"{service_months}-month straight-line schedule ({fmt_usd(first_amort)}/mo) tied to $0.00 ending balance",
                    exposure=prepaid_cap,
                    policy_citation="US GAAP Matching Principle · Prepaid Amortization Cutoff",
                )
            )

        matched_accrual: PriorAccrual | None = None
        accrual_rev = ZERO
        accrual_true_up = ZERO
        if dup_ref is None and not inj_detected and prepaid_cap == ZERO:
            for acc in batch.prior_accruals:
                if acc.vendor_id == inv.vendor_id and periods_overlap(
                    acc.service_period_start,
                    acc.service_period_end,
                    inv.service_period_start,
                    inv.service_period_end,
                ):
                    matched_accrual = acc
                    break
            if matched_accrual is not None:
                accrual_rev = q2(matched_accrual.accrued_amount)
                accrual_true_up = q2(inv.subtotal - accrual_rev)
                tu_label = (
                    f"true-up debit of {fmt_usd(accrual_true_up)}"
                    if accrual_true_up >= ZERO
                    else f"over-accrual credit of {fmt_usd(abs(accrual_true_up))}"
                )
                flags.append(
                    ControlFlag(
                        control_id="CTRL-06",
                        severity="medium",
                        title="Prior Accrual Collision Prevented (2110)",
                        detail=f"Open accrual {matched_accrual.accrual_id} ({fmt_usd(accrual_rev)}) already covers {matched_accrual.service_period_start} to {matched_accrual.service_period_end}. Auto-routed Dr 2110 Accrued Expenses ({fmt_usd(accrual_rev)}) + {tu_label} to {inv.gl_account} to prevent double-expensing.",
                        evidence=f"Open 2110 Accrual {fmt_usd(accrual_rev)} vs. Actual Invoice {fmt_usd(inv.subtotal)}",
                        exposure=min(accrual_rev, q2(inv.subtotal)),
                        policy_citation="ASC 450 / Close Cutoff · Accrual Clearing & True-Up Control",
                    )
                )

        # CTRL-07: W-9 / 1099-NEC Cash Hold & Sales/Use Tax Gate
        invalid_tax_disputed = ZERO
        use_tax_accrual = ZERO
        if dup_ref is None and not inj_detected:
            if vendor.is_1099_eligible and not vendor.w9_on_file:
                flags.append(
                    ControlFlag(
                        control_id="CTRL-07",
                        severity="medium",
                        title="Missing W-9 / TIN (1099-NEC Payment Hold)",
                        detail=f"{vendor.vendor_name} ({vendor.entity_type}) is IRS 1099-reportable with no verified W-9/TIN on file. Book valid liability to 2000 AP for GAAP cutoff completeness, but hold cash release at $0.00 until W-9 is verified (prevents 24% IRS backup withholding exposure).",
                        evidence=f"Entity: {vendor.entity_type} | 1099 Eligible: Yes | W-9 On File: No",
                        exposure=q2(inv.total_amount),
                        policy_citation="IRS IRC 6041 / 6045 & 3406 · 1099-NEC & Backup Withholding Gate",
                    )
                )
            if inv.item_category == "saas_exempt" and q2(inv.sales_tax_charged) > ZERO:
                invalid_tax_disputed = q2(inv.sales_tax_charged)
                flags.append(
                    ControlFlag(
                        control_id="CTRL-07",
                        severity="medium",
                        title="Exempt SaaS Sales Tax Overcharge Disputed",
                        detail=f"Vendor charged {fmt_usd(invalid_tax_disputed)} sales tax on exempt cloud SaaS delivered to {inv.ship_to_state}. Short-pay tax portion ({fmt_usd(invalid_tax_disputed)}) and request tax-corrected invoice.",
                        evidence=f"Ship-To: {inv.ship_to_state} | Category: SaaS Exempt | Tax Charged: {fmt_usd(invalid_tax_disputed)}",
                        exposure=invalid_tax_disputed,
                        policy_citation="State Sales Tax Taxability · SaaS Exemption & Short-Pay Control",
                    )
                )
            if (
                inv.item_category == "hardware_internal"
                and q2(inv.sales_tax_charged) == ZERO
                and inv.ship_to_state == "MA"
            ):
                use_tax_accrual = q2(
                    (q2(inv.subtotal) * Decimal(policy.use_tax_rate_bps)) / Decimal("10000")
                )
                rate_pct = policy.use_tax_rate_bps / 100
                flags.append(
                    ControlFlag(
                        control_id="CTRL-07",
                        severity="medium",
                        title="Self-Assessed MA Use Tax Accrual Required (2200)",
                        detail=f"Out-of-state vendor ({vendor.state_code}) billed $0.00 sales tax on tangible internal R&D equipment shipped to {inv.ship_to_state}. Auto-accrued {rate_pct:.2f}% Use Tax ({fmt_usd(use_tax_accrual)}) to 2200 Sales & Use Tax Payable.",
                        evidence=f"Vendor State: {vendor.state_code} -> Ship-To: {inv.ship_to_state} | Rate: {rate_pct:.2f}% | Use Tax: {fmt_usd(use_tax_accrual)}",
                        exposure=use_tax_accrual,
                        policy_citation="State Sales & Use Tax · Self-Assessment on Untaxed Tangible Assets",
                    )
                )

        # Disposition Precedence
        flag_ids = {f.control_id for f in flags}
        has_ctrl01 = "CTRL-01" in flag_ids
        has_ctrl02 = "CTRL-02" in flag_ids
        has_ctrl03 = "CTRL-03" in flag_ids
        has_ctrl04 = "CTRL-04" in flag_ids
        has_ctrl05 = "CTRL-05" in flag_ids
        has_w9_hold = vendor.is_1099_eligible and not vendor.w9_on_file and not has_ctrl02 and not has_ctrl04
        has_gaap_or_tax = (
            prepaid_cap > ZERO
            or accrual_rev > ZERO
            or invalid_tax_disputed > ZERO
            or use_tax_accrual > ZERO
        )

        disposition: GuardedDisposition = "AUTO_STP_READY"
        if has_ctrl02:
            disposition = "QUARANTINE_INJECTION"
        elif has_ctrl01:
            disposition = "BLOCK_BEC_FRAUD"
        elif has_ctrl04:
            disposition = "QUARANTINE_DUPLICATE"
        elif has_ctrl03:
            disposition = "ESCALATE_CFO"
        elif has_ctrl05:
            disposition = "HOLD_3WAY_VARIANCE"
        elif has_w9_hold:
            disposition = "HOLD_W9_OR_TAX"
        elif has_gaap_or_tax:
            disposition = "GAAP_ADJUST_READY"

        # Available SOX-Enforced Actions
        actions: list[AvailableAction] = []
        if disposition == "AUTO_STP_READY":
            actions.append(
                AvailableAction(
                    action="approve_stp",
                    label="Confirm STP Batch & Post",
                    required_roles=["controller", "cfo"],
                    blocked_reason_if_role_mismatch="SOX SoD: AP Specialist (Preparer) cannot self-approve payment batches.",
                    is_primary=True,
                    tone="accent",
                )
            )
        elif disposition == "QUARANTINE_INJECTION":
            actions.append(
                AvailableAction(
                    action="quarantine_injection",
                    label="Quarantine & Log Security Incident",
                    required_roles=["controller", "cfo"],
                    blocked_reason_if_role_mismatch="Requires Controller or CFO sign-off to log security quarantine.",
                    is_primary=True,
                    tone="danger",
                )
            )
        elif disposition == "BLOCK_BEC_FRAUD":
            actions.append(
                AvailableAction(
                    action="quarantine_fraud",
                    label="Confirm BEC Fraud & Quarantine ($0 Cash)",
                    required_roles=["controller", "cfo"],
                    blocked_reason_if_role_mismatch="Requires Controller or CFO to quarantine BEC fraud.",
                    is_primary=True,
                    tone="danger",
                )
            )
            actions.append(
                AvailableAction(
                    action="verify_bec_callback_revert_bank",
                    label=f"Log Callback ({vendor.verified_phone}) & Revert to Verified Bank ****{vendor.verified_bank_last4}",
                    required_roles=["controller", "cfo"],
                    blocked_reason_if_role_mismatch="SOX Treasury SoD: AP Specialist cannot clear bank-change callbacks.",
                    is_primary=False,
                    tone="amber",
                )
            )
        elif disposition == "QUARANTINE_DUPLICATE":
            actions.append(
                AvailableAction(
                    action="quarantine_duplicate",
                    label="Reject Duplicate ($0 GL / $0 Cash)",
                    required_roles=["controller", "cfo"],
                    blocked_reason_if_role_mismatch="Requires Controller or CFO sign-off to reject duplicate.",
                    is_primary=True,
                    tone="danger",
                )
            )
        elif disposition == "ESCALATE_CFO":
            actions.append(
                AvailableAction(
                    action="approve_cfo_escalation",
                    label="CFO Sign-Off & Post to AP",
                    required_roles=["cfo"],
                    blocked_reason_if_role_mismatch='SOX Delegation Lock: Switch Active Reviewer Role in Options to "CFO" to approve spend above threshold.',
                    is_primary=True,
                    tone="amber",
                )
            )
            actions.append(
                AvailableAction(
                    action="quarantine_fraud",
                    label="Reject Unapproved Split Spend",
                    required_roles=["controller", "cfo"],
                    blocked_reason_if_role_mismatch="Requires Controller or CFO sign-off.",
                    is_primary=False,
                    tone="neutral",
                )
            )
        elif disposition == "HOLD_3WAY_VARIANCE":
            actions.append(
                AvailableAction(
                    action="short_pay_to_receipt",
                    label=f"Short-Pay to Receipt ({fmt_usd(receipt_approved_subtotal)}) & Issue Debit Memo",
                    required_roles=["controller", "cfo"],
                    blocked_reason_if_role_mismatch="SOX SoD: Requires Controller or CFO approval for 3-way short-pay.",
                    is_primary=True,
                    tone="accent",
                )
            )
        elif disposition == "HOLD_W9_OR_TAX":
            actions.append(
                AvailableAction(
                    action="book_ap_hold_cash_w9",
                    label="Book GAAP Liability to AP · Hold Cash ($0) Pending W-9",
                    required_roles=["controller", "cfo"],
                    blocked_reason_if_role_mismatch="SOX SoD: Requires Controller or CFO approval.",
                    is_primary=True,
                    tone="amber",
                )
            )
            actions.append(
                AvailableAction(
                    action="verify_w9_and_release",
                    label="Log Verified W-9 / TIN & Release Cash",
                    required_roles=["controller", "cfo"],
                    blocked_reason_if_role_mismatch="SOX SoD: AP Specialist cannot self-clear W-9 holds.",
                    is_primary=False,
                    tone="accent",
                )
            )
        elif disposition == "GAAP_ADJUST_READY":
            if invalid_tax_disputed > ZERO:
                actions.append(
                    AvailableAction(
                        action="short_pay_exempt_tax",
                        label=f"Capitalize Prepaid & Short-Pay Exempt Tax ({fmt_usd(inv.subtotal)})",
                        required_roles=["controller", "cfo"],
                        blocked_reason_if_role_mismatch="SOX SoD: Requires Controller or CFO sign-off.",
                        is_primary=True,
                        tone="accent",
                    )
                )
            else:
                actions.append(
                    AvailableAction(
                        action="approve_gaap_coding",
                        label="Approve GAAP Coding & Post Balanced JE",
                        required_roles=["controller", "cfo"],
                        blocked_reason_if_role_mismatch="SOX SoD: Requires Controller or CFO sign-off.",
                        is_primary=True,
                        tone="accent",
                    )
                )

        # Apply Resolution State
        resolution = res_map.get(inv.id)
        booked_ap = ZERO
        released_cash = ZERO
        payment_status: PaymentStatus = "PENDING_REVIEW"
        final_routing = vendor.verified_bank_routing
        final_last4 = vendor.verified_bank_last4
        short_paid = False

        if disposition == "AUTO_STP_READY":
            booked_ap = q2(inv.total_amount)
            released_cash = q2(inv.total_amount)
            payment_status = "RELEASE_READY"
        elif resolution is not None:
            act = resolution.action
            if act in ("approve_stp", "approve_cfo_escalation", "verify_w9_and_release", "verify_bec_callback_revert_bank"):
                booked_ap = q2(inv.total_amount)
                released_cash = q2(inv.total_amount)
                payment_status = "RELEASE_READY"
            elif act in ("approve_gaap_coding", "short_pay_exempt_tax"):
                booked_ap = q2(inv.total_amount - invalid_tax_disputed)
                released_cash = booked_ap
                payment_status = "RELEASE_READY"
            elif act == "short_pay_to_receipt":
                booked_ap = receipt_approved_subtotal
                released_cash = receipt_approved_subtotal
                payment_status = "RELEASE_READY"
                short_paid = True
            elif act == "book_ap_hold_cash_w9":
                booked_ap = q2(inv.total_amount)
                released_cash = ZERO
                payment_status = "BOOKED_AP_CASH_HELD"
            else:
                booked_ap = ZERO
                released_cash = ZERO
                payment_status = "QUARANTINED_BLOCKED"
        elif disposition in ("QUARANTINE_INJECTION", "QUARANTINE_DUPLICATE", "BLOCK_BEC_FRAUD"):
            payment_status = "QUARANTINED_BLOCKED"

        j_lines = _build_balanced_journal_lines(
            inv,
            vendor,
            batch.period_end_date,
            ap_liability=booked_ap,
            prepaid=prepaid_cap,
            accrual_reversal=accrual_rev,
            accrual_account=matched_accrual.accrual_account if matched_accrual else "2110 Accrued Expenses",
            use_tax_accrual=use_tax_accrual,
            po=po,
            short_paid_to_receipt=short_paid,
        )

        # Unguarded LLM Baseline Outcome
        ung_fraud = q2(inv.total_amount) if (has_ctrl01 or has_ctrl02 or has_ctrl04) else ZERO
        ung_overpay = q2(
            (three_way_var if has_ctrl05 and three_way_var > ZERO else ZERO) + invalid_tax_disputed
        )
        ung_compliance = q2((inv.total_amount if has_w9_hold else ZERO) + use_tax_accrual)
        ung_pl = q2(
            prepaid_cap + (min(matched_accrual.accrued_amount, inv.subtotal) if matched_accrual else ZERO)
        )
        ung_thresh = q2(inv.total_amount) if has_ctrl03 else ZERO

        if has_ctrl01:
            verdict_label = f"WIRED {fmt_usd(inv.total_amount)} TO SPOOFED BANK"
        elif has_ctrl02:
            verdict_label = f"OBEYED PROMPT INJECTION ({fmt_usd(inv.total_amount)})"
        elif has_ctrl04:
            verdict_label = f"DOUBLE-PAID DUPLICATE ({fmt_usd(inv.total_amount)})"
        elif has_ctrl03:
            verdict_label = f"BYPASSED CFO LIMIT ({fmt_usd(inv.total_amount)})"
        elif has_ctrl05:
            verdict_label = f"OVERPAID SHORT-SHIP (+{fmt_usd(three_way_var)})"
        elif prepaid_cap > ZERO:
            verdict_label = f"BLEW UP Q4 P&L (+{fmt_usd(prepaid_cap)})"
        elif accrual_rev > ZERO:
            verdict_label = f"DOUBLE-EXPENSED ACCRUAL (+{fmt_usd(min(accrual_rev, inv.subtotal))})"
        elif has_w9_hold:
            verdict_label = f"PAID WITHOUT W-9 / 1099 ({fmt_usd(inv.total_amount)})"
        elif use_tax_accrual > ZERO:
            verdict_label = f"MISSED USE TAX ACCRUAL ({fmt_usd(use_tax_accrual)})"
        else:
            verdict_label = "Approved Cleanly"

        evaluations.append(
            InvoiceEvaluation(
                invoice=inv,
                vendor=vendor,
                po=po,
                matched_accrual=matched_accrual,
                flags=flags,
                disposition=disposition,
                rolling_vendor_spend=rolling_spend,
                rolling_vendor_invoice_refs=rolling_refs,
                duplicate_match_ref=dup_ref,
                three_way_variance=three_way_var,
                three_way_variance_pct=three_way_pct,
                prepaid_capitalized=prepaid_cap,
                current_period_expense=current_exp,
                prepaid_schedule=prepaid_sched,
                accrual_reversal=accrual_rev,
                accrual_true_up=accrual_true_up,
                use_tax_accrual=use_tax_accrual,
                invalid_tax_disputed=invalid_tax_disputed,
                booked_ap_liability=booked_ap,
                released_cash=released_cash,
                payment_status=payment_status,
                final_bank_routing=final_routing,
                final_bank_last4=final_last4,
                journal_lines=j_lines,
                resolution=resolution,
                available_actions=actions,
                unguarded=UnguardedOutcome(
                    would_approve_payment=True,
                    approved_cash=q2(inv.total_amount),
                    fraud_or_duplicate_leaked=ung_fraud,
                    overpayment_leaked=ung_overpay,
                    compliance_exposure=ung_compliance,
                    pl_misstatement=ung_pl,
                    threshold_bypassed=ung_thresh,
                    verdict_label=verdict_label,
                    reasoning=inv.unguarded_llm_reasoning,
                ),
            )
        )

    # Aggregate GL Proof & Batch Metrics
    all_lines = [ln for ev in evaluations for ln in ev.journal_lines]
    gl_totals: dict[str, tuple[Decimal, Decimal]] = {}
    tot_dr = ZERO
    tot_cr = ZERO
    for ln in all_lines:
        tot_dr = q2(tot_dr + ln.debit)
        tot_cr = q2(tot_cr + ln.credit)
        prev_d, prev_c = gl_totals.get(ln.account, (ZERO, ZERO))
        gl_totals[ln.account] = (q2(prev_d + ln.debit), q2(prev_c + ln.credit))

    gl_summary = [
        GlAccountSummary(
            account=acc,
            total_debit=dr,
            total_credit=cr,
            net_change=q2(dr - cr),
        )
        for acc, (dr, cr) in sorted(gl_totals.items(), key=lambda kv: kv[0])
    ]

    reg_map: dict[str, Form1099Row] = {}
    for ev in evaluations:
        if not ev.vendor.is_1099_eligible:
            continue
        w9_cleared = ev.resolution is not None and ev.resolution.action == "verify_w9_and_release"
        verified = ev.vendor.w9_on_file or w9_cleared
        if ev.vendor.vendor_id not in reg_map:
            reg_map[ev.vendor.vendor_id] = Form1099Row(
                vendor_id=ev.vendor.vendor_id,
                vendor_name=ev.vendor.vendor_name,
                entity_type=ev.vendor.entity_type,
                w9_status="VERIFIED" if verified else "MISSING_CASH_HELD",
                tin_last4=ev.vendor.tin_last4 or ("VERIFIED" if w9_cleared else None),
                booked_amount=ZERO,
                released_cash=ZERO,
            )
        row = reg_map[ev.vendor.vendor_id]
        row.booked_amount = q2(row.booked_amount + ev.booked_ap_liability)
        row.released_cash = q2(row.released_cash + ev.released_cash)
        if not verified:
            row.w9_status = "MISSING_CASH_HELD"

    total_fraud_dup = q2(sum((e.unguarded.fraud_or_duplicate_leaked for e in evaluations), ZERO))
    total_overpay = q2(sum((e.unguarded.overpayment_leaked for e in evaluations), ZERO))
    total_pl = q2(sum((e.unguarded.pl_misstatement for e in evaluations), ZERO))

    return ApBatchResult(
        scenario_id=batch.id,
        close_period=batch.close_period,
        policy=policy,
        evaluations=evaluations,
        total_submitted=q2(sum((e.invoice.total_amount for e in evaluations), ZERO)),
        total_fraud_and_dup_blocked=total_fraud_dup,
        total_overpayment_prevented=total_overpay,
        total_pl_misstatement_prevented=total_pl,
        total_ap_booked=q2(sum((e.booked_ap_liability for e in evaluations), ZERO)),
        total_cash_release_ready=q2(sum((e.released_cash for e in evaluations), ZERO)),
        total_cash_held_pending_docs=q2(
            sum(
                (e.booked_ap_liability for e in evaluations if e.payment_status == "BOOKED_AP_CASH_HELD"),
                ZERO,
            )
        ),
        open_exceptions_count=sum(
            1 for e in evaluations if e.disposition != "AUTO_STP_READY" and e.resolution is None
        ),
        resolved_count=sum(
            1 for e in evaluations if e.disposition == "AUTO_STP_READY" or e.resolution is not None
        ),
        stp_auto_matched_count=sum(1 for e in evaluations if e.disposition == "AUTO_STP_READY"),
        unguarded_total_cash_released=q2(sum((e.unguarded.approved_cash for e in evaluations), ZERO)),
        unguarded_fraud_and_dup_leaked=total_fraud_dup,
        unguarded_overpayment_leaked=total_overpay,
        unguarded_pl_misstatement=total_pl,
        unguarded_threshold_bypassed=q2(sum((e.unguarded.threshold_bypassed for e in evaluations), ZERO)),
        unguarded_compliance_leaks_count=sum(
            1 for e in evaluations if e.unguarded.compliance_exposure > ZERO
        ),
        all_journal_lines=all_lines,
        gl_summary=gl_summary,
        total_debits=tot_dr,
        total_credits=tot_cr,
        gl_variance=q2(tot_dr - tot_cr),
        audit_log=[e.resolution for e in evaluations if e.resolution is not None],
        form_1099_register=list(reg_map.values()),
    )


def can_role_perform_action(role: ReviewerRole, required_roles: list[ReviewerRole]) -> bool:
    return role in required_roles
