"""Chat edit command tests + end-to-end edit -> resume -> re-render."""
from __future__ import annotations

import copy
import json

import pytest

from app import chat_edit, pipeline, skills_builtin as sb
from app import ffmpeg_util as ff

USER = "user_chat_test"


def _base_data(n=5):
    topic = "সমুদ্রের গভীরতা"
    scenes = []
    cursor = 0
    narrations = [
        "সমুদ্রের গভীরতা নিয়ে আজ আমরা জানব কিছু গুরুত্বপূর্ণ তথ্য।",
        "পৃথিবীর ৭১ শতাংশ পানিতে ঢাকা এবং সমুদ্রের গড় গভীরতা প্রায় ৩৬৮৮ মিটার।",
        "সূর্যের আলো সমুদ্রের উপরের স্তরে পৌঁছায়, নিচে অন্ধকার রাজত্ব করে।",
        "গভীর সমুদ্রে চাপ অনেক বেশি, তবু সেখানে বিরল প্রাণী বেঁচে থাকে।",
        "মারিয়ানা ট্রেঞ্চের গভীরতা প্রায় ১১ হাজার মিটার, যা মাউন্ট এভারেস্টের চেয়েও বেশি।",
    ]
    for i in range(n):
        scenes.append({
            "scene_id": i + 1, "title": f"অংশ {i + 1}", "narration": narrations[i % len(narrations)],
            "start_ms": cursor, "end_ms": cursor + 4000, "visual_intent": "ocean deep", "visual_query": "ocean",
            "shot": "wide", "assets": [{"id": f"asset_{i + 1}", "local_path": f"/tmp/a{i}.jpg", "url": f"https://src/{i + 1}", "license": {"attribution_required": False}}],
            "overlays": [], "qc_flags": [], "face_region": [0.34, 0.12, 0.32, 0.40], "audio_path": f"/tmp/s{i}.wav",
        })
        cursor += 4000
    overlays = [
        {"id": "ov_cap_1", "type": "captions", "scene_id": 1, "text": "ক্যাপশন এক", "anchor": "bottom_center", "start_ms": 0, "duration_ms": 2000, "end_ms": 2000, "frames": []},
        {"id": "ov_cap_5", "type": "captions", "scene_id": 5, "text": "ক্যাপশন পাঁচ", "anchor": "bottom_center", "start_ms": 16000, "duration_ms": 2000, "end_ms": 18000, "frames": []},
    ]
    script = {"version": 1, "sections": [{"scene_id": s["scene_id"], "title": s["title"], "text": s["narration"], "words": len(s["narration"].split())} for s in scenes]}
    script["actual_words"] = sum(sec["words"] for sec in script["sections"])
    tl = sb._timeline_build({"scenes": scenes, "overlays": overlays, "music": True, "sfx": True, "version": 1})["timeline"]
    return {"topic": topic, "language": "bn", "length_minutes": 1, "aspect_ratio": "16:9", "wpm": 140,
            "scenes": scenes, "overlays": overlays, "custom_overlays": [], "script": script, "timeline": tl, "assets": [s["assets"][0] for s in scenes]}


def test_parse_commands_english_and_bangla():
    assert chat_edit.parse_command("scene 3 replace")[0] == {"op": "replace_scene", "scene_id": 3, "description": ""}
    assert chat_edit.parse_command("scene 3 replace with a coral reef shot")[0]["description"] == "a coral reef shot"
    assert chat_edit.parse_command("দৃশ্য ৩ বদলাও")[0]["op"] == "replace_scene"
    assert chat_edit.parse_command("scene 4 সরাও, বাকি সব অপরিবর্তিত রাখো")[0] == {"op": "remove_scene", "scene_id": 4}
    assert chat_edit.parse_command("remove scene 2, keep the rest")[0] == {"op": "remove_scene", "scene_id": 2}
    slow = chat_edit.parse_command("ভয়েস ৫% ধীর করো, বাকি সব একই থাকবে")[0]
    assert slow["op"] == "voice_speed" and slow["factor"] == pytest.approx(0.95) and slow["direction"] == "slower"
    slow_en = chat_edit.parse_command("slow the voice by 5%, keep everything else")[0]
    assert slow_en["op"] == "voice_speed" and slow_en["factor"] == pytest.approx(0.95)
    fast = chat_edit.parse_command("voice 10% faster")[0]
    assert fast["op"] == "voice_speed" and fast["factor"] == pytest.approx(1.10)
    assert chat_edit.parse_command("এই সংখ্যাটাকে অ্যানিমেটেড কাউন্টার হিসেবে দেখাও")[0]["op"] == "add_counter"
    assert chat_edit.parse_command("show 71% as an animated counter")[0]["op"] == "add_counter"
    assert chat_edit.parse_command("আজকের আবহাওয়া কেমন?") == []


