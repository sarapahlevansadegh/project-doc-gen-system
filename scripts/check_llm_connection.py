"""Check the connection to an OpenAI-compatible LLM endpoint, with and without the system proxy.

From the repo root:

    uv run --no-sync python scripts/check_llm_connection.py
    uv run --no-sync python scripts/check_llm_connection.py --sizes 3000,8000,15000,30000 --mode proxy --pause 8

Reads the endpoint from the shell or the repo's .env: DOCGEN_SRS_BASE_URL, DOCGEN_SRS_API_KEY,
DOCGEN_SRS_MODEL, or else ITERACOMPUTE_API_KEY, ITERACOMPUTE_MODEL (and optionally
DOCGEN_ITERACOMPUTE_BASE_URL). Costs next to nothing (max_tokens is 5). The key is never printed.

--sizes sends requests with prompts of those lengths in characters (a real SRS section is
up to 30000), to find the size where the server starts to refuse. --big is the same as
--sizes 30000. --mode proxy|direct|both chooses whether the system proxy is used.
--pause waits that many seconds between requests (a 429 means "too many requests").
"""
from __future__ import annotations

import argparse
import os
import re
import sys
import time
import urllib.request
from pathlib import Path

from dotenv import load_dotenv

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "backend"))
load_dotenv(ROOT / ".env", override=False)

import httpx  # noqa: E402
from services.openai_compatible_llm import endpoint_from_env  # noqa: E402


def mask(value: str) -> str:
    return re.sub(r"//[^@/]*@", "//***@", value)


def attempt(label: str, call, pause: float) -> None:
    start = time.monotonic()
    try:
        detail = call()
        print(f"    OK   {label} ({time.monotonic() - start:.1f}s) {detail}")
    except httpx.HTTPStatusError as exc:
        r = exc.response
        extra = f"Retry-After={r.headers.get('retry-after')}; " if r.headers.get("retry-after") else ""
        print(f"    FAIL {label} ({time.monotonic() - start:.1f}s) HTTP {r.status_code}; "
              f"{extra}server said: {' '.join(r.text.split())[:300]!r}")
    except Exception as exc:  # report every kind of failure
        print(f"    FAIL {label} ({time.monotonic() - start:.1f}s) {type(exc).__name__}: {str(exc)[:150]}")
    time.sleep(pause)


def run(trust_env: bool, base: str, key: str, model: str, sizes: list[int], pause: float) -> None:
    print(f"\n  trust_env={trust_env} ({'uses the system proxy' if trust_env else 'no proxy'})")
    headers = {"Authorization": f"Bearer {key}"}
    with httpx.Client(trust_env=trust_env, timeout=90.0, headers=headers) as client:
        def models():
            r = client.get(f"{base}/models")
            r.raise_for_status()
            ids = [m.get("id") for m in r.json().get("data", [])]
            return f"{len(ids)} models; your model listed: {model in ids}"

        def chat(prompt: str):
            def call():
                r = client.post(
                    f"{base}/chat/completions",
                    json={"model": model, "max_tokens": 5, "temperature": 0.0,
                          "messages": [{"role": "user", "content": prompt}]},
                )
                r.raise_for_status()
                return f"status {r.status_code}"
            return call

        attempt("GET  /models", models, pause)
        attempt("POST /chat/completions (tiny)", chat("Reply with OK."), pause)
        for n in sizes:
            attempt(f"POST /chat/completions ({n} chars)", chat("Say OK. " + "x " * (n // 2)), pause)


def main(sizes: list[int], mode: str, pause: float) -> int:
    try:
        endpoint = endpoint_from_env(any_provider=True)
    except ValueError as exc:
        print(exc)
        return 1
    if endpoint is None:
        print("No endpoint found. Set DOCGEN_SRS_BASE_URL, DOCGEN_SRS_API_KEY and "
              "DOCGEN_SRS_MODEL, or ITERACOMPUTE_API_KEY and ITERACOMPUTE_MODEL.")
        return 1
    base, key, model = endpoint["base_url"].rstrip("/"), endpoint["api_key"], endpoint["model"]

    print(f"Endpoint: {base}\nModel: {model}")
    proxies = urllib.request.getproxies()   # environment variables, plus the Windows setting
    print("System proxy:", {k: mask(v) for k, v in proxies.items()} or "none")
    if mode in ("proxy", "both"):
        run(True, base, key, model, sizes, pause)
    if mode in ("direct", "both"):
        run(False, base, key, model, sizes, pause)
    return 0


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[0])
    parser.add_argument("--big", action="store_true")
    parser.add_argument("--sizes", default="", help="comma-separated prompt lengths in characters")
    parser.add_argument("--mode", choices=("proxy", "direct", "both"), default="both")
    parser.add_argument("--pause", type=float, default=0.0)
    args = parser.parse_args()
    sizes = [int(x) for x in args.sizes.split(",") if x.strip()]
    if args.big and 30000 not in sizes:
        sizes.append(30000)
    sys.exit(main(sizes, args.mode, args.pause))
