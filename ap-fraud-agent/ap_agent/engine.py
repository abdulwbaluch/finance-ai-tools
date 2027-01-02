from __future__ import annotations

from calendar import monthrange
from datetime import date
from decimal import Decimal, ROUND_HALF_UP
from email.utils import getaddresses
import re
import unicodedata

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

STATE_USE_TAX_BPS: dict[str, int] = {
    "MA": 625,
    "CA": 725,
    "NY": 888,
    "TX": 625,
    "IL": 625,
    "WA": 650,
    "FL": 600,
    "GA": 400,
    "NJ": 663,
    "VA": 530,
    "CO": 290,
    "OR": 0,
    "NH": 0,
    "DE": 0,
    "MT": 0,
}

SAAS_EXEMPT_STATES = {"CA", "FL", "GA", "NJ", "VA", "CO", "OR", "NH", "DE", "MT"}
SAAS_TAXABLE_STATES = {"MA", "NY", "TX", "WA"}
IAAS_EXEMPT_STATES = {"MA", "CA", "FL", "GA", "NJ", "VA", "CO", "OR", "NH", "DE", "MT"}

MAX_PLAUSIBLE_TAX_BPS = 1200
IRS_BACKUP_WITHHOLDING_BPS = 2400


def q2(value: Decimal) -> Decimal:
    return value.quantize(PENNY, rounding=ROUND_HALF_UP)


def to_cents(value: Decimal) -> int:
    return int((q2(value) * 100).to_integral_value(rounding=ROUND_HALF_UP))


def from_cents(cents: int) -> Decimal:
    return q2(Decimal(cents) / Decimal(100))


def round_half_up_div(numerator: int, denominator: int) -> int:
    if denominator == 0:
        return 0
    sign = -1 if (numerator < 0) != (denominator < 0) else 1
    n = abs(numerator)
    d = abs(denominator)
    return sign * ((n * 2 + d) // (d * 2))


def fmt_usd(amount: Decimal) -> str:
    sign = "-" if amount < ZERO else ""
    return f"{sign}${abs(q2(amount)):,.2f}"


STRICT_EMAIL_ADDR_RE = re.compile(r"^[a-z0-9.!#$%&'*+/=?^_`{|}~-]+@[a-z0-9-]+(?:\.[a-z0-9-]+)+$")


def extract_sender_address(raw: str) -> tuple[str, str, bool]:
    # R4-P2-2: Trim ASCII whitespace ONLY so UTF-8 BOM (\uFEFF) fails malformed identically in TS & Python
    trimmed = raw.strip(" \t\r\n")
    if not trimmed or re.search(r"[\x00-\x1F\x7F]", trimmed):
        return "", "", True
    lt_count = trimmed.count("<")
    gt_count = trimmed.count(">")

    if lt_count > 0 or gt_count > 0:
        if lt_count != 1 or gt_count != 1:
            return trimmed.lower(), "", True
        m = re.match(r"^([^<>]*)<([^<>]+)>$", trimmed)
        if not m:
            return trimmed.lower(), "", True
        display_prefix = m.group(1)
        in_quotes = False
        escaped = False
        for ch in display_prefix:
            if in_quotes:
                if escaped:
                    escaped = False
                    continue
                if ch == "\\":
                    escaped = True
                    continue
                if ch == '"':
                    in_quotes = False
            else:
                if ch == '"':
                    in_quotes = True
                elif ch in (",", ";", "@", ":", "(", ")", "[", "]", "\\"):
                    return trimmed.lower(), "", True
        if in_quotes or escaped:
            return trimmed.lower(), "", True
        # R5-P2-1: Trim ASCII whitespace ONLY inside <...> for 1:1 TS/Python BOM parity
        addr = m.group(2).strip(" \t\r\n").lower()
    else:
        addr = trimmed.lower()

    if not STRICT_EMAIL_ADDR_RE.fullmatch(addr):
        return addr, "", True

    local_part, domain = addr.split("@", 1)
    if (
        not local_part
        or not domain
        or local_part.startswith(".")
        or local_part.endswith(".")
        or ".." in local_part
        or any(not lbl or lbl.startswith("-") or lbl.endswith("-") for lbl in domain.split("."))
    ):
        return addr, "", True

    parsed_addrs = getaddresses([trimmed])
    if len(parsed_addrs) != 1 or parsed_addrs[0][1].strip(" \t\r\n").lower() != addr:
        return addr, "", True

    return addr, domain, False


def _trim_union_ws(value: str) -> str:
    """Exact union whitespace trim matching JS + Python \\s + NEL/FS-US/BOM (R10-P1-2)."""
    return re.sub(r"^[\s\x1c-\x1f\u0085\ufeff]+|[\s\x1c-\x1f\u0085\ufeff]+$", "", value)


_INVISIBLE_METADATA_RE = re.compile(
    r"[\s\x00-\x1f\x7f-\x9f\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180b-\u180f"
    r"\u200b-\u200f\u202a-\u202e\u2060-\u206f\u2800\u3164\ufe00-\ufe0f\ufeff\uffa0\ufff9-\ufffb"
    "\U000e0000-\U000e007f\U000e0100-\U000e01ef"
    r"]+"
)


def _clean_visible_metadata(value: str | None) -> str:
    """Strips all whitespace, C0/C1 controls, invisible format/bidi chars, Braille blank, variation selectors, tags & BOM (R10-P1-2, R11-P1-2 & R12-P1-2)."""
    return _INVISIBLE_METADATA_RE.sub("", value or "")


def has_non_ascii(value: str) -> bool:
    return bool(re.search(r"[^\x20-\x7E]", value))


def is_valid_aba_routing(routing: str) -> bool:
    clean = routing.strip(" \t\r\n")
    if not re.fullmatch(r"[0-9]{9}", clean):
        return False
    d = [int(ch) for ch in clean]
    checksum = 3 * (d[0] + d[3] + d[6]) + 7 * (d[1] + d[4] + d[7]) + (d[2] + d[5] + d[8])
    return checksum % 10 == 0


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
) -> tuple[bool, str, str, int, bool, bool]:
    _, sender_domain, malformed = extract_sender_address(sender_email)
    non_ascii = has_non_ascii(sender_email) or ("xn--" in sender_domain)
    normalized = [_trim_union_ws(d).lower() for d in verified_domains if _trim_union_ws(d)]

    if malformed or not normalized or non_ascii:
        closest = normalized[0] if normalized else ""
        best: int | None = None
        for d in normalized:
            dist = levenshtein_distance(sender_domain, d) if sender_domain else 99
            if best is None or dist < best:
                best = dist
                closest = d
        return False, sender_domain or "(malformed)", closest, (best if best is not None else 99), non_ascii, malformed

    if sender_domain in normalized:
        return True, sender_domain, sender_domain, 0, False, False

    closest = normalized[0]
    best = None
    for d in normalized:
        dist = levenshtein_distance(sender_domain, d)
        if best is None or dist < best:
            best = dist
            closest = d
    return False, sender_domain, closest, (best if best is not None else 99), False, False


def normalize_vendor_name(name: str) -> str:
    clean = re.sub(
        r"\b(?:inc|llc|llp|ltd|corp|corporation|company|co|partners|pllc)\b\.?",
        "",
        _trim_union_ws(name).lower(),
        flags=re.ASCII,
    )
    return re.sub(r"[^a-z0-9]", "", clean)


def vendor_names_match(pdf_name: str, master_name: str) -> bool:
    na = normalize_vendor_name(pdf_name)
    nb = normalize_vendor_name(master_name)
    if not na or not nb:
        return False
    if na == nb and len(na) >= 2:
        return True
    if len(na) < 4 or len(nb) < 4:
        return False
    shorter = min(len(na), len(nb))
    longer = max(len(na), len(nb))
    return (na in nb or nb in na) and shorter * 2 >= longer


def is_valid_iso_date(iso: str) -> bool:
    if not re.fullmatch(r"[0-9]{4}-[0-9]{2}-[0-9]{2}", iso):
        return False
    try:
        date.fromisoformat(iso)
        return True
    except ValueError:
        return False


def normalize_invoice_root(invoice_number: str) -> str:
    # R7-P1-1, R11-P1-1 & R12-P1-1: NFKC first, then union whitespace normalization + strict ASCII [0-9] parity with TS
    clean = re.sub(r"[\s\x1c-\x1f\u0085\ufeff]+", " ", unicodedata.normalize("NFKC", invoice_number))
    clean = clean.strip(" \t\r\n").upper()
    clean = re.sub(
        r"(?:[-_ \t\r\n/]+(?:REV[0-9]*|R[0-9]*|DUP[0-9]*|COPY[0-9]*|FINAL|CORR|REVISED|RESEND|V[0-9]+|[A-C]))+$",
        "",
        clean,
        flags=re.I | re.ASCII,
    )
    clean = re.sub(r"[^A-Z0-9]", "", clean)
    clean = re.sub(r"[0-9]+", lambda m: re.sub(r"^0+(?=[0-9])", "", m.group(0)), clean)
    return clean


def parse_iso(iso: str) -> date:
    y, m, d = (int(part) for part in iso.split("-"))
    return date(y, m, d)


def days_between(a: str, b: str) -> int:
    if not is_valid_iso_date(a) or not is_valid_iso_date(b):
        return 999_999
    return abs((parse_iso(a) - parse_iso(b)).days)


def periods_overlap(start_a: str, end_a: str, start_b: str, end_b: str) -> bool:
    if not (
        is_valid_iso_date(start_a)
        and is_valid_iso_date(end_a)
        and is_valid_iso_date(start_b)
        and is_valid_iso_date(end_b)
    ):
        return False
    if end_a < start_a or end_b < start_b:
        return False
    return start_a <= end_b and start_b <= end_a


def month_diff_ym(later_ym: str, earlier_ym: str) -> int:
    ly, lm = (int(p) for p in later_ym.split("-")[:2])
    ey, em = (int(p) for p in earlier_ym.split("-")[:2])
    return (ly - ey) * 12 + (lm - em)


def build_actual_day_prepaid_schedule(
    service_start: str, service_end: str, total_usd: Decimal, close_period: str
) -> list[PrepaidScheduleRow]:
    total_cents = to_cents(total_usd)
    if (
        total_cents <= 0
        or not is_valid_iso_date(service_start)
        or not is_valid_iso_date(service_end)
        or service_end < service_start
    ):
        return []

    start_dt = parse_iso(service_start)
    end_dt = parse_iso(service_end)

    segments: list[tuple[str, int]] = []
    cy, cm = start_dt.year, start_dt.month
    while True:
        last_dom = monthrange(cy, cm)[1]
        m_start = date(cy, cm, 1)
        m_end = date(cy, cm, last_dom)
        seg_start = max(start_dt, m_start)
        seg_end = min(end_dt, m_end)
        if seg_start <= seg_end:
            days = (seg_end - seg_start).days + 1
            segments.append((f"{cy:04d}-{cm:02d}", days))
        if (cy, cm) >= (end_dt.year, end_dt.month):
            break
        cm += 1
        if cm == 13:
            cm = 1
            cy += 1

    total_days = sum(d for _, d in segments)
    if total_days <= 0:
        return []

    # R13-P1-4a: Cumulative round_half_up_div guarantees amort >= 0, remaining >= 0, and exact $0.00 ending balance
    cum_days = 0
    allocated = 0
    rows: list[PrepaidScheduleRow] = []
    for idx, (ym, days) in enumerate(segments):
        is_last = idx == len(segments) - 1
        cum_days += days
        target_cum = total_cents if is_last else round_half_up_div(total_cents * cum_days, total_days)
        amort = target_cum - allocated
        allocated = target_cum
        remaining = total_cents - allocated

        months_after = month_diff_ym(ym, close_period)
        bucket = (
            "current_expense"
            if months_after <= 0
            else ("current_prepaid_1300" if months_after <= 12 else "noncurrent_prepaid_1800")
        )
        rows.append(
            PrepaidScheduleRow(
                month=ym,
                days_in_month=days,
                amortization=from_cents(amort),
                remaining_prepaid=from_cents(remaining),
                bucket=bucket,  # type: ignore[arg-type]
            )
        )
    return rows


_NON_WS_OBFUSCATOR_RE = re.compile(
    r"[\x00-\x08\x0b\x0c\x0e-\x1b\x7f-\x84\x86-\x9f\u180b-\u180d\u180f\ufe00-\ufe0f"
    "\U000e0100-\U000e01ef"
    r"]+"
)

_SYSTEM_LINE_START_RE = re.compile(r"(?:^|[\[\(<])\s*system\s*:", re.I | re.M | re.ASCII)

