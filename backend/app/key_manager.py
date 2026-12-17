"""Gemini key manager: multiple keys, per-key status, per-agent model
selection, cooldowns, retries, usage counts and paid-tier consent.

Key rules
---------
* API keys are encrypted at rest and never returned to clients in clear text.
* 429            -> key goes to COOLDOWN until Retry-After (or default), try next key/model.
* 401/403        -> key is marked INVALID.
* 5xx            -> wait (Retry-After or backoff) and retry, then try the next key.
* 400/404 model  -> model is dropped from that key and the next model/key is tried.
* Paid tier use  -> blocked unless the owner enabled the explicit consent toggle.
"""
from __future__ import annotations

import json
import re
import time
import uuid
from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Callable, Protocol

from .security import decrypt_secret, encrypt_secret, mask_key

AGENTS = ("research", "script", "scene", "visual", "quality", "orchestrator")
DEFAULT_MODEL = "gemini-2.5-flash"
DEFAULT_FREE_MODELS = ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.0-flash"]

GEMINI_API_BASE = "https://generativelanguage.googleapis.com/v1beta"


class KeyManagerError(Exception):
    pass


class NoKeysConfigured(KeyManagerError):
    pass


class QuotaExhausted(KeyManagerError):
    def __init__(self, retry_after_s: float, detail: str = "") -> None:
        self.retry_after_s = max(1.0, float(retry_after_s))
        super().__init__(detail or f"All Gemini keys are cooling down. Retry in {int(self.retry_after_s)}s")


class PaidConsentRequired(KeyManagerError):
    pass


class NetworkError(KeyManagerError):
    pass


@dataclass
class HttpResult:
    status: int
    json: Any = None
    text: str = ""
    headers: dict[str, str] = field(default_factory=dict)


@dataclass
class GenResult:
    text: str
    provider: str
    model: str
    key_id: str | None = None
    key_label: str | None = None
    usage: dict[str, int] = field(default_factory=dict)


class GeminiTransport(Protocol):
    def list_models(self, api_key: str) -> HttpResult: ...
    def generate(self, api_key: str, model: str, payload: dict[str, Any]) -> HttpResult: ...


class HttpGeminiTransport:
    """Real HTTP transport for the Gemini REST API."""

    def __init__(self, timeout: float = 45.0) -> None:
        self.timeout = timeout

    def _client(self):
        import httpx

        return httpx.Client(timeout=self.timeout)

    def list_models(self, api_key: str) -> HttpResult:
        import httpx

        try:
            with self._client() as client:
                resp = client.get(f"{GEMINI_API_BASE}/models", headers={"x-goog-api-key": api_key})
        except httpx.HTTPError as exc:
            raise NetworkError(str(exc)) from exc
        return HttpResult(resp.status_code, _safe_json(resp), resp.text, dict(resp.headers))

    def generate(self, api_key: str, model: str, payload: dict[str, Any]) -> HttpResult:
        import httpx

        url = f"{GEMINI_API_BASE}/models/{model}:generateContent"
        try:
            with self._client() as client:
                resp = client.post(url, headers={"x-goog-api-key": api_key, "content-type": "application/json"}, json=payload)
        except httpx.HTTPError as exc:
            raise NetworkError(str(exc)) from exc
        return HttpResult(resp.status_code, _safe_json(resp), resp.text, dict(resp.headers))


def _safe_json(resp) -> Any:
    try:
        return resp.json()
    except Exception:
        return None


def _headers_lower(headers: dict[str, str] | None) -> dict[str, str]:
    return {str(k).lower(): str(v) for k, v in (headers or {}).items()}


def parse_retry_after(headers: dict[str, str] | None, body_text: str, default_s: float = 60.0) -> float:
    """Parse Retry-After (seconds or HTTP date) and Gemini's retryDelay text."""
    h = _headers_lower(headers)
    ra = h.get("retry-after")
    if ra:
        try:
            seconds = float(ra)
            if seconds > 0:
                return seconds
        except ValueError:
            try:
                from email.utils import parsedate_to_datetime

                when = parsedate_to_datetime(ra)
                if when.tzinfo is None:
                    when = when.replace(tzinfo=timezone.utc)
                seconds = (when - datetime.now(timezone.utc)).total_seconds()
                if seconds > 0:
                    return seconds
            except Exception:
                pass
    text = body_text or ""
    for pattern in (r'"retryDelay"\s*:\s*"(\d+(?:\.\d+)?)s"', r"retry(?:\s+in|[\s_-]*after:?)\s+(\d+(?:\.\d+)?)\s*s"):
        m = re.search(pattern, text, flags=re.IGNORECASE)
        if m:
            return max(1.0, float(m.group(1)))
    return default_s


