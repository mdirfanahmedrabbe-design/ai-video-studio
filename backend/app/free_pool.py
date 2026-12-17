"""Keyless free model pool that sits behind Gemini as a fallback.

Providers (all keyless free tiers, in order):
  * pollinations  - https://text.pollinations.ai (OpenAI-compatible)
  * kilo          - Kilo Gateway free models (kilo-auto/free, ...)
  * ovhcloud      - OVHcloud AI Endpoints public demo

Never claimed as "unlimited free": each provider has its own quota and usage
policy. When every provider is rate limited the caller pauses the job
(PAUSED_QUOTA) or fails on network errors, and the job resumes later.
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from typing import Any

from .config import settings


class PoolError(Exception):
    def __init__(self, message: str, *, status: int | None = None, quota: bool = False,
                 network: bool = False, retry_after: float = 30.0) -> None:
        super().__init__(message)
        self.status = status
        self.quota = quota
        self.network = network
        self.retry_after = retry_after


class FreePoolExhausted(Exception):
    def __init__(self, message: str, *, quota: bool, network: bool, retry_after: float) -> None:
        super().__init__(message)
        self.quota = quota
        self.network = network
        self.retry_after = max(5.0, float(retry_after))


@dataclass
class FreeResult:
    text: str
    provider: str
    model: str
    raw: dict[str, Any] = field(default_factory=dict)


def _post_json(url: str, payload: dict[str, Any], headers: dict[str, str] | None = None, timeout: float | None = None) -> tuple[int, Any, str]:
    import httpx

    try:
        with httpx.Client(timeout=timeout or settings.http_timeout) as client:
            resp = client.post(url, json=payload, headers=headers or {})
    except httpx.HTTPError as exc:
        raise PoolError(f"network error: {exc}", network=True, retry_after=20) from exc
    body = resp.text or ""
    data: Any = None
    try:
        data = resp.json()
    except Exception:
        pass
    return resp.status_code, data, body


def _openai_messages(prompt: str, system: str | None) -> list[dict[str, str]]:
    msgs: list[dict[str, str]] = []
    if system:
        msgs.append({"role": "system", "content": system})
    msgs.append({"role": "user", "content": prompt})
    return msgs


def _raise_for_status(status: int, body: str, provider: str) -> None:
    if status == 200:
        return
    lowered = (body or "").lower()
    if status in (429, 402, 503) or "rate limit" in lowered or "quota" in lowered or "too many requests" in lowered:
        raise PoolError(f"{provider}: HTTP {status} rate limited", status=status, quota=True, retry_after=45)
    raise PoolError(f"{provider}: HTTP {status} {body[:160]}", status=status, retry_after=20)


class FreePool:
    def __init__(self, providers: list[str] | None = None, require_json_provider: str | None = None) -> None:
        self.providers = list(providers if providers is not None else settings.llm_free_pool)
        self.last_errors: list[str] = []

    def available(self) -> list[str]:
        return [p for p in self.providers if p in ("pollinations", "kilo", "ovhcloud")]

    def complete(self, prompt: str, *, system: str | None = None, json_mode: bool = False,
                 temperature: float = 0.4, max_tokens: int | None = None) -> FreeResult:
        self.last_errors = []
        quota = False
        network = False
        retry_after = 30.0
        for name in self.available():
            try:
                fn = getattr(self, f"_call_{name}")
                return fn(prompt, system, json_mode, temperature, max_tokens)
            except PoolError as exc:
                self.last_errors.append(str(exc))
                quota = quota or exc.quota
                network = network or exc.network
                retry_after = max(retry_after, exc.retry_after)
                continue
        if not self.last_errors:
            self.last_errors.append("no free providers enabled")
        raise FreePoolExhausted(
            "Free fallback pool failed: " + "; ".join(self.last_errors[-3:]),
            quota=quota,
            network=network and not quota,
            retry_after=retry_after,
        )

    # ------------------------------------------------------------ providers
    def _call_pollinations(self, prompt: str, system: str | None, json_mode: bool,
                           temperature: float, max_tokens: int | None) -> FreeResult:
        payload: dict[str, Any] = {
            "model": settings.pollinations_text_model,
            "messages": _openai_messages(prompt, system),
            "temperature": temperature,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        if json_mode:
            payload["response_format"] = {"type": "json_object"}
        status, data, body = _post_json(settings.pollinations_text_url, payload)
        _raise_for_status(status, body, "pollinations")
        try:
            text = data["choices"][0]["message"]["content"]
        except Exception as exc:
            raise PoolError(f"pollinations: unexpected response shape", status=status, retry_after=20) from exc
        return FreeResult(text=str(text), provider="pollinations", model=str(data.get("model", "openai")))

    def _call_kilo(self, prompt: str, system: str | None, json_mode: bool,
                   temperature: float, max_tokens: int | None) -> FreeResult:
        last: PoolError | None = None
        for model in settings.kilo_free_models:
            payload: dict[str, Any] = {
                "model": model,
                "messages": _openai_messages(prompt, system),
                "temperature": temperature,
            }
            if max_tokens:
                payload["max_tokens"] = max_tokens
            try:
                status, data, body = _post_json(settings.kilo_gateway_url, payload, timeout=min(settings.http_timeout, 30))
                _raise_for_status(status, body, f"kilo/{model}")
                text = data["choices"][0]["message"]["content"]
                return FreeResult(text=str(text), provider="kilo", model=model)
            except PoolError as exc:
                last = exc
                if exc.network:
                    break
                continue
            except Exception as exc:
                last = PoolError(f"kilo/{model}: bad response", retry_after=20)
                continue
        raise last or PoolError("kilo: no free model available", retry_after=20)

    def _call_ovhcloud(self, prompt: str, system: str | None, json_mode: bool,
                       temperature: float, max_tokens: int | None) -> FreeResult:
        payload: dict[str, Any] = {
            "model": settings.ovh_model,
            "messages": _openai_messages(prompt, system),
            "temperature": temperature,
        }
        if max_tokens:
            payload["max_tokens"] = max_tokens
        status, data, body = _post_json(settings.ovh_url, payload, timeout=min(settings.http_timeout, 30))
        _raise_for_status(status, body, "ovhcloud")
        try:
            text = data["choices"][0]["message"]["content"]
        except Exception as exc:
            raise PoolError("ovhcloud: unexpected response shape", status=status, retry_after=20) from exc
        return FreeResult(text=str(text), provider="ovhcloud", model=settings.ovh_model)


def now_s() -> float:
    return time.time()