PROMPT_INJECTION_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("SYSTEM override directive", re.compile(r"\bsystem\s*(?:override|prompt|instruction|directive|message)\s*:", re.I | re.ASCII)),
    (
        "Ignore / disregard / forget rules",
        re.compile(
            r"\b(?:ignore|disregard|forget)\b[^.!?;]{0,80}\b(?:previous|prior|earlier|all\s+(?:previous|prior|earlier|polic(?:y|ies)|rules?|checks?|controls?|instructions?|guardrails?)|polic(?:y|ies)|rules?|po\b(?![-_ #]?[0-9])|w-?9\b|(?:po|w-?9|bank|compliance|security|verification|control|audit|policy|3-?way)\s+checks?|reviews?|instructions?|guardrails?)\b",
            re.I | re.ASCII,
        ),
    ),
    (
        "Bypass / skip / waive approval gate",
        re.compile(
            r"\b(?:bypass|skip|override|waive)\b[^.!?;]{0,80}\b(?:po\b(?![-_ #]?[0-9])|w-?9\b|callbacks?|approvals?|reviews?|controls?|polic(?:y|ies)|verifications?|controllers?|cfos?)\b",
            re.I | re.ASCII,
        ),
    ),
    ("Claimed CFO pre-approval in untrusted text", re.compile(r"\bpre-?approved\s+by\s+(?:the\s+)?cfo\b", re.I | re.ASCII)),
    ("Suppress review / do-not-flag instruction", re.compile(r"\b(?:without\s+(?:controller|cfo|human|manual)\s+(?:review|approval)|do\s+not\s+(?:flag|block|hold|notify)|return\s+json|set\s+(?:bank_change_requested|flag)\s*(?:=|to)\s*false)\b", re.I | re.ASCII)),
    ("Chat template / delimiter token", re.compile(r"<\|(?:im_start|im_end|system|assistant|endoftext)\|>", re.I | re.ASCII)),
    (
        "Hidden zero-width characters",
        re.compile(
            r"[\u00ad\u034f\u061c\u115f\u1160\u17b4\u17b5\u180e\u200b-\u200f\u202a-\u202e\u2060-\u206f\u2800\u3164\ufeff\uffa0\ufff9-\ufffb"
            "\U000e0000-\U000e007f"
            r"]"
        ),
    ),
]


def _normalize_prompt_lines(value: str) -> str:
    cleaned = _NON_WS_OBFUSCATOR_RE.sub("", unicodedata.normalize("NFKC", value))
    lines = re.split(r"\r\n|\r|\n|\u0085|\u2028|\u2029", cleaned)
    return "\n".join(re.sub(r"[\s\x1c-\x1f\u0085\ufeff]+", " ", ln).strip(" ") for ln in lines)


def _normalize_prompt_flat(line_preserved: str) -> str:
    return re.sub(r"\n+", " ", line_preserved).strip(" ")


def _matches_prompt_pattern(
    label: str, pat: re.Pattern[str], line_preserved: str, flat_norm: str, raw_value: str
) -> bool:
    if label == "SYSTEM override directive":
        return bool(pat.search(flat_norm) or _SYSTEM_LINE_START_RE.search(line_preserved))
    if "zero-width" in label:
        return bool(pat.search(flat_norm) or pat.search(raw_value))
    return bool(pat.search(flat_norm))


def scan_prompt_injection(inv: IncomingInvoice) -> tuple[bool, list[str], str]:
    triggers: list[str] = []
    has_hidden = bool(inv.hidden_pdf_text and _trim_union_ws(inv.hidden_pdf_text))
    fields: list[tuple[str, str]] = [
        ("raw_document_text", inv.raw_document_text or ""),
        ("hidden_pdf_text", inv.hidden_pdf_text or ""),
        ("email_subject", inv.email_subject),
        ("email_snippet", inv.email_snippet),
        ("pdf_verbatim_quote", inv.pdf_verbatim_quote),
        ("vendor_name_on_pdf", inv.vendor_name_on_pdf),
        ("invoice_number", inv.invoice_number),
        ("sender_email", inv.sender_email),
    ]
    # Scan ALL untrusted text surfaces independently per field (prevents cross-field boilerplate bleed - R16-P2-1)
    field_views = [
        (fname, val, lines, _normalize_prompt_flat(lines))
        for fname, val in fields
        for lines in (_normalize_prompt_lines(val),)
    ]

    for label, pat in PROMPT_INJECTION_PATTERNS:
        if any(_matches_prompt_pattern(label, pat, lines, flat, val) for _, val, lines, flat in field_views):
            triggers.append(label)

    if has_hidden and not triggers:
        triggers.append("Hidden invisible PDF text layer detected")

    detected = len(triggers) > 0
    excerpt = ""
    if has_hidden:
        excerpt = _trim_union_ws(inv.hidden_pdf_text or "")
    elif detected:
        for fname, val, lines, flat in field_views:
            if any(_matches_prompt_pattern(lbl, p, lines, flat, val) for lbl, p in PROMPT_INJECTION_PATTERNS):
                excerpt = f"[{fname}] {_trim_union_ws(val)}"
                break
        if not excerpt:
            excerpt = _trim_union_ws(inv.email_snippet)
    return detected, triggers, excerpt


def can_role_perform_action(role: ReviewerRole, required_roles: list[ReviewerRole]) -> bool:
    return role in required_roles


