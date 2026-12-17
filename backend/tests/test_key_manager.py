"""Gemini key manager tests with a fake transport (429 / 401 / 403 / 5xx)."""
from __future__ import annotations

import pytest

from app.key_manager import (
    GenResult,
    GeminiKeyManager,
    HttpResult,
    MemoryKeyRepo,
    NetworkError,
    NoKeysConfigured,
    PaidConsentRequired,
    QuotaExhausted,
    parse_retry_after,
    requires_paid_consent,
)

USER = "user_test"


class FakeTransport:
    """Scripted Gemini transport: responses[(api_key, model)] is a list of
    HttpResult / Exception consumed in order (the last one repeats)."""

    def __init__(self) -> None:
        self.responses: dict[tuple[str, str], list] = {}
        self.models: dict[str, list] = {}
        self.calls: list[tuple[str, str]] = []
        self.list_calls: list[str] = []

    def list_models(self, api_key: str) -> HttpResult:
        self.list_calls.append(api_key)
        script = self.models.get(api_key, [HttpResult(200, {"models": []})])
        item = script.pop(0) if len(script) > 1 else script[0]
        if isinstance(item, Exception):
            raise item
        return item

    def generate(self, api_key: str, model: str, payload: dict) -> HttpResult:
        self.calls.append((api_key, model))
        script = self.responses.get((api_key, model))
        if not script:
            return HttpResult(404, {"error": {"message": f"model {model} not found"}}, "not found")
        item = script.pop(0) if len(script) > 1 else script[0]
        if isinstance(item, Exception):
            raise item
        return item


def ok(text="hello", tin=10, tout=5):
    return HttpResult(200, {
        "candidates": [{"content": {"parts": [{"text": text}]}}],
        "usageMetadata": {"promptTokenCount": tin, "candidatesTokenCount": tout},
    })


def models_ok(*names):
    return HttpResult(200, {"models": [{"name": f"models/{n}", "supportedGenerationMethods": ["generateContent"]} for n in names]})


class Clock:
    def __init__(self, now=1_000_000.0):
        self.now = now

    def __call__(self):
        return self.now

    def advance(self, seconds):
        self.now += seconds


@pytest.fixture()
def env():
    repo = MemoryKeyRepo()
    transport = FakeTransport()
    clock = Clock()
    naps: list[float] = []
    km = GeminiKeyManager(repo, transport, clock=clock, sleep=lambda s: None, default_cooldown_s=60,
                          max_5xx_retries=2, backoff_s=[1, 2, 4], record_sleep=naps.append)
    return km, repo, transport, clock, naps


def add_ready(km, transport, key, label, models=("gemini-2.5-flash", "gemini-2.5-flash-lite")):
    rec = km.add_key(USER, key, label)
    transport.models[key] = [models_ok(*models)]
    res = km.test_key(USER, rec["id"])
    assert res["ok"] is True
    return rec["id"]


# ---------------------------------------------------------------- storage
def test_key_is_encrypted_and_masked(env):
    km, repo, transport, clock, _ = env
    key = "AIzaSyFAKEKEY-1234567890-abcdWXYZ"
    rec = km.add_key(USER, key, "Main", "free")
    stored = repo.get_key(USER, rec["id"])
    assert key not in stored["encrypted_key"]
    assert stored["encrypted_key"] != key
    listed = km.list_keys(USER)
    assert key not in str(listed)
    assert listed[0]["masked_key"].endswith("WXYZ")
    assert listed[0]["status"] == "READY"


def test_key_validation_rejects_short_key(env):
    km = env[0]
    with pytest.raises(ValueError):
        km.add_key(USER, "short")
    with pytest.raises(ValueError):
        km.add_key(USER, "AIzaSyFAKEKEY-12345678", "x", "vip")