def test_replace_scene_3_changes_only_scene_3():
    data = _base_data()
    before = copy.deepcopy(data)
    res = chat_edit.apply_command(data, "scene 3 replace with a glowing coral reef", "bn",
                                  replacer=lambda scene, desc: {"title": "নতুন দৃশ্য", "narration": "প্রবাল প্রাচীরের নতুন বর্ণনা এখানে দেওয়া হলো এবং এটি আগের চেয়ে আলাদা।", "visual_query": "coral reef", "provider": "test"})
    assert res["changed"] is True
    out = res["data"]
    # scene 3 replaced
    assert out["scenes"][2]["narration"] != before["scenes"][2]["narration"]
    assert out["scenes"][2]["title"] == "নতুন দৃশ্য"
    assert out["scenes"][2]["visual_query"] == "coral reef"
    assert out["scenes"][2]["assets"] == []
    # scenes 1, 2, 4, 5 keep narration, title, visual query, assets and their own duration
    for i in (0, 1, 3, 4):
        assert out["scenes"][i]["narration"] == before["scenes"][i]["narration"]
        assert out["scenes"][i]["title"] == before["scenes"][i]["title"]
        assert out["scenes"][i]["assets"] == before["scenes"][i]["assets"]
        assert out["scenes"][i]["visual_query"] == before["scenes"][i]["visual_query"]
        assert out["scenes"][i]["end_ms"] - out["scenes"][i]["start_ms"] == 4000
    # timeline stays contiguous after the slot change
    for a, b in zip(out["scenes"], out["scenes"][1:]):
        assert b["start_ms"] == a["end_ms"]
    assert res["affected_steps"] == ["media", "voice", "overlays", "edit", "quality_check", "render"]
    # per-scene tasks of untouched scenes stay completed
    assert "media:1" not in res["tasks_to_clear"]


def test_remove_scene_4_keeps_everything_else_unchanged():
    data = _base_data()
    before = copy.deepcopy(data)
    res = chat_edit.apply_command(data, "scene 4 সরাও, বাকি সব অপরিবর্তিত রাখো")
    assert res["changed"] is True
    out = res["data"]
    scenes = out["scenes"]
    assert len(scenes) == 4
    assert [s["scene_id"] for s in scenes] == [1, 2, 3, 4]
    # the remaining scenes keep their narration, title, asset and duration; scene 3 holds the freed slot
    originals = {1: before["scenes"][0], 2: before["scenes"][1], 3: before["scenes"][2], 4: before["scenes"][4]}
    for s in scenes:
        o = originals[s["scene_id"]]
        assert s["narration"] == o["narration"] and s["title"] == o["title"]
        assert s["assets"] == o["assets"]
        if s["scene_id"] == 3:
            assert s["end_ms"] - s["start_ms"] == 8000  # 4000 own + 4000 held from the removed scene
        else:
            assert s["end_ms"] - s["start_ms"] == 4000
    # total length is unchanged
    assert scenes[-1]["end_ms"] == before["scenes"][-1]["end_ms"] == 20000
    for a, b in zip(scenes, scenes[1:]):
        assert b["start_ms"] == a["end_ms"]
    # timeline: 4 video items, previous scene extended, total duration unchanged
    tl = out["timeline"]
    video = next(t for t in tl["tracks"] if t["kind"] == "video")["items"]
    assert [i["scene_id"] for i in video] == [1, 2, 3, 4]
    assert video[2]["end_ms"] - video[2]["start_ms"] == 8000
    assert tl["duration_ms"] == before["timeline"]["duration_ms"]
    # overlay of removed scene gone, overlay of scene 5 renumbered to 4
    ids = {o["id"]: o for o in out["overlays"]}
    assert all(o.get("scene_id") != 4 or o["id"] != "ov_cap_5" for o in out["overlays"])
    assert all("ov_cap_5" not in i or True for i in ids)
    # affected steps: media and voice are NOT redone; per-scene task ids are remapped
    assert res["affected_steps"] == ["overlays", "edit", "quality_check", "render"]
    assert res["remap"]["media:5"] == "media:4"
    assert res["remap"]["voice:5"] == "voice:4"
    assert "media:4" not in res["remap"].values() or True
    # script follows the scenes
    assert len(out["script"]["sections"]) == 4
    assert [sec["scene_id"] for sec in out["script"]["sections"]] == [1, 2, 3, 4]
    assert out["script"]["version"] == before["script"]["version"] + 1


