from __future__ import annotations

from datetime import date
from decimal import Decimal

from .models import ChargebeeInvoice, CloseDataset, ErpGlEntry, StripeTransaction


def _d(s: str) -> Decimal:
    return Decimal(s)


# =============================================================================
# 1. Jan 2026 - Messy Multi-Currency & Disputes Close (All 6 Real-World Breaks)
# =============================================================================
JAN_2026_MESSY = CloseDataset(
    close_id="jan-2026-messy",
    period_label="Jan 2026",
    scenario_label="Jan 2026 - Messy Multi-Currency & Disputes Close (7 Exceptions)",
    description=(
        "Full real-world SaaS close with duplicate payout posting, period-end cutoff in transit, "
        "Chargebee↔Stripe sync gap, unrecorded chargeback dispute, unbooked Stripe fees/EUR FX spread, "
        "minor CAD FX rounding dust ($2.15), and an unapplied bundled wire resolved via AI triage."
    ),
    period_start=date(2026, 1, 1),
    period_end=date(2026, 1, 31),
    invoices=[
        # Payout 1 - Cleanly reconciled
        ChargebeeInvoice(invoice_id="CB-2026-1001", customer_name="Acme Logistics Inc.", invoice_date=date(2026, 1, 4), invoice_amount=_d("12000.00"), status="paid", payment_channel="stripe", stripe_charge_id="ch_1001"),
        ChargebeeInvoice(invoice_id="CB-2026-1002", customer_name="Stratos Robotics", invoice_date=date(2026, 1, 5), invoice_amount=_d("15000.00"), status="paid", payment_channel="stripe", stripe_charge_id="ch_1002"),
        ChargebeeInvoice(invoice_id="CB-2026-1003", customer_name="Harbor MedTech", invoice_date=date(2026, 1, 6), invoice_amount=_d("9500.00"), status="paid", payment_channel="stripe", stripe_charge_id="ch_1003"),
        ChargebeeInvoice(invoice_id="CB-2026-1004", customer_name="Granite Energy", invoice_date=date(2026, 1, 7), invoice_amount=_d("8500.00"), status="paid", payment_channel="stripe", stripe_charge_id="ch_1004"),
        # Payout 2 - Missing Fees/EUR FX + Duplicate ERP Payout Posting
        ChargebeeInvoice(invoice_id="CB-2026-1005", customer_name="Helios Cloud", invoice_date=date(2026, 1, 14), invoice_amount=_d("14000.00"), status="paid", payment_channel="stripe", stripe_charge_id="ch_1005"),
        ChargebeeInvoice(invoice_id="CB-2026-1006", customer_name="Kestrel Bio GmbH", invoice_date=date(2026, 1, 15), currency="EUR", invoice_amount=_d("10000.00"), status="paid", payment_channel="stripe", stripe_charge_id="ch_1006"),
        ChargebeeInvoice(invoice_id="CB-2026-1007", customer_name="Cobalt Logistics", invoice_date=date(2026, 1, 16), invoice_amount=_d("6000.00"), status="paid", payment_channel="stripe", stripe_charge_id="ch_1007"),
        # Payout 3 - Sync Gap (1010) + Unrecorded Dispute + CAD FX Dust ($2.15) + Missing Fees
        ChargebeeInvoice(invoice_id="CB-2026-1008", customer_name="Meridian Systems", invoice_date=date(2026, 1, 21), invoice_amount=_d("16000.00"), status="paid", payment_channel="stripe", stripe_charge_id="ch_1008"),
        ChargebeeInvoice(invoice_id="CB-2026-1009", customer_name="Maple Leaf Health", invoice_date=date(2026, 1, 22), currency="CAD", invoice_amount=_d("9000.00"), status="paid", payment_channel="stripe", stripe_charge_id="ch_1009"),
        ChargebeeInvoice(invoice_id="CB-2026-1010", customer_name="Vanguard Fleet", invoice_date=date(2026, 1, 23), invoice_amount=_d("4200.00"), status="open", payment_channel="stripe", stripe_charge_id=None),
        # Payout 4 (In Transit - Feb 2 Bank Date)
        ChargebeeInvoice(invoice_id="CB-2026-1011", customer_name="Summit Robotics", invoice_date=date(2026, 1, 31), invoice_amount=_d("6800.00"), status="paid", payment_channel="stripe", stripe_charge_id="ch_1011"),
        # Direct Wires - 1012 + 1013 bundled in unapplied wire; 1014 clean
        ChargebeeInvoice(invoice_id="CB-2026-1012", customer_name="Northridge Holdings LLC", invoice_date=date(2026, 1, 10), invoice_amount=_d("8000.00"), status="open", payment_channel="wire"),
        ChargebeeInvoice(invoice_id="CB-2026-1013", customer_name="Northridge Holdings LLC", invoice_date=date(2026, 1, 12), invoice_amount=_d("6500.00"), status="open", payment_channel="wire"),
        ChargebeeInvoice(invoice_id="CB-2026-1014", customer_name="Beacon Biotech", invoice_date=date(2026, 1, 15), invoice_amount=_d("18000.00"), status="paid", payment_channel="wire"),
        # Legitimate current Net-30 open A/R (billed Jan 25, due Feb 24 - excluded from Jan expected cash)
        ChargebeeInvoice(invoice_id="CB-2026-1015", customer_name="Pinnacle Manufacturing", invoice_date=date(2026, 1, 25), due_date=date(2026, 2, 24), invoice_amount=_d("22000.00"), status="open", payment_channel="wire"),
    ],
    stripe_transactions=[
        # PO1 (settled Jan 12)
        StripeTransaction(txn_id="ch_1001", txn_type="charge", created_date=date(2026, 1, 4), customer_name="Acme Logistics Inc.", invoice_id="CB-2026-1001", payout_id="po_202601_01", payout_date=date(2026, 1, 12), gross_amount=_d("12000.00"), processing_fee=_d("348.30"), fx_fee_or_spread=_d("0.00"), net_amount=_d("11651.70")),
        StripeTransaction(txn_id="ch_1002", txn_type="charge", created_date=date(2026, 1, 5), customer_name="Stratos Robotics", invoice_id="CB-2026-1002", payout_id="po_202601_01", payout_date=date(2026, 1, 12), gross_amount=_d("15000.00"), processing_fee=_d("435.30"), fx_fee_or_spread=_d("0.00"), net_amount=_d("14564.70")),
        StripeTransaction(txn_id="ch_1003", txn_type="charge", created_date=date(2026, 1, 6), customer_name="Harbor MedTech", invoice_id="CB-2026-1003", payout_id="po_202601_01", payout_date=date(2026, 1, 12), gross_amount=_d("9500.00"), processing_fee=_d("275.80"), fx_fee_or_spread=_d("0.00"), net_amount=_d("9224.20")),
        StripeTransaction(txn_id="ch_1004", txn_type="charge", created_date=date(2026, 1, 7), customer_name="Granite Energy", invoice_id="CB-2026-1004", payout_id="po_202601_01", payout_date=date(2026, 1, 12), gross_amount=_d("8500.00"), processing_fee=_d("246.80"), fx_fee_or_spread=_d("0.00"), net_amount=_d("8253.20")),
        # PO2 (settled Jan 20)
        StripeTransaction(txn_id="ch_1005", txn_type="charge", created_date=date(2026, 1, 14), customer_name="Helios Cloud", invoice_id="CB-2026-1005", payout_id="po_202601_02", payout_date=date(2026, 1, 20), gross_amount=_d("14000.00"), processing_fee=_d("406.30"), fx_fee_or_spread=_d("0.00"), net_amount=_d("13593.70")),
        StripeTransaction(txn_id="ch_1006", txn_type="charge", created_date=date(2026, 1, 15), customer_name="Kestrel Bio GmbH", invoice_id="CB-2026-1006", payout_id="po_202601_02", payout_date=date(2026, 1, 20), currency="EUR", gross_amount=_d("10000.00"), processing_fee=_d("390.30"), fx_fee_or_spread=_d("184.60"), net_amount=_d("9425.10"), description="EUR settlement FX spread"),
        StripeTransaction(txn_id="ch_1007", txn_type="charge", created_date=date(2026, 1, 16), customer_name="Cobalt Logistics", invoice_id="CB-2026-1007", payout_id="po_202601_02", payout_date=date(2026, 1, 20), gross_amount=_d("6000.00"), processing_fee=_d("174.30"), fx_fee_or_spread=_d("0.00"), net_amount=_d("5825.70")),
        # PO3 (settled Jan 28)
        StripeTransaction(txn_id="ch_1008", txn_type="charge", created_date=date(2026, 1, 21), customer_name="Meridian Systems", invoice_id="CB-2026-1008", payout_id="po_202601_03", payout_date=date(2026, 1, 28), gross_amount=_d("16000.00"), processing_fee=_d("464.30"), fx_fee_or_spread=_d("0.00"), net_amount=_d("15535.70")),
        StripeTransaction(txn_id="ch_1009", txn_type="charge", created_date=date(2026, 1, 22), customer_name="Maple Leaf Health", invoice_id="CB-2026-1009", payout_id="po_202601_03", payout_date=date(2026, 1, 28), currency="CAD", gross_amount=_d("9000.00"), processing_fee=_d("261.30"), fx_fee_or_spread=_d("2.15"), net_amount=_d("8736.55"), description="CAD minor spot rounding"),
        StripeTransaction(txn_id="ch_1010", txn_type="charge", created_date=date(2026, 1, 23), customer_name="Vanguard Fleet", invoice_id="CB-2026-1010", payout_id="po_202601_03", payout_date=date(2026, 1, 28), gross_amount=_d("4200.00"), processing_fee=_d("122.10"), fx_fee_or_spread=_d("0.00"), net_amount=_d("4077.90"), description="Chargebee webhook dropped"),
        StripeTransaction(txn_id="dp_202601_01", txn_type="dispute", created_date=date(2026, 1, 26), customer_name="Ridgeway Retail", invoice_id="CB-2025-0942", payout_id="po_202601_03", payout_date=date(2026, 1, 28), gross_amount=_d("-1800.00"), processing_fee=_d("15.00"), fx_fee_or_spread=_d("0.00"), net_amount=_d("-1815.00"), description="Lost cardholder dispute + $15 fee"),
        # PO4 (In Transit - settles Feb 2)
        StripeTransaction(txn_id="ch_1011", txn_type="charge", created_date=date(2026, 1, 31), customer_name="Summit Robotics", invoice_id="CB-2026-1011", payout_id="po_202602_01", payout_date=date(2026, 2, 2), gross_amount=_d("6800.00"), processing_fee=_d("197.50"), fx_fee_or_spread=_d("0.00"), net_amount=_d("6602.50"), description="Jan 31 charge settling Feb 2"),
    ],
    erp_entries=[
        # PO1 - Fully Clean
        ErpGlEntry(entry_id="JE-4001", posting_date=date(2026, 1, 7), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="po_202601_01", memo="Chargebee Stripe receipts batch 1", debit=_d("45000.00")),
        ErpGlEntry(entry_id="JE-4001", posting_date=date(2026, 1, 7), account_code="1200", account_name="Accounts Receivable", reference_id="po_202601_01", memo="Clear A/R batch 1 (CB-1001..1004)", credit=_d("45000.00")),
        ErpGlEntry(entry_id="JE-4002", posting_date=date(2026, 1, 12), account_code="5200", account_name="Payment Processing Fees", reference_id="po_202601_01", memo="Stripe fees payout po_202601_01", debit=_d("1306.20")),
        ErpGlEntry(entry_id="JE-4002", posting_date=date(2026, 1, 12), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="po_202601_01", memo="Stripe fees payout po_202601_01", credit=_d("1306.20")),
        ErpGlEntry(entry_id="JE-4003", posting_date=date(2026, 1, 12), account_code="1000", account_name="Operating Cash (Bank)", reference_id="po_202601_01", memo="Stripe payout po_202601_01", debit=_d("43693.80")),
        ErpGlEntry(entry_id="JE-4003", posting_date=date(2026, 1, 12), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="po_202601_01", memo="Stripe payout po_202601_01", credit=_d("43693.80")),
        # Clean Direct Wire (Beacon Biotech)
        ErpGlEntry(entry_id="JE-4005", posting_date=date(2026, 1, 15), account_code="1000", account_name="Operating Cash (Bank)", reference_id="CB-2026-1014", memo="WIRE BEACON BIOTECH INV 1014", debit=_d("18000.00")),
        ErpGlEntry(entry_id="JE-4005", posting_date=date(2026, 1, 15), account_code="1200", account_name="Accounts Receivable", reference_id="CB-2026-1014", memo="Clear A/R CB-2026-1014", credit=_d("18000.00")),
        # PO2 - Missing Fees/FX + DUPLICATE Payout Posting
        ErpGlEntry(entry_id="JE-4011", posting_date=date(2026, 1, 16), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="po_202601_02", memo="Chargebee Stripe receipts batch 2", debit=_d("30000.00")),
        ErpGlEntry(entry_id="JE-4011", posting_date=date(2026, 1, 16), account_code="1200", account_name="Accounts Receivable", reference_id="po_202601_02", memo="Clear A/R batch 2 (CB-1005..1007)", credit=_d("30000.00")),
        ErpGlEntry(entry_id="JE-4012", posting_date=date(2026, 1, 20), account_code="1000", account_name="Operating Cash (Bank)", reference_id="po_202601_02", memo="Stripe payout po_202601_02 (bank feed)", debit=_d("28844.50")),
        ErpGlEntry(entry_id="JE-4012", posting_date=date(2026, 1, 20), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="po_202601_02", memo="Stripe payout po_202601_02 (bank feed)", credit=_d("28844.50")),
        ErpGlEntry(entry_id="JE-4013", posting_date=date(2026, 1, 20), account_code="1000", account_name="Operating Cash (Bank)", reference_id="po_202601_02", memo="Stripe payout po_202601_02 (duplicate webhook)", debit=_d("28844.50")),
        ErpGlEntry(entry_id="JE-4013", posting_date=date(2026, 1, 20), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="po_202601_02", memo="Stripe payout po_202601_02 (duplicate webhook)", credit=_d("28844.50")),
        # Unapplied Bundled Wire (Northridge Holdings)
        ErpGlEntry(entry_id="JE-4018", posting_date=date(2026, 1, 24), account_code="1000", account_name="Operating Cash (Bank)", reference_id="WIRE-8821", memo="ACH CR NORTHRIDGE HLDS INV 1012+1013", debit=_d("14500.00")),
        ErpGlEntry(entry_id="JE-4018", posting_date=date(2026, 1, 24), account_code="2200", account_name="Unapplied Customer Cash", reference_id="WIRE-8821", memo="ACH CR NORTHRIDGE HLDS INV 1012+1013", credit=_d("14500.00")),
        # PO3 - Only CB-1008 & CB-1009 cleared in A/R (missed 1010 sync gap, fees, dispute, FX dust)
        ErpGlEntry(entry_id="JE-4021", posting_date=date(2026, 1, 22), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="CB-2026-1008", memo="Chargebee Stripe receipt CB-2026-1008", debit=_d("16000.00")),
        ErpGlEntry(entry_id="JE-4021", posting_date=date(2026, 1, 22), account_code="1200", account_name="Accounts Receivable", reference_id="CB-2026-1008", memo="Clear A/R CB-2026-1008", credit=_d("16000.00")),
        ErpGlEntry(entry_id="JE-4022", posting_date=date(2026, 1, 22), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="CB-2026-1009", memo="Chargebee Stripe receipt CB-2026-1009", debit=_d("9000.00")),
        ErpGlEntry(entry_id="JE-4022", posting_date=date(2026, 1, 22), account_code="1200", account_name="Accounts Receivable", reference_id="CB-2026-1009", memo="Clear A/R CB-2026-1009", credit=_d("9000.00")),
        ErpGlEntry(entry_id="JE-4025", posting_date=date(2026, 1, 28), account_code="1000", account_name="Operating Cash (Bank)", reference_id="po_202601_03", memo="Stripe payout po_202601_03", debit=_d("26535.15")),
        ErpGlEntry(entry_id="JE-4025", posting_date=date(2026, 1, 28), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="po_202601_03", memo="Stripe payout po_202601_03", credit=_d("26535.15")),
    ],
)


