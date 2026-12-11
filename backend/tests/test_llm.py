from __future__ import annotations

import json
from typing import Any

import httpx
import pytest

from helmos.agents import llm as llm_mod
from helmos.agents import run_agent
from helmos.agents.llm import LLMClient, LLMError
from helmos.config import get_settings

from .test_agents import ORDER, decisions


def _fake(content: Any, seen: list[dict[str, Any]]):  # type: ignore[no-untyped-def]
    def post(url: str, json: dict[str, Any], headers: dict[str, str], timeout: float) -> httpx.Response:
        seen.append({"url": url, "body": json, "headers": headers, "timeout": timeout})
        body = {"choices": [{"message": {"content": content}}], "usage": {"total_tokens": 42}}
        return httpx.Response(200, json=body, request=httpx.Request("POST", url))

    return post


def test_from_settings_reads_every_field(monkeypatch: pytest.MonkeyPatch) -> None:
    s = get_settings()
    monkeypatch.setattr(s, "llm_base_url", "http://llm.test/v1/")
    monkeypatch.setattr(s, "llm_api_key", "k")
    monkeypatch.setattr(s, "llm_timeout_s", 7.5)
    c = LLMClient.from_settings()
    assert c is not None and c.base_url == "http://llm.test/v1" and c.timeout == 7.5 and c.label.startswith("llm:")


def test_model_extraction_drives_order_intake(company, stock, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    seen: list[dict[str, Any]] = []
    out = {
        "customer": "Konkan",
        "po": "KR-77",
        "lines": [{"product": "Assam tea 500 g", "qty": 10}, {"product": "steel mug", "qty": 4}],
    }
    monkeypatch.setattr(llm_mod.httpx, "post", _fake(json.dumps(out), seen))
    client = LLMClient("http://llm.test/v1", "k", "m")
    res = run_agent(company.ctx(), "order_intake", ORDER, llm=client)
    assert decisions(res)[0] == ("o2c.create_sales_order", "executed")
    assert client.calls == 1 and client.tokens == 42
    sent = seen[0]["body"]["messages"][1]["content"]
    assert "9876543210" not in sent, "PII must be masked before it reaches a model"
    assert seen[0]["headers"]["Authorization"] == "Bearer k"


def test_bad_model_output_falls_back_to_rules(company, stock, monkeypatch: pytest.MonkeyPatch) -> None:  # type: ignore[no-untyped-def]
    monkeypatch.setattr(llm_mod.httpx, "post", _fake("not json", []))
    client = LLMClient("http://llm.test/v1", None, "m")
    with pytest.raises(LLMError):
        client.json("s", "u")
    res = run_agent(company.ctx(), "order_intake", ORDER, llm=client)
    assert decisions(res)[0] == ("o2c.create_sales_order", "executed")
