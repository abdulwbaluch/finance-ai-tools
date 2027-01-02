from __future__ import annotations

from calendar import monthrange
from datetime import date, timedelta
from decimal import Decimal, ROUND_HALF_UP

from .models import (
    AllocatedObligation,
    Asc606Result,
    ContractExtraction,
    ControllerOverrides,
    GaapFlag,
    JournalEntryLine,
    MonthlyWaterfallRow,
    PerformanceObligation,
    TieOutCheck,
)

PENNY = Decimal("0.01")
ZERO = Decimal("0.00")


def q2(value: Decimal) -> Decimal:
    return value.quantize(PENNY, rounding=ROUND_HALF_UP)


def month_key(d: date) -> str:
    return f"{d.year:04d}-{d.month:02d}"


def iter_months(start: date, end: date) -> list[tuple[int, int]]:
    months: list[tuple[int, int]] = []
    y, m = start.year, start.month
    while (y, m) <= (end.year, end.month):
        months.append((y, m))
        if m == 12:
            y += 1
            m = 1
        else:
            m += 1
    return months


def active_days_in_month(year: int, month: int, start: date, end: date) -> int:
    m_start = date(year, month, 1)
    m_end = date(year, month, monthrange(year, month)[1])
    overlap_start = max(start, m_start)
    overlap_end = min(end, m_end)
    if overlap_end < overlap_start:
        return 0
    return (overlap_end - overlap_start).days + 1


def prorate_amount(
    total_amount: Decimal,
    start: date,
    end: date,
    method: str,
) -> dict[str, Decimal]:
    """Deterministic monthly revenue proration with exact penny tie-out in the final period."""
    total_amount = q2(total_amount)
    if total_amount == ZERO:
        return {}

    months = iter_months(start, end)
    if not months:
        return {}

    schedule: dict[str, Decimal] = {}
    if method == "equal_monthly":
        count = len(months)
        running = ZERO
        for idx, (y, m) in enumerate(months):
            key = f"{y:04d}-{m:02d}"
            if idx == count - 1:
                amt = q2(total_amount - running)
            else:
                amt = q2(total_amount / Decimal(count))
                running += amt
            schedule[key] = amt
        return schedule

    # Exact daily proration: active_days / total_days
    total_days = (end - start).days + 1
    if total_days <= 0:
        return {month_key(start): total_amount}

    running = ZERO
    for idx, (y, m) in enumerate(months):
        key = f"{y:04d}-{m:02d}"
        if idx == len(months) - 1:
            amt = q2(total_amount - running)
        else:
            days = active_days_in_month(y, m, start, end)
            amt = q2(total_amount * Decimal(days) / Decimal(total_days))
            running += amt
        schedule[key] = amt
    return schedule


def _revenue_account_for(pob: AllocatedObligation) -> tuple[str, str]:
    if pob.pob_type == "partner_hardware" and not pob.is_principal:
        return ("4300", "Net Agent Commission Revenue")
    if pob.pob_type in ("hardware", "partner_hardware"):
        return ("4200", "Hardware Revenue")
    if pob.pob_type == "services":
        return ("4100", "Professional Services Revenue")
    return ("4000", "SaaS Subscription Revenue")


def _effective_is_principal(
    pob: PerformanceObligation,
    overrides: ControllerOverrides,
    audit_trail: list[str],
) -> bool:
    pa = pob.principal_agent
    if not pa.applicable:
        return True

    # Control governs under ASC 606-10-55-37; 55-39 indicators are qualitative evidence, never a mechanical vote.
    base_principal = pa.is_principal

    ind_ov = overrides.principal_indicator_overrides.get(pob.id)
    if ind_ov:
        p1 = ind_ov.get("primary_fulfillment_responsibility", pa.primary_fulfillment_responsibility)
        p2 = ind_ov.get("inventory_risk", pa.inventory_risk)
        p3 = ind_ov.get("pricing_discretion", pa.pricing_discretion)
        if (
            p1 != pa.primary_fulfillment_responsibility
            or p2 != pa.inventory_risk
            or p3 != pa.pricing_discretion
        ):
            audit_trail.append(
                f"Controller documented ASC 606-10-55-39 qualitative indicators for '{pob.name}' "
                f"(Fulfillment: {'In-house' if p1 else 'Third-party'}, "
                f"Inventory Risk: {'Yes' if p2 else 'No'}, "
                f"Pricing Discretion: {'Yes' if p3 else 'No'}). "
                "Evaluated holistically under ASC 606-10-55-37 rather than by majority vote."
            )

    if pob.id in overrides.principal_override:
        forced = overrides.principal_override[pob.id]
        if forced != base_principal:
            audit_trail.append(
                f"Controller set '{pob.name}' control conclusion under ASC 606-10-55-37 to "
                f"{'Principal (Gross + COGS)' if forced else 'Agent (Net Commission)'}."
            )
        else:
            audit_trail.append(
                f"Controller confirmed '{pob.name}' control conclusion under ASC 606-10-55-37: "
                f"{'Principal (Gross + COGS)' if forced else 'Agent (Net Commission)'}."
            )
        return forced
    return base_principal


