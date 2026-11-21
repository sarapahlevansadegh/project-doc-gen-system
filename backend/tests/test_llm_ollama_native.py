"""Tests for the native Ollama call (thinking off, explicit context size)."""
from __future__ import annotations

from types import SimpleNamespace

import pytest
from agent.llm import LLMClient
from config import settings


class _FakeResponse:
    def __init__(self, body):
        self._body = body

    def raise_for_status(self):
        return None

    def json(self):
        return self._body


@pytest.fixture
def calls(monkeypatch):
    seen = SimpleNamespace(url=None, payload=None, timeout=None)

    def fake_post(url, json=None, timeout=None):
        seen.url, seen.payload, seen.timeout = url, json, timeout
        return _FakeResponse(
            {
                "message": {"content": "  hello  "},
                "prompt_eval_count": 12,
                "eval_count": 3,
            }
        )

    monkeypatch.setattr("httpx.post", fake_post)
    monkeypatch.setattr(settings, "ollama_url", "http://10.0.0.5:11434/v1")
    monkeypatch.setattr(settings, "ollama_native_api", True)
    monkeypatch.setattr(settings, "ollama_think", False)
    monkeypatch.setattr(settings, "ollama_num_ctx", 8192)
    monkeypatch.setattr(settings, "llm_timeout_seconds", 321)
    return seen


def test_native_call_turns_thinking_off_and_sets_context(calls):
    text = LLMClient(provider="ollama", model="qwen3.5:27b").generate("hi", 500, 0.1)

    assert text == "hello"
    assert calls.url == "http://10.0.0.5:11434/api/chat"
    assert calls.payload["model"] == "qwen3.5:27b"
    assert calls.payload["think"] is False
    assert calls.payload["stream"] is False
    assert calls.payload["options"] == {
        "temperature": 0.1,
        "num_predict": 500,
        "num_ctx": 8192,
    }
    assert calls.timeout.read == 321


def test_missing_content_returns_empty_text(monkeypatch, calls):
    monkeypatch.setattr(
        "httpx.post", lambda url, json=None, timeout=None: _FakeResponse({"message": {}})
    )

    assert LLMClient(provider="ollama", model="m").generate("hi", 10, 0.0) == ""


def test_native_call_is_off_by_default_for_other_providers(monkeypatch, calls):
    monkeypatch.setattr(settings, "ollama_native_api", False)

    client = LLMClient(provider="ollama", model="m")
    client._client = SimpleNamespace(
        chat=SimpleNamespace(
            completions=SimpleNamespace(
                create=lambda **kw: SimpleNamespace(
                    choices=[SimpleNamespace(message=SimpleNamespace(content=" ok "))]
                )
            )
        )
    )

    assert client.generate("hi", 10, 0.0) == "ok"
    assert calls.url is None