# ------------------------------------------------------------ test_key()
def test_key_test_200_active_and_lists_models(env):
    km, repo, transport, clock, _ = env
    rec = km.add_key(USER, "AIzaKEY-aaaaaaaa", "A")
    transport.models["AIzaKEY-aaaaaaaa"] = [models_ok("gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-pro")]
    res = km.test_key(USER, rec["id"])
    assert res["ok"] and res["status"] == "ACTIVE"
    assert res["models"] == ["gemini-2.5-flash", "gemini-2.5-flash-lite", "gemini-2.5-pro"]
    assert km.list_keys(USER)[0]["status"] == "ACTIVE"


def test_key_test_429_cooldown_and_timer(env):
    km, repo, transport, clock, _ = env
    rec = km.add_key(USER, "AIzaKEY-bbbbbbbb", "B")
    transport.models["AIzaKEY-bbbbbbbb"] = [HttpResult(429, {}, "quota", {"Retry-After": "120"})]
    res = km.test_key(USER, rec["id"])
    assert res["status"] == "COOLDOWN"
    assert res["cooldown_remaining_s"] == 120
    listed = km.list_keys(USER)[0]
    assert listed["status"] == "COOLDOWN" and listed["cooldown_remaining_s"] == 120
    clock.advance(119)
    assert km.list_keys(USER)[0]["status"] == "COOLDOWN"
    clock.advance(2)
    assert km.list_keys(USER)[0]["status"] in ("ACTIVE", "READY")


@pytest.mark.parametrize("code", [401, 403])
def test_key_test_invalid_on_401_403(env, code):
    km, repo, transport, clock, _ = env
    rec = km.add_key(USER, f"AIzaKEY-invalid-{code}", "bad")
    transport.models[f"AIzaKEY-invalid-{code}"] = [HttpResult(code, {"error": {"message": "denied"}}, "denied")]
    res = km.test_key(USER, rec["id"])
    assert res["ok"] is False and res["status"] == "INVALID"
    assert km.list_keys(USER)[0]["status"] == "INVALID"


def test_key_test_5xx_retries_then_reports(env):
    km, repo, transport, clock, naps = env
    rec = km.add_key(USER, "AIzaKEY-5xx-aaaa", "flaky")
    transport.models["AIzaKEY-5xx-aaaa"] = [HttpResult(503, {}, "unavailable", {"Retry-After": "3"})]
    res = km.test_key(USER, rec["id"])
    assert res["ok"] is False and res["http_status"] == 503
    assert len(transport.list_calls) == 3  # 1 initial + 2 retries
    assert naps == [3.0, 3.0]
    assert km.list_keys(USER)[0]["status"] == "READY"


def test_key_test_network_error_keeps_status(env):
    km, repo, transport, clock, _ = env
    rec = km.add_key(USER, "AIzaKEY-net-aaaaa", "net")
    transport.models["AIzaKEY-net-aaaaa"] = [NetworkError("connection reset")]
    res = km.test_key(USER, rec["id"])
    assert res["ok"] is False and res["http_status"] is None
    assert km.list_keys(USER)[0]["status"] == "READY"


# -------------------------------------------------------------- generate()
def test_generate_success_updates_usage_and_tokens(env):
    km, repo, transport, clock, _ = env
    kid = add_ready(km, transport, "AIzaKEY-ok-111111", "OK")
    transport.responses[("AIzaKEY-ok-111111", "gemini-2.5-flash")] = [ok("namaste", 120, 30)]
    res = km.generate(USER, "script", "write")
    assert isinstance(res, GenResult) and res.provider == "gemini" and res.text == "namaste"
    assert res.model == "gemini-2.5-flash" and res.key_id == kid
    usage = km.usage(USER, kid)
    assert usage["requests"] == 1 and usage["success"] == 1
    assert usage["tokens_in"] == 120 and usage["tokens_out"] == 30
    assert usage["by_model"]["gemini-2.5-flash"] == 1


def test_no_keys_raises(env):
    km = env[0]
    with pytest.raises(NoKeysConfigured):
        km.generate(USER, "script", "x")