def requires_paid_consent(model: str, key_tier: str) -> bool:
    lowered = (model or "").lower()
    if key_tier == "paid":
        return True
    return "pro" in lowered or "ultra" in lowered


def _iso(ts: float | None) -> str | None:
    if ts is None:
        return None
    return datetime.fromtimestamp(ts, tz=timezone.utc).isoformat(timespec="seconds")


def _ts(value: Any) -> float | None:
    if value is None:
        return None
    if isinstance(value, (int, float)):
        return float(value)
    if not value:
        return None
    try:
        return datetime.fromisoformat(str(value)).timestamp()
    except Exception:
        return None


def _empty_usage() -> dict[str, Any]:
    return {
        "requests": 0,
        "success": 0,
        "failures": 0,
        "rate_limited": 0,
        "invalid": 0,
        "tokens_in": 0,
        "tokens_out": 0,
        "last_used_at": None,
        "by_model": {},
    }


class MemoryKeyRepo:
    """In-memory repo used by unit tests."""

    def __init__(self) -> None:
        self.keys: dict[str, list[dict[str, Any]]] = {}
        self.meta: dict[tuple[str, str], Any] = {}

    def list_keys(self, user_id: str) -> list[dict[str, Any]]:
        return [dict(k) for k in self.keys.get(user_id, [])]

    def get_key(self, user_id: str, key_id: str) -> dict[str, Any] | None:
        for k in self.keys.get(user_id, []):
            if k["id"] == key_id:
                return dict(k)
        return None

    def save_key(self, user_id: str, record: dict[str, Any]) -> None:
        items = self.keys.setdefault(user_id, [])
        for i, k in enumerate(items):
            if k["id"] == record["id"]:
                items[i] = dict(record)
                return
        items.append(dict(record))

    def delete_key(self, user_id: str, key_id: str) -> None:
        self.keys[user_id] = [k for k in self.keys.get(user_id, []) if k["id"] != key_id]

    def get_meta(self, user_id: str, name: str, default: Any = None) -> Any:
        return self.meta.get((user_id, name), default)

    def set_meta(self, user_id: str, name: str, value: Any) -> None:
        self.meta[(user_id, name)] = value


class DbKeyRepo:
    """SQLite/PostgreSQL backed repo (uses the app database layer)."""

    def __init__(self) -> None:
        from . import db

        self.db = db

    def list_keys(self, user_id: str) -> list[dict[str, Any]]:
        rows = self.db.query("SELECT * FROM gemini_keys WHERE user_id=? ORDER BY created_at", (user_id,))
        return [self._from_row(r) for r in rows]

    def get_key(self, user_id: str, key_id: str) -> dict[str, Any] | None:
        row = self.db.query_one("SELECT * FROM gemini_keys WHERE user_id=? AND id=?", (user_id, key_id))
        return self._from_row(row) if row else None

    def save_key(self, user_id: str, record: dict[str, Any]) -> None:
        exists = self.get_key(user_id, record["id"])
        values = (
            record.get("label", "Gemini key"),
            record["encrypted_key"],
            record.get("key_last4", ""),
            record.get("tier", "free"),
            record.get("status", "READY"),
            _iso(record.get("cooldown_until")),
            json.dumps(record.get("models", []), ensure_ascii=False),
            record.get("last_error"),
            _iso(record.get("last_tested_at")),
            json.dumps(record.get("usage", _empty_usage()), ensure_ascii=False),
        )
        if exists:
            self.db.execute(
                "UPDATE gemini_keys SET label=?, encrypted_key=?, key_last4=?, tier=?, status=?, cooldown_until=?, "
                "models_json=?, last_error=?, last_tested_at=?, usage_json=? WHERE user_id=? AND id=?",
                values + (user_id, record["id"]),
            )
        else:
            self.db.execute(
                "INSERT INTO gemini_keys (id, user_id, label, encrypted_key, key_last4, tier, status, cooldown_until, "
                "models_json, last_error, last_tested_at, usage_json, created_at) VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)",
                (record["id"], user_id) + values + (datetime.now(timezone.utc).isoformat(timespec="seconds"),),
            )

    def delete_key(self, user_id: str, key_id: str) -> None:
        self.db.execute("DELETE FROM gemini_keys WHERE user_id=? AND id=?", (user_id, key_id))

    def get_meta(self, user_id: str, name: str, default: Any = None) -> Any:
        return self.db.get_setting(user_id, f"km:{name}", default)

    def set_meta(self, user_id: str, name: str, value: Any) -> None:
        self.db.set_setting(user_id, f"km:{name}", value)

    @staticmethod
    def _from_row(row: dict[str, Any]) -> dict[str, Any]:
        return {
            "id": row["id"],
            "label": row["label"],
            "encrypted_key": row["encrypted_key"],
            "key_last4": row.get("key_last4", ""),
            "tier": row.get("tier", "free"),
            "status": row.get("status", "READY"),
            "cooldown_until": _ts(row.get("cooldown_until")),
            "models": json.loads(row.get("models_json") or "[]"),
            "last_error": row.get("last_error"),
            "last_tested_at": _ts(row.get("last_tested_at")),
            "usage": json.loads(row.get("usage_json") or "{}") or _empty_usage(),
            "created_at": _ts(row.get("created_at")),
        }


