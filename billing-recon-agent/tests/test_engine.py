from decimal import Decimal
import pytest

from recon import SAMPLE_CLOSES, ReconciliationPolicy, run_reconciliation_engine
from recon.csv_loader import dataset_to_sample_csvs, load_close_from_csvs
from recon.memo import generate_close_memo

ZERO = Decimal("0.00")


def test_jan_2026_detects_all_six_exception_categories():
    ds = SAMPLE_CLOSES["jan-2026-messy"]
    res = run_reconciliation_engine(ds, ReconciliationPolicy(fx_dust_tolerance=ZERO))

    categories = {e.category for e in res.exceptions}
    assert categories == {
        "duplicate_gl_posting",
        "payout_in_transit",
        "billing_processor_sync_gap",
        "unrecorded_refund_dispute",
        "fee_and_fx_drift",
        "fx_rounding_dust",
        "unapplied_cash_ai_match",
    }
    assert res.fully_reconciled is False
    assert res.open_exception_count == 7
    assert res.expected_in_transit_clearing == Decimal("6602.50")


def test_jan_2026_approving_all_exceptions_ties_every_gl_account_to_zero():
    ds = SAMPLE_CLOSES["jan-2026-messy"]
    initial = run_reconciliation_engine(ds, ReconciliationPolicy(fx_dust_tolerance=ZERO))
    all_ids = [e.id for e in initial.exceptions]

    final = run_reconciliation_engine(
        ds, ReconciliationPolicy(fx_dust_tolerance=ZERO, approved_exception_ids=all_ids)
    )

    assert final.fully_reconciled is True
    assert final.remaining_open_variance == ZERO
    assert final.je_variance == ZERO
    assert final.je_total_debits == final.je_total_credits
    assert final.erp_post_approval_cash == final.stripe_and_wire_expected_cash == Decimal("131573.45")

    gl_map = {g.account_code: g for g in final.gl_tie_outs}
    for code, row in gl_map.items():
        assert row.remaining_variance == ZERO, f"Account {code} did not tie: {row}"

    # Verify exact expected closing balances on every account
    assert gl_map["1050"].post_approval_balance == Decimal("6602.50")  # Exact Feb 2 payout in transit
    assert gl_map["1200"].post_approval_balance == Decimal("143500.00")  # All 14 invoices cleared
    assert gl_map["2200"].post_approval_balance == ZERO  # Unapplied wire cleared
    assert gl_map["4900"].post_approval_balance == Decimal("1800.00")  # Chargeback principal
    assert gl_map["5200"].post_approval_balance == Decimal("3322.30")  # All Stripe charge fees
    assert gl_map["5210"].post_approval_balance == Decimal("15.00")  # Dispute fee
    assert gl_map["6900"].post_approval_balance == Decimal("186.75")  # EUR spread + CAD dust


def test_fx_dust_tolerance_auto_clears_minor_rounding():
    ds = SAMPLE_CLOSES["feb-2026-routine"]

    strict = run_reconciliation_engine(ds, ReconciliationPolicy(fx_dust_tolerance=ZERO))
    assert strict.open_exception_count == 3
    assert strict.auto_cleared_count == 0

    tolerant = run_reconciliation_engine(ds, ReconciliationPolicy(fx_dust_tolerance=Decimal("5.00")))
    assert tolerant.auto_cleared_count == 1
    assert tolerant.open_exception_count == 2
    assert tolerant.je_variance == ZERO

    # Approving remaining 2 reconciles Feb 2026 cleanly to $0.00
    remaining_ids = [e.id for e in tolerant.exceptions if e.status == "open"]
    closed = run_reconciliation_engine(
        ds,
        ReconciliationPolicy(fx_dust_tolerance=Decimal("5.00"), approved_exception_ids=remaining_ids),
    )
    assert closed.fully_reconciled is True
    gl_map = {g.account_code: g for g in closed.gl_tie_outs}
    assert gl_map["1050"].post_approval_balance == Decimal("4110.25")
    assert all(g.remaining_variance == ZERO for g in closed.gl_tie_outs)


def test_mar_2026_clean_baseline_has_zero_false_positives():
    ds = SAMPLE_CLOSES["mar-2026-clean"]
    res = run_reconciliation_engine(ds, ReconciliationPolicy(fx_dust_tolerance=ZERO))

    assert res.exceptions == []
    assert res.open_exception_count == 0
    assert res.remaining_open_variance == ZERO
    assert res.fully_reconciled is True
    assert all(g.remaining_variance == ZERO for g in res.gl_tie_outs)


def test_ai_unapplied_wire_match_verifies_exact_sum():
    ds = SAMPLE_CLOSES["jan-2026-messy"]
    res = run_reconciliation_engine(ds)
    ai_excs = [e for e in res.exceptions if e.category == "unapplied_cash_ai_match"]
    assert len(ai_excs) == 1
    ai = ai_excs[0].ai_triage
    assert ai is not None
    assert ai.matched_invoice_ids == ["CB-2026-1012", "CB-2026-1013"]
    assert ai.deterministic_sum_verified is True
    assert ai_excs[0].variance_impact == Decimal("14500.00")


def test_csv_round_trip_matches_sample_close_identically():
    orig = SAMPLE_CLOSES["jan-2026-messy"]
    cb_csv, st_csv, gl_csv = dataset_to_sample_csvs(orig)
    reloaded = load_close_from_csvs(
        cb_csv,
        st_csv,
        gl_csv,
        period_label=orig.period_label,
        period_start=orig.period_start,
        period_end=orig.period_end,
    )

    r1 = run_reconciliation_engine(orig)
    r2 = run_reconciliation_engine(reloaded)
    assert r1.total_detected_variance == r2.total_detected_variance
    assert [e.id for e in r1.exceptions] == [e.id for e in r2.exceptions]


