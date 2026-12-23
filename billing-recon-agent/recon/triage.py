from __future__ import annotations

from decimal import Decimal
import json
import os
from typing import Literal

from .models import AiTriageSuggestion, ChargebeeInvoice, ReconciliationException

SYSTEM_PROMPT = """You are a senior Corporate Controller's reconciliation assistant.
You NEVER perform final accounting math or invent journal entry numbers.
Given an unstructured bank wire memo and a list of open Chargebee invoices, identify the most likely invoice IDs being paid and draft a concise, audit-ready explanation quoting the raw bank memo verbatim.
Return strict JSON matching:
{"matched_invoice_ids": ["CB-..."], "confidence_pct": 95, "reasoning": "..."}
"""


def triage_unapplied_wire_with_llm(
    wire_amount: Decimal,
    bank_memo: str,
    open_invoices: list[ChargebeeInvoice],
    provider: Literal["gemini", "openai", "anthropic"] = "gemini",
    api_key: str | None = None,
) -> AiTriageSuggestion:
    """Calls an LLM strictly to propose candidate invoice IDs from an unstructured bank memo,
    then ALWAYS verifies the Decimal sum deterministically before returning."""
    invoice_catalog = [
        {
            "invoice_id": inv.invoice_id,
            "customer_name": inv.customer_name,
            "invoice_date": str(inv.invoice_date),
            "amount_usd": f"{inv.invoice_amount:.2f}",
        }
        for inv in open_invoices
    ]
    user_payload = json.dumps(
        {
            "unapplied_wire_amount_usd": f"{wire_amount:.2f}",
            "raw_bank_memo": bank_memo,
            "open_chargebee_invoices": invoice_catalog,
        },
        indent=2,
    )

    if provider == "gemini":
        from google import genai
        from google.genai import types

        key = api_key or os.environ.get("GEMINI_API_KEY")
        if not key:
            raise ValueError("Missing GEMINI_API_KEY")
        client = genai.Client(api_key=key)
        resp = client.models.generate_content(
            model="gemini-2.5-flash",
            contents=user_payload,
            config=types.GenerateContentConfig(
                system_instruction=SYSTEM_PROMPT,
                response_mime_type="application/json",
                temperature=0.0,
            ),
        )
        raw_json = resp.text or "{}"
    elif provider == "openai":
        from openai import OpenAI

        key = api_key or os.environ.get("OPENAI_API_KEY")
        if not key:
            raise ValueError("Missing OPENAI_API_KEY")
        client = OpenAI(api_key=key)
        resp = client.chat.completions.create(
            model="gpt-4o-mini",
            temperature=0.0,
            response_format={"type": "json_object"},
            messages=[
                {"role": "system", "content": SYSTEM_PROMPT},
                {"role": "user", "content": user_payload},
            ],
        )
        raw_json = resp.choices[0].message.content or "{}"
    else:
        import anthropic

        key = api_key or os.environ.get("ANTHROPIC_API_KEY")
        if not key:
            raise ValueError("Missing ANTHROPIC_API_KEY")
        client = anthropic.Anthropic(api_key=key)
        msg = client.messages.create(
            model="claude-3-5-sonnet-latest",
            max_tokens=1024,
            temperature=0.0,
            system=SYSTEM_PROMPT,
            messages=[{"role": "user", "content": user_payload}],
        )
        raw_json = msg.content[0].text if msg.content else "{}"

    parsed = json.loads(raw_json)
    proposed_ids: list[str] = parsed.get("matched_invoice_ids", [])
    by_id = {inv.invoice_id: inv for inv in open_invoices}
    matched = [by_id[i] for i in proposed_ids if i in by_id]

    # Controls-first guard: NEVER accept an LLM match unless exact Decimal sum equals wire_amount
    verified_sum = sum((inv.invoice_amount for inv in matched), Decimal("0.00")).quantize(Decimal("0.01"))
    exact_match = verified_sum == wire_amount.quantize(Decimal("0.01")) and len(matched) > 0

    return AiTriageSuggestion(
        suggested_by_ai=True,
        confidence_pct=int(parsed.get("confidence_pct", 80)),
        matched_invoice_ids=[inv.invoice_id for inv in matched],
        deterministic_sum_verified=exact_match,
        bank_memo_quote=bank_memo,
        reasoning=str(parsed.get("reasoning", ""))
        + (
            f" [Deterministic check PASS: sum ${verified_sum:,.2f} == ${wire_amount:,.2f}.]"
            if exact_match
            else f" [BLOCKED: sum ${verified_sum:,.2f} != ${wire_amount:,.2f} — requires manual review.]"
        ),
    )


def draft_exception_audit_note(exc: ReconciliationException) -> str:
    return (
        f"[{exc.severity.upper()}] {exc.title} (${exc.variance_impact:,.2f}) — "
        f"{exc.summary} Evidence: Chargebee ({exc.evidence.chargebee}) | "
        f"Stripe ({exc.evidence.stripe}) | ERP ({exc.evidence.erp_gl})."
    )
