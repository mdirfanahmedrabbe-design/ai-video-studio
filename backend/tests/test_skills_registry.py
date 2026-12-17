"""Skills registry tests: 100+ real built-in skills, toggles, run tests,
and the Custom Skill Center (manifest validation, unsafe permissions)."""
from __future__ import annotations

import copy

import pytest

from app import db
from app.skills import (
    AGENTS,
    ALLOWED_PERMISSIONS,
    SkillDisabled,
    SkillError,
    UnsafePermissionError,
    add_custom_skill,
    delete_custom_skill,
    export_custom_skills,
    get_skill_meta,
    import_custom_skills,
    list_skills,
    run_skill,
    run_test,
    set_enabled,
    update_custom_skill,
    validate_manifest,
)
from app.skills_builtin import CATEGORIES, SKILLS, count_skills

USER = "user_skills_test"
TEXT_ANIMATION_IDS = [
    "text.animated_counter", "text.callout_box", "text.lower_third", "text.captions", "text.title_card",
    "text.chapter_marker", "text.quote_card", "text.number_ticker", "text.progress_bar",
]


def test_at_least_100_builtin_skills_with_complete_metadata():
    assert count_skills() >= 100
    assert len(SKILLS) == count_skills()
    for sid, skill in SKILLS.items():
        assert skill["category"] in CATEGORIES, sid
        assert skill["agent_types"] and all(a in AGENTS for a in skill["agent_types"]), sid
        assert skill["description"]["bn"] and skill["description"]["en"], sid
        assert skill["name"]["bn"] and skill["name"]["en"], sid
        for field in ("inputs_schema", "outputs_schema"):
            schema = skill[field]
            assert schema.get("type") == "object", (sid, field)
            for prop, spec in schema["properties"].items():
                assert spec["type"] in ("string", "integer", "number", "boolean", "array", "object"), (sid, prop)
                assert "description" in spec and "default" in spec, (sid, prop)
            for req in schema.get("required", []):
                assert req in schema["properties"], (sid, req)
    # every category has real skills
    for cat in CATEGORIES:
        assert any(s["category"] == cat for s in SKILLS.values()), cat
    # text-animation skills exist
    for sid in TEXT_ANIMATION_IDS:
        assert sid in SKILLS and SKILLS[sid]["category"] == "text_animation"


def test_all_builtin_skills_run_test_pass():
    failures = []
    for sid in SKILLS:
        res = run_test(USER, sid)
        if not res["passed"]:
            failures.append((sid, res.get("error")))
    assert failures == [], f"skills failed their run test: {failures[:10]}"


def test_text_animation_run_test_actually_renders():
    for sid in TEXT_ANIMATION_IDS:
        res = run_test(USER, sid)
        assert res["passed"], (sid, res.get("error"))
        overlay = res["output"]["overlay"]
        for key in ("anchor", "style", "safe_area", "start_ms", "duration_ms", "type"):
            assert key in overlay, (sid, key)
        assert res["extra"].get("rendered") is True
        assert res["extra"].get("max_alpha", 0) > 0
        assert res["extra"].get("width") == 1280 and res["extra"].get("height") == 720


def test_representative_skills_do_real_work():
    assert run_skill(USER, "script.word_count", {"text": "সমুদ্রের গভীরতা আমাদের কল্পনার চেয়েও বেশি।"})["output"]["words"] == 6
    assert run_skill(USER, "script.target_words", {"length_minutes": 10, "wpm": 140})["output"]["target_words"] == 1400
    assert run_skill(USER, "scene.scene_count", {"length_minutes": 20, "seconds_per_scene": 20})["output"]["scene_count"] == 60
    res = run_skill(USER, "media.license_check", {"license_name": "CC BY-NC-ND 4.0"})
    assert res["output"]["acceptable"] is False
    res = run_skill(USER, "media.license_check", {"license_name": "CC BY-SA 4.0"})
    assert res["output"]["acceptable"] is True
    res = run_skill(USER, "qc.check_bangla_spelling", {"text": "আমরা পরিক্ষা দিয়েছি।", "extra_map": {}})
    assert res["output"]["passed"] is False and res["output"]["issues"][0]["suggestion"] == "পরীক্ষা"
    res = run_skill(USER, "scene.allocate_timings", {"scenes": [{"narration": "প্রথম দৃশ্যের বর্ণনা এখানে থাকে।"}, {"narration": "দ্বিতীয় দৃশ্যের বর্ণনা একটু বড় এবং বিস্তারিত।"}], "wpm": 140, "start_ms": 0, "mode": "estimate"})
    t = res["output"]["timings"]
    assert t[0]["start_ms"] == 0 and t[1]["start_ms"] == t[0]["end_ms"] and t[1]["end_ms"] == res["output"]["total_ms"]
    res = run_skill(USER, "text.animated_counter", {"value": 71, "suffix": "%", "prefix": "", "text": "শতাংশ", "anchor": "top_right", "style_preset": "vibrant", "language": "bn", "start_ms": 500, "duration_ms": 3000})
    assert res["output"]["overlay"]["type"] == "animated_counter" and res["output"]["overlay"]["value"] == 71
    # unknown / missing inputs are rejected
    with pytest.raises(SkillError):
        run_skill(USER, "text.captions", {"text": 123})


def test_disable_and_enable_builtin_skill():
    sid = "script.hook_line"
    set_enabled(USER, sid, False)
    with pytest.raises(SkillDisabled):
        run_skill(USER, sid, {"topic": "সমুদ্র", "language": "bn"})
    listed = {s["id"]: s for s in list_skills(USER)["skills"]}
    assert listed[sid]["enabled"] is False
    res = run_test(USER, sid)
    assert res["passed"] is False
    set_enabled(USER, sid, True)
    assert run_test(USER, sid)["passed"] is True