# =============================================================================
# 2. Feb 2026 - Routine SaaS Close (Fees, Cutoff & $3.40 FX Dust)
# =============================================================================
FEB_2026_ROUTINE = CloseDataset(
    close_id="feb-2026-routine",
    period_label="Feb 2026",
    scenario_label="Feb 2026 - Routine Close (Fees, Cutoff & FX Dust)",
    description=(
        "Typical recurring SaaS month-end with unbooked Stripe fees, one Feb 28 payout in transit to March, "
        "and $3.40 GBP FX rounding dust (toggle $5.00 tolerance in Options to watch it auto-clear)."
    ),
    period_start=date(2026, 2, 1),
    period_end=date(2026, 2, 28),
    invoices=[
        ChargebeeInvoice(invoice_id="CB-2026-2001", customer_name="Acme Logistics Inc.", invoice_date=date(2026, 2, 4), invoice_amount=_d("22000.00"), status="paid", payment_channel="stripe", stripe_charge_id="ch_2001"),
        ChargebeeInvoice(invoice_id="CB-2026-2002", customer_name="Thames FinTech Ltd", invoice_date=date(2026, 2, 10), currency="GBP", invoice_amount=_d("18000.00"), status="paid", payment_channel="stripe", stripe_charge_id="ch_2002"),
        ChargebeeInvoice(invoice_id="CB-2026-2003", customer_name="Harbor MedTech", invoice_date=date(2026, 2, 18), invoice_amount=_d("24000.00"), status="paid", payment_channel="stripe", stripe_charge_id="ch_2003"),
        ChargebeeInvoice(invoice_id="CB-2026-2004", customer_name="Beacon Biotech", invoice_date=date(2026, 2, 20), invoice_amount=_d("30000.00"), status="paid", payment_channel="wire"),
        ChargebeeInvoice(invoice_id="CB-2026-2005", customer_name="Granite Energy", invoice_date=date(2026, 2, 28), invoice_amount=_d("4235.00"), status="paid", payment_channel="stripe", stripe_charge_id="ch_2005"),
    ],
    stripe_transactions=[
        StripeTransaction(txn_id="ch_2001", txn_type="charge", created_date=date(2026, 2, 4), customer_name="Acme Logistics Inc.", invoice_id="CB-2026-2001", payout_id="po_202602_02", payout_date=date(2026, 2, 12), gross_amount=_d("22000.00"), processing_fee=_d("638.30"), fx_fee_or_spread=_d("0.00"), net_amount=_d("21361.70")),
        StripeTransaction(txn_id="ch_2002", txn_type="charge", created_date=date(2026, 2, 10), customer_name="Thames FinTech Ltd", invoice_id="CB-2026-2002", payout_id="po_202602_02", payout_date=date(2026, 2, 12), currency="GBP", gross_amount=_d("18000.00"), processing_fee=_d("522.30"), fx_fee_or_spread=_d("3.40"), net_amount=_d("17474.30"), description="GBP minor spot rounding"),
        StripeTransaction(txn_id="ch_2003", txn_type="charge", created_date=date(2026, 2, 18), customer_name="Harbor MedTech", invoice_id="CB-2026-2003", payout_id="po_202602_03", payout_date=date(2026, 2, 24), gross_amount=_d("24000.00"), processing_fee=_d("696.30"), fx_fee_or_spread=_d("0.00"), net_amount=_d("23303.70")),
        StripeTransaction(txn_id="ch_2005", txn_type="charge", created_date=date(2026, 2, 28), customer_name="Granite Energy", invoice_id="CB-2026-2005", payout_id="po_202603_01", payout_date=date(2026, 3, 2), gross_amount=_d("4235.00"), processing_fee=_d("124.75"), fx_fee_or_spread=_d("0.00"), net_amount=_d("4110.25"), description="Feb 28 charge settling Mar 2"),
    ],
    erp_entries=[
        ErpGlEntry(entry_id="JE-5001", posting_date=date(2026, 2, 10), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="po_202602_02", memo="Chargebee Stripe receipts batch 1", debit=_d("40000.00")),
        ErpGlEntry(entry_id="JE-5001", posting_date=date(2026, 2, 10), account_code="1200", account_name="Accounts Receivable", reference_id="po_202602_02", memo="Clear A/R CB-2001..2002", credit=_d("40000.00")),
        ErpGlEntry(entry_id="JE-5002", posting_date=date(2026, 2, 12), account_code="1000", account_name="Operating Cash (Bank)", reference_id="po_202602_02", memo="Stripe payout po_202602_02", debit=_d("38836.00")),
        ErpGlEntry(entry_id="JE-5002", posting_date=date(2026, 2, 12), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="po_202602_02", memo="Stripe payout po_202602_02", credit=_d("38836.00")),
        ErpGlEntry(entry_id="JE-5005", posting_date=date(2026, 2, 18), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="po_202602_03", memo="Chargebee Stripe receipt CB-2003", debit=_d("24000.00")),
        ErpGlEntry(entry_id="JE-5005", posting_date=date(2026, 2, 18), account_code="1200", account_name="Accounts Receivable", reference_id="po_202602_03", memo="Clear A/R CB-2003", credit=_d("24000.00")),
        ErpGlEntry(entry_id="JE-5006", posting_date=date(2026, 2, 24), account_code="1000", account_name="Operating Cash (Bank)", reference_id="po_202602_03", memo="Stripe payout po_202602_03", debit=_d("23303.70")),
        ErpGlEntry(entry_id="JE-5006", posting_date=date(2026, 2, 24), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="po_202602_03", memo="Stripe payout po_202602_03", credit=_d("23303.70")),
        ErpGlEntry(entry_id="JE-5009", posting_date=date(2026, 2, 20), account_code="1000", account_name="Operating Cash (Bank)", reference_id="CB-2026-2004", memo="WIRE BEACON BIOTECH INV 2004", debit=_d("30000.00")),
        ErpGlEntry(entry_id="JE-5009", posting_date=date(2026, 2, 20), account_code="1200", account_name="Accounts Receivable", reference_id="CB-2026-2004", memo="Clear A/R CB-2004", credit=_d("30000.00")),
    ],
)


