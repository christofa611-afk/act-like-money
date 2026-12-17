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


def chat_json(system: str, user: str, llm_cfg: dict, timeout: int = 120) -> tuple[dict, str]:
    """Return (parsed_json, provider_name)."""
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
        if prov.get("json_mode"):
            body["response_format"] = {"type": "json_object"}
        for attempt in range(2):
            try:
                resp = requests.post(
                    prov["base_url"].rstrip("/") + "/chat/completions",
                    headers={"Authorization": f"Bearer {key}", "Content-Type": "application/json"},
                    json=body, timeout=timeout,
                )
                if resp.status_code == 429:
                    wait = int(resp.headers.get("retry-after", "20"))
                    time.sleep(min(wait, 60))
                    continue
                resp.raise_for_status()
                content = resp.json()["choices"][0]["message"]["content"]
                return _extract_json(content), prov["name"]
            except Exception as exc:  # noqa: BLE001 - any failure -> next attempt/provider
                errors.append(f"{prov['name']}#{attempt}: {str(exc)[:200]}")
                time.sleep(3)
    raise LLMError("all LLM providers failed: " + " | ".join(errors))
