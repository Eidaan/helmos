"""A small, provider-neutral LLM client for any OpenAI-compatible chat endpoint.

Helmos runs fully without a model: every agent has a deterministic planner. When
``HELMOS_LLM_BASE_URL`` is set, agents that benefit from a model use it for extraction,
always on PII-masked text, and fall back to their rules if the call fails.
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

import httpx

from ..config import get_settings

log = logging.getLogger(__name__)


class LLMError(RuntimeError):
    pass


@dataclass
class LLMClient:
    base_url: str
    api_key: str | None
    model: str
    timeout: float = 30.0
    calls: int = 0
    tokens: int = 0

    @classmethod
    def from_settings(cls) -> LLMClient | None:
        s = get_settings()
        if not s.llm_base_url:
            return None
        return cls(s.llm_base_url.rstrip("/"), s.llm_api_key, s.llm_model, s.llm_timeout_s)

    @property
    def label(self) -> str:
        return f"llm:{self.model}"

    def json(self, system: str, user: str) -> dict[str, Any]:
        """Ask for a JSON object. Raises LLMError on transport or parse failure."""
        headers = {"Content-Type": "application/json"}
        if self.api_key:
            headers["Authorization"] = f"Bearer {self.api_key}"
        body = {
            "model": self.model,
            "temperature": 0,
            "response_format": {"type": "json_object"},
            "messages": [{"role": "system", "content": system}, {"role": "user", "content": user}],
        }
        try:
            r = httpx.post(f"{self.base_url}/chat/completions", json=body, headers=headers, timeout=self.timeout)
            r.raise_for_status()
            data = r.json()
        except (httpx.HTTPError, ValueError) as exc:
            raise LLMError(f"model call failed: {exc}") from exc
        self.calls += 1
        self.tokens += int(data.get("usage", {}).get("total_tokens", 0))
        try:
            content = data["choices"][0]["message"]["content"]
            out = json.loads(content)
        except (KeyError, IndexError, TypeError, json.JSONDecodeError) as exc:
            raise LLMError("model returned something that is not JSON") from exc
        if not isinstance(out, dict):
            raise LLMError("model returned JSON that is not an object")
        return out
