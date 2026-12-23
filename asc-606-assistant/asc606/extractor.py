from __future__ import annotations

import json
import os
import urllib.request
from typing import Literal

from .models import ContractExtraction

SYSTEM_PROMPT = """You are a senior technical accounting extraction assistant supporting a Corporate Controller.
Your ONLY job is to read a customer contract / Order Form / Amendment and extract structured terms into strict JSON matching the provided schema.

RULES:
1. NEVER calculate revenue schedules, monthly proration, or journal entries. Extract contractual inputs only.
2. Include exact verbatim source_quote excerpts from the contract for every obligation, billing milestone, amendment, and special clause.
3. For third-party / pass-through hardware or partner items, populate principal_agent indicators accurately (primary_fulfillment_responsibility, inventory_risk, pricing_discretion).
4. Flag termination-for-convenience clauses, renewal discounts >= 20% (potential material rights), and SLA credit caps explicitly.
5. Return ONLY valid JSON (no markdown fences) conforming to the schema.
"""


def extract_text_from_pdf_bytes(pdf_bytes: bytes) -> str:
    """Extract plain text from uploaded PDF bytes using pypdf (optional dependency)."""
    try:
        import io
        from pypdf import PdfReader
    except ImportError as exc:
        raise RuntimeError(
            "PDF extraction requires 'pypdf'. Install with `pip install pypdf` or paste plain text."
        ) from exc

    reader = PdfReader(io.BytesIO(pdf_bytes))
    pages = [page.extract_text() or "" for page in reader.pages]
    return "\n\n".join(pages).strip()


def _strip_json_fences(raw: str) -> str:
    text = raw.strip()
    if text.startswith("```"):
        lines = text.splitlines()
        if lines and lines[0].startswith("```"):
            lines = lines[1:]
        if lines and lines[-1].strip() == "```":
            lines = lines[:-1]
        text = "\n".join(lines).strip()
    return text


def _call_openai(prompt: str, api_key: str, model: str) -> str:
    payload = {
        "model": model,
        "temperature": 0,
        "response_format": {"type": "json_object"},
        "messages": [
            {"role": "system", "content": SYSTEM_PROMPT},
            {"role": "user", "content": prompt},
        ],
    }
    req = urllib.request.Request(
        "https://api.openai.com/v1/chat/completions",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "Authorization": f"Bearer {api_key}",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["choices"][0]["message"]["content"]


def _call_anthropic(prompt: str, api_key: str, model: str) -> str:
    payload = {
        "model": model,
        "max_tokens": 4096,
        "temperature": 0,
        "system": SYSTEM_PROMPT,
        "messages": [{"role": "user", "content": prompt}],
    }
    req = urllib.request.Request(
        "https://api.anthropic.com/v1/messages",
        data=json.dumps(payload).encode("utf-8"),
        headers={
            "x-api-key": api_key,
            "anthropic-version": "2023-06-01",
            "Content-Type": "application/json",
        },
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["content"][0]["text"]


def _call_gemini(prompt: str, api_key: str, model: str) -> str:
    payload = {
        "system_instruction": {"parts": [{"text": SYSTEM_PROMPT}]},
        "contents": [{"role": "user", "parts": [{"text": prompt}]}],
        "generationConfig": {
            "temperature": 0,
            "responseMimeType": "application/json",
        },
    }
    url = f"https://generativelanguage.googleapis.com/v1beta/models/{model}:generateContent?key={api_key}"
    req = urllib.request.Request(
        url,
        data=json.dumps(payload).encode("utf-8"),
        headers={"Content-Type": "application/json"},
        method="POST",
    )
    with urllib.request.urlopen(req, timeout=60) as resp:
        data = json.loads(resp.read().decode("utf-8"))
    return data["candidates"][0]["content"]["parts"][0]["text"]


def extract_contract_with_llm(
    contract_text: str,
    provider: Literal["gemini", "openai", "anthropic"] = "gemini",
    api_key: str | None = None,
    model: str | None = None,
) -> ContractExtraction:
    """Provider-agnostic LLM contract extraction validated strictly through Pydantic."""
    env_map = {
        "gemini": ("GEMINI_API_KEY", "gemini-2.5-flash"),
        "openai": ("OPENAI_API_KEY", "gpt-4.1-mini"),
        "anthropic": ("ANTHROPIC_API_KEY", "claude-sonnet-4-20250514"),
    }
    env_var, default_model = env_map[provider]
    key = api_key or os.environ.get(env_var)
    if not key:
        raise ValueError(f"Missing API key for provider '{provider}'. Set {env_var} or pass api_key.")

    chosen_model = model or default_model
    schema_json = json.dumps(ContractExtraction.model_json_schema(), indent=2)
    user_prompt = (
        f"Extract the following contract into JSON strictly matching this JSON Schema:\n"
        f"{schema_json}\n\n"
        f"CONTRACT TEXT:\n{contract_text}"
    )

    if provider == "openai":
        raw = _call_openai(user_prompt, key, chosen_model)
    elif provider == "anthropic":
        raw = _call_anthropic(user_prompt, key, chosen_model)
    else:
        raw = _call_gemini(user_prompt, key, chosen_model)

    parsed = json.loads(_strip_json_fences(raw))
    parsed["raw_contract_text"] = contract_text
    return ContractExtraction.model_validate(parsed)
