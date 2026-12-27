from __future__ import annotations

from datetime import date
from decimal import Decimal

from .models import (
    BillingMilestone,
    ContractAmendment,
    ContractExtraction,
    PerformanceObligation,
    PrincipalAgentAssessment,
    SourceCitation,
)

SAMPLE_CONTRACTS: dict[str, ContractExtraction] = {
    "hybrid-bundle": ContractExtraction(
        contract_id="hybrid-bundle",
        scenario_label="Hybrid SaaS + Hardware + Onboarding (SSP)",
        customer_name="Acme Logistics Inc.",
        contract_title="Order Form #OF-2026-104 - Platform, Edge Sensors & Onboarding",
        execution_date=date(2026, 1, 10),
        contract_start=date(2026, 1, 15),
        contract_end=date(2027, 1, 14),
        payment_terms="Net 30 (100% upfront)",
        raw_contract_text="""ORDER FORM #OF-2026-104
Customer: Acme Logistics Inc. | Execution Date: January 10, 2026
Subscription Term: January 15, 2026 through January 14, 2027 (12 months, non-cancellable).

1. COMMERCIAL SCHEDULE (Bundled Package Price: $120,000.00)
   a) Cloud Operations Platform Subscription (12 mos, 2026-01-15 to 2027-01-14): $96,000 (List SSP: $108,000)
   b) Edge Sensor Hardware Kit (15 units, FOB Shipping Point, est. delivery Feb 1, 2026): $18,000 (List SSP: $24,000)
   c) Guided Platform Configuration & Onboarding (Jan 15 – Feb 28, 2026): $6,000 (List SSP: $12,000)
      Note: Onboarding consists strictly of proprietary tenant provisioning and sensor pairing required to activate the SaaS platform and cannot be performed by third parties.

2. BILLING & PAYMENT
   Total Fees of $120,000.00 shall be invoiced in full upon Subscription Start Date (January 15, 2026), Net 30.

3. SERVICE LEVEL AGREEMENT
   Provider targets 99.9% monthly uptime; documented SLA breaches entitle Customer to service credits capped at 5% of monthly subscription fees.""",
        performance_obligations=[
            PerformanceObligation(
                id="saas",
                name="Cloud Operations Platform Subscription",
                pob_type="saas",
                contract_price=Decimal("96000.00"),
                standalone_selling_price=Decimal("108000.00"),
                distinct=True,
                recognition_pattern="over_time",
                start_date=date(2026, 1, 15),
                end_date=date(2027, 1, 14),
                source_quote="Cloud Operations Platform Subscription (12 mos, 2026-01-15 to 2027-01-14): $96,000 (List SSP: $108,000)",
            ),
            PerformanceObligation(
                id="hardware",
                name="Edge Sensor Hardware Kit (15 Units)",
                pob_type="hardware",
                contract_price=Decimal("18000.00"),
                standalone_selling_price=Decimal("24000.00"),
                distinct=True,
                recognition_pattern="point_in_time",
                start_date=date(2026, 2, 1),
                end_date=date(2026, 2, 1),
                delivery_date=date(2026, 2, 1),
                source_quote="Edge Sensor Hardware Kit (15 units, FOB Shipping Point, est. delivery Feb 1, 2026): $18,000 (List SSP: $24,000)",
            ),
            PerformanceObligation(
                id="onboarding",
                name="Guided Platform Configuration & Onboarding",
                pob_type="services",
                contract_price=Decimal("6000.00"),
                standalone_selling_price=Decimal("12000.00"),
                distinct=False,
                bundle_into_pob_id="saas",
                recognition_pattern="over_time",
                start_date=date(2026, 1, 15),
                end_date=date(2026, 2, 28),
                source_quote="Onboarding consists strictly of proprietary tenant provisioning and sensor pairing required to activate the SaaS platform and cannot be performed by third parties.",
            ),
        ],
        billing_schedule=[
            BillingMilestone(
                invoice_date=date(2026, 1, 15),
                amount=Decimal("120000.00"),
                description="Upfront bundled annual invoice (SaaS + Hardware + Onboarding)",
                source_quote="Total Fees of $120,000.00 shall be invoiced in full upon Subscription Start Date (January 15, 2026), Net 30.",
            )
        ],
        sla_credit_cap_pct=Decimal("5"),
        sla_quote="documented SLA breaches entitle Customer to service credits capped at 5% of monthly subscription fees.",
        citations=[
            SourceCitation(
                field="Term & Non-Cancellable",
                section="Header",
                quote="Subscription Term: January 15, 2026 through January 14, 2027 (12 months, non-cancellable).",
            ),
            SourceCitation(
                field="Hardware Transfer of Control",
                section="Section 1(b)",
                quote="FOB Shipping Point, est. delivery Feb 1, 2026",
            ),
            SourceCitation(
                field="Non-Distinct Onboarding",
                section="Section 1(c)",
                quote="proprietary tenant provisioning and sensor pairing required to activate the SaaS platform",
            ),
        ],
    ),
    "enterprise-ramp": ContractExtraction(
        contract_id="enterprise-ramp",
        scenario_label="24-Mo Enterprise Ramp (Contract Asset + TFC Hold)",
        customer_name="Northstar BioLabs",
        contract_title="Enterprise MSA & Order #NS-2026-08 - 2-Year Ramped SaaS",
        execution_date=date(2025, 12, 20),
        contract_start=date(2026, 1, 1),
        contract_end=date(2027, 12, 31),
        payment_terms="Annual upfront per contract year",
        raw_contract_text="""ENTERPRISE ORDER FORM #NS-2026-08
Customer: Northstar BioLabs | Term: January 1, 2026 – December 31, 2027 (24 months)

1. RAMPED SUBSCRIPTION FEES (Same 250 Enterprise Seats throughout Term)
   - Year 1 (Jan 1, 2026 – Dec 31, 2026): $60,000 invoiced Jan 1, 2026
   - Year 2 (Jan 1, 2027 – Dec 31, 2027): $120,000 invoiced Jan 1, 2027
   Total 24-Month Contract Value: $180,000.00 (no increase in seat count or functionality between Year 1 and Year 2).

2. TERMINATION FOR CONVENIENCE (NON-STANDARD)
   Customer may terminate this Order Form for convenience upon 30 days' prior written notice and receive a pro-rata refund of any prepaid, unused subscription fees.

3. RENEWAL OPTION
   Upon expiration of the Initial Term, Customer holds an option to renew Year 3 at a 40% discount off then-current list price.""",
        performance_obligations=[
            PerformanceObligation(
                id="enterprise_saas",
                name="Enterprise Platform Subscription (250 Seats, 24-Mo Ramp)",
                pob_type="saas",
                contract_price=Decimal("180000.00"),
                standalone_selling_price=Decimal("180000.00"),
                distinct=True,
                recognition_pattern="over_time",
                start_date=date(2026, 1, 1),
                end_date=date(2027, 12, 31),
                source_quote="Total 24-Month Contract Value: $180,000.00 (no increase in seat count or functionality between Year 1 and Year 2).",
            )
        ],
        billing_schedule=[
            BillingMilestone(
                invoice_date=date(2026, 1, 1),
                amount=Decimal("60000.00"),
                description="Year 1 Ramp Annual Invoice",
                source_quote="Year 1 (Jan 1, 2026 – Dec 31, 2026): $60,000 invoiced Jan 1, 2026",
            ),
            BillingMilestone(
                invoice_date=date(2027, 1, 1),
                amount=Decimal("120000.00"),
                description="Year 2 Ramp Annual Invoice",
                source_quote="Year 2 (Jan 1, 2027 – Dec 31, 2027): $120,000 invoiced Jan 1, 2027",
            ),
        ],
        termination_for_convenience=True,
        termination_notice_days=30,
        termination_refund_pro_rata=True,
        termination_quote="Customer may terminate this Order Form for convenience upon 30 days' prior written notice and receive a pro-rata refund of any prepaid, unused subscription fees.",
        renewal_discount_pct=Decimal("40"),
        renewal_discount_quote="Customer holds an option to renew Year 3 at a 40% discount off then-current list price.",
        citations=[
            SourceCitation(
                field="Ramped Pricing without Volume Step-Up",
                section="Section 1",
                quote="no increase in seat count or functionality between Year 1 and Year 2",
            ),
            SourceCitation(
                field="Termination for Convenience",
                section="Section 2",
                quote="30 days' prior written notice and receive a pro-rata refund of any prepaid, unused subscription fees",
            ),
            SourceCitation(
                field="Material Right (Renewal Discount)",
                section="Section 3",
                quote="option to renew Year 3 at a 40% discount off then-current list price",
            ),
        ],
    ),
    "principal-agent": ContractExtraction(
        contract_id="principal-agent",
        scenario_label="Principal vs. Agent (Gross vs. Net Hardware)",
        customer_name="Meridian Retail Group",
        contract_title="Order #MRG-2026-31 - Analytics SaaS + OEM Drop-Ship Scanners",
        execution_date=date(2026, 2, 20),
        contract_start=date(2026, 3, 1),
        contract_end=date(2027, 2, 28),
        payment_terms="Net 30 upfront",
        raw_contract_text="""ORDER FORM #MRG-2026-31
Customer: Meridian Retail Group | Subscription Term: March 1, 2026 – February 28, 2027

1. PROPRIETARY SAAS SUBSCRIPTION
   Meridian Analytics Cloud (12 months, Mar 1, 2026 – Feb 28, 2027): $72,000.00.

2. THIRD-PARTY OEM SCANNER HARDWARE (DROP-SHIP ARRANGEMENT)
   Customer orders 40 Zephyr-Pro Handheld Scanners at OEM's fixed MSRP of $1,000/unit ($40,000.00 total), billed by Company on behalf of Zephyr Hardware Corp.
   - Fulfillment & Warranty: Zephyr Hardware Corp. ships directly from OEM warehouse on March 15, 2026 and bears sole warranty and support responsibility.
   - Inventory Risk: Company never takes legal title or physical custody and bears zero return or obsolescence risk.
   - Pricing & Fee: OEM dictates customer MSRP; Company retains a fixed 20% referral commission ($8,000.00) and remits $32,000.00 to Zephyr Hardware Corp.

3. BILLING
   Single combined invoice of $112,000.00 issued March 1, 2026 ($72,000 SaaS + $40,000 OEM Scanners).""",
        performance_obligations=[
            PerformanceObligation(
                id="analytics_saas",
                name="Meridian Analytics Cloud Subscription",
                pob_type="saas",
                contract_price=Decimal("72000.00"),
                standalone_selling_price=Decimal("72000.00"),
                distinct=True,
                recognition_pattern="over_time",
                start_date=date(2026, 3, 1),
                end_date=date(2027, 2, 28),
                source_quote="Meridian Analytics Cloud (12 months, Mar 1, 2026 – Feb 28, 2027): $72,000.00.",
            ),
            PerformanceObligation(
                id="oem_scanners",
                name="Third-Party OEM Scanner Hardware (40 Units)",
                pob_type="partner_hardware",
                contract_price=Decimal("40000.00"),
                standalone_selling_price=Decimal("40000.00"),
                distinct=True,
                recognition_pattern="point_in_time",
                start_date=date(2026, 3, 15),
                end_date=date(2026, 3, 15),
                delivery_date=date(2026, 3, 15),
                principal_agent=PrincipalAgentAssessment(
                    applicable=True,
                    default_is_principal=False,
                    gross_amount=Decimal("40000.00"),
                    partner_cost=Decimal("32000.00"),
                    primary_fulfillment_responsibility=False,
                    inventory_risk=False,
                    pricing_discretion=False,
                    rationale="OEM fulfills/warrants directly, Company takes zero inventory title/risk, and OEM sets MSRP -> Agent (Net $8,000 commission).",
                    source_quote="Zephyr Hardware Corp. ships directly... Company never takes legal title... OEM dictates customer MSRP; Company retains a fixed 20% referral commission ($8,000.00).",
                ),
                source_quote="40 Zephyr-Pro Handheld Scanners at OEM's fixed MSRP of $1,000/unit ($40,000.00 total)",
            ),
        ],
        billing_schedule=[
            BillingMilestone(
                invoice_date=date(2026, 3, 1),
                amount=Decimal("112000.00"),
                partner_passthrough_amount=Decimal("32000.00"),
                description="Combined invoice ($72,000 SaaS + $40,000 OEM Scanners; $32,000 payable to OEM)",
                source_quote="Single combined invoice of $112,000.00 issued March 1, 2026 ($72,000 SaaS + $40,000 OEM Scanners).",
            )
        ],
        citations=[
            SourceCitation(
                field="Fulfillment Responsibility",
                section="Section 2",
                quote="Zephyr Hardware Corp. ships directly from OEM warehouse on March 15, 2026 and bears sole warranty and support responsibility.",
            ),
            SourceCitation(
                field="Inventory Risk",
                section="Section 2",
                quote="Company never takes legal title or physical custody and bears zero return or obsolescence risk.",
            ),
            SourceCitation(
                field="Pricing Discretion",
                section="Section 2",
                quote="OEM dictates customer MSRP; Company retains a fixed 20% referral commission ($8,000.00) and remits $32,000.00 to Zephyr Hardware Corp.",
            ),
        ],
    ),
    "midterm-amendment": ContractExtraction(
        contract_id="midterm-amendment",
        scenario_label="Mid-Term Amendment (ASC 606-10-25-13 Prospective)",
        customer_name="Vanguard Industrial Corp.",
        contract_title="Order #VI-2026-02 + Amendment #1 (Expansion & Extension)",
        execution_date=date(2025, 12, 18),
        contract_start=date(2026, 1, 1),
        contract_end=date(2026, 12, 31),
        payment_terms="Annual upfront + Amendment billed on effective date",
        raw_contract_text="""ORIGINAL ORDER FORM #VI-2026-02
Customer: Vanguard Industrial Corp. | Initial Term: January 1, 2026 – December 31, 2026 (12 months)
1. Core Enterprise SaaS (100 Seats @ $1,000/seat/yr): $100,000.00, invoiced January 1, 2026.

---

AMENDMENT #1 (Executed & Effective July 1, 2026)
1. EXPANSION & TERM EXTENSION
   Effective July 1, 2026, Customer adds 50 additional Enterprise Seats (150 seats total) AND extends the entire subscription term by 6 months through June 30, 2027.
2. INCREMENTAL CONSIDERATION VS. SSP
   Customer agrees to pay $80,000.00 incremental fees (invoiced July 1, 2026) for the 50 added seats and 6-month extension.
   Note: Standalone Selling Price for 50 seats (12 mos) + 100-seat 6-month extension is $125,000.00 - incremental pricing is below SSP.""",
        performance_obligations=[
            PerformanceObligation(
                id="core_saas",
                name="Core Enterprise SaaS (100 → 150 Seats)",
                pob_type="saas",
                contract_price=Decimal("100000.00"),
                standalone_selling_price=Decimal("100000.00"),
                distinct=True,
                recognition_pattern="over_time",
                start_date=date(2026, 1, 1),
                end_date=date(2026, 12, 31),
                source_quote="Core Enterprise SaaS (100 Seats @ $1,000/seat/yr): $100,000.00, invoiced January 1, 2026.",
            )
        ],
        billing_schedule=[
            BillingMilestone(
                invoice_date=date(2026, 1, 1),
                amount=Decimal("100000.00"),
                description="Initial 12-Month Enterprise SaaS Invoice",
                source_quote="Core Enterprise SaaS (100 Seats @ $1,000/seat/yr): $100,000.00, invoiced January 1, 2026.",
            )
        ],
        amendment=ContractAmendment(
            effective_date=date(2026, 7, 1),
            description="Add 50 seats + extend full term 6 months through 2027-06-30 below SSP",
            target_pob_id="core_saas",
            adds_distinct_goods_or_services=True,
            priced_at_ssp=False,
            incremental_consideration=Decimal("80000.00"),
            incremental_ssp=Decimal("125000.00"),
            new_end_date=date(2027, 6, 30),
            billing_date=date(2026, 7, 1),
            source_quote="Customer agrees to pay $80,000.00 incremental fees (invoiced July 1, 2026)... Standalone Selling Price... is $125,000.00 - incremental pricing is below SSP.",
        ),
        citations=[
            SourceCitation(
                field="Original Scope",
                section="Original Order",
                quote="100 Seats @ $1,000/seat/yr: $100,000.00, invoiced January 1, 2026.",
            ),
            SourceCitation(
                field="Modification Pricing vs. SSP",
                section="Amendment #1",
                quote="$80,000.00 incremental fees... Standalone Selling Price for 50 seats (12 mos) + 100-seat 6-month extension is $125,000.00",
            ),
        ],
    ),
}