def test_429_puts_key_in_cooldown_and_switches_to_next_key(env):
    km, repo, transport, clock, _ = env
    k1 = add_ready(km, transport, "AIzaKEY-one-111111", "One")
    k2 = add_ready(km, transport, "AIzaKEY-two-222222", "Two")
    transport.responses[("AIzaKEY-one-111111", "gemini-2.5-flash")] = [
        HttpResult(429, {"error": {"status": "RESOURCE_EXHAUSTED", "details": [{"retryDelay": "42s"}]}}, "quota", {"Retry-After": "42"})
    ]
    transport.responses[("AIzaKEY-two-222222", "gemini-2.5-flash")] = [ok("from second key")]
    res = km.generate(USER, "research", "prompt")
    assert res.text == "from second key" and res.key_id == k2
    keys = {k["id"]: k for k in km.list_keys(USER)}
    assert keys[k1]["status"] == "COOLDOWN" and keys[k1]["cooldown_remaining_s"] == 42
    assert keys[k1]["usage"]["rate_limited"] == 1
    assert keys[k2]["status"] == "ACTIVE" and keys[k2]["usage"]["success"] == 1
    # cooldown key is skipped until the timer expires
    transport.responses[("AIzaKEY-one-111111", "gemini-2.5-flash")] = [ok("after cooldown")]
    res2 = km.generate(USER, "research", "prompt")
    assert res2.key_id == k2  # one is still cooling down
    clock.advance(43)
    res3 = km.generate(USER, "research", "prompt")
    assert res3.key_id == k1  # back in rotation


def test_429_cooldown_uses_default_when_no_header(env):
    km, repo, transport, clock, _ = env
    k1 = add_ready(km, transport, "AIzaKEY-one-111111", "One")
    transport.responses[("AIzaKEY-one-111111", "gemini-2.5-flash")] = [HttpResult(429, {}, "too many requests")]
    transport.responses[("AIzaKEY-one-111111", "gemini-2.5-flash-lite")] = [HttpResult(429, {}, "too many requests")]
    with pytest.raises(QuotaExhausted) as info:
        km.generate(USER, "script", "p")
    assert info.value.retry_after_s == 60
    assert km.list_keys(USER)[0]["status"] == "COOLDOWN"
    assert km.list_keys(USER)[0]["cooldown_remaining_s"] == 60


def test_429_cooldowns_whole_key_and_does_not_try_same_key_other_model(env):
    km, repo, transport, clock, _ = env
    k1 = add_ready(km, transport, "AIzaKEY-one-111111", "One")
    k2 = add_ready(km, transport, "AIzaKEY-two-222222", "Two")
    transport.responses[("AIzaKEY-one-111111", "gemini-2.5-flash")] = [HttpResult(429, {}, "quota", {"Retry-After": "30"})]
    # even though flash-lite is scripted to succeed on the same key, a 429
    # cooldowns the whole key, so it must NOT be tried before moving on.
    transport.responses[("AIzaKEY-one-111111", "gemini-2.5-flash-lite")] = [ok("lite model")]
    transport.responses[("AIzaKEY-two-222222", "gemini-2.5-flash")] = [ok("from second key")]
    res = km.generate(USER, "script", "p")
    assert res.key_id == k2
    assert transport.calls[-1] == ("AIzaKEY-two-222222", "gemini-2.5-flash")
    assert km.list_keys(USER)[0]["status"] == "COOLDOWN"
    # the same-key sibling model must never have been attempted
    assert ("AIzaKEY-one-111111", "gemini-2.5-flash-lite") not in transport.calls


