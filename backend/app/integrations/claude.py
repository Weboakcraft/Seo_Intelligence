"""Claude (Anthropic Messages API). All prompts are built server-side; the key never reaches the browser."""
from __future__ import annotations

import json
import re

from ..errors import ProviderError
from .base import ProviderClient, load_credentials

API_URL = "https://api.anthropic.com/v1/messages"
API_VERSION = "2023-06-01"


class Claude(ProviderClient):
    provider = "claude"
    timeout = 180.0
    max_attempts = 3

    def __init__(self, db, *, require_tested: bool = True):
        super().__init__(db)
        creds = load_credentials(db, "claude", require_tested=require_tested)
        self.api_key = creds["api_key"]
        self.model = creds.get("model") or "claude-sonnet-5-5"

    def complete(self, system: str, messages: list[dict], *, max_tokens: int = 4000, temperature: float = 0.3) -> str:
        r = self.request(
            "POST", API_URL, endpoint_label="claude/messages",
            headers={"x-api-key": self.api_key, "anthropic-version": API_VERSION, "content-type": "application/json"},
            json={"model": self.model, "max_tokens": max_tokens, "system": system, "messages": messages,
                  "temperature": temperature},
            units_fn=lambda resp: sum((resp.json().get("usage") or {}).get(k, 0) for k in ("input_tokens", "output_tokens")),
        )
        j = r.json()
        parts = [c.get("text", "") for c in j.get("content", []) if c.get("type") == "text"]
        if not parts:
            raise ProviderError("claude", f"Empty response (stop_reason={j.get('stop_reason')}).")
        return "".join(parts)

    def complete_json(self, system: str, prompt: str, *, max_tokens: int = 6000) -> dict:
        sys = system + "\n\nRespond with one valid JSON object only. No markdown fences, no commentary."
        text = self.complete(sys, [{"role": "user", "content": prompt}], max_tokens=max_tokens)
        try:
            return extract_json(text)
        except ValueError:
            text2 = self.complete(sys, [{"role": "user", "content": prompt},
                                        {"role": "assistant", "content": text[:20000]},
                                        {"role": "user", "content": "That was not valid JSON. Return the same content as one valid JSON object only."}],
                                  max_tokens=max_tokens)
            return extract_json(text2)

    def test(self) -> str:
        out = self.complete("You are a connection test.", [{"role": "user", "content": "Reply with the word OK."}],
                            max_tokens=5, temperature=0)
        return f"Claude OK — model {self.model} replied '{out.strip()[:20]}'."


def extract_json(text: str) -> dict:
    t = text.strip()
    t = re.sub(r"^```(?:json)?\s*|\s*```$", "", t)
    try:
        return json.loads(t)
    except json.JSONDecodeError:
        pass
    start, end = t.find("{"), t.rfind("}")
    if start != -1 and end > start:
        try:
            return json.loads(t[start:end + 1])
        except json.JSONDecodeError:
            pass
    raise ValueError("No valid JSON object in model output")
