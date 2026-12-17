"""End-to-end offline pipeline + checkpoint/resume tests (real FFmpeg render)."""
from __future__ import annotations

import copy
import json

import pytest

from app import db, pipeline, presenter
from app import ffmpeg_util as ff
from app.media import validate_license_record
from app.pipeline import STEP_HANDLERS, JobPausedNetwork, JobPausedQuota, STEPS

USER = "user_pipeline_test"


def _new_project(minutes=1, language="bn", topic="সমুদ্রের গভীরতা", aspect="16:9"):
    project = pipeline.create_project(USER, {"topic": topic, "language": language, "length_minutes": minutes, "aspect_ratio": aspect})
    job = pipeline.create_job(USER, project["id"], "run")
    return project, job


@pytest.fixture(scope="module")
def completed():
    project = pipeline.create_project(USER, {"topic": "সমুদ্রের গভীরতা", "language": "bn", "length_minutes": 1, "aspect_ratio": "16:9"})
    job = pipeline.create_job(USER, project["id"], "run")
    pipeline.execute_job(job["id"], llm=None)
    return pipeline.get_job(USER, job["id"]), pipeline.get_project(USER, project["id"])


def test_full_offline_run_completes_all_10_steps(completed):
    job, project = completed
    assert job["state"] == "COMPLETED", job.get("error")
    for step in STEPS:
        assert job["steps"][step]["status"] == "done", step
        assert step in job["results"], step
        assert step in job["checkpoint"]["completed_task_ids"], step
    data = project["data"]
    # research / fact check / script / scene plan
    assert data["research"]["local_mode"] is True
    assert data["fact_check"]["verified"] >= 0
    script = data["script"]
    assert script["target_words"] == 140
    assert abs(script["actual_words"] - 140) <= 14, script["actual_words"]
    assert len(script["sections"]) == data["expected_scenes"] == 3
    scenes = data["scenes"]
    assert len(scenes) == 3
    assert "সমুদ্র" in data["topic"]
    for i, sc in enumerate(scenes):
        for key in ("scene_id", "narration", "start_ms", "end_ms", "visual_intent", "assets", "overlays", "qc_flags"):
            assert key in sc, (i, key)
        assert sc["scene_id"] == i + 1
        assert sc["narration"].strip()
        assert sc["end_ms"] > sc["start_ms"]
        assert len(sc["assets"]) == 1 and sc["assets"][0]["local_path"]
        assert (i == 0) or (sc["start_ms"] == scenes[i - 1]["end_ms"])
        problems = validate_license_record(sc["assets"][0]["license"])
        assert problems == [], problems
        assert sc["assets"][0]["license"]["project_id"] == project["id"]
    # no repeated media across scenes (no padding with repeated shots)
    assert len({sc["assets"][0]["license"]["source_url"] for sc in scenes}) == len(scenes)
    # voice with per-sentence timing
    voice = data["voice"]
    assert voice["provider"] == "offline-silence" and voice["silent_fallback"] is True
    assert voice["voice_id"] == presenter.DEFAULT_PRESENTER["voice"]["voice_id"]
    assert len(data["sentences"]) >= 3
    for s in data["sentences"]:
        assert s["end_ms"] > s["start_ms"] and s["text"]
    # overlays: rendered to real PNG frames
    overlays = data["overlays"]
    types = {o["type"] for o in overlays}
    assert {"title_card", "lower_third", "chapter_marker", "captions", "progress_bar"} <= types
    for o in overlays:
        assert o["frames"] and all(__import__("pathlib").Path(f).exists() for f in o["frames"])
        assert o["bbox"] and o["duration_ms"] > 0
        assert "start_ms" in o and "anchor" in o and "safe_area" in o
    # multi-track timeline
    tl = data["timeline"]
    assert tl["version"] == 1
    kinds = [t["kind"] for t in tl["tracks"]]
    assert kinds == ["video", "overlays", "voice", "music", "sfx"]
    assert all(t["items"] for t in tl["tracks"])
    assert tl["duration_ms"] == scenes[-1]["end_ms"]
    # QC
    report = data["qc_report"]
    assert report["passed"] is True, report["hard_failures"]
    ids = {c["id"] for c in report["checks"]}
    assert {"narration", "media", "spelling", "subtitle_bounds", "overlay_safe_area", "license", "duration", "word_count", "scene_count"} <= ids
    # render
    render = data["render"]
    assert render["watermark"] is False and render["video_codec"] == "h264" and render["audio_codec"] == "aac"
    assert render["width"] == 1280 and render["height"] == 720
    assert render["size_bytes"] > 50_000
    assert __import__("pathlib").Path(render["video_path"]).exists()
    info = ff.media_info(render["video_path"])
    assert info["width"] == 1280 and info["height"] == 720
    assert abs(info["duration_ms"] - 60_000) <= 2_500, info
    # checkpoint content required by the blueprint
    cp = job["checkpoint"]
    for key in ("project_id", "job_id", "completed_task_ids", "current_task", "scene_index", "asset_ids",
                "script_version", "voice_provider", "voice_id", "voice_settings", "timeline_version",
                "render_settings", "last_success_at", "retry_count"):
        assert key in cp, key
    assert cp["project_id"] == project["id"] and cp["job_id"] == job["id"]
    assert len(cp["asset_ids"]) == 3
    assert cp["script_version"] == 1 and cp["timeline_version"] == 1
    assert cp["render_settings"]["video_codec"] == "libx264"
    # per-scene sub tasks recorded
    for i in (1, 2, 3):
        assert f"media:{i}" in cp["completed_task_ids"]
        assert f"voice_raw:{i}" in cp["completed_task_ids"]