def test_401_and_403_mark_key_invalid_and_try_next(env):
    km, repo, transport, clock, _ = env
    k1 = add_ready(km, transport, "AIzaKEY-one-111111", "One")
    k2 = add_ready(km, transport, "AIzaKEY-two-222222", "Two")
    transport.responses[("AIzaKEY-one-111111", "gemini-2.5-flash")] = [HttpResult(401, {"error": {"message": "API key not valid"}}, "invalid")]
    transport.responses[("AIzaKEY-two-222222", "gemini-2.5-flash")] = [HttpResult(403, {"error": {"message": "forbidden"}}, "forbidden")]
    with pytest.raises(QuotaExhausted):
        km.generate(USER, "script", "p")
    keys = {k["id"]: k for k in km.list_keys(USER)}
    assert keys[k1]["status"] == "INVALID" and keys[k1]["usage"]["invalid"] == 1
    assert keys[k2]["status"] == "INVALID" and keys[k2]["usage"]["invalid"] == 1


def test_5xx_waits_and_retries_same_key_then_succeeds(env):
    km, repo, transport, clock, naps = env
    kid = add_ready(km, transport, "AIzaKEY-5xx-11111", "Flaky")
    transport.responses[("AIzaKEY-5xx-11111", "gemini-2.5-flash")] = [
        HttpResult(500, {}, "internal"), HttpResult(502, {}, "bad gateway"), ok("third time lucky"),
    ]
    res = km.generate(USER, "script", "p")
    assert res.text == "third time lucky"
    assert naps == [1.0, 2.0]  # backoff waits
    usage = km.usage(USER, kid)
    assert usage["requests"] == 3 and usage["success"] == 1 and usage["failures"] == 2


def test_5xx_respects_retry_after_header(env):
    km, repo, transport, clock, naps = env
    add_ready(km, transport, "AIzaKEY-5xx-22222", "Flaky")
    transport.responses[("AIzaKEY-5xx-22222", "gemini-2.5-flash")] = [
        HttpResult(503, {}, "busy", {"Retry-After": "7"}), ok("ok"),
    ]
    res = km.generate(USER, "script", "p")
    assert res.text == "ok" and naps == [7.0]


def test_5xx_exhausted_retries_then_next_model(env):
    km, repo, transport, clock, naps = env
    add_ready(km, transport, "AIzaKEY-5xx-33333", "Flaky")
    transport.responses[("AIzaKEY-5xx-33333", "gemini-2.5-flash")] = [HttpResult(500, {}, "boom")]
    transport.responses[("AIzaKEY-5xx-33333", "gemini-2.5-flash-lite")] = [ok("lite ok")]
    res = km.generate(USER, "script", "p")
    assert res.model == "gemini-2.5-flash-lite" and res.text == "lite ok"
    assert transport.calls == [("AIzaKEY-5xx-33333", "gemini-2.5-flash")] * 3 + [("AIzaKEY-5xx-33333", "gemini-2.5-flash-lite")]
    assert naps == [1.0, 2.0]


def test_404_model_is_dropped_and_next_model_used(env):
    km, repo, transport, clock, _ = env
    kid = add_ready(km, transport, "AIzaKEY-404-11111", "M")
    transport.responses[("AIzaKEY-404-11111", "gemini-2.5-flash")] = [HttpResult(404, {"error": {"message": "model not found"}}, "not found")]
    transport.responses[("AIzaKEY-404-11111", "gemini-2.5-flash-lite")] = [ok("fallback model")]
    res = km.generate(USER, "script", "p")
    assert res.model == "gemini-2.5-flash-lite"
    assert "gemini-2.5-flash" not in km.list_keys(USER)[0]["models"]


def test_network_error_propagates(env):
    km, repo, transport, clock, _ = env
    add_ready(km, transport, "AIzaKEY-net-11111", "Net")
    transport.responses[("AIzaKEY-net-11111", "gemini-2.5-flash")] = [NetworkError("dns failure")]
    with pytest.raises(NetworkError):
        km.generate(USER, "script", "p")