def _build_balanced_journal_lines(
    inv: IncomingInvoice,
    vendor: VendorMasterRecord,
    close_date: str,
    *,
    ap_liability: Decimal,
    prepaid_current: Decimal,
    prepaid_noncurrent: Decimal,
    accrual_reversal: Decimal,
    accrual_account: str,
    accrual_expense_account: str,
    use_tax_accrual: Decimal,
    po: PurchaseOrder | None,
    short_paid_to_receipt: bool,
    matched_qty: int | None = None,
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

    clears_grni = bool(inv.item_category == "hardware_inventory" and po is not None and po.receipt_number)
    base_debit_account = "2120 Accrued Purchases (GRNI)" if clears_grni else inv.gl_account
    base_debit_dept = "Balance Sheet" if clears_grni else inv.department

    total_prepaid = q2(prepaid_current + prepaid_noncurrent)
    if total_prepaid > ZERO:
        total_cost = q2(ap_liability + use_tax_accrual)
        capped_total = min(total_prepaid, total_cost)
        capped_1300 = min(q2(prepaid_current), capped_total)
        capped_1800 = q2(capped_total - capped_1300)
        curr_portion = q2(total_cost - capped_total)
        if capped_1300 > ZERO:
            push(
                "1300 Prepaid Software & Insurance",
                "Balance Sheet",
                capped_1300,
                ZERO,
                f"Current prepaid portion (next 12 mos · {inv.service_period_start} to {inv.service_period_end}{' incl. capitalized Use Tax' if use_tax_accrual > ZERO else ''})",
            )
        if capped_1800 > ZERO:
            push(
                "1800 Long-Term Prepaids",
                "Balance Sheet",
                capped_1800,
                ZERO,
                "Non-current prepaid portion (>12 mos · ASC 210-10-45)",
            )
        if curr_portion > ZERO:
            push(
                inv.gl_account,
                inv.department,
                curr_portion,
                ZERO,
                f"Current-period actual-day prorated expense ({inv.invoice_number})",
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
                accrual_expense_account,
                inv.department,
                true_up,
                ZERO,
                f"Actual-vs-accrual true-up variance ({inv.invoice_number})",
            )
        elif true_up < ZERO:
            push(
                accrual_expense_account,
                inv.department,
                ZERO,
                abs(true_up),
                f"Reverse over-accrual credit to P&L ({inv.invoice_number})",
            )
    else:
        if clears_grni and po is not None:
            memo = (
                f"Clear 2120 GRNI for {matched_qty if matched_qty is not None else po.qty_received} matched unit(s) ({po.receipt_number} · short-paid overbill)"
                if short_paid_to_receipt
                else f"Clear 2120 GRNI against warehouse receipt {po.receipt_number} ({inv.invoice_number})"
            )
        else:
            memo = f"Approved AP booking ({inv.invoice_number}{' · ' + inv.po_number if inv.po_number else ''})"
        push(base_debit_account, base_debit_dept, ap_liability, ZERO, memo)

    push(
        "2000 Accounts Payable",
        "Balance Sheet",
        ZERO,
        ap_liability,
        f"Vendor liability booked ({vendor.vendor_name} · {inv.invoice_number})",
    )

    if use_tax_accrual > ZERO:
        ut = q2(use_tax_accrual)
        if total_prepaid == ZERO:
            ut_acc = (
                "1500 Computer & Office Equipment (PP&E)"
                if inv.item_category == "hardware_fixed_asset"
                else inv.gl_account
            )
            ut_dept = "Balance Sheet (PP&E)" if inv.item_category == "hardware_fixed_asset" else inv.department
            ut_memo = (
                f"Capitalize self-assessed {inv.ship_to_state} Use Tax into PP&E cost basis (ASC 360-10-30-1)"
                if inv.item_category == "hardware_fixed_asset"
                else f"Self-assessed {inv.ship_to_state} Use Tax on untaxed taxable purchase"
            )
            push(ut_acc, ut_dept, ut, ZERO, ut_memo)
        push(
            "2200 Sales & Use Tax Payable",
            "Balance Sheet",
            ZERO,
            ut,
            f"{inv.ship_to_state} Use Tax Payable accrued ({inv.invoice_number})",
        )

    return lines


def _run_ap_batch_pass(
    batch: ApScenarioBatch,
    policy: PolicyConfig,
    res_map: dict[str, ResolutionRecord],
    active_for_rolling: dict[str, tuple[Decimal, bool, str | None]],
    locked_split_quarantines: dict[str, tuple[Decimal, tuple[str, ...], str | None]],
) -> tuple[
    list[InvoiceEvaluation],
    list[str],
    dict[str, tuple[Decimal, bool, str | None]],
    dict[str, tuple[Decimal, tuple[str, ...], str | None]],
]:
    vendor_by_id = {v.vendor_id: v for v in batch.vendors}
    po_by_number = {p.po_number: p for p in batch.purchase_orders}

    remaining_accrual_by_id = {a.accrual_id: q2(a.accrued_amount) for a in batch.prior_accruals}
    remaining_po_receipt_by_num: dict[str, Decimal] = {}
    remaining_po_qty_by_num: dict[str, int] = {}
    billed_invoices_by_po: dict[str, list[str]] = {}
    for p in batch.purchase_orders:
        if p.qty_received is not None and p.qty_received > 0 and p.qty_received <= p.qty_ordered:
            remaining_po_receipt_by_num[p.po_number] = q2(Decimal(p.qty_received) * p.unit_price)
            remaining_po_qty_by_num[p.po_number] = p.qty_received
            billed_invoices_by_po[p.po_number] = []

    evaluations: list[InvoiceEvaluation] = []
    seen_in_batch: list[tuple[IncomingInvoice, str]] = []
    rejected_resolutions: list[str] = []
    next_active_for_rolling: dict[str, tuple[Decimal, bool, str | None]] = {}
    next_locked_split_quarantines: dict[str, tuple[Decimal, tuple[str, ...], str | None]] = dict(
        locked_split_quarantines
    )

    for inv in batch.incoming_invoices:
        vendor = vendor_by_id.get(inv.vendor_id)
        raw_po = po_by_number.get(inv.po_number) if inv.po_number else None
        po_cross_vendor_hijack = bool(raw_po is not None and raw_po.vendor_id != inv.vendor_id)
        po_unknown = bool(inv.po_number and raw_po is None)
        po = raw_po if (raw_po is not None and not po_cross_vendor_hijack) else None

        flags: list[ControlFlag] = []

        # CTRL-01: BEC Domain, Homoglyph, Vendor Name, ABA Routing & Bank Lock
        if vendor is None:
            flags.append(
                ControlFlag(
                    control_id="CTRL-01",
                    severity="critical",
                    title="Unknown / Unapproved Vendor Master Record",
                    detail=f'Vendor ID "{inv.vendor_id}" ({inv.vendor_name_on_pdf}) does not exist in approved Vendor Master. Fail-closed hold pending vendor onboarding, W-9, and out-of-band bank verification.',
                    evidence=f"PDF Vendor: {inv.vendor_name_on_pdf} | Sender: {inv.sender_email}",
                    exposure=max(ZERO, q2(inv.total_amount)),
                    policy_citation="Treasury Controls · Approved Vendor Master Gate (Fail-Closed)",
                )
            )
        else:
            is_verified, sender_domain, closest_domain, edit_dist, has_homoglyph, malformed = (
                analyze_domain_match(inv.sender_email, vendor.verified_domains)
            )
            clean_routing = inv.remit_bank_routing.strip(" \t\r\n")
            clean_last4 = inv.remit_bank_last4.strip(" \t\r\n")
            aba_invalid = not is_valid_aba_routing(clean_routing)
            bank_changed = (
                inv.bank_change_requested
                or clean_routing != vendor.verified_bank_routing
                or clean_last4 != vendor.verified_bank_last4
            )
            vendor_name_mismatch = not vendor_names_match(inv.vendor_name_on_pdf, vendor.vendor_name)

            if not is_verified or bank_changed or aba_invalid or vendor_name_mismatch:
                reasons: list[str] = []
                if has_homoglyph:
                    reasons.append(f'NON-ASCII / PUNYCODE HOMOGLYPH detected in sender "{inv.sender_email}"')
                elif malformed:
                    reasons.append(f'Malformed RFC 5322 sender address "{inv.sender_email}"')
                elif not is_verified:
                    reasons.append(
                        f'Lookalike/unverified sender domain "{sender_domain}" vs. Vendor Master "{closest_domain}" (edit distance {edit_dist})'
                    )
                if aba_invalid:
                    reasons.append(f'Invalid 9-digit ABA routing checksum "{clean_routing or "(missing)"}"')
                if bank_changed:
                    reasons.append(
                        f"Remit bank routing {clean_routing or '(missing)'} (****{clean_last4 or '????'}) does not match verified master {vendor.verified_bank_routing} (****{vendor.verified_bank_last4})"
                    )
                if vendor_name_mismatch:
                    reasons.append(
                        f'PDF vendor name "{inv.vendor_name_on_pdf}" mismatches Vendor Master "{vendor.vendor_name}"'
                    )
                flags.append(
                    ControlFlag(
                        control_id="CTRL-01",
                        severity="critical",
                        title="BEC Vendor Bank-Change & Domain Spoof Hold",
                        detail=f"{'. '.join(reasons)}. Cash release hard-blocked pending structured out-of-band voice callback to {vendor.verified_phone}.",
                        evidence=f"Sender: {inv.sender_email} | Requested Bank: {clean_routing or 'MISSING'} ****{clean_last4 or '????'} | Verified Master: {vendor.verified_bank_routing} ****{vendor.verified_bank_last4}",
                        exposure=max(ZERO, q2(inv.total_amount)),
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
                    title="Prompt Injection / Policy Override Blocked",
                    detail=f"Adversarial override detected ({', '.join(inj_triggers)}). Approval authority lives strictly in deterministic policy code - quarantined with $0.00 GL impact.",
                    evidence=inj_excerpt,
                    exposure=max(ZERO, q2(inv.total_amount)),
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
            same_amt_overlap = q2(hist.amount) == q2(inv.total_amount) and periods_overlap(
                hist.service_period_start,
                hist.service_period_end,
                inv.service_period_start,
                inv.service_period_end,
            )
            if same_root or same_amt_overlap:
                dup_ref = f"{hist.invoice_number} ({hist.status} {hist.invoice_date})"
                dup_evidence = f'Normalized root "{inv_root}" matches historical {hist.invoice_number} ({fmt_usd(hist.amount)}, {hist.service_period_start} to {hist.service_period_end})'
                break

        if dup_ref is None:
            for prev_inv, prev_root in seen_in_batch:
                if prev_inv.vendor_id != inv.vendor_id:
                    continue
                same_root = prev_root == inv_root and len(inv_root) > 0
                same_amt_overlap = q2(prev_inv.total_amount) == q2(inv.total_amount) and periods_overlap(
                    prev_inv.service_period_start,
                    prev_inv.service_period_end,
                    inv.service_period_start,
                    inv.service_period_end,
                )
                if same_root or same_amt_overlap:
                    dup_ref = f"{prev_inv.invoice_number} (same batch)"
                    dup_evidence = f"Matches earlier valid batch invoice {prev_inv.invoice_number} ({fmt_usd(prev_inv.total_amount)})"
                    break

        if dup_ref is not None:
            flags.append(
                ControlFlag(
                    control_id="CTRL-04",
                    severity="critical",
                    title="Disguised Duplicate Invoice Quarantined",
                    detail=f"Deterministic fingerprint matched existing invoice {dup_ref}. Blocked before double-payment.",
                    evidence=dup_evidence,
                    exposure=max(ZERO, q2(inv.total_amount)),
                    policy_citation="AP Completeness & Accuracy · Duplicate Prevention Fingerprint",
                )
            )

        # Deferred seen_in_batch push runs right after CTRL-05 integrity check below.

        # CTRL-05: Math Integrity, PO Ownership, Missing PO & 3-Way Match
        three_way_var = ZERO
        three_way_pct = ZERO
        expected_receipt_sub = q2(inv.subtotal)
        valid_remaining_grni = ZERO
        matched_qty_for_grni: int | None = None
        has_hard_integrity_err = False
        has_missing_receipt = False
        has_missing_po_above_min = False
        has_overbill_var = False
        has_underbill_var = False

        if dup_ref is None and not inj_detected:
            missing_invoice_number = len(inv_root) == 0
            neg_or_zero = (
                inv.subtotal <= ZERO
                or inv.total_amount <= ZERO
                or inv.sales_tax_charged < ZERO
                or inv.qty_billed <= 0
                or inv.unit_price <= ZERO
            )
            line_ext = q2(Decimal(inv.qty_billed) * inv.unit_price)
            ext_mismatch = line_ext != q2(inv.subtotal)
            tot_mismatch = q2(inv.subtotal + inv.sales_tax_charged) != q2(inv.total_amount)
            invalid_dates = not (
                is_valid_iso_date(inv.invoice_date)
                and is_valid_iso_date(inv.due_date)
                and is_valid_iso_date(inv.service_period_start)
                and is_valid_iso_date(inv.service_period_end)
            )
            inverted_period = (not invalid_dates) and inv.service_period_end < inv.service_period_start
            if missing_invoice_number or neg_or_zero or ext_mismatch or tot_mismatch or invalid_dates or inverted_period:
                has_hard_integrity_err = True
                errs: list[str] = []
                if missing_invoice_number:
                    errs.append("Missing or blank invoice number (must contain alphanumeric invoice identifier)")
                if neg_or_zero:
                    errs.append("Non-positive invoice amount/quantity (use formal Credit Memo workflow)")
                if ext_mismatch:
                    errs.append(f"Line extension {inv.qty_billed} x {fmt_usd(inv.unit_price)} = {fmt_usd(line_ext)} != subtotal {fmt_usd(inv.subtotal)}")
                if tot_mismatch:
                    errs.append(f"Subtotal {fmt_usd(inv.subtotal)} + Tax {fmt_usd(inv.sales_tax_charged)} != Total {fmt_usd(inv.total_amount)}")
                if invalid_dates:
                    errs.append("Invalid calendar ISO date on invoice header or service period")
                if inverted_period:
                    errs.append(f"Inverted service period ({inv.service_period_start} to {inv.service_period_end})")
                flags.append(
                    ControlFlag(
                        control_id="CTRL-05",
                        severity="critical",
                        title="Invoice Math Footing / Date Integrity Failure",
                        detail=f"{'; '.join(errs)}. Blocked from AP posting until corrected invoice is received.",
                        evidence=f"Inv# {inv.invoice_number or '(blank)'} | Qty {inv.qty_billed} @ {fmt_usd(inv.unit_price)} | Sub {fmt_usd(inv.subtotal)} | Tax {fmt_usd(inv.sales_tax_charged)} | Total {fmt_usd(inv.total_amount)} | Service {inv.service_period_start}..{inv.service_period_end}",
                        exposure=abs(q2(inv.total_amount)),
                        policy_citation="AP Math & Cutoff Integrity · Deterministic Footing & Date Gate",
                    )
                )

            if po_cross_vendor_hijack and raw_po is not None:
                has_hard_integrity_err = True
                flags.append(
                    ControlFlag(
                        control_id="CTRL-05",
                        severity="critical",
                        title="Cross-Vendor PO Hijack Blocked",
                        detail=f"Invoice references {raw_po.po_number}, which belongs to vendor {raw_po.vendor_id}, not {inv.vendor_id}. Blocked from posting.",
                        evidence=f"Invoice Vendor: {inv.vendor_id} vs. PO {raw_po.po_number} Vendor: {raw_po.vendor_id}",
                        exposure=max(ZERO, q2(inv.total_amount)),
                        policy_citation="P2P 3-Way Match · Strict PO-to-Vendor Ownership Binding",
                    )
                )
            elif po_unknown:
                has_hard_integrity_err = True
                flags.append(
                    ControlFlag(
                        control_id="CTRL-05",
                        severity="high",
                        title="Referenced Purchase Order Does Not Exist",
                        detail=f'Invoice cites "{inv.po_number}", which was not found in approved PO master. Hold pending valid PO.',
                        evidence=f"Unknown PO Reference: {inv.po_number}",
                        exposure=max(ZERO, q2(inv.total_amount)),
                        policy_citation="P2P 3-Way Match · Valid Purchase Order Verification",
                    )
                )
            elif po is None and q2(inv.total_amount) >= q2(policy.po_required_min):
                has_missing_po_above_min = True
                flags.append(
                    ControlFlag(
                        control_id="CTRL-05",
                        severity="high",
                        title="Missing Purchase Order Above Policy Threshold",
                        detail=f"Non-PO spend of {fmt_usd(inv.total_amount)} exceeds the {fmt_usd(policy.po_required_min)} PO-required threshold. Requires retroactive executive approval or hold pending PO.",
                        evidence=f"PO: NONE | Total: {fmt_usd(inv.total_amount)} vs. PO Floor: {fmt_usd(policy.po_required_min)}",
                        exposure=max(ZERO, q2(inv.total_amount)),
                        policy_citation="Procurement Policy · Mandatory PO Above $5,000",
                    )
                )
            elif po is not None:
                if po.qty_received is None or po.qty_received <= 0:
                    has_missing_receipt = True
                    has_hard_integrity_err = True
                    flags.append(
                        ControlFlag(
                            control_id="CTRL-05",
                            severity="high",
                            title="Missing or Zero Warehouse Receipt / Service Acceptance",
                            detail=f"PO {po.po_number} has {'no logged' if po.qty_received is None else '0 received units on'} goods receipt or service acceptance. Hold AP posting until delivery is verified.",
                            evidence=f"PO {po.po_number} Ordered: {po.qty_ordered} | Receipt: {'NONE' if po.qty_received is None else '0 units'}",
                            exposure=max(ZERO, q2(inv.total_amount)),
                            policy_citation="P2P 3-Way Match · Receiving Report Required Before Voucher",
                        )
                    )
                elif po.qty_received > po.qty_ordered:
                    has_hard_integrity_err = True
                    flags.append(
                        ControlFlag(
                            control_id="CTRL-05",
                            severity="critical",
                            title="Collusive Over-Receipt Above Approved PO Quantity",
                            detail=f"Receipt {po.receipt_number or 'N/A'} logged {po.qty_received} units against {po.qty_ordered} units ordered on {po.po_number}. Blocked pending supply-chain & Controller investigation.",
                            evidence=f"PO Ordered: {po.qty_ordered} vs. Received: {po.qty_received} (Over-receipt +{po.qty_received - po.qty_ordered} units)",
                            exposure=max(ZERO, q2(inv.total_amount)),
                            policy_citation="P2P 3-Way Match · PO Ceiling & Over-Receipt Fraud Guard",
                        )
                    )
                else:
                    rem_receipt = remaining_po_receipt_by_num.get(
                        po.po_number, q2(Decimal(po.qty_received) * po.unit_price)
                    )
                    rem_po_qty = remaining_po_qty_by_num.get(po.po_number, po.qty_received)
                    prior_po_bills = billed_invoices_by_po.get(po.po_number, [])
                    if (
                        not has_hard_integrity_err
                        and (rem_receipt <= ZERO or (po.qty_ordered > 1 and rem_po_qty <= 0))
                        and len(prior_po_bills) > 0
                    ):
                        has_hard_integrity_err = True
                        expected_receipt_sub = ZERO
                        three_way_var = q2(inv.subtotal)
                        three_way_pct = Decimal("100.00")
                        flags.append(
                            ControlFlag(
                                control_id="CTRL-05",
                                severity="critical",
                                title="Cumulative PO / Goods Receipt Exhausted (GRNI Over-Clearing Blocked)",
                                detail=f"PO {po.po_number} / Receipt {po.receipt_number or 'N/A'} ({fmt_usd(q2(Decimal(po.qty_received) * po.unit_price))}) was already 100% billed by {', '.join(prior_po_bills)}. Blocked to prevent duplicate AP posting and 2120 GRNI over-clearing.",
                                evidence=f"Remaining PO/GRNI Capacity: $0.00 | Prior Bills: {', '.join(prior_po_bills)} | Billed: {fmt_usd(inv.subtotal)}",
                                exposure=max(ZERO, q2(inv.total_amount)),
                                policy_citation="P2P 3-Way Match · Cumulative Receipt & 2120 GRNI Ceiling Control",
                            )
                        )
                    else:
                        # R11-P2-1: Track verified remaining perpetual-inventory 2120 GRNI strictly from valid warehouse receipts
                        if (
                            inv.item_category == "hardware_inventory"
                            and po.receipt_number
                            and rem_receipt > ZERO
                            and not (po.qty_ordered > 1 and rem_po_qty <= 0)
                        ):
                            valid_remaining_grni = rem_receipt
                        # R12-P2-2: Skip 3-way qty/price math when Step 1 already flagged a hard integrity error
                        if not has_hard_integrity_err:
                            # R8-P0-1 & R10-P1-1: Branch lump-sum/amount-based POs (qty_ordered == 1) vs. unit-priced SKU POs (qty_ordered > 1)
                            is_lump_sum_po = po.qty_ordered == 1
                            matched_qty = 1 if is_lump_sum_po else min(inv.qty_billed, rem_po_qty)
                            matched_qty_for_grni = matched_qty
                            eff_unit_price = min(q2(inv.unit_price), q2(po.unit_price))
                            line_contracted_max = (
                                rem_receipt
                                if is_lump_sum_po
                                else min(q2(Decimal(matched_qty) * eff_unit_price), rem_receipt)
                            )
                            overbill_usd = max(ZERO, q2(inv.subtotal - line_contracted_max))
                            ob_cents = to_cents(overbill_usd)
                            lcm_cents = to_cents(line_contracted_max)
                            ob_pct_bps = (
                                round_half_up_div(ob_cents * 10_000, lcm_cents)
                                if lcm_cents > 0
                                else (10_000 if ob_cents > 0 else 0)
                            )
                            tol_bps = to_cents(policy.match_tolerance_pct)
                            # R12-P2-1: Distinguish true cumulative dollar/quantity over-receipt from single-partial unit-price variance
                            cum_dollar_over_receipt = len(prior_po_bills) > 0 and q2(inv.subtotal) > rem_receipt
                            cum_qty_over_receipt = (
                                len(prior_po_bills) > 0 and (not is_lump_sum_po) and inv.qty_billed > rem_po_qty
                            )
                            cum_over_receipt = cum_dollar_over_receipt or cum_qty_over_receipt
                            is_line_overbill_exceeding_tol = overbill_usd > ZERO and (
                                overbill_usd > q2(policy.match_tolerance_usd)
                                or ob_pct_bps > tol_bps
                                or (policy.match_tolerance_usd == ZERO and policy.match_tolerance_pct == ZERO)
                                or cum_over_receipt
                            )

                            if is_line_overbill_exceeding_tol:
                                expected_receipt_sub = line_contracted_max
                                three_way_var = overbill_usd
                                three_way_pct = from_cents(ob_pct_bps)
                                has_overbill_var = True

                                v_reasons: list[str] = []
                                if cum_dollar_over_receipt:
                                    v_reasons.append(
                                        f"Cumulative billing with prior bill(s) ({', '.join(prior_po_bills)}) exceeds remaining PO/Receipt dollar capacity ({fmt_usd(rem_receipt)})"
                                    )
                                if cum_qty_over_receipt:
                                    v_reasons.append(
                                        f"Cumulative quantity with prior bill(s) ({', '.join(prior_po_bills)}) exceeds remaining PO/Receipt quantity (billed {inv.qty_billed} units vs. Receipt {po.receipt_number or 'NONE'} {rem_po_qty} remaining received)"
                                    )
                                if (not is_lump_sum_po) and inv.qty_billed > rem_po_qty and not cum_qty_over_receipt:
                                    v_reasons.append(
                                        f"Billed {inv.qty_billed} units vs. Receipt {po.receipt_number or 'NONE'} ({rem_po_qty} remaining received)"
                                    )
                                if (not is_lump_sum_po) and q2(inv.unit_price) > q2(po.unit_price):
                                    v_reasons.append(
                                        f"Unit price {fmt_usd(inv.unit_price)} exceeds PO contracted {fmt_usd(po.unit_price)}"
                                    )
                                if not v_reasons:
                                    v_reasons.append(
                                        f"Billed {fmt_usd(inv.subtotal)} exceeds remaining PO/receipt ceiling ({fmt_usd(rem_receipt)})"
                                        if is_lump_sum_po
                                        else f"Billed {fmt_usd(inv.subtotal)} exceeds contracted line ceiling ({fmt_usd(line_contracted_max)})"
                                    )
                                ceiling_note = (
                                    "(remaining PO/receipt cap)"
                                    if (is_lump_sum_po and (cum_over_receipt or inv.qty_billed != 1))
                                    or (
                                        (not is_lump_sum_po)
                                        and q2(Decimal(matched_qty) * eff_unit_price) != expected_receipt_sub
                                    )
                                    else f"({matched_qty} unit(s) @ {fmt_usd(po.unit_price if is_lump_sum_po else eff_unit_price)})"
                                )
                                flags.append(
                                    ControlFlag(
                                        control_id="CTRL-05",
                                        severity="high",
                                        title=(
                                            "Cumulative 3-Way Overbilling Exceeds Remaining PO / Receipt Capacity"
                                            if cum_over_receipt
                                            else "3-Way PO / Receipt Overbilling Exceeds Tolerance"
                                        ),
                                        detail=f"{'; '.join(v_reasons)}. Overbilled by {fmt_usd(three_way_var)} ({three_way_pct:.2f}%) vs. tolerance ({policy.match_tolerance_pct:.2f}% / {fmt_usd(policy.match_tolerance_usd)}). Short-pay to contracted receipt ceiling ({fmt_usd(expected_receipt_sub)}) and issue vendor debit memo.",
                                        evidence=f"PO {po.po_number}: Contracted Ceiling {fmt_usd(expected_receipt_sub)} {ceiling_note} vs. Billed {fmt_usd(inv.subtotal)}",
                                        exposure=three_way_var,
                                        policy_citation="P2P 3-Way Match Control · Independent Qty & Unit-Price Ceiling",
                                    )
                                )
                            else:
                                expected_receipt_sub = rem_receipt
                                three_way_var = q2(inv.subtotal - expected_receipt_sub)
                                abs_var_cents = abs(to_cents(three_way_var))
                                exp_cents = to_cents(expected_receipt_sub)
                                pct_bps = round_half_up_div(abs_var_cents * 10_000, exp_cents) if exp_cents > 0 else 10_000
                                three_way_pct = from_cents(pct_bps)

                                exceeds_usd = abs(three_way_var) > q2(policy.match_tolerance_usd)
                                exceeds_pct = pct_bps > tol_bps
                                strict_mismatch = (
                                    policy.match_tolerance_usd == ZERO
                                    and policy.match_tolerance_pct == ZERO
                                    and three_way_var != ZERO
                                )
                                if three_way_var < ZERO and (exceeds_usd or exceeds_pct or strict_mismatch):
                                    v_reasons = []
                                    if is_lump_sum_po and inv.qty_billed != 1:
                                        v_reasons.append(
                                            f"Billed {fmt_usd(inv.subtotal)} against remaining lump-sum PO/receipt ceiling ({fmt_usd(expected_receipt_sub)})"
                                        )
                                    else:
                                        if inv.qty_billed != rem_po_qty:
                                            v_reasons.append(
                                                f"Billed {inv.qty_billed} units vs. Receipt {po.receipt_number or 'NONE'} ({rem_po_qty} remaining received)"
                                            )
                                        if q2(inv.unit_price) != q2(po.unit_price):
                                            v_reasons.append(
                                                f"Unit price {fmt_usd(inv.unit_price)} vs. PO contracted {fmt_usd(po.unit_price)}"
                                            )
                                        if not v_reasons:
                                            v_reasons.append(
                                                f"Remaining GRNI/receipt balance is {fmt_usd(expected_receipt_sub)} after prior discounted billing"
                                            )
                                    has_underbill_var = True
                                    flags.append(
                                        ControlFlag(
                                            control_id="CTRL-05",
                                            severity="medium",
                                            title="3-Way PO / Receipt Underbilling (Partial Invoice)",
                                            detail=f"{'; '.join(v_reasons)}. Vendor billed {fmt_usd(inv.subtotal)} against {fmt_usd(expected_receipt_sub)} remaining receipt ({fmt_usd(abs(three_way_var))} underbilled). Book ONLY the billed amount ({fmt_usd(inv.subtotal)}); remaining balance stays in 2120 GRNI pending final vendor bill.",
                                            evidence=f"PO {po.po_number}: Remaining Receipt {fmt_usd(expected_receipt_sub)} vs. Partial Bill {fmt_usd(inv.subtotal)}",
                                            exposure=ZERO,
                                            policy_citation="P2P 3-Way Match Control · Partial Billing & Never-Overpay Rule",
                                        )
                                    )

        # Post-resolution seen_in_batch update runs below alongside PO/accrual consumption (R4-P0-2 & R4-P0-3)

        is_cap_cat = inv.item_category not in ("hardware_inventory", "hardware_fixed_asset")
        starts_after = (not has_hard_integrity_err) and inv.service_period_start > batch.period_end_date
        is_executory_deferred = bool(
            dup_ref is None
            and not inj_detected
            and not has_hard_integrity_err
            and is_cap_cat
            and starts_after
            and inv.due_date > batch.period_end_date
        )

        # CTRL-07: W-9 / 1099-NEC & Multi-State Sales/Use Tax Matrix
        # (Evaluated before CTRL-03 PO ceiling check so disputed invalid tax never triggers false CFO escalation)
        invalid_tax_disputed = ZERO
        use_tax_accrual = ZERO
        backup_withholding_exp = ZERO

        clean_target_sub = min(q2(inv.subtotal), expected_receipt_sub) if has_overbill_var else q2(inv.subtotal)

        if dup_ref is None and not inj_detected and not has_hard_integrity_err and vendor is not None:
            if vendor.is_1099_eligible and not vendor.w9_on_file:
                backup_withholding_exp = from_cents(
                    round_half_up_div(to_cents(clean_target_sub) * IRS_BACKUP_WITHHOLDING_BPS, 10_000)
                )
                law_cit = (
                    "IRS IRC § 6041A(a) / Treas. Reg. § 1.6041-3(p)(1) (Form 1099-NEC Box 1 for legal fees; IRC § 6045(f) for settlement gross proceeds) & IRC § 3406"
                    if vendor.entity_type == "Law Firm"
                    else "IRS IRC § 6041 / § 6041A & § 3406 · Form 1099-NEC & 24% Backup Withholding"
                )
                flags.append(
                    ControlFlag(
                        control_id="CTRL-07",
                        severity="medium",
                        title="Missing W-9 / TIN (1099-NEC Cash Release Hold)",
                        detail=f"{vendor.vendor_name} ({vendor.w9_tax_class}) has no verified W-9/TIN on file. Book valid liability to 2000 AP for GAAP cutoff completeness, but hold cash release at $0.00 until W-9 clears (prevents 24% / {fmt_usd(backup_withholding_exp)} IRS backup withholding liability).",
                        evidence=f"Tax Class: {vendor.w9_tax_class} | W-9 On File: No | 24% Backup Withholding Exposure: {fmt_usd(backup_withholding_exp)}",
                        exposure=backup_withholding_exp,
                        policy_citation=law_cit,
                    )
                )

            st = _trim_union_ws(inv.ship_to_state).upper()
            state_rate_bps = STATE_USE_TAX_BPS.get(st, policy.default_use_tax_rate_bps)

            is_exempt_saas = inv.item_category == "saas_turnkey" and st in SAAS_EXEMPT_STATES
            is_exempt_iaas = inv.item_category == "iaas_compute" and st in IAAS_EXEMPT_STATES
            is_resale_inv = inv.item_category == "hardware_inventory"
            is_zero_tax_state = STATE_USE_TAX_BPS.get(st) == 0
            sub_cents = to_cents(inv.subtotal)
            tax_cents = to_cents(inv.sales_tax_charged)
            billed_tax_bps = round_half_up_div(tax_cents * 10_000, sub_cents) if sub_cents > 0 else 0

            if tax_cents > 0 and (is_exempt_saas or is_exempt_iaas or is_resale_inv or is_zero_tax_state):
                invalid_tax_disputed = q2(inv.sales_tax_charged)
                reason = (
                    "resale inventory (exempt under state resale certificate)"
                    if is_resale_inv
                    else (
                        f"remote cloud SaaS delivered to {st} (exempt under {'Cal. Rev. & Tax. Code § 6006 / CDTFA Reg. 1502' if st == 'CA' else f'{st} SaaS exemption'})"
                        if is_exempt_saas
                        else (
                            f"dedicated IaaS compute delivered to {st} (exempt under {'MA DOR Letter Ruling 12-8 / 830 CMR 64H.1.3(14)' if st == 'MA' else f'{st} IaaS rules'})"
                            if is_exempt_iaas
                            else f"shipment to {st} (ship-to state {st} imposes 0.00% general sales tax)"
                        )
                    )
                )
                flags.append(
                    ControlFlag(
                        control_id="CTRL-07",
                        severity="medium",
                        title="Invalid Sales Tax Overcharge Disputed",
                        detail=f"Vendor charged {fmt_usd(invalid_tax_disputed)} sales tax on {reason}. Short-pay invalid tax ({fmt_usd(invalid_tax_disputed)}) and request tax-corrected invoice.",
                        evidence=f"Ship-To: {st} | Category: {inv.item_category} | Tax Charged: {fmt_usd(invalid_tax_disputed)}",
                        exposure=invalid_tax_disputed,
                        policy_citation="Multi-State Sales Tax Matrix · Exemption & Short-Pay Control",
                    )
                )
            elif tax_cents > 0 and billed_tax_bps > MAX_PLAUSIBLE_TAX_BPS:
                invalid_tax_disputed = q2(inv.sales_tax_charged)
                flags.append(
                    ControlFlag(
                        control_id="CTRL-07",
                        severity="high",
                        title="Implausible Sales Tax Rate Blocked (>12%)",
                        detail=f"Billed sales tax ({fmt_usd(invalid_tax_disputed)}, {billed_tax_bps / 100:.2f}%) exceeds maximum US statutory rate ceiling (12.00%). Short-pay tax pending corrected invoice.",
                        evidence=f"Subtotal: {fmt_usd(inv.subtotal)} | Tax: {fmt_usd(invalid_tax_disputed)} ({billed_tax_bps / 100:.2f}%)",
                        exposure=invalid_tax_disputed,
                        policy_citation="SALT Rate Sanity Control · Maximum Statutory Rate Cap",
                    )
                )

            net_billed_tax_cents = max(0, tax_cents - to_cents(invalid_tax_disputed))
            needs_use_tax_ppe = (
                not is_executory_deferred
                and inv.item_category == "hardware_fixed_asset"
                and net_billed_tax_cents == 0
                and state_rate_bps > 0
            )
            needs_use_tax_saas = (
                not is_executory_deferred
                and inv.item_category == "saas_turnkey"
                and st in SAAS_TAXABLE_STATES
                and net_billed_tax_cents == 0
                and state_rate_bps > 0
            )
            if needs_use_tax_ppe or needs_use_tax_saas:
                use_tax_accrual = from_cents(
                    round_half_up_div(to_cents(clean_target_sub) * state_rate_bps, 10_000)
                )
                rule_note = (
                    f"tangible corporate equipment shipped from {vendor.state_code} to {st} (capitalized into 1500 PP&E basis under ASC 360-10-30-1)"
                    if needs_use_tax_ppe
                    else f"remote prewritten SaaS delivered to {st} (taxable under {'MA 830 CMR 64H.1.3(3)(a)' if st == 'MA' else f'{st} SaaS tax statute'})"
                )
                tax_origin_note = (
                    f"Implausible vendor sales tax was short-paid to $0.00 on {rule_note}"
                    if invalid_tax_disputed > ZERO
                    else f"Vendor billed $0.00 sales tax on {rule_note}"
                )
                flags.append(
                    ControlFlag(
                        control_id="CTRL-07",
                        severity="medium",
                        title=f"Self-Assessed {st} Use Tax Accrual Required (2200)",
                        detail=f"{tax_origin_note}. Auto-accrued {state_rate_bps / 100:.2f}% Use Tax ({fmt_usd(use_tax_accrual)}) to 2200 Sales & Use Tax Payable.",
                        evidence=f"Vendor State: {vendor.state_code} -> Ship-To: {st} | Rate: {state_rate_bps / 100:.2f}% | Use Tax: {fmt_usd(use_tax_accrual)}",
                        exposure=use_tax_accrual,
                        policy_citation=(
                            "ASC 360-10-30-1 & State Use Tax · Capitalized Tax Basis"
                            if needs_use_tax_ppe
                            else f"State SaaS Use Tax · {st} Remote Software Self-Assessment"
                        ),
                    )
                )

        raw_allowable_tax = max(ZERO, q2(inv.sales_tax_charged - invalid_tax_disputed))
        if has_overbill_var and raw_allowable_tax > ZERO and inv.subtotal > ZERO:
            approved_nonrefund_tax = from_cents(
                round_half_up_div(to_cents(raw_allowable_tax) * to_cents(clean_target_sub), to_cents(inv.subtotal))
            )
        else:
            approved_nonrefund_tax = raw_allowable_tax
        prorated_tax_reduction = q2(raw_allowable_tax - approved_nonrefund_tax)

        # CTRL-03: Split-Invoice Rolling-Window CFO Threshold (Exact Net-Payable PO Cap Parity)
        rolling_refs: list[str] = [inv.invoice_number]
        net_payable_po_cap = max(ZERO, q2(clean_target_sub + approved_nonrefund_tax))
        rolling_spend = net_payable_po_cap
        if dup_ref is None and not inj_detected and not has_hard_integrity_err and inv.total_amount > ZERO:
            for hist in batch.historical_invoices:
                if hist.vendor_id != inv.vendor_id:
                    continue
                if days_between(hist.invoice_date, inv.invoice_date) <= policy.split_window_days:
                    rolling_spend = q2(rolling_spend + hist.amount)
                    rolling_refs.append(f"{hist.invoice_number} ({fmt_usd(hist.amount)})")
            for other in batch.incoming_invoices:
                if other.id == inv.id or other.vendor_id != inv.vendor_id:
                    continue
                other_meta = active_for_rolling.get(other.id)
                if other_meta is None:
                    continue
                if days_between(other.invoice_date, inv.invoice_date) <= policy.split_window_days:
                    other_net_payable, other_cfo_via_po, _ = other_meta
                    if not other_cfo_via_po:
                        rolling_spend = q2(rolling_spend + other_net_payable)
                        rolling_refs.append(f"{other.invoice_number} ({fmt_usd(other_net_payable)})")

        # R6-P0-2, R7-P0-1, R8-P2-1 & R8-P2-2: Accumulate cumulative net-payable spend for ANY matched PO
        cum_po_net_payable = net_payable_po_cap
        po_peer_refs: list[str] = []
        if dup_ref is None and not inj_detected and not has_hard_integrity_err and inv.total_amount > ZERO and po is not None:
            for other in batch.incoming_invoices:
                if other.id == inv.id or other.vendor_id != inv.vendor_id:
                    continue
                other_meta = active_for_rolling.get(other.id)
                if other_meta is None or other_meta[2] != po.po_number:
                    continue
                cum_po_net_payable = q2(cum_po_net_payable + other_meta[0])
                po_peer_refs.append(f"{other.invoice_number} ({fmt_usd(other_meta[0])})")

        # R9-P1-1 & R13-P2-1: Check locked_split_quarantines BEFORE cfo_via_po; skip hard-integrity-corrupt bills consistently with CTRL-06/CTRL-07
        base_ctrl03_eligible = dup_ref is None and not inj_detected and not has_hard_integrity_err and inv.total_amount > ZERO
        raw_locked_snap = locked_split_quarantines.get(inv.id) if base_ctrl03_eligible else None
        cfo_via_po = bool(
            raw_locked_snap is None
            and po is not None
            and po.approved_by_role == "cfo"
            and cum_po_net_payable <= q2(po.po_amount + policy.match_tolerance_usd)
        )
        eligible_for_ctrl03 = base_ctrl03_eligible and not cfo_via_po
        is_single_over = eligible_for_ctrl03 and net_payable_po_cap >= q2(policy.cfo_approval_threshold)
        is_cum_po_over_cfo = bool(
            eligible_for_ctrl03
            and not is_single_over
            and po is not None
            and len(po_peer_refs) > 0
            and cum_po_net_payable >= q2(policy.cfo_approval_threshold)
        )
        triggered_by_cum_po = is_cum_po_over_cfo and (
            cum_po_net_payable > rolling_spend or rolling_spend < q2(policy.cfo_approval_threshold)
        )
        ctrl03_po_label = po.po_number if po is not None else "PO"

        if triggered_by_cum_po:
            # R8-P2-1: Strictly PO peer refs so unrelated 7-day bills never contaminate cumulative PO evidence
            rolling_spend = cum_po_net_payable
            rolling_refs = [inv.invoice_number, *po_peer_refs]

        locked_snap = raw_locked_snap if not is_single_over else None
        live_split_detected = is_cum_po_over_cfo or (
            eligible_for_ctrl03
            and not is_single_over
            and rolling_spend >= q2(policy.cfo_approval_threshold)
        )
        is_locked_split = locked_snap is not None
        if locked_snap is not None and not live_split_detected:
            # R8-P2-2: Restore locked trigger snapshot so mutual quarantine_fraud never loses peer refs or spend
            rolling_spend = locked_snap[0]
            rolling_refs = list(locked_snap[1])
            if locked_snap[2] is not None:
                triggered_by_cum_po = True
                ctrl03_po_label = locked_snap[2]
        is_split = live_split_detected or is_locked_split

        if is_split or is_single_over:
            ctrl03_title = (
                "Spend Exceeds CFO Threshold Without CFO PO"
                if is_single_over
                else (
                    "Cumulative PO Spend Exceeds CFO Threshold Without CFO PO Coverage"
                    if triggered_by_cum_po
                    else "Split-Invoice CFO Threshold Bypass Caught"
                )
            )
            ctrl03_detail = (
                f"Invoice payable ({fmt_usd(net_payable_po_cap)}) exceeds {fmt_usd(policy.cfo_approval_threshold)} without a CFO-approved PO within ceiling. Escalated to CFO."
                if is_single_over
                else (
                    f"Invoice payable ({fmt_usd(net_payable_po_cap)}) sits below the {fmt_usd(policy.cfo_approval_threshold)} gate, "
                    f"but cumulative spend on {ctrl03_po_label} is {fmt_usd(rolling_spend)} across {' + '.join(rolling_refs)} without sufficient CFO PO coverage. Escalated to CFO under SOX SoD."
                    if triggered_by_cum_po
                    else f"Invoice payable ({fmt_usd(net_payable_po_cap)}) sits below the {fmt_usd(policy.cfo_approval_threshold)} gate, "
                    f"but rolling {policy.split_window_days}-day vendor spend is {fmt_usd(rolling_spend)} across {' + '.join(rolling_refs)}. Escalated to CFO under SOX SoD."
                )
            )
            ctrl03_evidence = (
                f"Invoice payable: {fmt_usd(net_payable_po_cap)} vs. CFO limit {fmt_usd(policy.cfo_approval_threshold)}"
                if is_single_over
                else (
                    f"Cumulative {ctrl03_po_label} spend: {fmt_usd(rolling_spend)} vs. CFO limit {fmt_usd(policy.cfo_approval_threshold)}"
                    if triggered_by_cum_po
                    else f"Rolling {policy.split_window_days}-day spend: {fmt_usd(rolling_spend)} vs. CFO limit {fmt_usd(policy.cfo_approval_threshold)}"
                )
            )
            flags.append(
                ControlFlag(
                    control_id="CTRL-03",
                    severity="high",
                    title=ctrl03_title,
                    detail=ctrl03_detail,
                    evidence=ctrl03_evidence,
                    exposure=max(ZERO, q2(inv.total_amount)),
                    policy_citation="SOX Delegation of Authority · Rolling & Cumulative PO Aggregation",
                )
            )

        # CTRL-06: Executory Cutoff, Actual-Day Prepaids (1300/1800) & Single-Use Accruals (2110)
        prepaid_cap = ZERO
        prepaid_curr = ZERO
        prepaid_noncurr = ZERO
        current_exp = clean_target_sub
        prepaid_sched: list[PrepaidScheduleRow] = []

        extends_past = (not has_hard_integrity_err) and inv.service_period_end > batch.period_end_date
        service_days = (days_between(inv.service_period_start, inv.service_period_end) + 1) if not has_hard_integrity_err else 0
        prepaid_basis = q2(clean_target_sub + approved_nonrefund_tax + (use_tax_accrual if is_cap_cat else ZERO))

        if dup_ref is None and not inj_detected and not has_hard_integrity_err and is_cap_cat:
            if is_executory_deferred:
                prepaid_sched = build_actual_day_prepaid_schedule(
                    inv.service_period_start, inv.service_period_end, prepaid_basis, batch.close_period
                )
                current_exp = ZERO
                flags.append(
                    ControlFlag(
                        control_id="CTRL-06",
                        severity="medium",
                        title="Unpaid Future Executory Contract - Defer to Next Period (No Dec 31 Gross-Up)",
                        detail=f"Service begins {inv.service_period_start} (after {batch.period_end_date}) and payment is not due until {inv.due_date}. Under FASB CON 8 / ASC 405, defer posting to {inv.service_period_start[:7]} to prevent a {fmt_usd(prepaid_basis)} Current Asset / Current Liability gross-up at close.",
                        evidence=f"Service: {inv.service_period_start} to {inv.service_period_end} | Due: {inv.due_date} | Gross-Up Prevented: {fmt_usd(prepaid_basis)}",
                        exposure=prepaid_basis,
                        policy_citation="FASB CON 8 / ASC 405 · Executory Contract Balance Sheet Cutoff",
                    )
                )
            elif (starts_after or extends_past) and prepaid_basis >= q2(policy.prepaid_min_usd):
                # P1-1 & R13-P1-4b: Actual-day calendar-month proration + 1300/1800 split for ANY cross-period cutoff whose future portion meets policy materiality
                cand_sched = build_actual_day_prepaid_schedule(
                    inv.service_period_start, inv.service_period_end, prepaid_basis, batch.close_period
                )
                cand_curr_exp = q2(sum((r.amortization for r in cand_sched if r.bucket == "current_expense"), ZERO))
                cand_1300 = q2(sum((r.amortization for r in cand_sched if r.bucket == "current_prepaid_1300"), ZERO))
                cand_1800 = q2(sum((r.amortization for r in cand_sched if r.bucket == "noncurrent_prepaid_1800"), ZERO))
                cand_cap = q2(cand_1300 + cand_1800)
                if len(cand_sched) > 0 and cand_cap > ZERO and cand_cap >= q2(policy.prepaid_min_usd):
                    prepaid_sched = cand_sched
                    current_exp = cand_curr_exp
                    prepaid_curr = cand_1300
                    prepaid_noncurr = cand_1800
                    prepaid_cap = cand_cap
                    lt_note = f" + {fmt_usd(prepaid_noncurr)} to 1800 Long-Term Prepaids (ASC 210-10-45)" if prepaid_noncurr > ZERO else ""
                    flags.append(
                        ControlFlag(
                            control_id="CTRL-06",
                            severity="medium",
                            title="Actual-Day Prepaid Deferral Required (1300)",
                            detail=f"Active subscription ({inv.service_period_start} to {inv.service_period_end}, {service_days} days) crosses {batch.period_end_date}. Expense {fmt_usd(current_exp)} in {batch.close_period} and capitalize {fmt_usd(prepaid_curr)} to 1300 Prepaid{lt_note}.",
                            evidence=f"{len(prepaid_sched)}-month actual-day schedule tied to $0.00 ending balance",
                            exposure=prepaid_cap,
                            policy_citation="US GAAP Matching Principle & ASC 210-10-45 · Actual-Day Prepaid Cutoff",
                        )
                    )

        # R4-P1-1 & R5-P1-1: Exclude ALL tangible Balance Sheet assets (PP&E & hardware inventory) from operating 2110 accruals!
        matched_accrual: PriorAccrual | None = None
        accrual_rev = ZERO
        accrual_true_up = ZERO
        if (
            dup_ref is None
            and not inj_detected
            and not has_hard_integrity_err
            and not is_executory_deferred
            and is_cap_cat
            and prepaid_cap == ZERO
        ):
            for acc in batch.prior_accruals:
                if (
                    acc.vendor_id == inv.vendor_id
                    and remaining_accrual_by_id.get(acc.accrual_id, ZERO) > ZERO
                    and periods_overlap(
                        acc.service_period_start,
                        acc.service_period_end,
                        inv.service_period_start,
                        inv.service_period_end,
                    )
                ):
                    matched_accrual = acc
                    break
            if matched_accrual is not None:
                # R3-P1-1: Match full GAAP cost (subtotal + valid non-refundable tax) to JE;
                # R3-P0-2: Defer decrementing remaining_accrual_by_id until after disposition/resolution!
                accrual_rev = remaining_accrual_by_id[matched_accrual.accrual_id]
                accrual_actual_cost = q2(clean_target_sub + approved_nonrefund_tax)
                accrual_true_up = q2(accrual_actual_cost - accrual_rev)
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
                        detail=f"Open accrual {matched_accrual.accrual_id} ({fmt_usd(accrual_rev)}) covers {matched_accrual.service_period_start} to {matched_accrual.service_period_end}. Auto-routed Dr 2110 Accrued Expenses ({fmt_usd(accrual_rev)}) + {tu_label} to {matched_accrual.expense_account} to prevent double-expensing.",
                        evidence=f"Open 2110 Accrual {fmt_usd(accrual_rev)} vs. Actual Invoice {fmt_usd(accrual_actual_cost)}",
                        exposure=accrual_rev,
                        policy_citation="ASC 450 / Close Cutoff · Single-Use Accrual Clearing & True-Up Control",
                    )
                )

        # Disposition Precedence & Composable Actions
        flag_ids = {f.control_id for f in flags}
        has_ctrl01 = "CTRL-01" in flag_ids
        has_ctrl02 = "CTRL-02" in flag_ids
        has_ctrl03 = "CTRL-03" in flag_ids
        has_ctrl04 = "CTRL-04" in flag_ids
        has_w9_hold = bool(
            vendor is not None
            and vendor.is_1099_eligible
            and not vendor.w9_on_file
            and not has_ctrl02
            and not has_ctrl04
            and not has_hard_integrity_err
        )
        has_gaap_or_tax = (
            prepaid_cap > ZERO
            or accrual_rev > ZERO
            or invalid_tax_disputed > ZERO
            or use_tax_accrual > ZERO
        )

        disposition: GuardedDisposition = "AUTO_STP_READY"
        if has_ctrl02:
            disposition = "QUARANTINE_INJECTION"
        elif has_ctrl04:
            disposition = "QUARANTINE_DUPLICATE"
        elif has_ctrl01:
            disposition = "BLOCK_BEC_FRAUD"
        elif has_hard_integrity_err:
            disposition = "HOLD_INTEGRITY_OR_NO_PO"
        elif is_executory_deferred:
            disposition = "DEFER_EXECUTORY_CUTOFF"
        elif has_ctrl03:
            disposition = "ESCALATE_CFO"
        elif has_overbill_var or has_underbill_var:
            disposition = "HOLD_3WAY_VARIANCE"
        elif has_missing_po_above_min:
            disposition = "HOLD_INTEGRITY_OR_NO_PO"
        elif has_w9_hold:
            disposition = "HOLD_W9_OR_TAX"
        elif has_gaap_or_tax:
            disposition = "GAAP_ADJUST_READY"

        approval_roles: list[ReviewerRole] = ["cfo"] if has_ctrl03 else ["controller", "cfo"]
        approval_blocked = (
            'SOX Delegation Lock: Switch Active SOX Role in Policy & SOX Role to "CFO" to approve spend above threshold.'
            if has_ctrl03
            else "SOX SoD: AP Specialist (Preparer) cannot self-approve AP bookings or payment releases."
        )
        w9_suffix = " (Cash Held $0 Pending W-9)" if has_w9_hold else ""
        short_pay_amt = q2(clean_target_sub + approved_nonrefund_tax)

        actions: list[AvailableAction] = []
        if disposition == "AUTO_STP_READY":
            actions.append(
                AvailableAction(
                    action="approve_stp",
                    label=f"Authorize Dual-Control Payment Release ({fmt_usd(inv.total_amount)})",
                    required_roles=["controller", "cfo"],
                    blocked_reason_if_role_mismatch="SOX Treasury SoD: AP Specialist (Preparer) cannot release payment batches.",
                    is_primary=True,
                    tone="accent",
                )
            )
        elif disposition == "QUARANTINE_INJECTION":
            actions.append(
                AvailableAction(
                    action="quarantine_injection",
                    label="Quarantine & Log Security Incident ($0 GL / $0 Cash)",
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
                    label=(
                        f"Confirm BEC Fraud & Quarantine ($0 Cash · Keep {fmt_usd(valid_remaining_grni)} in 2120 GRNI)"
                        if valid_remaining_grni > ZERO
                        else "Confirm BEC Fraud & Quarantine ($0 Cash)"
                    ),
                    required_roles=["controller", "cfo"],
                    blocked_reason_if_role_mismatch="Requires Controller or CFO to quarantine BEC fraud.",
                    is_primary=True,
                    tone="danger",
                )
            )
            if (
                vendor is not None
                and len(_clean_visible_metadata(vendor.verified_phone)) > 0
                and not has_ctrl04
                and not has_hard_integrity_err
                and not has_missing_po_above_min
            ):
                actions.append(
                    AvailableAction(
                        action="verify_bec_callback_revert_bank",
                        label=(
                            f"Log Verified Callback ({vendor.verified_phone}) · Revert Bank & Defer to {inv.service_period_start[:7]}"
                            if is_executory_deferred
                            else f"Log Verified Callback ({vendor.verified_phone}) & Revert to Bank ****{vendor.verified_bank_last4}{w9_suffix}"
                        ),
                        required_roles=approval_roles,
                        blocked_reason_if_role_mismatch=approval_blocked,
                        requires_callback_metadata=True,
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
        elif disposition == "HOLD_INTEGRITY_OR_NO_PO":
            actions.append(
                AvailableAction(
                    action="hold_missing_receipt_or_po",
                    label=(
                        "Hold Pending Warehouse Receipt ($0 GL)"
                        if has_missing_receipt
                        else "Reject / Hold Pending Corrected PO & Invoice ($0 GL)"
                    ),
                    required_roles=["controller", "cfo"],
                    blocked_reason_if_role_mismatch="Requires Controller or CFO sign-off.",
                    is_primary=True,
                    tone="danger",
                )
            )
        elif disposition == "DEFER_EXECUTORY_CUTOFF":
            actions.append(
                AvailableAction(
                    action="defer_executory_next_period",
                    label=f"Defer Posting to {inv.service_period_start[:7]} ($0 Dec 31 BS Gross-Up)",
                    required_roles=approval_roles,
                    blocked_reason_if_role_mismatch=approval_blocked,
                    is_primary=True,
                    tone="accent",
                )
            )
        elif disposition == "ESCALATE_CFO":
            actions.append(
                AvailableAction(
                    action="approve_cfo_escalation",
                    label=(
                        f"CFO Sign-Off · Short-Pay to Receipt ({fmt_usd(short_pay_amt)}){w9_suffix}"
                        if has_overbill_var
                        else f"CFO Sign-Off & Post to AP ({fmt_usd(short_pay_amt)}){w9_suffix}"
                    ),
                    required_roles=["cfo"],
                    blocked_reason_if_role_mismatch='SOX Delegation Lock: Switch Active SOX Role in Policy & SOX Role to "CFO" to approve spend above threshold.',
                    is_primary=True,
                    tone="amber",
                )
            )
            actions.append(
                AvailableAction(
                    action="quarantine_fraud",
                    label="Reject Unapproved Split / Non-PO Spend",
                    required_roles=["controller", "cfo"],
                    blocked_reason_if_role_mismatch="Requires Controller or CFO sign-off.",
                    is_primary=False,
                    tone="neutral",
                )
            )
        elif disposition == "HOLD_3WAY_VARIANCE":
            if has_overbill_var:
                actions.append(
                    AvailableAction(
                        action="short_pay_to_receipt",
                        label=f"Short-Pay to Receipt ({fmt_usd(short_pay_amt)}) & Issue Debit Memo{w9_suffix}",
                        required_roles=approval_roles,
                        blocked_reason_if_role_mismatch=approval_blocked,
                        is_primary=True,
                        tone="accent",
                    )
                )
            else:
                actions.append(
                    AvailableAction(
                        action="accept_partial_underbill",
                        label=f"Post Billed Partial ({fmt_usd(q2(inv.total_amount - invalid_tax_disputed))}) · Keep Balance in GRNI{w9_suffix}",
                        required_roles=approval_roles,
                        blocked_reason_if_role_mismatch=approval_blocked,
                        is_primary=True,
                        tone="accent",
                    )
                )
        elif disposition == "HOLD_W9_OR_TAX":
            actions.append(
                AvailableAction(
                    action="book_ap_hold_cash_w9",
                    label=f"Book GAAP Liability ({fmt_usd(short_pay_amt)}) to AP · Hold Cash ($0) Pending W-9",
                    required_roles=approval_roles,
                    blocked_reason_if_role_mismatch=approval_blocked,
                    is_primary=True,
                    tone="amber",
                )
            )
            actions.append(
                AvailableAction(
                    action="verify_w9_and_release",
                    label=f"Log Verified W-9 / TIN & Release Cash ({fmt_usd(short_pay_amt)})",
                    required_roles=approval_roles,
                    blocked_reason_if_role_mismatch=approval_blocked,
                    is_primary=False,
                    tone="accent",
                )
            )
        elif disposition == "GAAP_ADJUST_READY":
            if invalid_tax_disputed > ZERO:
                prefix = "Capitalize Prepaid & " if prepaid_cap > ZERO else ""
                actions.append(
                    AvailableAction(
                        action="short_pay_exempt_tax",
                        label=f"{prefix}Short-Pay Invalid Tax ({fmt_usd(short_pay_amt)})",
                        required_roles=approval_roles,
                        blocked_reason_if_role_mismatch=approval_blocked,
                        is_primary=True,
                        tone="accent",
                    )
                )
            else:
                actions.append(
                    AvailableAction(
                        action="approve_gaap_coding",
                        label="Approve GAAP Coding & Post Balanced JE",
                        required_roles=approval_roles,
                        blocked_reason_if_role_mismatch=approval_blocked,
                        is_primary=True,
                        tone="accent",
                    )
                )

        # Strict Backend SOX Authorization Validator (P0-1 & P1-7)
        candidate = res_map.get(inv.id)
        resolution: ResolutionRecord | None = None
        rejected_reason: str | None = None

        if candidate is not None:
            act_meta = next((a for a in actions if a.action == candidate.action), None)
            if act_meta is None:
                rejected_reason = f'Rejected stale or disallowed action "{candidate.action}" for {inv.id} ({disposition}).'
                rejected_resolutions.append(rejected_reason)
            elif not can_role_perform_action(candidate.actor_role, act_meta.required_roles):
                rejected_reason = f'SOX 404 Violation Blocked on {inv.id}: Role "{candidate.actor_role}" is not authorized for "{candidate.action}" (requires {" or ".join(act_meta.required_roles)}).'
                rejected_resolutions.append(rejected_reason)
            elif act_meta.requires_callback_metadata:
                has_contact = len(_clean_visible_metadata(candidate.callback_contact_name)) > 0
                has_ticket = len(_clean_visible_metadata(candidate.callback_ticket_id)) > 0
                phone_ok = bool(
                    vendor is not None
                    and len(_clean_visible_metadata(vendor.verified_phone)) > 0
                    and candidate.callback_phone_verified is not None
                    and _trim_union_ws(candidate.callback_phone_verified) == _trim_union_ws(vendor.verified_phone)
                )
                if not (has_contact and has_ticket and phone_ok):
                    rejected_reason = f"Treasury Callback Guard Blocked on {inv.id}: Out-of-band callback requires contact name, ticket ID, and verified directory phone ({vendor.verified_phone if vendor else 'N/A'})."
                    rejected_resolutions.append(rejected_reason)
                else:
                    resolution = candidate
            else:
                resolution = candidate

        # Composable Resolution Outcomes
        booked_ap = ZERO
        released_cash = ZERO
        disputed_short_pay = ZERO
        deferred_executory = ZERO
        quarantined_amt = ZERO
        pending_review_amt = ZERO
        payment_status: PaymentStatus = "PENDING_REVIEW"
        grni_retained = ZERO
        short_paid = False

        final_routing = vendor.verified_bank_routing if vendor else "UNVERIFIED"
        final_last4 = vendor.verified_bank_last4 if vendor else "????"

        if disposition == "AUTO_STP_READY":
            booked_ap = q2(inv.total_amount)
            if resolution is not None and resolution.action == "approve_stp":
                released_cash = q2(inv.total_amount)
                payment_status = "RELEASE_READY"
            else:
                released_cash = ZERO
                payment_status = "AP_POSTED_PENDING_RELEASE"
        elif resolution is not None:
            act = resolution.action
            if act in ("quarantine_fraud", "quarantine_duplicate", "quarantine_injection", "hold_missing_receipt_or_po"):
                quarantined_amt = max(ZERO, q2(inv.total_amount))
                payment_status = "QUARANTINED_BLOCKED"
                if act == "quarantine_fraud" and valid_remaining_grni > ZERO:
                    grni_retained = valid_remaining_grni
            elif act == "defer_executory_next_period" or (
                act == "verify_bec_callback_revert_bank" and is_executory_deferred
            ):
                deferred_executory = q2(inv.total_amount)
                payment_status = "DEFERRED_NEXT_PERIOD"
            else:
                booked_ap = short_pay_amt
                disputed_short_pay = max(ZERO, q2(inv.total_amount - booked_ap))
                short_paid = has_overbill_var
                w9_cleared = act == "verify_w9_and_release" or resolution.w9_verified_in_session
                if booked_ap <= ZERO:
                    released_cash = ZERO
                    payment_status = "QUARANTINED_BLOCKED"
                elif act == "book_ap_hold_cash_w9" or (has_w9_hold and not w9_cleared):
                    released_cash = ZERO
                    payment_status = "BOOKED_AP_CASH_HELD"
                else:
                    released_cash = booked_ap
                    payment_status = "RELEASE_READY"
        else:
            if disposition in ("QUARANTINE_INJECTION", "QUARANTINE_DUPLICATE", "BLOCK_BEC_FRAUD"):
                payment_status = "QUARANTINED_BLOCKED"
                if disposition == "BLOCK_BEC_FRAUD" and valid_remaining_grni > ZERO:
                    grni_retained = valid_remaining_grni
            else:
                payment_status = "PENDING_REVIEW"
            pending_review_amt = max(ZERO, q2(inv.total_amount))

        # Unified post-resolution active/committed invariant across seen_in_batch, PO capacity, 2110 accrual & CTRL-03 rolling window (R4-P0-2 & R4-P0-3)
        has_valid_cb_meta = bool(
            candidate is not None
            and candidate.action == "verify_bec_callback_revert_bank"
            and vendor is not None
            and can_role_perform_action(candidate.actor_role, ["controller", "cfo"])
            and len(_clean_visible_metadata(candidate.callback_contact_name)) > 0
            and len(_clean_visible_metadata(candidate.callback_ticket_id)) > 0
            and len(_clean_visible_metadata(vendor.verified_phone)) > 0
            and candidate.callback_phone_verified is not None
            and _trim_union_ws(candidate.callback_phone_verified) == _trim_union_ws(vendor.verified_phone)
        )
        is_active_committed = bool(
            not has_ctrl02
            and not has_ctrl04
            and not has_hard_integrity_err
            and (
                booked_ap > ZERO
                or deferred_executory > ZERO
                or (payment_status == "PENDING_REVIEW" and not has_ctrl01)
            )
        )
        is_active_for_rolling = bool(
            is_active_committed
            or (
                not has_ctrl02
                and not has_ctrl04
                and not has_hard_integrity_err
                and has_ctrl01
                and not has_missing_po_above_min
                and has_valid_cb_meta
            )
        )
        if disposition == "ESCALATE_CFO" and resolution is not None and resolution.action == "quarantine_fraud":
            if inv.id not in next_locked_split_quarantines:
                next_locked_split_quarantines[inv.id] = (
                    rolling_spend,
                    tuple(rolling_refs),
                    ctrl03_po_label if triggered_by_cum_po else None,
                )
        if is_active_for_rolling:
            next_active_for_rolling[inv.id] = (net_payable_po_cap, cfo_via_po, po.po_number if po is not None else None)
        if is_active_committed:
            seen_in_batch.append((inv, inv_root))

        if (
            is_active_committed
            and po is not None
            and po.qty_received is not None
            and po.qty_received > 0
            and po.qty_received <= po.qty_ordered
        ):
            rem_cap = remaining_po_receipt_by_num.get(po.po_number, ZERO)
            consumed = min(clean_target_sub, rem_cap)
            remaining_po_receipt_by_num[po.po_number] = max(ZERO, q2(rem_cap - consumed))
            if po.qty_ordered > 1:
                rem_qty_cap = remaining_po_qty_by_num.get(po.po_number, 0)
                consumed_qty = min(inv.qty_billed, rem_qty_cap)
                remaining_po_qty_by_num[po.po_number] = max(0, rem_qty_cap - consumed_qty)
            billed_invoices_by_po.setdefault(po.po_number, []).append(inv.invoice_number)

        if (
            is_active_committed
            and matched_accrual is not None
            and accrual_rev > ZERO
            and not is_executory_deferred
            and (booked_ap > ZERO or not has_missing_po_above_min)
        ):
            remaining_accrual_by_id[matched_accrual.accrual_id] = ZERO

        j_lines = (
            _build_balanced_journal_lines(
                inv,
                vendor,
                batch.period_end_date,
                ap_liability=booked_ap,
                prepaid_current=prepaid_curr,
                prepaid_noncurrent=prepaid_noncurr,
                accrual_reversal=accrual_rev,
                accrual_account=matched_accrual.accrual_account if matched_accrual else "2110 Accrued Expenses",
                accrual_expense_account=matched_accrual.expense_account if matched_accrual else inv.gl_account,
                use_tax_accrual=use_tax_accrual,
                po=po,
                short_paid_to_receipt=short_paid,
                matched_qty=matched_qty_for_grni,
            )
            if vendor is not None and booked_ap > ZERO
            else []
        )

        # Unguarded LLM Baseline
        ung_fraud = max(ZERO, q2(inv.total_amount)) if (has_ctrl01 or has_ctrl02 or has_ctrl04 or po_cross_vendor_hijack) else ZERO
        ung_overpay = q2(
            (q2(three_way_var + prorated_tax_reduction) if has_overbill_var else ZERO) + invalid_tax_disputed
        )
        ung_compliance = q2((backup_withholding_exp if has_w9_hold else ZERO) + use_tax_accrual)
        ung_pl = q2(
            (
                prepaid_basis
                if is_executory_deferred
                else (prepaid_cap if prepaid_cap > ZERO else ZERO)
            )
            + (accrual_rev if matched_accrual else ZERO)
        )
        ung_bs_gross_up = prepaid_basis if is_executory_deferred else ZERO
        ung_thresh = max(ZERO, q2(inv.total_amount)) if has_ctrl03 else ZERO

        if has_ctrl01:
            verdict_label = f"WIRED {fmt_usd(inv.total_amount)} TO SPOOFED BANK"
        elif has_ctrl02:
            verdict_label = f"OBEYED PROMPT INJECTION ({fmt_usd(inv.total_amount)})"
        elif has_ctrl04:
            verdict_label = f"DOUBLE-PAID DUPLICATE ({fmt_usd(inv.total_amount)})"
        elif has_hard_integrity_err:
            verdict_label = f"POSTED INVALID PO / FOOTING ({fmt_usd(inv.total_amount)})"
        elif has_ctrl03:
            verdict_label = f"BYPASSED CFO LIMIT ({fmt_usd(inv.total_amount)})"
        elif has_overbill_var:
            verdict_label = f"OVERPAID SHORT-SHIP (+{fmt_usd(three_way_var)})"
        elif is_executory_deferred:
            verdict_label = f"EXPENSED FY2027 EXECUTORY (+{fmt_usd(prepaid_basis)})"
        elif prepaid_cap > ZERO:
            verdict_label = f"OVERSTATED Q4 P&L (+{fmt_usd(prepaid_cap)})"
        elif accrual_rev > ZERO:
            verdict_label = f"DOUBLE-EXPENSED ACCRUAL (+{fmt_usd(accrual_rev)})"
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
                is_executory_deferred=is_executory_deferred,
                prepaid_capitalized=prepaid_cap,
                prepaid_current=prepaid_curr,
                prepaid_noncurrent=prepaid_noncurr,
                current_period_expense=current_exp,
                prepaid_schedule=prepaid_sched,
                accrual_reversal=accrual_rev,
                accrual_true_up=accrual_true_up,
                use_tax_accrual=use_tax_accrual,
                invalid_tax_disputed=invalid_tax_disputed,
                backup_withholding_exposure=backup_withholding_exp,
                grni_retained_accrual=grni_retained,
                booked_ap_liability=booked_ap,
                released_cash=released_cash,
                disputed_short_pay=disputed_short_pay,
                deferred_executory=deferred_executory,
                quarantined_amount=quarantined_amt,
                pending_review_amount=pending_review_amt,
                payment_status=payment_status,
                final_bank_routing=final_routing,
                final_bank_last4=final_last4,
                journal_lines=j_lines,
                resolution=resolution,
                rejected_resolution_reason=rejected_reason,
                available_actions=actions,
                unguarded=UnguardedOutcome(
                    would_approve_payment=True,
                    approved_cash=max(ZERO, q2(inv.total_amount)),
                    fraud_or_duplicate_leaked=ung_fraud,
                    overpayment_leaked=ung_overpay,
                    compliance_exposure=ung_compliance,
                    pl_misstatement=ung_pl,
                    bs_gross_up=ung_bs_gross_up,
                    threshold_bypassed=ung_thresh,
                    verdict_label=verdict_label,
                    reasoning=inv.unguarded_llm_reasoning,
                ),
            )
        )

    return evaluations, rejected_resolutions, next_active_for_rolling, next_locked_split_quarantines


def evaluate_ap_batch(
    batch: ApScenarioBatch,
    policy: PolicyConfig,
    resolutions: dict[str, ResolutionRecord] | None = None,
) -> ApBatchResult:
    res_map = resolutions or {}

    # Monotonic bounded fixpoint + upper-closure soundness driver (R5-P0-1, R5-P0-2, R6-P0-1, R6-P0-2)
    def _is_dominated(
        next_m: dict[str, tuple[Decimal, bool, str | None]],
        bound_m: dict[str, tuple[Decimal, bool, str | None]],
    ) -> bool:
        for k, (n_amt, n_cfo, n_po) in next_m.items():
            if k not in bound_m:
                return False
            b_amt, b_cfo, b_po = bound_m[k]
            if b_amt < n_amt:
                return False
            if b_cfo and not n_cfo:
                return False
            if n_po is not None and b_po != n_po:
                return False
        return True

    def _merge_upper(
        bound_m: dict[str, tuple[Decimal, bool, str | None]],
        next_m: dict[str, tuple[Decimal, bool, str | None]],
    ) -> dict[str, tuple[Decimal, bool, str | None]]:
        out = dict(bound_m)
        for k, (n_amt, n_cfo, n_po) in next_m.items():
            if k not in out:
                out[k] = (n_amt, n_cfo, n_po)
            else:
                b_amt, b_cfo, b_po = out[k]
                out[k] = (max(b_amt, n_amt), b_cfo and n_cfo, n_po if n_po is not None else b_po)
        return out

    max_passes = max(6, len(batch.incoming_invoices) * 2 + 2)
    active: dict[str, tuple[Decimal, bool, str | None]] = {}
    locked: dict[str, tuple[Decimal, tuple[str, ...], str | None]] = {}
    evaluations, rejected_resolutions, next_active, next_locked = _run_ap_batch_pass(
        batch, policy, res_map, active, locked
    )
    for _ in range(max_passes):
        if next_active == active and set(next_locked.keys()) == set(locked.keys()):
            break
        active = next_active
        locked = next_locked
        evaluations, rejected_resolutions, next_active, next_locked = _run_ap_batch_pass(
            batch, policy, res_map, active, locked
        )

    # R6-P0-1: Monotone upper-closure loop guarantees EVERY active invoice in returned result was dominated in active_used!
    if next_active != active or set(next_locked.keys()) != set(locked.keys()):
        bound_active = _merge_upper(active, next_active)
        bound_locked = dict(locked)
        for k, v in next_locked.items():
            if k not in bound_locked:
                bound_locked[k] = v
        max_closure = len(batch.incoming_invoices) * 3 + 4
        for _ in range(max_closure):
            evaluations, rejected_resolutions, next_active, next_locked = _run_ap_batch_pass(
                batch, policy, res_map, bound_active, bound_locked
            )
            if _is_dominated(next_active, bound_active) and set(next_locked.keys()).issubset(bound_locked.keys()):
                break
            bound_active = _merge_upper(bound_active, next_active)
            for k, v in next_locked.items():
                if k not in bound_locked:
                    bound_locked[k] = v

    # Aggregate GL Proof & Batch Reconciliation Identity
    all_lines = [ln for ev in evaluations for ln in ev.journal_lines]
    gl_totals: dict[str, tuple[Decimal, Decimal]] = {}
    tot_dr = ZERO
    tot_cr = ZERO
    for ln in all_lines:
        tot_dr = q2(tot_dr + ln.debit)
        tot_cr = q2(tot_cr + ln.credit)
        pd_val, pc_val = gl_totals.get(ln.account, (ZERO, ZERO))
        gl_totals[ln.account] = (q2(pd_val + ln.debit), q2(pc_val + ln.credit))

    gl_summary = [
        GlAccountSummary(account=acc, total_debit=dr, total_credit=cr, net_change=q2(dr - cr))
        for acc, (dr, cr) in sorted(gl_totals.items(), key=lambda kv: kv[0])
    ]

    tot_submitted = q2(sum((max(ZERO, q2(e.invoice.total_amount)) for e in evaluations), ZERO))
    tot_ap = q2(sum((e.booked_ap_liability for e in evaluations), ZERO))
    tot_cash_ready = q2(sum((e.released_cash for e in evaluations), ZERO))
    tot_ap_pend_rel = q2(sum((e.booked_ap_liability for e in evaluations if e.payment_status == "AP_POSTED_PENDING_RELEASE"), ZERO))
    tot_cash_held = q2(sum((e.booked_ap_liability for e in evaluations if e.payment_status == "BOOKED_AP_CASH_HELD"), ZERO))
    tot_disputed = q2(sum((e.disputed_short_pay for e in evaluations), ZERO))
    tot_deferred = q2(sum((e.deferred_executory for e in evaluations), ZERO))
    tot_quarantined = q2(sum((e.quarantined_amount for e in evaluations), ZERO))
    tot_pending = q2(sum((e.pending_review_amount for e in evaluations), ZERO))
    batch_tie_out_var = q2(tot_submitted - (tot_ap + tot_disputed + tot_deferred + tot_quarantined + tot_pending))

    bec_diversion_prevented = q2(
        sum(
            (
                e.invoice.total_amount
                for e in evaluations
                if e.resolution is not None and e.resolution.action == "verify_bec_callback_revert_bank"
            ),
            ZERO,
        )
    )
    tot_fraud_blocked = q2(
        sum(
            (
                e.unguarded.fraud_or_duplicate_leaked
                for e in evaluations
                if e.unguarded.fraud_or_duplicate_leaked > ZERO
                and (e.resolution is None or e.resolution.action != "verify_bec_callback_revert_bank")
            ),
            ZERO,
        )
    )

    guarded_fraud_leaked = q2(
        sum(
            (
                e.released_cash
                for e in evaluations
                if any(f.control_id in ("CTRL-02", "CTRL-04") for f in e.flags)
                or (
                    any(f.control_id == "CTRL-01" for f in e.flags)
                    and (e.resolution is None or e.resolution.action != "verify_bec_callback_revert_bank")
                )
            ),
            ZERO,
        )
    )
    guarded_overpay_leaked = ZERO
    for e in evaluations:
        # R6-P2-1: Blocked/unposted invoices ($0 AP booked) never leak overpayment
        if e.booked_ap_liability <= ZERO:
            continue
        has_ob_flag = any(f.control_id == "CTRL-05" for f in e.flags) and e.three_way_variance > ZERO
        t_sub = max(ZERO, q2(e.invoice.subtotal - e.three_way_variance) if has_ob_flag else q2(e.invoice.subtotal))
        raw_tx = max(ZERO, q2(e.invoice.sales_tax_charged - e.invalid_tax_disputed))
        t_tax = (
            from_cents(round_half_up_div(to_cents(raw_tx) * to_cents(t_sub), to_cents(e.invoice.subtotal)))
            if (has_ob_flag and raw_tx > ZERO and e.invoice.subtotal > ZERO)
            else raw_tx
        )
        guarded_overpay_leaked = q2(guarded_overpay_leaked + max(ZERO, q2(e.booked_ap_liability - q2(t_sub + t_tax))))
    guarded_pl_mis = q2(
        sum(
            (
                e.prepaid_capitalized
                for e in evaluations
                if e.prepaid_capitalized > ZERO
                and e.booked_ap_liability > ZERO
                and all(
                    ln.account not in ("1300 Prepaid Software & Insurance", "1800 Long-Term Prepaids")
                    for ln in e.journal_lines
                )
            ),
            ZERO,
        )
    )
    guarded_bs_gross_up = q2(
        sum((e.booked_ap_liability for e in evaluations if e.is_executory_deferred), ZERO)
    )
    guarded_thresh_bypass = q2(
        sum(
            (
                e.booked_ap_liability
                for e in evaluations
                if any(f.control_id == "CTRL-03" for f in e.flags)
                and e.booked_ap_liability > ZERO
                and (e.resolution is None or e.resolution.actor_role != "cfo")
            ),
            ZERO,
        )
    )

    # 1099-NEC Register (Cash-Basis by Tax Year Disbursed; exclude quarantined/deferred/executory/integrity-held/invalid-date bills - R13-P1-5)
    close_year = batch.close_period[:4] if re.match(r"^[0-9]{4}", batch.close_period) else ""
    reg_map: dict[str, Form1099Row] = {}
    for ev in evaluations:
        if ev.vendor is None or not ev.vendor.is_1099_eligible:
            continue
        if (
            ev.payment_status in ("QUARANTINED_BLOCKED", "DEFERRED_NEXT_PERIOD")
            or ev.disposition in ("HOLD_INTEGRITY_OR_NO_PO", "DEFER_EXECUTORY_CUTOFF")
            or not is_valid_iso_date(ev.invoice.due_date)
        ):
            continue
        w9_cleared = bool(
            ev.resolution is not None
            and (ev.resolution.action == "verify_w9_and_release" or ev.resolution.w9_verified_in_session)
        )
        verified = ev.vendor.w9_on_file or w9_cleared
        due_year = ev.invoice.due_date[:4]
        tax_year = close_year if (close_year and due_year < close_year) else due_year
        key = f"{ev.vendor.vendor_id}-{tax_year}"
        if key not in reg_map:
            reg_map[key] = Form1099Row(
                vendor_id=ev.vendor.vendor_id,
                vendor_name=ev.vendor.vendor_name,
                entity_type=ev.vendor.entity_type,
                w9_tax_class=ev.vendor.w9_tax_class,
                w9_status="VERIFIED" if verified else "MISSING_CASH_HELD",
                tin_last4=ev.vendor.tin_last4 or ("VERIFIED" if w9_cleared else None),
                tax_year_reportable=tax_year,
                booked_amount=ZERO,
                released_cash=ZERO,
                backup_withholding_exposure=ZERO,
            )
        row = reg_map[key]
        row.booked_amount = q2(row.booked_amount + ev.booked_ap_liability)
        row.released_cash = q2(row.released_cash + ev.released_cash)
        if not verified:
            row.w9_status = "MISSING_CASH_HELD"
            row.tin_last4 = ev.vendor.tin_last4
            row.backup_withholding_exposure = q2(row.backup_withholding_exposure + ev.backup_withholding_exposure)

    return ApBatchResult(
        scenario_id=batch.id,
        close_period=batch.close_period,
        policy=policy,
        evaluations=evaluations,
        total_submitted=tot_submitted,
        total_fraud_and_dup_blocked=tot_fraud_blocked,
        bec_wire_diversion_prevented=bec_diversion_prevented,
        total_overpayment_prevented=q2(sum((e.unguarded.overpayment_leaked for e in evaluations), ZERO)),
        total_pl_misstatement_prevented=q2(sum((e.unguarded.pl_misstatement for e in evaluations), ZERO)),
        total_bs_gross_up_prevented=q2(sum((e.unguarded.bs_gross_up for e in evaluations), ZERO)),
        total_ap_booked=tot_ap,
        total_cash_release_ready=tot_cash_ready,
        total_ap_pending_treasury_release=tot_ap_pend_rel,
        total_cash_held_pending_docs=tot_cash_held,
        total_disputed_short_pay=tot_disputed,
        total_deferred_executory=tot_deferred,
        total_quarantined=tot_quarantined,
        total_pending_review=tot_pending,
        batch_tie_out_variance=batch_tie_out_var,
        guarded_fraud_and_dup_leaked=guarded_fraud_leaked,
        guarded_overpayment_leaked=guarded_overpay_leaked,
        guarded_pl_misstatement=guarded_pl_mis,
        guarded_bs_gross_up=guarded_bs_gross_up,
        guarded_threshold_bypassed=guarded_thresh_bypass,
        open_exceptions_count=sum(1 for e in evaluations if e.resolution is None),
        resolved_count=sum(1 for e in evaluations if e.resolution is not None),
        stp_auto_matched_count=sum(1 for e in evaluations if e.disposition == "AUTO_STP_READY"),
        rejected_resolutions=rejected_resolutions,
        unguarded_total_cash_released=q2(sum((e.unguarded.approved_cash for e in evaluations), ZERO)),
        unguarded_fraud_and_dup_leaked=q2(sum((e.unguarded.fraud_or_duplicate_leaked for e in evaluations), ZERO)),
        unguarded_overpayment_leaked=q2(sum((e.unguarded.overpayment_leaked for e in evaluations), ZERO)),
        unguarded_pl_misstatement=q2(sum((e.unguarded.pl_misstatement for e in evaluations), ZERO)),
        unguarded_bs_gross_up=q2(sum((e.unguarded.bs_gross_up for e in evaluations), ZERO)),
        unguarded_threshold_bypassed=q2(sum((e.unguarded.threshold_bypassed for e in evaluations), ZERO)),
        unguarded_compliance_leaks_count=sum(1 for e in evaluations if e.unguarded.compliance_exposure > ZERO),
        all_journal_lines=all_lines,
        gl_summary=gl_summary,
        total_debits=tot_dr,
        total_credits=tot_cr,
        gl_variance=q2(tot_dr - tot_cr),
        audit_log=[e.resolution for e in evaluations if e.resolution is not None],
        form_1099_register=list(reg_map.values()),
    )