def test_qc_reported_for_every_step_result(completed):
    job, _ = completed
    assert job["results"]["research"]["data"]["notes"]
    assert job["results"]["scene_plan"]["data"]["scene_count"] == 3
    assert job["results"]["media"]["data"]["assets"]
    assert job["results"]["voice"]["data"]["sentences"]
    assert job["results"]["overlays"]["data"]["count"] >= 5
    assert job["results"]["edit"]["data"]["timeline"]["tracks"]
    assert job["results"]["quality_check"]["data"]["report"]["passed"] is True
    assert job["results"]["render"]["data"]["video_path"]


def test_quota_pause_then_resume_skips_finished_tasks(monkeypatch, tmp_path):
    project, job = _new_project(1)
    calls = {"script": 0, "research": 0, "media": 0, "voice": 0}

    orig_script = STEP_HANDLERS["script"]
    def flaky_script(ctx):
        calls["script"] += 1
        if calls["script"] == 1:
            raise JobPausedQuota("Gemini quota exhausted and free pool busy", retry_after=30)
        return orig_script(ctx)
    def counting_research(ctx):
        calls["research"] += 1
        return orig_research(ctx)
    def counting_media(ctx):
        calls["media"] += 1
        return orig_media(ctx)
    def counting_voice(ctx):
        calls["voice"] += 1
        return orig_voice(ctx)
    def fake_render(ctx):
        out = tmp_path / "fake.mp4"
        out.write_bytes(b"fake-mp4-bytes")
        return {"video_path": str(out), "width": 1280, "height": 720, "duration_ms": 60000, "size_bytes": 14,
                "video_codec": "h264", "audio_codec": "aac", "watermark": False, "render_settings": {}, "url": "/x"}

    orig_research = STEP_HANDLERS["research"]
    orig_media = STEP_HANDLERS["media"]
    orig_voice = STEP_HANDLERS["voice"]
    orig_render = STEP_HANDLERS["render"]
    monkeypatch.setitem(STEP_HANDLERS, "script", flaky_script)
    monkeypatch.setitem(STEP_HANDLERS, "research", counting_research)
    monkeypatch.setitem(STEP_HANDLERS, "media", counting_media)
    monkeypatch.setitem(STEP_HANDLERS, "voice", counting_voice)
    monkeypatch.setitem(STEP_HANDLERS, "render", fake_render)
    try:
        pipeline.execute_job(job["id"], llm=None)
        paused = pipeline.get_job(USER, job["id"])
        assert paused["state"] == "PAUSED_QUOTA"
        assert "quota" in (paused["error"] or "").lower()
        done = paused["checkpoint"]["completed_task_ids"]
        assert "research" in done and "fact_check" in done and "script" not in done and "media" not in done
        assert paused["steps"]["script"]["status"] == "running"
        assert paused["results"]["research"]["data"]["notes"]
        assert calls == {"script": 1, "research": 1, "media": 0, "voice": 0}

        resumed = pipeline.resume_job(USER, job["id"])
        assert resumed["state"] == "PENDING"
        pipeline.execute_job(job["id"], llm=None)
        final = pipeline.get_job(USER, job["id"])
        assert final["state"] == "COMPLETED", final["error"]
        # finished tasks were never redone
        assert calls["research"] == 1 and calls["script"] == 2 and calls["media"] == 1 and calls["voice"] == 1
        tasks = final["checkpoint"]["completed_task_ids"]
        assert tasks.count("research") == 1 and tasks.count("script") == 1
        assert tasks.count("media:1") == 1
    finally:
        monkeypatch.setitem(STEP_HANDLERS, "script", orig_script)
        monkeypatch.setitem(STEP_HANDLERS, "research", orig_research)
        monkeypatch.setitem(STEP_HANDLERS, "media", orig_media)
        monkeypatch.setitem(STEP_HANDLERS, "voice", orig_voice)
        monkeypatch.setitem(STEP_HANDLERS, "render", orig_render)