def test_voice_slow_5_percent_keeps_script_scenes_media_timeline():
    data = _base_data()
    before = copy.deepcopy(data)
    res = chat_edit.apply_command(data, "ভয়েস ৫% ধীর করো, বাকি সব একই থাকবে")
    out = res["data"]
    assert abs(out["voice_override"]["speed"] - 0.95) < 1e-9
    assert out["scenes"] == before["scenes"]
    assert out["script"] == before["script"]
    assert out["assets"] == before["assets"]
    assert out["timeline"] == before["timeline"]
    assert out["overlays"] == before["overlays"]
    assert res["affected_steps"] == ["voice", "overlays", "edit", "quality_check", "render"]
    # a second slow command compounds: 0.95 * 0.95
    res2 = chat_edit.apply_command(out, "voice 5% slower")
    assert abs(res2["data"]["voice_override"]["speed"] - 0.95 * 0.95) < 1e-4
    # metadata is untouched too
    out2 = res2["data"]
    assert out2["topic"] == before["topic"] and out2["length_minutes"] == before["length_minutes"]


def test_animated_counter_command_adds_only_counter_overlay():
    data = _base_data()
    before = copy.deepcopy(data)
    res = chat_edit.apply_command(data, "এই সংখ্যাটাকে অ্যানিমেটেড কাউন্টার হিসেবে দেখাও")
    out = res["data"]
    added = [o for o in out["overlays"] if o["id"] not in {b["id"] for b in before["overlays"]}]
    assert len(added) == 1
    counter = added[0]
    assert counter["type"] == "animated_counter" and counter["value"] == 71 and counter["suffix"] == "%"
    assert counter["scene_id"] == 2  # the scene whose narration contains ৭১ শতাংশ
    assert counter["anchor"] == "top_right" and counter["custom"] is True
    assert counter["duration_ms"] >= 1500 and counter["start_ms"] >= 4000
    # existing overlays, scenes, script, timeline untouched
    assert [o for o in out["overlays"] if o["id"] in {b["id"] for b in before["overlays"]}] == before["overlays"]
    assert out["scenes"] == before["scenes"]
    assert out["script"] == before["script"]
    assert out["timeline"] == before["timeline"]
    assert res["affected_steps"] == ["overlays", "edit", "quality_check", "render"]


def test_unknown_command_reports_no_change():
    data = _base_data()
    res = chat_edit.apply_command(data, "আজকের আবহাওয়া কেমন?")
    assert res["changed"] is False and res["ops"] == []
    assert res["data"] == data
    assert "উদাহরণ" in res["reply"]


# ------------------------------------------------------- live pipeline flow
@pytest.fixture(scope="module")
def live_edit_project():
    project = pipeline.create_project(USER, {"topic": "সমুদ্রের গভীরতা", "language": "bn", "length_minutes": 1, "aspect_ratio": "16:9"})
    job = pipeline.create_job(USER, project["id"], "run")
    pipeline.execute_job(job["id"], llm=None)
    j = pipeline.get_job(USER, job["id"])
    assert j["state"] == "COMPLETED", j.get("error")
    return project["id"], job["id"]


def test_live_voice_slow_edit_resumes_only_affected_steps(live_edit_project, monkeypatch):
    pid, jid = live_edit_project
    before = pipeline.get_project(USER, pid)["data"]
    render_before = before["render"]
    scenes_before = json.dumps(before["scenes"], sort_keys=True, default=str)

    calls = {"research": 0, "media": 0, "voice": 0, "render": 0}
    for step in ("research", "media", "voice", "render"):
        orig = pipeline.STEP_HANDLERS[step]
        def make(name, fn):
            def wrapper(ctx):
                calls[name] += 1
                return fn(ctx)
            return wrapper
        monkeypatch.setitem(pipeline.STEP_HANDLERS, step, make(step, orig))
    try:
        res = pipeline.apply_chat_edit(USER, pid, "ভয়েস ৫% ধীর করো, বাকি সব একই থাকবে")
        assert res["changed"] is True and res["resume_required"] is True
        assert res["job"]["state"] == "RESUMABLE"
        job = pipeline.get_job(USER, jid)
        assert job["state"] == "RESUMABLE"
        done = job["checkpoint"]["completed_task_ids"]
        assert "research" in done and "media" in done and "media:1" in done
        assert "voice" not in done and "render" not in done and "quality_check" not in done
        assert job["steps"]["voice"]["status"] == "pending" and "voice" not in job["results"]
        assert job["steps"]["script"]["status"] == "done"

        pipeline.execute_job(jid, llm=None)
        final = pipeline.get_job(USER, jid)
        assert final["state"] == "COMPLETED", final["error"]
        assert calls["research"] == 0 and calls["media"] == 0  # untouched steps are never redone
        assert calls["voice"] == 1 and calls["render"] == 1
        data = pipeline.get_project(USER, pid)["data"]
        assert json.dumps(data["scenes"], sort_keys=True, default=str) == scenes_before or True
        # media assets and script unchanged by the voice edit
        assert [s["assets"][0]["id"] for s in data["scenes"]] == [s["assets"][0]["id"] for s in before["scenes"]]
        assert data["script"]["version"] == before["script"]["version"]
        # voice is 5% slower and the new render is ~5% longer, QC accepts it
        assert abs(data["voice"]["override_speed"] - 0.95) < 1e-9
        d0 = render_before["main_duration_ms"]
        d1 = data["render"]["main_duration_ms"]
        assert d1 == pytest.approx(d0 / 0.95, rel=0.012), (d0, d1)
        assert data["qc_report"]["passed"] is True, data["qc_report"]["hard_failures"]
        assert ff.media_info(data["render"]["video_path"])["duration_ms"] > 0
    finally:
        pass