def test_close_memo_renders_all_sections():
    ds = SAMPLE_CLOSES["jan-2026-messy"]
    res = run_reconciliation_engine(ds)
    memo = generate_close_memo(ds, res)
    assert "Month-End Order-to-Cash Reconciliation Sign-Off" in memo
    assert "General Ledger 3-Way Account Tie-Out" in memo
    assert "Exception Disposition Log" in memo
    assert "Controller Audit Trail" in memo


def test_unposted_settled_payout_is_detected_and_reconciled():
    orig = SAMPLE_CLOSES["mar-2026-clean"]
    # Simulate a missing bank feed deposit for settled payout po_202603_02 ($31,071.70)
    missing_entries = [e for e in orig.erp_entries if e.entry_id != "JE-6003"]
    ds = orig.model_copy(update={"erp_entries": missing_entries})

    detected = run_reconciliation_engine(ds)
    assert detected.fully_reconciled is False
    assert len(detected.exceptions) == 1
    assert detected.exceptions[0].category == "unposted_settled_payout"
    assert detected.exceptions[0].variance_impact == Decimal("31071.70")

    resolved = run_reconciliation_engine(
        ds, ReconciliationPolicy(approved_exception_ids=[detected.exceptions[0].id])
    )
    assert resolved.fully_reconciled is True
    assert resolved.je_variance == ZERO
    assert all(g.remaining_variance == ZERO for g in resolved.gl_tie_outs)


def test_fx_dust_aggregate_cap_blocks_auto_clear():
    from datetime import date
    from recon.models import StripeTransaction

    base = SAMPLE_CLOSES["feb-2026-routine"]
    # Add 6 small $4.50 FX dust items ($27.00 + existing $2.15 = $29.15 > $25.00 period cap)
    extra_dust = [
        StripeTransaction(
            txn_id=f"ch_dust_cap_{i}",
            txn_type="charge",
            invoice_id=f"CB-DUST-{i}",
            customer_name=f"EU Dust Co {i}",
            created_date=date(2026, 2, 10),
            payout_id="po_202602_01",
            payout_date=date(2026, 2, 12),
            currency="EUR",
            gross_amount=Decimal("100.00"),
            processing_fee=Decimal("0.00"),
            fx_fee_or_spread=Decimal("4.50"),
            net_amount=Decimal("95.50"),
        )
        for i in range(6)
    ]
    ds = base.model_copy(update={"stripe_transactions": [*base.stripe_transactions, *extra_dust]})
    res = run_reconciliation_engine(ds, ReconciliationPolicy(fx_dust_tolerance=Decimal("5.00")))
    dust_excs = [e for e in res.exceptions if e.category == "fx_rounding_dust"]
    assert len(dust_excs) >= 7
    assert res.auto_cleared_count == 0
    assert all(e.status == "open" for e in dust_excs)
    assert any("period materiality cap" in line.lower() for line in res.audit_trail)


def test_ambiguous_duplicate_amount_wire_flags_manual_review():
    from datetime import date
    from recon.models import ChargebeeInvoice

    base = SAMPLE_CLOSES["jan-2026-messy"]
    # Add an extra open invoice for Northridge Holdings LLC with identical $8,000 amount as CB-2026-1012 so two distinct subsets sum to $14,500
    dup_inv = ChargebeeInvoice(
        invoice_id="CB-2026-1099",
        customer_name="Northridge Holdings LLC",
        invoice_date=date(2026, 1, 18),
        currency="USD",
        invoice_amount=Decimal("8000.00"),
        status="open",
        payment_channel="wire",
    )
    # Remove explicit invoice numbers from wire memo so customer subset-sum is exercised
    cleaned_erp = [
        e.model_copy(update={"memo": "WIRE NORTHRIDGE HOLDINGS Q1 PAYMENT"})
        if e.account_code == "2200" and e.credit > ZERO
        else e
        for e in base.erp_entries
    ]
    ds = base.model_copy(
        update={"invoices": [*base.invoices, dup_inv], "erp_entries": cleaned_erp}
    )
    res = run_reconciliation_engine(ds)
    ai_excs = [e for e in res.exceptions if e.category == "unapplied_cash_ai_match"]
    assert len(ai_excs) == 1
    assert ai_excs[0].severity == "high"
    assert ai_excs[0].ai_triage is not None
    assert ai_excs[0].ai_triage.deterministic_sum_verified is False
    assert ai_excs[0].ai_triage.confidence_pct <= 60


def test_legitimate_open_net30_ar_not_flagged_and_ties_all_gl_accounts():
    # Jan 2026 carries CB-2026-1015 ($22,000, due Feb 24); Mar 2026 carries CB-2026-3005 ($18,500, due Apr 25)
    jan = run_reconciliation_engine(SAMPLE_CLOSES["jan-2026-messy"])
    assert jan.normal_open_ar == Decimal("22000.00")
    assert jan.chargebee_total_billed == Decimal("165500.00")
    assert not any("1015" in e.id or "1015" in e.title for e in jan.exceptions)

    mar = run_reconciliation_engine(SAMPLE_CLOSES["mar-2026-clean"])
    assert mar.normal_open_ar == Decimal("18500.00")
    assert mar.chargebee_total_billed == Decimal("130500.00")
    assert mar.exceptions == []
    assert mar.fully_reconciled is True
    assert all(g.remaining_variance == ZERO for g in mar.gl_tie_outs)