# =============================================================================
# 3. Mar 2026 - Clean Automated Baseline ($0.00 Variance)
# =============================================================================
MAR_2026_CLEAN = CloseDataset(
    close_id="mar-2026-clean",
    period_label="Mar 2026",
    scenario_label="Mar 2026 - Clean Automated Baseline ($0.00 Variance)",
    description=(
        "Post-automation control baseline: Chargebee, Stripe, and ERP GL tie cleanly across all accounts "
        "with zero exceptions - proving zero false positives."
    ),
    period_start=date(2026, 3, 1),
    period_end=date(2026, 3, 31),
    invoices=[
        ChargebeeInvoice(invoice_id="CB-2026-3001", customer_name="Acme Logistics Inc.", invoice_date=date(2026, 3, 4), invoice_amount=_d("32000.00"), status="paid", payment_channel="stripe", stripe_charge_id="ch_3001"),
        ChargebeeInvoice(invoice_id="CB-2026-3002", customer_name="Stratos Robotics", invoice_date=date(2026, 3, 12), invoice_amount=_d("28000.00"), status="paid", payment_channel="stripe", stripe_charge_id="ch_3002"),
        ChargebeeInvoice(invoice_id="CB-2026-3003", customer_name="Meridian Systems", invoice_date=date(2026, 3, 18), invoice_amount=_d("22000.00"), status="paid", payment_channel="stripe", stripe_charge_id="ch_3003"),
        ChargebeeInvoice(invoice_id="CB-2026-3004", customer_name="Beacon Biotech", invoice_date=date(2026, 3, 21), invoice_amount=_d("30000.00"), status="paid", payment_channel="wire"),
        # Legitimate current Net-30 open A/R (billed Mar 26, due Apr 25 - zero false positive)
        ChargebeeInvoice(invoice_id="CB-2026-3005", customer_name="Pinnacle Manufacturing", invoice_date=date(2026, 3, 26), due_date=date(2026, 4, 25), invoice_amount=_d("18500.00"), status="open", payment_channel="wire"),
    ],
    stripe_transactions=[
        StripeTransaction(txn_id="ch_3001", txn_type="charge", created_date=date(2026, 3, 4), customer_name="Acme Logistics Inc.", invoice_id="CB-2026-3001", payout_id="po_202603_02", payout_date=date(2026, 3, 10), gross_amount=_d("32000.00"), processing_fee=_d("928.30"), fx_fee_or_spread=_d("0.00"), net_amount=_d("31071.70")),
        StripeTransaction(txn_id="ch_3002", txn_type="charge", created_date=date(2026, 3, 12), customer_name="Stratos Robotics", invoice_id="CB-2026-3002", payout_id="po_202603_03", payout_date=date(2026, 3, 22), gross_amount=_d("28000.00"), processing_fee=_d("812.30"), fx_fee_or_spread=_d("0.00"), net_amount=_d("27187.70")),
        StripeTransaction(txn_id="ch_3003", txn_type="charge", created_date=date(2026, 3, 18), customer_name="Meridian Systems", invoice_id="CB-2026-3003", payout_id="po_202603_03", payout_date=date(2026, 3, 22), gross_amount=_d("22000.00"), processing_fee=_d("638.30"), fx_fee_or_spread=_d("0.00"), net_amount=_d("21361.70")),
    ],
    erp_entries=[
        ErpGlEntry(entry_id="JE-6001", posting_date=date(2026, 3, 4), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="po_202603_02", memo="Chargebee Stripe receipt CB-3001", debit=_d("32000.00")),
        ErpGlEntry(entry_id="JE-6001", posting_date=date(2026, 3, 4), account_code="1200", account_name="Accounts Receivable", reference_id="po_202603_02", memo="Clear A/R CB-3001", credit=_d("32000.00")),
        ErpGlEntry(entry_id="JE-6002", posting_date=date(2026, 3, 10), account_code="5200", account_name="Payment Processing Fees", reference_id="po_202603_02", memo="Stripe fees po_202603_02", debit=_d("928.30")),
        ErpGlEntry(entry_id="JE-6002", posting_date=date(2026, 3, 10), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="po_202603_02", memo="Stripe fees po_202603_02", credit=_d("928.30")),
        ErpGlEntry(entry_id="JE-6003", posting_date=date(2026, 3, 10), account_code="1000", account_name="Operating Cash (Bank)", reference_id="po_202603_02", memo="Stripe payout po_202603_02", debit=_d("31071.70")),
        ErpGlEntry(entry_id="JE-6003", posting_date=date(2026, 3, 10), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="po_202603_02", memo="Stripe payout po_202603_02", credit=_d("31071.70")),
        ErpGlEntry(entry_id="JE-6004", posting_date=date(2026, 3, 18), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="po_202603_03", memo="Chargebee Stripe receipts CB-3002..3003", debit=_d("50000.00")),
        ErpGlEntry(entry_id="JE-6004", posting_date=date(2026, 3, 18), account_code="1200", account_name="Accounts Receivable", reference_id="po_202603_03", memo="Clear A/R CB-3002..3003", credit=_d("50000.00")),
        ErpGlEntry(entry_id="JE-6005", posting_date=date(2026, 3, 22), account_code="5200", account_name="Payment Processing Fees", reference_id="po_202603_03", memo="Stripe fees po_202603_03", debit=_d("1450.60")),
        ErpGlEntry(entry_id="JE-6005", posting_date=date(2026, 3, 22), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="po_202603_03", memo="Stripe fees po_202603_03", credit=_d("1450.60")),
        ErpGlEntry(entry_id="JE-6006", posting_date=date(2026, 3, 22), account_code="1000", account_name="Operating Cash (Bank)", reference_id="po_202603_03", memo="Stripe payout po_202603_03", debit=_d("48549.40")),
        ErpGlEntry(entry_id="JE-6006", posting_date=date(2026, 3, 22), account_code="1050", account_name="Stripe Clearing (Undeposited Funds)", reference_id="po_202603_03", memo="Stripe payout po_202603_03", credit=_d("48549.40")),
        ErpGlEntry(entry_id="JE-6009", posting_date=date(2026, 3, 21), account_code="1000", account_name="Operating Cash (Bank)", reference_id="CB-2026-3004", memo="WIRE BEACON BIOTECH INV 3004", debit=_d("30000.00")),
        ErpGlEntry(entry_id="JE-6009", posting_date=date(2026, 3, 21), account_code="1200", account_name="Accounts Receivable", reference_id="CB-2026-3004", memo="Clear A/R CB-3004", credit=_d("30000.00")),
    ],
)

SAMPLE_CLOSES: dict[str, CloseDataset] = {
    JAN_2026_MESSY.close_id: JAN_2026_MESSY,
    FEB_2026_ROUTINE.close_id: FEB_2026_ROUTINE,
    MAR_2026_CLEAN.close_id: MAR_2026_CLEAN,
}
