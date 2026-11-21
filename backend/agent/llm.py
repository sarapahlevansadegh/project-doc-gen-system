"""LLM provider abstraction layer.

Supports multiple providers selected via environment:

- anthropic
- groq
- openai
- ollama
- openrouter
- gemini
- iteracompute

API keys/URLs are loaded from environment settings.

The anthropic provider can also talk to an Anthropic-compatible gateway:
set ANTHROPIC_BASE_URL (without /v1) and ANTHROPIC_AUTH_TOKEN.
"""

from __future__ import annotations

import logging
import os
import time
from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from config import settings


logger = logging.getLogger(__name__)

LLMProvider = str

ANTHROPIC = "anthropic"
GROQ = "groq"
OPENAI = "openai"
OLLAMA = "ollama"
OPENROUTER = "openrouter"
GEMINI = "gemini"
ITERACOMPUTE = "iteracompute"

_ANTHROPIC_DEFAULT_BASE_URL = "https://api.anthropic.com"


_USER_AGENT = (
    "Mozilla/5.0 (Windows NT 10.0; Win64; x64) "
    "AppleWebKit/537.36 "
    "(KHTML, like Gecko) "
    "Chrome/120.0.0.0 Safari/537.36"
)


@dataclass
class GenerationResult:
    text: str


GenerateFn = Callable[[str, int, float], str]


def _provider_from_env() -> LLMProvider:
    return (
        os.getenv(
            "DOCGEN_LLM_PROVIDER",
            settings.llm_provider,
        )
        .lower()
        .strip()
    )


def _http_client():
    try:
        import httpx

        return httpx.Client(
            headers={
                "User-Agent": _USER_AGENT
            },
            timeout=httpx.Timeout(
                120.0,
                connect=15.0,
            ),
        )

    except ImportError:
        return None


def _anthropic_text(response: Any) -> str:
    """Join all text blocks of an Anthropic response.

    The response content is a list of blocks (text, thinking, ...).
    Blocks without text are skipped. An empty result is an error, so it
    never silently flows into document generation.
    """

    parts = [
        block.text
        for block in (response.content or [])
        if isinstance(getattr(block, "text", None), str)
    ]

    text = "".join(parts).strip()

    if not text:
        raise RuntimeError(
            "Anthropic response contained no text "
            f"(stop_reason={getattr(response, 'stop_reason', None)})"
        )

    return text


