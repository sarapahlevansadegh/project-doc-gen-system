"""Thin client for any OpenAI-compatible chat endpoint (most free LLM APIs).

Used by scripts/generate_srs.py when DOCGEN_SRS_BASE_URL is set, so a new
provider needs only a base URL, a key and a model name. It has the same
``generate(prompt, max_tokens, temperature) -> str`` shape as
agent.llm.LLMClient and leaves agent/llm.py untouched.

Free tiers have low rate limits: ``min_interval`` spaces the calls and the
SDK retries 429 answers with backoff.
"""
from __future__ import annotations

import os
import time
from collections.abc import Mapping

ITERACOMPUTE_DEFAULT_BASE = "https://api.iteracompute.com/v1"


def _need(env: Mapping[str, str], base_url: str, key_var: str, model_var: str) -> dict:
    missing = [v for v in (key_var, model_var) if not env.get(v)]
    if missing:
        raise ValueError(f"missing in the environment or .env: {', '.join(missing)}")
    return {"base_url": base_url, "api_key": env[key_var], "model": env[model_var]}


def endpoint_from_env(
    env: Mapping[str, str] | None = None, any_provider: bool = False
) -> dict | None:
    """Settings of the OpenAI-compatible endpoint to use, or None for the project's LLMClient.

    1. DOCGEN_SRS_BASE_URL (+ DOCGEN_SRS_API_KEY, DOCGEN_SRS_MODEL): any provider.
    2. The project provider is "iteracompute" (DOCGEN_LLM_PROVIDER or LLM_PROVIDER):
       DOCGEN_ITERACOMPUTE_BASE_URL (optional), ITERACOMPUTE_API_KEY, ITERACOMPUTE_MODEL.
    ``any_provider`` also accepts the IteraCompute variables when the provider is another one
    (used by the connection check).
    """
    env = os.environ if env is None else env
    if env.get("DOCGEN_SRS_BASE_URL"):
        return _need(env, env["DOCGEN_SRS_BASE_URL"], "DOCGEN_SRS_API_KEY", "DOCGEN_SRS_MODEL")
    provider = (env.get("DOCGEN_LLM_PROVIDER") or env.get("LLM_PROVIDER") or "").strip().lower()
    if provider == "iteracompute" or (any_provider and env.get("ITERACOMPUTE_API_KEY")):
        base = env.get("DOCGEN_ITERACOMPUTE_BASE_URL") or ITERACOMPUTE_DEFAULT_BASE
        return _need(env, base, "ITERACOMPUTE_API_KEY", "ITERACOMPUTE_MODEL")
    return None


class OpenAICompatibleLLM:
    def __init__(
        self,
        base_url: str,
        api_key: str,
        model: str,
        timeout: float = 180.0,
        max_retries: int = 5,
        min_interval: float = 0.0,
        client=None,
    ):
        self.provider = base_url
        self.model = model
        self._min_interval = min_interval
        self._last_call: float | None = None
        if client is None:
            from openai import OpenAI

            client = OpenAI(
                base_url=base_url, api_key=api_key,
                timeout=timeout, max_retries=max_retries,
            )
        self._client = client

    def generate(self, prompt: str, max_tokens: int = 4000, temperature: float = 0.0) -> str:
        if self._last_call is not None:
            wait = self._min_interval - (time.monotonic() - self._last_call)
            if wait > 0:
                time.sleep(wait)
        response = self._client.chat.completions.create(
            model=self.model,
            messages=[{"role": "user", "content": prompt}],
            max_tokens=max_tokens,
            temperature=temperature,
        )
        self._last_call = time.monotonic()
        choice = response.choices[0]
        if not choice.message.content:
            raise RuntimeError(f"empty reply (finish_reason={choice.finish_reason})")
        return choice.message.content