def _manifest(**over):
    m = {
        "id": "custom.test.headline",
        "name": "Headline Formatter",
        "version": "1.0.0",
        "description": "Formats a headline in a template.",
        "agent_types": ["script", "delivery"],
        "inputs": {"type": "object", "properties": {"text": {"type": "string"}, "topic": {"type": "string"}}},
        "outputs": {"type": "object", "properties": {"text": {"type": "string"}}},
        "permissions": ["text.read", "text.transform"],
        "execution": {"mode": "declarative", "op": "template", "params": {"template": "{topic}: {text}"}, "timeout_ms": 2000},
    }
    m.update(over)
    return m


def test_custom_skill_add_run_toggle_export_import_delete():
    created = add_custom_skill(USER, _manifest())
    assert created["id"] == "custom.test.headline" and created["enabled"] is False
    # disabled custom skills cannot run
    with pytest.raises(SkillDisabled):
        run_skill(USER, "custom.test.headline", {"text": "গভীরতা", "topic": "সমুদ্র"})
    set_enabled(USER, "custom.test.headline", True)
    res = run_skill(USER, "custom.test.headline", {"text": "গভীরতা", "topic": "সমুদ্র"})
    assert res["output"]["text"] == "সমুদ্র: গভীরতা"
    # test with defaults also works
    assert run_test(USER, "custom.test.headline")["passed"] is True
    # listed with the rest
    listed = list_skills(USER, q="headline")
    assert any(s["id"] == "custom.test.headline" for s in listed["skills"])
    # update
    update_custom_skill(USER, "custom.test.headline", _manifest(execution={"mode": "declarative", "op": "uppercase", "params": {}, "timeout_ms": 1000}))
    assert run_skill(USER, "custom.test.headline", {"text": "abc", "topic": "x"})["output"]["text"] == "ABC"
    # export / delete / import round trip
    exported = export_custom_skills(USER)
    assert [s["id"] for s in exported["skills"]] == ["custom.test.headline"]
    delete_custom_skill(USER, "custom.test.headline")
    assert export_custom_skills(USER)["skills"] == []
    imported = import_custom_skills(USER, exported)
    assert imported["imported"] == ["custom.test.headline"] and imported["rejected"] == []
    delete_custom_skill(USER, "custom.test.headline")


@pytest.mark.parametrize("bad_perm", ["shell.exec", "fs.write", "secrets.read", "process.spawn", "env.read", "network.any", "admin.root"])
def test_unsafe_permissions_are_rejected(bad_perm):
    with pytest.raises(UnsafePermissionError) as info:
        validate_manifest(_manifest(permissions=["text.read", bad_perm]))
    assert "Unsafe permission rejected" in str(info.value)
    assert bad_perm not in ALLOWED_PERMISSIONS


def test_invalid_manifests_are_rejected():
    cases = [
        _manifest(id="Bad ID!"),
        _manifest(id="custom.test.headline", name=""),
        _manifest(version="v1"),
        _manifest(agent_types=[]),
        _manifest(agent_types=["hacker"]),
        _manifest(inputs="not-an-object"),
        _manifest(execution={"mode": "shell", "timeout_ms": 1000}),
        _manifest(execution={"mode": "declarative", "op": "eval", "timeout_ms": 1000}),
        _manifest(execution={"mode": "declarative", "op": "uppercase", "timeout_ms": 999999}),
        _manifest(execution={"mode": "http", "url": "http://insecure.example/hook", "timeout_ms": 1000}, permissions=["network.fetch"]),
        _manifest(execution={"mode": "http", "url": "https://example.com/hook", "timeout_ms": 1000}, permissions=["text.read"]),
        _manifest(execution={"mode": "declarative", "op": "uppercase", "timeout_ms": 1000}, permissions=["network.fetch"]),
        _manifest(id="script.hook_line"),
    ]
    for m in cases:
        with pytest.raises(SkillError):
            validate_manifest(m)
    missing = _manifest()
    del missing["permissions"]
    with pytest.raises(SkillError):
        validate_manifest(missing)


def test_http_manifest_requires_https_and_permission():
    m = _manifest(
        id="custom.test.webhook",
        execution={"mode": "http", "url": "https://hooks.example.com/skill", "method": "POST", "timeout_ms": 5000},
        permissions=["text.read", "network.fetch"],
    )
    normalized = validate_manifest(m)
    assert normalized["execution"]["mode"] == "http"
    add_custom_skill(USER, normalized)
    delete_custom_skill(USER, "custom.test.webhook")


def test_duplicate_custom_skill_rejected():
    add_custom_skill(USER, _manifest())
    with pytest.raises(SkillError):
        add_custom_skill(USER, _manifest())
    delete_custom_skill(USER, "custom.test.headline")


def test_import_reports_rejected_entries():
    payload = {"skills": [_manifest(), _manifest(id="custom.test.bad", permissions=["shell.exec"], execution={"mode": "declarative", "op": "uppercase", "timeout_ms": 1000})]}
    res = import_custom_skills(USER, payload)
    assert res["imported"] == ["custom.test.headline"]
    assert len(res["rejected"]) == 1 and "Unsafe permission" in res["rejected"][0]["error"]
    delete_custom_skill(USER, "custom.test.headline")


def test_builtin_registry_is_not_mutated_by_custom_skills():
    before = copy.deepcopy(sorted(SKILLS.keys()))
    add_custom_skill(USER, _manifest())
    assert sorted(SKILLS.keys()) == before
    delete_custom_skill(USER, "custom.test.headline")
