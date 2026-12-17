"""Free-tier LLM client with provider fallback (OpenAI-compatible chat API).

Providers come from config/settings.json -> llm.providers and are tried in
order. A provider is skipped when its API key env var is empty. Any HTTP
error, 429, timeout or non-JSON reply moves on to the next provider.
"""
from __future__ import annotations

import json
import os
import re
import time

import requests


class LLMError(RuntimeError):
    pass


def _extract_json(text: str) -> dict:
    text = text.strip()
    text = re.sub(r"^```(?:json)?\s*|\s*```$", "", text)
    start, end = text.find("{"), text.rfind("}")
    if start == -1 or end == -1:
        raise ValueError("no JSON object in reply")
    return json.loads(text[start:end + 1])


def chat_json(system: str, user: str, llm_cfg: dict, timeout: int = 180,
              strict_schema: dict | None = None) -> tuple[dict, str]:
    """Return (parsed_json, provider_name). Providers with "structured": true get strict JSON-schema output."""
    errors = []
    for prov in llm_cfg["providers"]:
        key = os.environ.get(prov["api_key_env"], "")
        model = prov.get("model") or os.environ.get(prov.get("model_env", ""), "")
        if not key or not model:
            errors.append(f"{prov['name']}: not configured")
            continue
        body = {
            "model": model,
            "temperature": llm_cfg.get("temperature", 0.8),
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        if llm_cfg.get("max_tokens"):
            body["max_completion_tokens"] = llm_cfg["max_tokens"]
        if prov.get("structured") and strict_schema:
            body["response_format"] = {"type": "json_schema", "json_schema": {
                "name": "act_like_money_post", "strict": True, "schema": strict_schema}}
        elif prov.get("json_mode") or prov.get("structured"):
            body["response_format"] = {"type": "json_object"}
        for attempt in range(4):
            try:
                resp = requests.post(
                    prov["base_url"].rstrip("/") + "/chat/completions",
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    json=body, timeout=timeout,
                )
                if resp.status_code == 429:  # free-tier tokens-per-minute limit: wait it out
                    wait = float(resp.headers.get("retry-after", "30") or 30)
                    errors.append(f"{prov['name']}: rate limited, waited {min(wait, 65):.0f}s")
                    time.sleep(min(wait, 65) + 1)
                    continue
                if resp.status_code == 400 and body.get("response_format", {}).get("type") == "json_schema":
                    # strict decoding rejected the draft: retry this provider once in plain JSON mode
                    errors.append(f"{prov['name']}: strict schema rejected, retrying in JSON mode")
                    body["response_format"] = {"type": "json_object"}
                    continue
                if resp.status_code >= 400:
                    raise LLMError(f"HTTP {resp.status_code}: {resp.text[:300]}")
                content = resp.json()["choices"][0]["message"]["content"]
                return _extract_json(content), prov["name"]
            except Exception as exc:  # noqa: BLE001 - any failure -> next attempt/provider
                errors.append(f"{prov['name']}#{attempt}: {str(exc)[:200]}")
                time.sleep(3)
    raise LLMError("all LLM providers failed: " + " | ".join(errors))