def _collect_flags(
    contract: ContractExtraction,
    allocated: list[AllocatedObligation],
    overrides: ControllerOverrides,
    amendment_treatment: str | None,
    tfc_enforced: bool = False,
) -> list[GaapFlag]:
    flags: list[GaapFlag] = []

    # 1. Termination for convenience (ASC 606-10-25-3 / 25-4)
    if contract.termination_for_convenience:
        severity = "high" if contract.termination_refund_pro_rata else "medium"
        notice = f"{contract.termination_notice_days}-day notice" if contract.termination_notice_days else "convenience"
        flags.append(
            GaapFlag(
                code="TERM_FOR_CONVENIENCE",
                severity=severity,
                asc_reference="ASC 606-10-25-3 / 25-4",
                title=(
                    "Termination for Convenience Enforced (ASC 606-10-25-3)"
                    if tfc_enforced
                    else "Termination for Convenience Detected (GAAP Hold)"
                ),
                detail=(
                    f"Contract permits {notice} termination with pro-rata refund and no substantive penalty. "
                    "Cross-year straight-lining and 1260 Contract Asset are blocked ($0.00 Contract Asset); "
                    "unearned prepaid fees beyond the notice window represent refundable customer deposits (ASC 606-10-45-2 / 25-7 / 25-8)."
                    if tfc_enforced
                    else (
                        f"Contract permits {notice} termination"
                        + (" with pro-rata refund of prepaid fees. " if contract.termination_refund_pro_rata else ". ")
                        + "GAAP Hold: pro-forma full-term schedule assumes Legal excises TFC or adds a substantive termination penalty prior to posting."
                    )
                ),
                source_quote=contract.termination_quote,
                requires_controller_signoff=True,
            )
        )

    # 2. Material right / renewal discount (ASC 606-10-55-42)
    if contract.renewal_discount_pct is not None and contract.renewal_discount_pct >= Decimal("20"):
        flags.append(
            GaapFlag(
                code="MATERIAL_RIGHT_RENEWAL",
                severity="high",
                asc_reference="ASC 606-10-55-42",
                title=f"Potential Material Right ({contract.renewal_discount_pct}% Renewal Discount)",
                detail=(
                    "Discounted renewal option may represent a distinct material right requiring partial deferral of "
                    "initial transaction price over the option period if incremental to discounts offered to similar customers."
                ),
                source_quote=contract.renewal_discount_quote,
                requires_controller_signoff=True,
            )
        )

    # 3. Variable consideration / SLA credits (ASC 606-10-32-5)
    if contract.sla_credit_cap_pct is not None and contract.sla_credit_cap_pct > ZERO:
        flags.append(
            GaapFlag(
                code="SLA_VARIABLE_CONSIDERATION",
                severity="info",
                asc_reference="ASC 606-10-32-5",
                title=f"SLA Service Credit Cap ({contract.sla_credit_cap_pct}%)",
                detail=(
                    "Service-level uptime credits represent variable consideration. Constrain revenue only if historical "
                    "experience indicates probable credit issuance."
                ),
                source_quote=contract.sla_quote,
                requires_controller_signoff=False,
            )
        )

    # 4. Non-distinct bundling flags (ASC 606-10-25-21)
    for pob in contract.performance_obligations:
        is_distinct = overrides.pob_distinct_overrides.get(pob.id, pob.distinct)
        if not is_distinct:
            flags.append(
                GaapFlag(
                    code="NON_DISTINCT_BUNDLED",
                    severity="medium",
                    asc_reference="ASC 606-10-25-21",
                    title=f"Non-Distinct Obligation Bundled: {pob.name}",
                    detail=(
                        f"'{pob.name}' does not transfer a standalone benefit independent of the core SaaS platform and "
                        "is combined into the primary subscription POB for ratable recognition."
                    ),
                    source_quote=pob.source_quote,
                    requires_controller_signoff=True,
                )
            )
        if pob.standalone_selling_price is None:
            flags.append(
                GaapFlag(
                    code="SSP_MISSING",
                    severity="high",
                    asc_reference="ASC 606-10-32-33",
                    title=f"Standalone Selling Price Missing: {pob.name}",
                    detail="SSP was not directly observable; defaulted to contractual price pending Controller SSP study.",
                    source_quote=pob.source_quote,
                    requires_controller_signoff=True,
                )
            )

    # 5. Principal vs. Agent flags (ASC 606-10-55-36)
    for alloc in allocated:
        orig = next((p for p in contract.performance_obligations if p.id == alloc.id), None)
        if orig and orig.principal_agent.applicable:
            flags.append(
                GaapFlag(
                    code="PRINCIPAL_VS_AGENT",
                    severity="high",
                    asc_reference="ASC 606-10-55-36",
                    title=(
                        f"Principal vs. Agent Evaluated: {orig.name} -> "
                        f"{'Principal (Gross)' if alloc.is_principal else 'Agent (Net)'}"
                    ),
                    detail=(
                        f"Gross customer charge ${alloc.gross_billed:,.2f}, OEM cost ${orig.principal_agent.partner_cost:,.2f}. "
                        + (
                            f"Recognized NET (${alloc.allocated_price:,.2f} commission); ${alloc.partner_payable:,.2f} recorded to Partner Payable."
                            if not alloc.is_principal
                            else f"Recognized GROSS (${alloc.allocated_price:,.2f} revenue); OEM cost recorded separately to COGS."
                        )
                    ),
                    source_quote=orig.principal_agent.source_quote or orig.source_quote,
                    requires_controller_signoff=True,
                )
            )

    # 6. Contract Amendment / Modification flag (ASC 606-10-25-12 / 25-13)
    if contract.amendment and amendment_treatment:
        am = contract.amendment
        labels = {
            "separate_contract": ("ASC 606-10-25-12", "Separate Contract"),
            "prospective": ("ASC 606-10-25-13(a)", "Prospective (Termination & New Contract)"),
            "cumulative_catch_up": ("ASC 606-10-25-13(b)", "Cumulative Catch-Up"),
        }
        asc_ref, label = labels[amendment_treatment]
        flags.append(
            GaapFlag(
                code="CONTRACT_MODIFICATION",
                severity="high",
                asc_reference=asc_ref,
                title=f"Mid-Term Amendment Classified: {label}",
                detail=(
                    f"Effective {am.effective_date.isoformat()}: adds ${am.incremental_consideration:,.2f} "
                    f"(SSP ${am.incremental_ssp:,.2f}), extending term through {am.new_end_date.isoformat()}."
                ),
                source_quote=am.source_quote,
                requires_controller_signoff=True,
            )
        )

    return flags