def test_network_pause_then_resume(monkeypatch, tmp_path):
    project, job = _new_project(1, topic="মহাকাশ")
    calls = {"scene_plan": 0}
    orig_plan = STEP_HANDLERS["scene_plan"]
    orig_render = STEP_HANDLERS["render"]

    def flaky_plan(ctx):
        calls["scene_plan"] += 1
        if calls["scene_plan"] == 1:
            raise JobPausedNetwork("network unreachable", retry_after=15)
        return orig_plan(ctx)

    def fake_render(ctx):
        out = tmp_path / "fake2.mp4"
        out.write_bytes(b"fake")
        return {"video_path": str(out), "width": 1280, "height": 720, "duration_ms": 60000, "size_bytes": 4,
                "video_codec": "h264", "audio_codec": "aac", "watermark": False, "render_settings": {}, "url": "/y"}

    monkeypatch.setitem(STEP_HANDLERS, "scene_plan", flaky_plan)
    monkeypatch.setitem(STEP_HANDLERS, "render", fake_render)
    try:
        pipeline.execute_job(job["id"], llm=None)
        paused = pipeline.get_job(USER, job["id"])
        assert paused["state"] == "PAUSED_NETWORK"
        assert "network" in (paused["error"] or "").lower()
        assert "scene_plan" not in paused["checkpoint"]["completed_task_ids"]
        assert "script" in paused["checkpoint"]["completed_task_ids"]
        pipeline.execute_job(job["id"], llm=None)  # direct resume
        final = pipeline.get_job(USER, job["id"])
        assert final["state"] == "COMPLETED", final["error"]
        assert calls["scene_plan"] == 2
    finally:
        monkeypatch.setitem(STEP_HANDLERS, "scene_plan", orig_plan)
        monkeypatch.setitem(STEP_HANDLERS, "render", orig_render)


def test_running_job_becomes_resumable_after_restart():
    project, job = _new_project(1)
    pipeline.save_job(job["id"], state="RUNNING")
    steps = {"research": {"status": "running", "updated_at": None, "summary": ""}}
    pipeline.save_job(job["id"], steps=steps)
    pipeline.worker_startup_recovery()
    row = pipeline.get_job(USER, job["id"])
    assert row["state"] == "RESUMABLE"
    assert row["steps"]["research"]["status"] == "pending"


def test_resume_completed_job_does_nothing(completed, monkeypatch):
    job, _ = completed
    def boom(ctx):
        raise AssertionError("step handler must not run for a completed job")
    for step in STEPS:
        monkeypatch.setitem(STEP_HANDLERS, step, boom)
    res = pipeline.resume_job(USER, job["id"])
    assert res["state"] == "COMPLETED"
    pipeline.execute_job(job["id"], llm=None)
    assert pipeline.get_job(USER, job["id"])["state"] == "COMPLETED"


def test_keys_and_model_changes_never_change_presenter_script_scenes_timeline(completed):
    from app.key_manager import GeminiKeyManager, MemoryKeyRepo

    job, project = completed
    before = project["data"]
    snapshot = json.dumps({k: before[k] for k in ("script", "scenes", "timeline", "voice", "overlays")}, sort_keys=True, default=str)
    presenter_before = presenter.get_presenter(USER)

    km = GeminiKeyManager(MemoryKeyRepo())
    k1 = km.add_key(USER, "AIzaSyFAKE-KEY-0000000001", "Key 1")
    k2 = km.add_key(USER, "AIzaSyFAKE-KEY-0000000002", "Key 2", "paid")
    km.set_agent_model(USER, "script", "gemini-2.5-flash-lite", k1["id"])
    km.set_agent_model(USER, "script", "gemini-2.5-pro", k2["id"])
    km.set_paid_consent(USER, True)
    km.remove_key(USER, k1["id"])

    project_after = pipeline.get_project(USER, project["id"])
    after = project_after["data"]
    snapshot_after = json.dumps({k: after[k] for k in ("script", "scenes", "timeline", "voice", "overlays")}, sort_keys=True, default=str)
    assert snapshot_after == snapshot
    presenter_after = presenter.get_presenter(USER)
    assert presenter_after == presenter_before
    assert project_after["presenter"]["voice"]["voice_id"] == presenter_before["voice"]["voice_id"] == "bn-BD-free-female"


def test_length_rules_for_5_10_20_minutes():
    from app import content

    for minutes, wpm in ((5, 140), (10, 140), (20, 140)):
        target = content.target_word_count(minutes, "bn")
        assert target == int(round(minutes * 140))
        scenes = content.expected_scene_count(minutes)
        assert scenes == minutes * 3  # 15 / 30 / 60 scenes at ~20s each
        # offline script planning for the same length produces matching words and scenes without repeating sentences
        project = {"topic": "সমুদ্রের গভীরতা", "language": "bn", "length_minutes": minutes,
                   "data": {}}
        research = content.local_research(project, [])
        script = content.local_script(project, research)
        assert len(script["sections"]) == scenes
        assert abs(script["actual_words"] - target) <= target * 0.10, (minutes, script["actual_words"], target)
        sentences = [s.strip() for sec in script["sections"] for s in sec["text"].split("।") if len(s.strip()) > 25]
        assert len(sentences) == len(set(sentences)), "script must not repeat sentences"
        timings = content.estimate_duration_ms(" ".join(sec["text"] for sec in script["sections"]), wpm)
        assert abs(timings - minutes * 60_000) <= minutes * 60_000 * 0.10