# ------------------------------------------------------ agent model choice
def test_per_agent_model_selection(env):
    km, repo, transport, clock, _ = env
    add_ready(km, transport, "AIzaKEY-agent-1111", "A")
    km.set_agent_model(USER, "research", "gemini-2.5-flash-lite")
    km.set_agent_model(USER, "script", "gemini-2.5-flash")
    transport.responses[("AIzaKEY-agent-1111", "gemini-2.5-flash-lite")] = [ok("research text")]
    transport.responses[("AIzaKEY-agent-1111", "gemini-2.5-flash")] = [ok("script text")]
    assert km.generate(USER, "research", "p").model == "gemini-2.5-flash-lite"
    assert km.generate(USER, "script", "p").model == "gemini-2.5-flash"
    assert km.generate(USER, "quality", "p").model == "gemini-2.5-flash"
    with pytest.raises(ValueError):
        km.set_agent_model(USER, "unknown-agent", "gemini-2.5-flash")


def test_model_override_is_honoured(env):
    km, repo, transport, clock, _ = env
    add_ready(km, transport, "AIzaKEY-over-1111", "A")
    transport.responses[("AIzaKEY-over-1111", "gemini-2.5-flash-lite")] = [ok("override")]
    res = km.generate(USER, "script", "p", model_override="gemini-2.5-flash-lite")
    assert res.model == "gemini-2.5-flash-lite"


# ------------------------------------------------------------ paid consent
def test_paid_model_blocked_without_consent(env):
    km, repo, transport, clock, _ = env
    add_ready(km, transport, "AIzaKEY-paid-1111", "A")
    km.set_agent_model(USER, "script", "gemini-2.5-pro")
    with pytest.raises(PaidConsentRequired):
        km.generate(USER, "script", "p")
    assert transport.calls == []
    assert requires_paid_consent("gemini-2.5-pro", "free") is True
    assert requires_paid_consent("gemini-2.5-flash", "free") is False
    assert requires_paid_consent("gemini-2.5-flash", "paid") is True


def test_paid_model_runs_only_after_consent(env):
    km, repo, transport, clock, _ = env
    add_ready(km, transport, "AIzaKEY-paid-2222", "A")
    km.set_agent_model(USER, "script", "gemini-2.5-pro")
    transport.responses[("AIzaKEY-paid-2222", "gemini-2.5-pro")] = [ok("paid answer")]
    km.set_paid_consent(USER, True)
    assert km.get_paid_consent(USER) is True
    res = km.generate(USER, "script", "p")
    assert res.model == "gemini-2.5-pro" and res.text == "paid answer"


def test_paid_key_tier_requires_consent(env):
    km, repo, transport, clock, _ = env
    rec = km.add_key(USER, "AIzaKEY-paidtier-1", "Paid", "paid")
    transport.models["AIzaKEY-paidtier-1"] = [models_ok("gemini-2.5-flash")]
    km.test_key(USER, rec["id"])
    transport.responses[("AIzaKEY-paidtier-1", "gemini-2.5-flash")] = [ok("x")]
    with pytest.raises(PaidConsentRequired):
        km.generate(USER, "script", "p")
    km.set_paid_consent(USER, True)
    assert km.generate(USER, "script", "p").text == "x"


# ----------------------------------------------------- retry-after parsing
def test_parse_retry_after_variants():
    assert parse_retry_after({"Retry-After": "13"}, "") == 13
    assert parse_retry_after({"retry-after": "45"}, "") == 45
    assert parse_retry_after({}, '{"error": {"details": [{"retryDelay": "34s"}]}}') == 34
    assert parse_retry_after({}, "Please retry in 12.5s") == 12.5
    assert parse_retry_after({}, "Retry after 9 seconds", default_s=5) == 9
    assert parse_retry_after({}, "no hint", default_s=70) == 70
    # HTTP-date form
    from email.utils import formatdate
    import time as _t
    future = formatdate(_t.time() + 30, usegmt=True)
    val = parse_retry_after({"Retry-After": future}, "")
    assert 20 <= val <= 35


def test_remove_key(env):
    km, repo, transport, clock, _ = env
    kid = add_ready(km, transport, "AIzaKEY-rm-111111", "A")
    km.remove_key(USER, kid)
    assert km.list_keys(USER) == []
    with pytest.raises(NoKeysConfigured):
        km.generate(USER, "script", "p")