def run_asc606_engine(
    contract: ContractExtraction,
    overrides: ControllerOverrides | None = None,
) -> Asc606Result:
    """Deterministic ASC 606 engine (exact Decimal penny math, zero LLM arithmetic)."""
    ov = overrides or ControllerOverrides()
    audit_trail: list[str] = [
        f"Proration convention: {'Exact Daily' if ov.proration_method == 'exact_daily' else 'Equal Monthly'}."
    ]
    audit_trail.extend(ov.override_notes)

    # Step 2: Combine non-distinct obligations into their parent POB
    pob_map = {p.id: p for p in contract.performance_obligations}
    distinct_pobs: list[PerformanceObligation] = []
    bundled_by_target: dict[str, list[PerformanceObligation]] = {}

    for p in contract.performance_obligations:
        is_distinct = ov.pob_distinct_overrides.get(p.id, p.distinct)
        if p.id in ov.pob_distinct_overrides and ov.pob_distinct_overrides[p.id] != p.distinct:
            audit_trail.append(
                f"Controller overrode '{p.name}' distinctness -> {'Distinct' if is_distinct else 'Non-Distinct (Bundled)'}."
            )
        if not is_distinct and p.bundle_into_pob_id and p.bundle_into_pob_id in pob_map:
            bundled_by_target.setdefault(p.bundle_into_pob_id, []).append(p)
        else:
            distinct_pobs.append(p)

    # Step 3 & Principal vs. Agent gross/net transaction price determination
    effective_items: list[dict] = []
    total_base_transaction_price = ZERO
    total_ssp = ZERO
    partner_passthrough_total = ZERO

    for p in distinct_pobs:
        bundled = bundled_by_target.get(p.id, [])
        is_principal = _effective_is_principal(p, ov, audit_trail)

        if p.principal_agent.applicable and not is_principal:
            # Agent: only net commission enters transaction price & SSP
            eff_price = p.principal_agent.net_commission
            eff_ssp = eff_price
            gross_billed = q2(p.principal_agent.gross_amount)
            partner_payable = q2(p.principal_agent.partner_cost)
            partner_cost = q2(p.principal_agent.partner_cost)
            partner_passthrough_total += partner_payable
        else:
            bundled_price = sum((b.contract_price for b in bundled), ZERO)
            bundled_ssp = sum(
                ((b.standalone_selling_price if b.standalone_selling_price is not None else b.contract_price) for b in bundled),
                ZERO,
            )
            eff_price = q2(p.contract_price + bundled_price)
            base_ssp = p.standalone_selling_price if p.standalone_selling_price is not None else p.contract_price
            eff_ssp = q2(base_ssp + bundled_ssp)
            gross_billed = eff_price
            partner_payable = ZERO
            partner_cost = q2(p.principal_agent.partner_cost) if p.principal_agent.applicable else ZERO

        total_base_transaction_price += eff_price
        total_ssp += eff_ssp
        effective_items.append(
            {
                "pob": p,
                "bundled_names": [b.name for b in bundled],
                "contract_price": eff_price,
                "ssp": eff_ssp,
                "is_principal": is_principal,
                "gross_billed": gross_billed,
                "partner_payable": partner_payable,
                "partner_cost": partner_cost,
            }
        )

    # Step 4: Relative SSP Allocation (with penny residual absorbed on largest / final distinct POB)
    allocated: list[AllocatedObligation] = []
    alloc_running = ZERO
    for idx, item in enumerate(effective_items):
        p: PerformanceObligation = item["pob"]
        ssp: Decimal = item["ssp"]
        weight = (ssp / total_ssp) if total_ssp > ZERO else Decimal("1")
        if idx == len(effective_items) - 1:
            alloc_price = q2(total_base_transaction_price - alloc_running)
        else:
            alloc_price = q2(total_base_transaction_price * weight)
            alloc_running += alloc_price

        allocated.append(
            AllocatedObligation(
                id=p.id,
                name=p.name + (f" (+ {', '.join(item['bundled_names'])})" if item["bundled_names"] else ""),
                pob_type=p.pob_type,
                recognition_pattern=p.recognition_pattern,
                start_date=p.start_date,
                end_date=p.end_date,
                delivery_date=p.delivery_date,
                bundled_member_names=item["bundled_names"],
                contract_price=item["contract_price"],
                ssp=ssp,
                ssp_weight_pct=q2(weight * Decimal("100")),
                allocated_price=alloc_price,
                is_principal=item["is_principal"],
                gross_billed=item["gross_billed"],
                partner_payable=item["partner_payable"],
                partner_cost=item["partner_cost"],
            )
        )

    # Step 5: Build per-POB monthly recognition schedules (handling Contract Amendments)
    pob_schedules: dict[str, dict[str, Decimal]] = {}
    catch_up_by_month: dict[str, Decimal] = {}
    amendment_treatment: str | None = None
    total_effective_tx_price = total_base_transaction_price

    if contract.amendment:
        am = contract.amendment
        amendment_treatment = ov.amendment_treatment_override or am.default_treatment
        if ov.amendment_treatment_override and ov.amendment_treatment_override != am.default_treatment:
            audit_trail.append(
                f"Controller overrode amendment classification from '{am.default_treatment}' to '{amendment_treatment}'."
            )
        total_effective_tx_price = q2(total_base_transaction_price + am.incremental_consideration)

    has_refundable_tfc = bool(contract.termination_for_convenience and contract.termination_refund_pro_rata)
    tfc_enforced = has_refundable_tfc and ov.enforce_tfc
    gaap_hold_reasons: list[str] = []

    if has_refundable_tfc:
        notice_days = contract.termination_notice_days or 30
        if tfc_enforced:
            audit_trail.append(
                f"Enforced ASC 606-10-25-3 ({notice_days}-day TFC with pro-rata refund): blocked cross-year ramp "
                "straight-lining and 1260 Contract Asset; revenue capped per enforceable billing tranche ($0.00 Contract Asset)."
            )
        else:
            term_months = max(
                1,
                (contract.contract_end.year - contract.contract_start.year) * 12
                + (contract.contract_end.month - contract.contract_start.month)
                + 1,
            )
            gaap_hold_reasons.append(
                f"Unresolved {notice_days}-day TFC with pro-rata refund (ASC 606-10-25-3)"
            )
            audit_trail.append(
                f"GAAP Hold (ASC 606-10-25-3): Controller selected Pro Forma {term_months}-Mo schedule overriding TFC cap, "
                "assuming TFC is excised or paired with a substantive termination penalty."
            )

    if contract.renewal_discount_pct is not None and contract.renewal_discount_pct >= Decimal("20"):
        gaap_hold_reasons.append(
            f"Unquantified Material Right ({contract.renewal_discount_pct}% renewal discount, ASC 606-10-55-42)"
        )

    any_agent_passthrough_preview = partner_passthrough_total > ZERO
    sorted_milestones = sorted(contract.billing_schedule, key=lambda b: b.invoice_date)

    # Precompute enforceable billing tranches for single- and multi-POB TFC ramp contracts (ASC 606-10-25-3)
    tfc_tranche_by_pob: dict[str, list[Decimal]] = {}
    tfc_non_multi_by_pob: dict[str, list[tuple[int, Decimal]]] = {}
    orig_tranche_by_pob: dict[str, int] = {}
    if tfc_enforced and len(sorted_milestones) >= 2 and not contract.amendment:
        tranche_rev = [
            q2(b.amount - (b.partner_passthrough_amount if any_agent_passthrough_preview else ZERO))
            for b in sorted_milestones
        ]
        second_date = sorted_milestones[1].invoice_date
        multi_tranche_pobs = [
            a for a in allocated if a.recognition_pattern == "over_time" and a.end_date >= second_date
        ]
        multi_ids = {a.id for a in multi_tranche_pobs}
        non_multi_pobs = [a for a in allocated if a.id not in multi_ids]
        non_multi_by_tranche: list[list[AllocatedObligation]] = [[] for _ in sorted_milestones]
        for other in non_multi_pobs:
            anchor_date = other.delivery_date or other.start_date
            t_idx = 0
            for i, b in enumerate(sorted_milestones):
                if b.invoice_date <= anchor_date:
                    t_idx = i
            orig_tranche_by_pob[other.id] = t_idx
            non_multi_by_tranche[t_idx].append(other)

        total_tranche_rev = q2(sum(tranche_rev, ZERO))
        total_allocated_all = q2(sum((a.allocated_price for a in allocated), ZERO))
        multi_total = q2(sum((a.allocated_price for a in multi_tranche_pobs), ZERO))

        if total_tranche_rev == total_allocated_all and all(v >= ZERO for v in tranche_rev):
            tranche_avail: list[Decimal] = []
            carry_items: list[tuple[AllocatedObligation, Decimal]] = []
            deferred_early = ZERO

            for t in range(len(sorted_milestones)):
                due_items: list[tuple[AllocatedObligation, Decimal]] = [
                    *carry_items,
                    *((pob, pob.allocated_price) for pob in non_multi_by_tranche[t]),
                ]
                due_sum = q2(sum((amt for _, amt in due_items), ZERO))
                cap = tranche_rev[t]

                if due_sum <= cap:
                    for pob, amt in due_items:
                        if amt > ZERO:
                            tfc_non_multi_by_pob.setdefault(pob.id, []).append((t, amt))
                    carry_items = []
                    tranche_avail.append(q2(cap - due_sum))
                else:
                    next_carry: list[tuple[AllocatedObligation, Decimal]] = []
                    assigned = ZERO
                    for idx, (pob, amt) in enumerate(due_items):
                        is_last = idx == len(due_items) - 1
                        rec_now = (
                            max(ZERO, q2(cap - assigned))
                            if is_last
                            else min(amt, q2(cap * amt / due_sum))
                        )
                        defer_amt = q2(amt - rec_now)
                        assigned = q2(assigned + rec_now)
                        if rec_now > ZERO:
                            tfc_non_multi_by_pob.setdefault(pob.id, []).append((t, rec_now))
                        if defer_amt > ZERO:
                            next_carry.append((pob, defer_amt))
                            deferred_early = q2(deferred_early + defer_amt)
                    carry_items = next_carry
                    tranche_avail.append(ZERO)

            if deferred_early > ZERO:
                audit_trail.append(
                    f"ASC 606-10-25-3 enforceable billing cap deferred ${deferred_early:,.2f} of early-tranche "
                    "allocation until subsequent enforceable milestone billing ($0.00 Contract Asset)."
                )

            avail_total = q2(sum(tranche_avail, ZERO))
            if (
                len(multi_tranche_pobs) >= 1
                and multi_total > ZERO
                and avail_total == multi_total
                and all(v >= ZERO for v in tranche_avail)
            ):
                if len(multi_tranche_pobs) == 1:
                    tfc_tranche_by_pob[multi_tranche_pobs[0].id] = tranche_avail
                else:
                    running_by_tranche = [ZERO for _ in tranche_avail]
                    for p_idx, p in enumerate(multi_tranche_pobs):
                        is_last_pob = p_idx == len(multi_tranche_pobs) - 1
                        slices: list[Decimal] = []
                        pob_sum = ZERO
                        for t, t_avail in enumerate(tranche_avail):
                            is_last_tranche = t == len(tranche_avail) - 1
                            if is_last_pob:
                                amt = q2(t_avail - running_by_tranche[t])
                            elif is_last_tranche:
                                amt = q2(p.allocated_price - pob_sum)
                            else:
                                amt = q2(t_avail * p.allocated_price / multi_total)
                            slices.append(amt)
                            running_by_tranche[t] = q2(running_by_tranche[t] + amt)
                            pob_sum = q2(pob_sum + amt)
                        tfc_tranche_by_pob[p.id] = slices

    for alloc in allocated:
        if contract.amendment and contract.amendment.target_pob_id == alloc.id and amendment_treatment:
            am = contract.amendment
            mod_month = month_key(am.effective_date)
            split_mid_month = am.effective_date.day > 1 and ov.proration_method == "exact_daily"

            # Original schedule prior to modification
            orig_sched = prorate_amount(alloc.allocated_price, alloc.start_date, alloc.end_date, ov.proration_method)
            pre_mod_sched: dict[str, Decimal] = {}
            for k, v in orig_sched.items():
                if k < mod_month:
                    pre_mod_sched[k] = v
                elif k == mod_month and split_mid_month:
                    my, mm = int(k[:4]), int(k[5:7])
                    day_before = am.effective_date - timedelta(days=1)
                    pre_days = active_days_in_month(my, mm, alloc.start_date, day_before)
                    full_days = active_days_in_month(my, mm, alloc.start_date, alloc.end_date)
                    pre_slice = q2(v * Decimal(pre_days) / Decimal(full_days)) if full_days > 0 else ZERO
                    if pre_slice != ZERO:
                        pre_mod_sched[k] = pre_slice
            recognized_pre_mod = q2(sum(pre_mod_sched.values(), ZERO))

            if amendment_treatment == "separate_contract":
                # Keep original schedule intact; layer incremental consideration as separate POB over new window
                inc_sched = prorate_amount(
                    am.incremental_consideration, am.effective_date, am.new_end_date, ov.proration_method
                )
                combined = dict(orig_sched)
                for k, v in inc_sched.items():
                    combined[k] = q2(combined.get(k, ZERO) + v)
                pob_schedules[alloc.id] = combined
                alloc.allocated_price = q2(alloc.allocated_price + am.incremental_consideration)
                alloc.end_date = max(alloc.end_date, am.new_end_date)

            elif amendment_treatment == "prospective":
                # ASC 606-10-25-13(a): remaining unrecognized + incremental blended prospectively
                unrecognized_remaining = q2(alloc.allocated_price - recognized_pre_mod)
                blended_pool = q2(unrecognized_remaining + am.incremental_consideration)
                post_mod_sched = prorate_amount(blended_pool, am.effective_date, am.new_end_date, ov.proration_method)
                combined = dict(pre_mod_sched)
                for k, v in post_mod_sched.items():
                    combined[k] = q2(combined.get(k, ZERO) + v)
                pob_schedules[alloc.id] = combined
                alloc.allocated_price = q2(alloc.allocated_price + am.incremental_consideration)
                alloc.end_date = am.new_end_date

            else:
                # ASC 606-10-25-13(b): Cumulative catch-up based on updated total contract price over full term
                updated_total = q2(alloc.allocated_price + am.incremental_consideration)
                full_updated = prorate_amount(updated_total, alloc.start_date, am.new_end_date, ov.proration_method)
                should_have_recognized_pre = ZERO
                mod_month_pre_updated = ZERO
                for k, v in full_updated.items():
                    if k < mod_month:
                        should_have_recognized_pre = q2(should_have_recognized_pre + v)
                    elif k == mod_month and split_mid_month:
                        my, mm = int(k[:4]), int(k[5:7])
                        day_before = am.effective_date - timedelta(days=1)
                        pre_days = active_days_in_month(my, mm, alloc.start_date, day_before)
                        full_days = active_days_in_month(my, mm, alloc.start_date, am.new_end_date)
                        mod_month_pre_updated = q2(v * Decimal(pre_days) / Decimal(full_days)) if full_days > 0 else ZERO
                        should_have_recognized_pre = q2(should_have_recognized_pre + mod_month_pre_updated)
                catch_up = q2(should_have_recognized_pre - recognized_pre_mod)
                catch_up_by_month[mod_month] = q2(catch_up_by_month.get(mod_month, ZERO) + catch_up)

                combined = dict(pre_mod_sched)
                for k, v in full_updated.items():
                    if k == mod_month:
                        post_part = q2(v - mod_month_pre_updated) if split_mid_month else v
                        combined[k] = q2(combined.get(k, ZERO) + post_part + catch_up)
                    elif k > mod_month:
                        combined[k] = v
                pob_schedules[alloc.id] = combined
                alloc.allocated_price = updated_total
                alloc.end_date = am.new_end_date
        else:
            non_multi_slices = tfc_non_multi_by_pob.get(alloc.id)
            if non_multi_slices and (
                len(non_multi_slices) > 1 or non_multi_slices[0][0] != orig_tranche_by_pob.get(alloc.id, 0)
            ):
                split_sched: dict[str, Decimal] = {}
                orig_t = orig_tranche_by_pob.get(alloc.id, 0)
                for slice_t, slice_amt in non_multi_slices:
                    if slice_t == orig_t:
                        if alloc.recognition_pattern == "point_in_time":
                            rec_date = alloc.delivery_date or alloc.start_date
                            mk = month_key(rec_date)
                            split_sched[mk] = q2(split_sched.get(mk, ZERO) + slice_amt)
                        else:
                            sub = prorate_amount(slice_amt, alloc.start_date, alloc.end_date, ov.proration_method)
                            for k, v in sub.items():
                                split_sched[k] = q2(split_sched.get(k, ZERO) + v)
                    else:
                        release_mk = month_key(sorted_milestones[slice_t].invoice_date)
                        split_sched[release_mk] = q2(split_sched.get(release_mk, ZERO) + slice_amt)
                pob_schedules[alloc.id] = split_sched
            elif alloc.recognition_pattern == "point_in_time":
                rec_date = alloc.delivery_date or alloc.start_date
                pob_schedules[alloc.id] = {month_key(rec_date): alloc.allocated_price}
            elif alloc.id in tfc_tranche_by_pob:
                # ASC 606-10-25-3 / 25-4: Enforceable rights do not extend across future unbilled ramp years
                tranche_amounts = tfc_tranche_by_pob[alloc.id]
                tranche_schedule: dict[str, Decimal] = {}
                for idx, b in enumerate(sorted_milestones):
                    rev_amt = tranche_amounts[idx]
                    if rev_amt <= ZERO:
                        continue
                    win_start = max(b.invoice_date, alloc.start_date)
                    win_end = (
                        sorted_milestones[idx + 1].invoice_date - timedelta(days=1)
                        if idx < len(sorted_milestones) - 1
                        else alloc.end_date
                    )
                    sub = prorate_amount(rev_amt, win_start, max(win_start, win_end), ov.proration_method)
                    for k, v in sub.items():
                        tranche_schedule[k] = q2(tranche_schedule.get(k, ZERO) + v)
                pob_schedules[alloc.id] = tranche_schedule
            else:
                pob_schedules[alloc.id] = prorate_amount(
                    alloc.allocated_price, alloc.start_date, alloc.end_date, ov.proration_method
                )

    # Gather all active billing & recognition months
    all_dates = [contract.contract_start, contract.contract_end]
    for b in contract.billing_schedule:
        all_dates.append(b.invoice_date)
    if contract.amendment:
        all_dates.extend([contract.amendment.billing_date, contract.amendment.new_end_date])
    for alloc in allocated:
        all_dates.extend([alloc.start_date, alloc.end_date])
        if alloc.delivery_date:
            all_dates.append(alloc.delivery_date)

    timeline = [f"{y:04d}-{m:02d}" for y, m in iter_months(min(all_dates), max(all_dates))]

    # Map billings by month (splitting out Agent partner pass-through payable when Agent applies)
    rev_billings_by_month: dict[str, Decimal] = {}
    passthrough_by_month: dict[str, Decimal] = {}
    gross_customer_billings = ZERO

    # Check if partner pass-through is treated as Agent or overridden to Principal
    any_agent_passthrough = partner_passthrough_total > ZERO

    for b in contract.billing_schedule:
        mk = month_key(b.invoice_date)
        gross_customer_billings += q2(b.amount)
        pt = q2(b.partner_passthrough_amount) if any_agent_passthrough else ZERO
        rev_part = q2(b.amount - pt)
        rev_billings_by_month[mk] = q2(rev_billings_by_month.get(mk, ZERO) + rev_part)
        passthrough_by_month[mk] = q2(passthrough_by_month.get(mk, ZERO) + pt)

    if contract.amendment:
        mk = month_key(contract.amendment.billing_date)
        amt = q2(contract.amendment.incremental_consideration)
        gross_customer_billings += amt
        rev_billings_by_month[mk] = q2(rev_billings_by_month.get(mk, ZERO) + amt)

    # Build monthly waterfall & balanced ERP Journal Entries
    waterfall: list[MonthlyWaterfallRow] = []
    journal_entries: list[JournalEntryLine] = []
    net_balance = ZERO  # >0 = Deferred Revenue (Liability); <0 = Unbilled A/R (Contract Asset)
    principal_cogs_total = ZERO

    for mk in timeline:
        opening = net_balance
        rev_bill = rev_billings_by_month.get(mk, ZERO)
        pt_bill = passthrough_by_month.get(mk, ZERO)
        total_invoice = q2(rev_bill + pt_bill)

        rec_by_pob = {alloc.id: pob_schedules.get(alloc.id, {}).get(mk, ZERO) for alloc in allocated}
        total_rec = q2(sum(rec_by_pob.values(), ZERO))
        catch_up = catch_up_by_month.get(mk, ZERO)

        # Skip leading/trailing completely empty periods
        if opening == ZERO and total_invoice == ZERO and total_rec == ZERO:
            continue

        ending = q2(opening + rev_bill - total_rec)
        ending_asset = q2(-ending) if ending < ZERO else ZERO
        ending_liability = ending if ending > ZERO else ZERO

        waterfall.append(
            MonthlyWaterfallRow(
                period=mk,
                opening_net_balance=opening,
                billings_recognized_base=rev_bill,
                partner_passthrough_billed=pt_bill,
                recognized_by_pob=rec_by_pob,
                total_recognized=total_rec,
                catch_up_adjustment=catch_up,
                ending_net_balance=ending,
                ending_contract_asset=ending_asset,
                ending_contract_liability=ending_liability,
            )
        )

        # Journal Entries for Billing (under ASC 606-10-45 net contract position)
        if total_invoice > ZERO:
            journal_entries.append(
                JournalEntryLine(
                    period=mk,
                    entry_type="Billing",
                    account_code="1200",
                    account_name="Accounts Receivable",
                    debit=total_invoice,
                    credit=ZERO,
                    memo=f"Customer billing - {contract.customer_name}",
                )
            )
            if pt_bill > ZERO:
                journal_entries.append(
                    JournalEntryLine(
                        period=mk,
                        entry_type="Billing",
                        account_code="2150",
                        account_name="Partner Payable (Agent Pass-Through)",
                        debit=ZERO,
                        credit=pt_bill,
                        memo="Third-party OEM remittance payable (ASC 606 Agent net presentation)",
                    )
                )
            if rev_bill > ZERO:
                # Settle existing Contract Asset (Unbilled A/R) first, remainder to Deferred Revenue
                unbilled_open = q2(-opening) if opening < ZERO else ZERO
                clear_unbilled = min(rev_bill, unbilled_open)
                to_deferred = q2(rev_bill - clear_unbilled)
                if clear_unbilled > ZERO:
                    journal_entries.append(
                        JournalEntryLine(
                            period=mk,
                            entry_type="Billing",
                            account_code="1260",
                            account_name="Contract Asset (ASC 606-10-45-3)",
                            debit=ZERO,
                            credit=clear_unbilled,
                            memo="Reclassify billed portion of previously recognized ramp Contract Asset",
                        )
                    )
                if to_deferred > ZERO:
                    journal_entries.append(
                        JournalEntryLine(
                            period=mk,
                            entry_type="Billing",
                            account_code="2300",
                            account_name="Deferred Revenue (Contract Liability)",
                            debit=ZERO,
                            credit=to_deferred,
                            memo="Defer upfront customer billing pending performance obligation satisfaction",
                        )
                    )

        # Journal Entries for Revenue Recognition (handles positive or negative catch-up cleanly)
        if total_rec != ZERO:
            post_bill_balance = q2(opening + rev_bill)
            entry_label = "RevRec + Catch-Up" if catch_up != ZERO else "Revenue Recognition"

            if total_rec > ZERO:
                # Draw down Deferred Revenue first; any excess creates Unbilled A/R (Contract Asset)
                avail_deferred = post_bill_balance if post_bill_balance > ZERO else ZERO
                from_deferred = min(total_rec, avail_deferred)
                to_unbilled = q2(total_rec - from_deferred)

                if from_deferred > ZERO:
                    journal_entries.append(
                        JournalEntryLine(
                            period=mk,
                            entry_type=entry_label,
                            account_code="2300",
                            account_name="Deferred Revenue (Contract Liability)",
                            debit=from_deferred,
                            credit=ZERO,
                            memo=f"Recognize deferred revenue for {mk}",
                        )
                    )
                if to_unbilled > ZERO:
                    journal_entries.append(
                        JournalEntryLine(
                            period=mk,
                            entry_type=entry_label,
                            account_code="1260",
                            account_name="Contract Asset (ASC 606-10-45-3)",
                            debit=to_unbilled,
                            credit=ZERO,
                            memo=f"Record 45-3 Contract Asset where recognized ramp revenue exceeds billings ({mk})",
                        )
                    )

                for alloc in allocated:
                    amt = rec_by_pob.get(alloc.id, ZERO)
                    if amt > ZERO:
                        acct_code, acct_name = _revenue_account_for(alloc)
                        memo_text = (
                            f"{alloc.name} - net commission recognized upon OEM shipment (ASC 606-10-55-38, {mk})"
                            if (alloc.pob_type == "partner_hardware" and not alloc.is_principal)
                            else f"{alloc.name} ({mk})"
                        )
                        journal_entries.append(
                            JournalEntryLine(
                                period=mk,
                                entry_type=entry_label,
                                account_code=acct_code,
                                account_name=acct_name,
                                debit=ZERO,
                                credit=amt,
                                memo=memo_text,
                            )
                        )
                        # In Principal (Gross) mode, book matching COGS & OEM AP so gross margin ties identically to Agent mode
                        if alloc.pob_type == "partner_hardware" and alloc.is_principal and alloc.partner_cost > ZERO:
                            principal_cogs_total = q2(principal_cogs_total + alloc.partner_cost)
                            gross_margin = q2(amt - alloc.partner_cost)
                            journal_entries.append(
                                JournalEntryLine(
                                    period=mk,
                                    entry_type="Cost of Revenue (COGS)",
                                    account_code="5100",
                                    account_name="Cost of Hardware Revenue (COGS)",
                                    debit=alloc.partner_cost,
                                    credit=ZERO,
                                    memo=f"OEM hardware cost matching gross revenue - net gross margin ${gross_margin:,.2f} ({mk})",
                                )
                            )
                            journal_entries.append(
                                JournalEntryLine(
                                    period=mk,
                                    entry_type="Cost of Revenue (COGS)",
                                    account_code="2000",
                                    account_name="Accounts Payable - OEM Vendor",
                                    debit=ZERO,
                                    credit=alloc.partner_cost,
                                    memo=f"Amount payable to OEM vendor for fulfilled hardware ({mk})",
                                )
                            )
            else:
                # Negative cumulative catch-up adjustment (ASC 606-10-25-13(b) downward modification)
                abs_rev = q2(-total_rec)
                for alloc in allocated:
                    amt = rec_by_pob.get(alloc.id, ZERO)
                    if amt < ZERO:
                        acct_code, acct_name = _revenue_account_for(alloc)
                        journal_entries.append(
                            JournalEntryLine(
                                period=mk,
                                entry_type=entry_label,
                                account_code=acct_code,
                                account_name=acct_name,
                                debit=q2(-amt),
                                credit=ZERO,
                                memo=f"Cumulative catch-up reversal - {alloc.name} ({mk})",
                            )
                        )
                    elif amt > ZERO:
                        acct_code, acct_name = _revenue_account_for(alloc)
                        journal_entries.append(
                            JournalEntryLine(
                                period=mk,
                                entry_type=entry_label,
                                account_code=acct_code,
                                account_name=acct_name,
                                debit=ZERO,
                                credit=amt,
                                memo=f"{alloc.name} ({mk})",
                            )
                        )
                open_unbilled = q2(-post_bill_balance) if post_bill_balance < ZERO else ZERO
                clear_unbilled = min(abs_rev, open_unbilled)
                to_deferred = q2(abs_rev - clear_unbilled)
                if clear_unbilled > ZERO:
                    journal_entries.append(
                        JournalEntryLine(
                            period=mk,
                            entry_type=entry_label,
                            account_code="1260",
                            account_name="Contract Asset (ASC 606-10-45-3)",
                            debit=ZERO,
                            credit=clear_unbilled,
                            memo=f"Reverse 45-3 Contract Asset for negative cumulative catch-up ({mk})",
                        )
                    )
                if to_deferred > ZERO:
                    journal_entries.append(
                        JournalEntryLine(
                            period=mk,
                            entry_type=entry_label,
                            account_code="2300",
                            account_name="Deferred Revenue (Contract Liability)",
                            debit=ZERO,
                            credit=to_deferred,
                            memo=f"Increase Deferred Revenue for negative cumulative catch-up ({mk})",
                        )
                    )

        net_balance = ending

    # Audit Tie-Out Checks
    total_allocated = q2(sum((a.allocated_price for a in allocated), ZERO))
    total_recognized = q2(sum((r.total_recognized for r in waterfall), ZERO))
    total_rev_billings = q2(sum((r.billings_recognized_base for r in waterfall), ZERO))
    final_ending = waterfall[-1].ending_net_balance if waterfall else ZERO
    je_debits = q2(sum((j.debit for j in journal_entries), ZERO))
    je_credits = q2(sum((j.credit for j in journal_entries), ZERO))

    rev_variance = q2(total_recognized - total_allocated)
    je_variance = q2(je_debits - je_credits)
    # Exact tie-out: total recognized == total allocated, JEs balance, and ending balance == billings - recognized
    balance_check = q2(total_rev_billings - total_recognized - final_ending)
    passed = (rev_variance == ZERO) and (je_variance == ZERO) and (balance_check == ZERO)

    tie_out = TieOutCheck(
        total_allocated_revenue=total_allocated,
        total_recognized_revenue=total_recognized,
        total_revenue_billings=total_rev_billings,
        final_ending_net_balance=final_ending,
        journal_total_debits=je_debits,
        journal_total_credits=je_credits,
        revenue_variance=rev_variance,
        je_variance=je_variance,
        passed=passed,
    )

    flags = _collect_flags(contract, allocated, ov, amendment_treatment, tfc_enforced=tfc_enforced)

    return Asc606Result(
        contract_id=contract.contract_id,
        customer_name=contract.customer_name,
        contract_title=contract.contract_title,
        proration_method=ov.proration_method,
        tfc_enforced=tfc_enforced,
        gaap_hold_reasons=gaap_hold_reasons,
        effective_transaction_price=total_effective_tx_price,
        gross_customer_billings=q2(gross_customer_billings),
        partner_passthrough_total=q2(partner_passthrough_total),
        principal_cogs_total=principal_cogs_total,
        amendment_treatment_applied=amendment_treatment,
        allocated_obligations=allocated,
        waterfall=waterfall,
        journal_entries=journal_entries,
        flags=flags,
        audit_trail=audit_trail,
        tie_out=tie_out,
    )