class LLMClient:

    def __init__(
        self,
        provider: LLMProvider | None = None,
        model: str | None = None,
        generate_fn: GenerateFn | None = None,
    ):

        self.provider = provider or _provider_from_env()

        self.model = (
            model
            or self._default_model()
        )

        self._generate_fn = generate_fn
        self._client: Any = None


    def _default_model(self) -> str:

        models = {

            GROQ: (
                "DOCGEN_GROQ_MODEL",
                "llama-3.3-70b-versatile",
            ),

            OPENAI: (
                "DOCGEN_OPENAI_MODEL",
                "gpt-4o-mini",
            ),

            OLLAMA: (
                "DOCGEN_OLLAMA_MODEL",
                "llama3.1",
            ),

            OPENROUTER: (
                "DOCGEN_OPENROUTER_MODEL",
                "google/gemini-2.5-pro",
            ),

            GEMINI: (
                "DOCGEN_LLM_MODEL",
                "gemini-2.5-flash",
            ),

            ANTHROPIC: (
                "DOCGEN_ANTHROPIC_MODEL",
                "claude-3-5-sonnet-20241022",
            ),

            ITERACOMPUTE: (
               
               "ITERACOMPUTE_MODEL",
               "qwen/qwen3.8-27b",

),



        }


        if self.provider not in models:
            raise ValueError(
                f"Unsupported LLM provider: {self.provider}"
            )


        env_name, default = models[self.provider]


        return os.getenv(
            env_name,
            default,
        )


    def _get_client(self):

        if self._client is not None:
            return self._client


        http_client = _http_client()


        if self.provider == GROQ:

            from groq import Groq

            self._client = Groq(
                api_key=settings.groq_api_key,
                http_client=http_client,
            )


        elif self.provider == OPENAI:

            from openai import OpenAI

            self._client = OpenAI(
                api_key=settings.openai_api_key,
                http_client=http_client,
            )


        elif self.provider == OLLAMA:

            from openai import OpenAI

            self._client = OpenAI(
                base_url=settings.ollama_url,
                api_key="ollama",
                http_client=http_client,
            )


        elif self.provider == OPENROUTER:

            from openai import OpenAI

            self._client = OpenAI(
                base_url=(
                    "https://openrouter.ai/api/v1"
                ),
                api_key=settings.openrouter_api_key,
                http_client=http_client,
            )


        elif self.provider == GEMINI:

            from openai import OpenAI

            self._client = OpenAI(
                base_url=(
                    "https://generativelanguage.googleapis.com/v1beta/openai/"
                ),
                api_key=settings.gemini_api_key,
                http_client=http_client,
            )

        elif self.provider == ITERACOMPUTE:

              from openai import OpenAI

              self._client = OpenAI(
                 base_url=settings.iteracompute_base_url,
                 api_key=settings.iteracompute_api_key,
                 http_client=http_client,
    )



        elif self.provider == ANTHROPIC:

            from anthropic import Anthropic

            kwargs: dict[str, Any] = {
                "http_client": http_client,
                # Always explicit: the SDK would otherwise read
                # ANTHROPIC_BASE_URL from the environment, and an
                # empty value there would break the URL.
                "base_url": (
                    settings.anthropic_base_url
                    or _ANTHROPIC_DEFAULT_BASE_URL
                ),
            }

            if settings.anthropic_auth_token:
                # Gateway mode: Authorization: Bearer <token>
                kwargs["auth_token"] = settings.anthropic_auth_token
            else:
                # Direct Anthropic API: x-api-key header
                kwargs["api_key"] = settings.anthropic_api_key

            self._client = Anthropic(**kwargs)


        else:
            raise ValueError(
                f"Unsupported provider {self.provider}"
            )


        return self._client



    def _generate_ollama_native(
        self,
        prompt: str,
        max_tokens: int,
        temperature: float,
    ) -> str:
        """One call to Ollama's native /api/chat.

        The OpenAI-compatible endpoint cannot switch "thinking" off or set the
        context size. A thinking model can spend the whole token budget before
        it answers, and a small default context silently cuts long prompts.
        """

        import httpx

        base = settings.ollama_url.rstrip("/")

        if base.endswith("/v1"):
            base = base[: -len("/v1")]

        payload = {
            "model": self.model,
            "messages": [{"role": "user", "content": prompt}],
            "stream": False,
            "think": settings.ollama_think,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
                "num_ctx": settings.ollama_num_ctx,
            },
        }

        started = time.monotonic()

        response = httpx.post(
            f"{base}/api/chat",
            json=payload,
            timeout=httpx.Timeout(
                float(settings.llm_timeout_seconds),
                connect=15.0,
            ),
        )
        response.raise_for_status()

        data = response.json()
        text = ((data.get("message") or {}).get("content") or "").strip()

        logger.info(
            "ollama %s: %.1fs, prompt_tokens=%s, output_tokens=%s",
            self.model,
            time.monotonic() - started,
            data.get("prompt_eval_count"),
            data.get("eval_count"),
        )

        return text


    def generate(
        self,
        prompt: str,
        max_tokens: int = 2000,
        temperature: float = 0.3,
    ) -> str:


        if self._generate_fn:
            return self._generate_fn(
                prompt,
                max_tokens,
                temperature,
            )


        if self.provider == OLLAMA and settings.ollama_native_api:
            return self._generate_ollama_native(
                prompt,
                max_tokens,
                temperature,
            )


        client = self._get_client()


        OPENAI_STYLE_PROVIDERS = {
            GROQ,
            OPENAI,
            OLLAMA,
            OPENROUTER,
            GEMINI,
            ITERACOMPUTE,
        }


        if self.provider in OPENAI_STYLE_PROVIDERS:

            response = client.chat.completions.create(
                model=self.model,
                messages=[
                    {
                        "role": "user",
                        "content": prompt,
                    }
                ],
                max_tokens=max_tokens,
                temperature=temperature,
            )


            return (
                response
                .choices[0]
                .message
                .content
                .strip()
            )


        response = client.messages.create(
            model=self.model,
            max_tokens=max_tokens,
            temperature=temperature,
            messages=[
                {
                    "role": "user",
                    "content": prompt,
                }
            ],
        )


        _log_anthropic_usage(response)
        return _anthropic_text(response)

    def generate_cached(
        self,
        prefix: str,
        suffix: str,
        max_tokens: int = 2000,
        temperature: float = 0.3,
    ) -> str:
        """Like generate(prefix + suffix), but marks the prefix for prompt caching.

        Put the text that repeats across calls in `prefix` and what changes in `suffix`.
        Only the anthropic provider caches; every other provider (and a custom generate_fn)
        gets the plain concatenated prompt. DOCGEN_PROMPT_CACHE=0 turns caching off.
        """
        if (
            self._generate_fn
            or self.provider != ANTHROPIC
            or os.environ.get("DOCGEN_PROMPT_CACHE", "1") == "0"
        ):
            return self.generate(prefix + suffix, max_tokens, temperature)

        response = self._get_client().messages.create(
            model=self.model,
            max_tokens=max_tokens,
            temperature=temperature,
            messages=[
                {
                    "role": "user",
                    "content": [
                        {
                            "type": "text",
                            "text": prefix,
                            "cache_control": {"type": "ephemeral"},
                        },
                        {"type": "text", "text": suffix},
                    ],
                }
            ],
        )
        _log_anthropic_usage(response)
        return _anthropic_text(response)


def _log_anthropic_usage(response: Any) -> None:
    """Log token counts so the real cost of each call can be measured."""
    usage = getattr(response, "usage", None)
    if usage is None:
        return
    logger.info(
        "anthropic usage: input=%s output=%s cache_write=%s cache_read=%s",
        getattr(usage, "input_tokens", None),
        getattr(usage, "output_tokens", None),
        getattr(usage, "cache_creation_input_tokens", None),
        getattr(usage, "cache_read_input_tokens", None),
    )


def get_llm_client(
    generate_fn: GenerateFn | None = None,
) -> LLMClient:

    return LLMClient(
        generate_fn=generate_fn
    )