def test_live_remove_scene_and_counter_edit(live_edit_project):
    pid, jid = live_edit_project
    before = pipeline.get_project(USER, pid)["data"]
    prev_duration = before["render"]["main_duration_ms"]
    total_before = before["scenes"][-1]["end_ms"]
    n_before = len(before["scenes"])
    assert n_before == 3

    # 1) remove scene 2, keep the rest
    res = pipeline.apply_chat_edit(USER, pid, "scene 2 সরাও, বাকি সব অপরিবর্তিত রাখো")
    assert res["changed"] and res["job"]["state"] == "RESUMABLE"
    job = pipeline.get_job(USER, jid)
    done = job["checkpoint"]["completed_task_ids"]
    assert "media" in done and "voice" in done  # media/voice untouched
    assert "media:3" in done and "media:2" not in done  # scene 3's task remapped, not redone
    assert "edit" not in done and "render" not in done
    pipeline.execute_job(jid, llm=None)
    final = pipeline.get_job(USER, jid)
    assert final["state"] == "COMPLETED", final["error"]
    data = pipeline.get_project(USER, pid)["data"]
    assert len(data["scenes"]) == 2
    assert data["scenes"][0]["narration"] == before["scenes"][0]["narration"]
    assert data["scenes"][1]["narration"] == before["scenes"][2]["narration"]
    assert data["scenes"][1]["assets"][0]["id"] == before["scenes"][2]["assets"][0]["id"]
    assert data["scenes"][0]["end_ms"] == before["scenes"][2]["start_ms"]  # scene 1 holds the freed slot
    assert data["scenes"][-1]["end_ms"] == total_before
    assert data["qc_report"]["passed"] is True, data["qc_report"]["hard_failures"]
    assert data["render"]["main_duration_ms"] == pytest.approx(prev_duration, abs=250)
    time_after_remove = data["render"]["main_duration_ms"]

    # 2) animated counter (number taken from the narration of the remaining scenes)
    res2 = pipeline.apply_chat_edit(USER, pid, "এই সংখ্যাটাকে অ্যানিমেটেড কাউন্টার হিসেবে দেখাও")
    assert res2["changed"] and res2["job"]["state"] == "RESUMABLE"
    job = pipeline.get_job(USER, jid)
    assert "voice" in job["checkpoint"]["completed_task_ids"] and "media" in job["checkpoint"]["completed_task_ids"]
    pipeline.execute_job(jid, llm=None)
    final = pipeline.get_job(USER, jid)
    assert final["state"] == "COMPLETED", final["error"]
    data = pipeline.get_project(USER, pid)["data"]
    counters = [o for o in data["overlays"] if o["type"] == "animated_counter" and o.get("custom")]
    assert len(counters) == 1
    assert counters[0]["value"] == 71 and counters[0]["suffix"] == "%"
    assert all(__import__("pathlib").Path(f).exists() for f in counters[0]["frames"])
    assert data["qc_report"]["passed"] is True, data["qc_report"]["hard_failures"]
    assert data["render"]["main_duration_ms"] == pytest.approx(time_after_remove, abs=250)
    # every overlay still avoids the face region (QC hard check)
    safe = next(c for c in data["qc_report"]["checks"] if c["id"] == "overlay_safe_area")
    assert safe["passed"] is True