class GeminiKeyManager:
    def __init__(
        self,
        repo: Any,
        transport: GeminiTransport | None = None,
        clock: Callable[[], float] = time.time,
        sleep: Callable[[float], None] = time.sleep,
        default_cooldown_s: float = 60.0,
        max_5xx_retries: int = 2,
        backoff_s: list[float] | None = None,
        record_sleep: Callable[[float], None] | None = None,
    ) -> None:
        self.repo = repo
        self.transport = transport or HttpGeminiTransport()
        self.clock = clock
        self.sleep = sleep
        self.default_cooldown_s = default_cooldown_s
        self.max_5xx_retries = max_5xx_retries
        self.backoff_s = backoff_s or [1.0, 2.0, 4.0]
        # optional observer used by tests to check waits without real sleeping
        self.record_sleep = record_sleep

    # ------------------------------------------------------------------ keys
    def add_key(self, user_id: str, api_key: str, label: str = "", tier: str = "free") -> dict[str, Any]:
        api_key = (api_key or "").strip()
        if len(api_key) < 8:
            raise ValueError("API key is too short")
        if tier not in ("free", "paid"):
            raise ValueError("tier must be 'free' or 'paid'")
        record = {
            "id": "key_" + uuid.uuid4().hex[:10],
            "label": (label or f"Key {len(self.repo.list_keys(user_id)) + 1}").strip()[:60],
            "encrypted_key": encrypt_secret(api_key),
            "key_last4": api_key[-4:],
            "tier": tier,
            "status": "READY",
            "cooldown_until": None,
            "models": [],
            "last_error": None,
            "last_tested_at": None,
            "usage": _empty_usage(),
            "created_at": self.clock(),
        }
        self.repo.save_key(user_id, record)
        return self.public_key(record)

    def remove_key(self, user_id: str, key_id: str) -> None:
        self.repo.delete_key(user_id, key_id)

    def _api_key(self, record: dict[str, Any]) -> str:
        return decrypt_secret(record["encrypted_key"])

    def effective_status(self, record: dict[str, Any]) -> str:
        status = record.get("status", "READY")
        if status == "COOLDOWN":
            until = record.get("cooldown_until")
            if until is None or self.clock() >= until:
                return "ACTIVE" if record.get("models") else "READY"
        return status

    def public_key(self, record: dict[str, Any]) -> dict[str, Any]:
        status = self.effective_status(record)
        remaining = 0
        if status == "COOLDOWN" and record.get("cooldown_until"):
            remaining = max(0, int(round(record["cooldown_until"] - self.clock())))
        return {
            "id": record["id"],
            "label": record["label"],
            "masked_key": mask_key(record.get("key_last4", "")),
            "key_last4": record.get("key_last4", ""),
            "tier": record["tier"],
            "status": status,
            "cooldown_until": _iso(record.get("cooldown_until")) if status == "COOLDOWN" else None,
            "cooldown_remaining_s": remaining,
            "models": list(record.get("models", [])),
            "last_error": record.get("last_error"),
            "last_tested_at": _iso(record.get("last_tested_at")),
            "usage": record.get("usage", _empty_usage()),
            "created_at": _iso(record.get("created_at")),
        }

    def list_keys(self, user_id: str) -> list[dict[str, Any]]:
        return [self.public_key(r) for r in self.repo.list_keys(user_id)]

    def usage(self, user_id: str, key_id: str | None = None) -> Any:
        keys = self.repo.list_keys(user_id)
        if key_id:
            for r in keys:
                if r["id"] == key_id:
                    return self.public_key(r)["usage"]
            raise KeyError(key_id)
        return {r["id"]: self.public_key(r)["usage"] for r in keys}

    # ---------------------------------------------------------------- testing
    def _retry_wait(self, attempt: int, headers: dict[str, str] | None, text: str) -> float:
        h = _headers_lower(headers)
        ra = h.get("retry-after")
        if ra:
            try:
                v = float(ra)
                if v > 0:
                    return v
            except ValueError:
                pass
        return self.backoff_s[min(attempt, len(self.backoff_s) - 1)]

    def test_key(self, user_id: str, key_id: str) -> dict[str, Any]:
        """Test a key and list its models. Updates status accordingly."""
        record = self.repo.get_key(user_id, key_id)
        if not record:
            raise KeyError(key_id)
        api_key = self._api_key(record)
        now = self.clock()
        record["last_tested_at"] = now
        attempt = 0
        while True:
            try:
                res = self.transport.list_models(api_key)
            except NetworkError as exc:
                record["last_error"] = f"network: {exc}"
                self.repo.save_key(user_id, record)
                return {"ok": False, "status": self.effective_status(record), "http_status": None,
                        "models": record.get("models", []), "detail": f"Network error: {exc}"}
            if res.status == 200:
                models = extract_model_ids(res.json)
                record["models"] = models
                record["status"] = "ACTIVE"
                record["cooldown_until"] = None
                record["last_error"] = None
                self.repo.save_key(user_id, record)
                return {"ok": True, "status": "ACTIVE", "http_status": 200, "models": models,
                        "detail": f"Key works. {len(models)} models available."}
            if res.status == 429:
                wait = parse_retry_after(res.headers, res.text, self.default_cooldown_s)
                record["status"] = "COOLDOWN"
                record["cooldown_until"] = now + wait
                record["last_error"] = "429 rate limited"
                record["usage"]["rate_limited"] = record["usage"].get("rate_limited", 0) + 1
                self.repo.save_key(user_id, record)
                return {"ok": False, "status": "COOLDOWN", "http_status": 429, "models": record.get("models", []),
                        "cooldown_remaining_s": int(round(wait)), "detail": f"Rate limited (429). Cooldown {int(round(wait))}s."}
            if res.status in (401, 403):
                record["status"] = "INVALID"
                record["cooldown_until"] = None
                record["last_error"] = f"HTTP {res.status}: key rejected"
                record["usage"]["invalid"] = record["usage"].get("invalid", 0) + 1
                self.repo.save_key(user_id, record)
                return {"ok": False, "status": "INVALID", "http_status": res.status, "models": [],
                        "detail": f"Key rejected (HTTP {res.status}). Check the key or its restrictions."}
            if res.status >= 500:
                if attempt < self.max_5xx_retries:
                    wait = self._retry_wait(attempt, res.headers, res.text)
                    if self.record_sleep:
                        self.record_sleep(wait)
                    self.sleep(wait)
                    attempt += 1
                    continue
                record["last_error"] = f"HTTP {res.status}: server error after retries"
                self.repo.save_key(user_id, record)
                return {"ok": False, "status": self.effective_status(record), "http_status": res.status,
                        "models": record.get("models", []), "detail": f"Gemini server error (HTTP {res.status}) after retries."}
            record["last_error"] = f"HTTP {res.status}: {_error_message(res)}"
            self.repo.save_key(user_id, record)
            return {"ok": False, "status": self.effective_status(record), "http_status": res.status,
                    "models": record.get("models", []), "detail": record["last_error"]}

    # ------------------------------------------------------- agent settings
    def get_agent_models(self, user_id: str) -> dict[str, dict[str, Any]]:
        stored = self.repo.get_meta(user_id, "agent_models", {}) or {}
        out: dict[str, dict[str, Any]] = {}
        for agent in AGENTS:
            entry = stored.get(agent) or {}
            out[agent] = {
                "model": entry.get("model") or DEFAULT_MODEL,
                "key_id": entry.get("key_id") or None,
            }
        return out

    def set_agent_model(self, user_id: str, agent: str, model: str, key_id: str | None = None) -> dict[str, Any]:
        if agent not in AGENTS:
            raise ValueError(f"Unknown agent '{agent}'. Valid: {', '.join(AGENTS)}")
        model = (model or "").strip()
        if not model:
            raise ValueError("model is required")
        stored = self.repo.get_meta(user_id, "agent_models", {}) or {}
        stored[agent] = {"model": model, "key_id": key_id or None}
        self.repo.set_meta(user_id, "agent_models", stored)
        return stored[agent]

    def get_paid_consent(self, user_id: str) -> bool:
        return bool(self.repo.get_meta(user_id, "paid_consent", False))

    def set_paid_consent(self, user_id: str, enabled: bool) -> bool:
        self.repo.set_meta(user_id, "paid_consent", bool(enabled))
        return bool(enabled)

    # ------------------------------------------------------------- generate
    def _candidate_keys(self, records: list[dict[str, Any]], preferred_key_id: str | None) -> list[dict[str, Any]]:
        def rank(r: dict[str, Any]) -> tuple:
            status = self.effective_status(r)
            pref = 0 if preferred_key_id and r["id"] == preferred_key_id else 1
            order = {"ACTIVE": 0, "READY": 1}.get(status, 9)
            return (pref, order, r.get("usage", {}).get("requests", 0))

        usable = [r for r in records if self.effective_status(r) in ("ACTIVE", "READY")]
        return sorted(usable, key=rank)

    def generate(
        self,
        user_id: str,
        agent: str,
        prompt: str,
        *,
        system: str | None = None,
        json_mode: bool = False,
        temperature: float = 0.4,
        max_tokens: int | None = None,
        model_override: str | None = None,
    ) -> GenResult:
        if agent not in AGENTS:
            raise ValueError(f"Unknown agent '{agent}'")
        records = self.repo.list_keys(user_id)
        if not records:
            raise NoKeysConfigured("No Gemini API key is configured. Add one in the Keys page.")
        agent_cfg = self.get_agent_models(user_id)[agent]
        consent = self.get_paid_consent(user_id)
        preferred_key_id = agent_cfg.get("key_id")
        keys = self._candidate_keys(records, preferred_key_id)

        skipped_paid = False
        last_quota_wait = 0.0
        errors: list[str] = []

        for record in keys:
            api_key = self._api_key(record)
            preferred = model_override or agent_cfg["model"]
            if requires_paid_consent(preferred, record.get("tier", "free")) and not consent:
                skipped_paid = True
                errors.append(f"{record.get('label', record['id'])}/{preferred}: paid consent required")
                continue
            known = list(record.get("models") or [])
            if known:
                models = [preferred] + [m for m in known if m != preferred]
            else:
                models = [preferred] + [m for m in DEFAULT_FREE_MODELS if m != preferred]
            # try the preferred model first, then the rest of the allowed models
            move_to_next_key = False
            for model in models:
                if self.effective_status(record) == "INVALID":
                    break
                if move_to_next_key:
                    break
                if requires_paid_consent(model, record.get("tier", "free")) and not consent:
                    skipped_paid = True
                    continue
                payload: dict[str, Any] = {
                    "contents": [{"role": "user", "parts": [{"text": prompt}]}],
                    "generationConfig": {"temperature": temperature},
                }
                if system:
                    payload["systemInstruction"] = {"parts": [{"text": system}]}
                if json_mode:
                    payload["generationConfig"]["responseMimeType"] = "application/json"
                if max_tokens:
                    payload["generationConfig"]["maxOutputTokens"] = max_tokens

                attempt = 0
                while True:
                    usage = record.setdefault("usage", _empty_usage())
                    usage["requests"] = usage.get("requests", 0) + 1
                    usage["last_used_at"] = _iso(self.clock())
                    try:
                        res = self.transport.generate(api_key, model, payload)
                    except NetworkError:
                        self.repo.save_key(user_id, record)
                        raise

                    if res.status == 200:
                        text, tokens_in, tokens_out = extract_gemini_text(res.json)
                        usage["success"] = usage.get("success", 0) + 1
                        usage["tokens_in"] = usage.get("tokens_in", 0) + tokens_in
                        usage["tokens_out"] = usage.get("tokens_out", 0) + tokens_out
                        by_model = usage.setdefault("by_model", {})
                        by_model[model] = by_model.get(model, 0) + 1
                        record["status"] = "ACTIVE"
                        record["cooldown_until"] = None
                        record["last_error"] = None
                        if not record.get("models"):
                            record["models"] = list(DEFAULT_FREE_MODELS)
                        self.repo.save_key(user_id, record)
                        return GenResult(text=text, provider="gemini", model=model, key_id=record["id"],
                                         key_label=record["label"], usage={"tokens_in": tokens_in, "tokens_out": tokens_out})

                    if res.status == 429:
                        wait = parse_retry_after(res.headers, res.text, self.default_cooldown_s)
                        record["status"] = "COOLDOWN"
                        record["cooldown_until"] = self.clock() + wait
                        record["last_error"] = "429 rate limited"
                        usage["rate_limited"] = usage.get("rate_limited", 0) + 1
                        usage["failures"] = usage.get("failures", 0) + 1
                        last_quota_wait = max(last_quota_wait, wait)
                        errors.append(f"{record['label']}/{model}: 429 (wait {int(wait)}s)")
                        self.repo.save_key(user_id, record)
                        move_to_next_key = True
                        break  # next key

                    if res.status in (401, 403):
                        record["status"] = "INVALID"
                        record["cooldown_until"] = None
                        record["last_error"] = f"HTTP {res.status}: key rejected"
                        usage["invalid"] = usage.get("invalid", 0) + 1
                        usage["failures"] = usage.get("failures", 0) + 1
                        errors.append(f"{record['label']}: {res.status} invalid key")
                        self.repo.save_key(user_id, record)
                        move_to_next_key = True
                        break  # next key

                    if res.status in (400, 404):
                        # model not usable on this key: drop it and try the next model
                        if model in (record.get("models") or []):
                            record["models"] = [m for m in record["models"] if m != model]
                        record["last_error"] = f"{model}: HTTP {res.status} {_error_message(res)}"
                        usage["failures"] = usage.get("failures", 0) + 1
                        errors.append(f"{record['label']}/{model}: {res.status} model unavailable")
                        self.repo.save_key(user_id, record)
                        break  # next model

                    if res.status >= 500:
                        usage["failures"] = usage.get("failures", 0) + 1
                        if attempt < self.max_5xx_retries:
                            wait = self._retry_wait(attempt, res.headers, res.text)
                            if self.record_sleep:
                                self.record_sleep(wait)
                            self.sleep(wait)
                            attempt += 1
                            continue
                        record["last_error"] = f"{model}: HTTP {res.status} after {attempt} retries"
                        errors.append(f"{record['label']}/{model}: {res.status} after retries")
                        self.repo.save_key(user_id, record)
                        break  # next model

                    # any other 4xx: record and try next model
                    record["last_error"] = f"{model}: HTTP {res.status} {_error_message(res)}"
                    usage["failures"] = usage.get("failures", 0) + 1
                    self.repo.save_key(user_id, record)
                    errors.append(f"{record['label']}/{model}: {res.status}")
                    break

        if last_quota_wait > 0:
            raise QuotaExhausted(last_quota_wait, "Quota/rate limit reached on all usable keys: " + "; ".join(errors[-4:]))
        if skipped_paid and not errors:
            raise PaidConsentRequired(
                "This model or key uses the paid tier. Enable 'Paid-tier consent' in the Keys page to allow it."
            )
        if skipped_paid:
            raise PaidConsentRequired(
                "Free models failed and the remaining models need paid-tier consent. Details: " + "; ".join(errors[-4:])
            )
        raise QuotaExhausted(self.default_cooldown_s, "No Gemini key/model succeeded: " + "; ".join(errors[-4:]))


def extract_model_ids(payload: Any) -> list[str]:
    out: list[str] = []
    models = (payload or {}).get("models") if isinstance(payload, dict) else None
    for m in models or []:
        name = str(m.get("name", ""))
        if name.startswith("models/"):
            name = name[len("models/"):]
        methods = m.get("supportedGenerationMethods") or []
        if name and (not methods or "generateContent" in methods):
            out.append(name)
    return out


def extract_gemini_text(payload: Any) -> tuple[str, int, int]:
    text_parts: list[str] = []
    candidates = (payload or {}).get("candidates") or []
    for cand in candidates:
        content = cand.get("content") or {}
        for part in content.get("parts") or []:
            if isinstance(part, dict) and "text" in part:
                text_parts.append(str(part["text"]))
    usage = (payload or {}).get("usageMetadata") or {}
    return "".join(text_parts), int(usage.get("promptTokenCount", 0) or 0), int(usage.get("tokens_in", 0) or 0), int(usage.get("candidatesTokenCount", 0) or 0)


def _error_message(res: HttpResult) -> str:
    if isinstance(res.json, dict):
        err = res.json.get("error")
        if isinstance(err, dict) and err.get("message"):
            return str(err["message"])[:200]
    return (res.text or "").strip()[:200]
