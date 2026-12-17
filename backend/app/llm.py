"""LLM service: Gemini keys first, keyless free pool behind them, then the
pipeline's local generator. Also owns JSON extraction helpers."""
from __future__ import annotations

import json
import re
from dataclasses import dataclass
from typing import Any

from .config import settings
from .free_pool import FreePool, FreePoolExhausted, PoolError
from .key_manager import (
    DbKeyRepo,
    GeminiKeyManager,
    NetworkError,
    NoKeysConfigured,
    PaidConsentRequired,
    QuotaExhausted,
)


class OfflineMode(Exception):
    """Raised when the backend runs in STUDIO_OFFLINE=1 mode."""


class NetworkUnavailable(Exception):
    def __init__(self, message: str, retry_after: float = 20.0) -> None:
        super().__init__(message)
        self.retry_after = retry_after


@dataclass
class LLMResult:
    text: str
    provider: str
    model: str
    key_id: str | None = None


def extract_json(text: str) -> Any:
    """Extract the first JSON object/array from a model answer."""
    if text is None:
        raise ValueError("empty answer")
    cleaned = text.strip()
    cleaned = re.sub(r"^```(?:json)?\s*", "", cleaned, flags=re.IGNORECASE)
    cleaned = re.sub(r"\s*```$", "", cleaned)
    try:
        return json.loads(cleaned)
    except Exception:
        pass
    # find first balanced {...} or [...]
    for start_char, end_char in (("{", "}"), ("[", "]")):
        start = cleaned.find(start_char)
        if start == -1:
            continue
        depth = 0
        in_str = False
        escape = False
        for i in range(start, len(cleaned)):
            ch = cleaned[i]
            if in_str:
                if escape:
                    escape = False
                elif ch == "\\":
                    escape = True
                elif ch == '"':
                    in_str = False
                continue
            if ch == '"':
                in_str = True
            elif ch == start_char:
                depth += 1
            elif ch == end_char:
                depth -= 1
                if depth == 0:
                    candidate = cleaned[start:i + 1]
                    try:
                        return json.loads(candidate)
                    except Exception:
                        break
    raise ValueError("No valid JSON found in model answer")


class LLMService:
    def __init__(self, key_manager: GeminiKeyManager | None = None, free_pool: FreePool | None = None) -> None:
        self.key_manager = key_manager or GeminiKeyManager(DbKeyRepo())
        self.free_pool = free_pool or FreePool()

    def complete(
        self,
        user_id: str,
        agent: str,
        prompt: str,
        *,
        system: str | None = None,
        json_mode: bool = False,
        temperature: float = 0.4,
        max_tokens: int | None = None,
    ) -> LLMResult:
        if settings.offline:
            raise OfflineMode("STUDIO_OFFLINE=1")
        gemini_error: str | None = None
        try:
            res = self.key_manager.generate(
                user_id, agent, prompt, system=system, json_mode=json_mode,
                temperature=temperature, max_tokens=max_tokens,
            )
            return LLMResult(text=res.text, provider="gemini", model=res.model, key_id=res.key_id)
        except NetworkError as exc:
            raise NetworkUnavailable(f"Gemini network error: {exc}", retry_after=20) from exc
        except (NoKeysConfigured, QuotaExhausted, PaidConsentRequired) as exc:
            gemini_error = str(exc)

        try:
            free = self.free_pool.complete(
                prompt, system=system, json_mode=json_mode, temperature=temperature, max_tokens=max_tokens
            )
            return LLMResult(text=free.text, provider=free.provider, model=free.model)
        except FreePoolExhausted as exc:
            detail = f"{gemini_error}; {exc}"
            if exc.network and not exc.quota:
                raise NetworkUnavailable(detail, retry_after=exc.retry_after) from exc
            raise QuotaExhausted(exc.retry_after, detail) from exc


_default_llm: LLMService | None = None


def get_llm() -> LLMService:
    global _default_llm
    if _default_llm is None:
        _default_llm = LLMService()
    return _default_llm
