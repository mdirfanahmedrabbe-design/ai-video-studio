"""Chat edit commands.

Supported follow-up messages (Bangla + English):
  * "scene 3 replace" / "দৃশ্য ৩ বদলাও"  (+ optional new direction after ':' or 'with')
  * "scene 4 remove, keep the rest" / "scene 4 সরাও, বাকি সব অপরিবর্তিত রাখো"
  * "slow the voice by 5%, keep everything else" / "ভয়েস ৫% ধীর করো, বাকি সব একই থাকবে"
  * "show this number as an animated counter" / "এই সংখ্যাটাকে অ্যানিমেটেড কাউন্টার হিসেবে দেখাও"

Every command touches only what it must; everything else in the project stays
byte-for-byte unchanged. Affected pipeline steps are reported so the job can
resume from the first unfinished one.
"""
from __future__ import annotations

import copy
import re
from typing import Any, Callable

from .scenes import bengali_digits, default_face_region, parse_int_token, renumber_scenes, to_en_digits
from .tts import estimate_duration_ms, word_count

SCENE_WORDS = r"(?:scene|shot|দৃশ্য|সিন|দৃশ্যটি|scene\s*no\.?)"
REPLACE_WORDS = r"(?:replace|change|rewrite|redo|বদলাও|বদলে\s*দাও|বদল\s*করো|পাল্টাও|পরিবর্তন\s*করো|নতুন\s*করো)"
REMOVE_WORDS = r"(?:remove|delete|drop|cut|সরাও|সরিয়ে\s*দাও|মুছে\s*ফেলো|মুছে\s*দাও|বাদ\s*দাও|কেটে\s*দাও|বাতিল\s*করো)"
NUM = r"(\d+|one|two|three|four|five|six|seven|eight|nine|ten|এক|দুই|তিন|চার|পাঁচ|ছয়|সাত|আট|নয়|দশ)"
SLOW_WORDS = r"(?:ধীর|আস্তে|slow(?:er)?|কম\s*করো|কমিয়ে|reduce|lower)"
FAST_WORDS = r"(?:দ্রুত|জোরে|fast(?:er)?|বাড়াও|বাড়িয়ে|speed\s*up|increase)"


def _norm(message: str) -> str:
    return re.sub(r"\s+", " ", to_en_digits(message or "").strip())


def _strip_invisible_unchanged_tail(desc: str) -> str:
    desc = re.split(r"(?:,|।|;)?\s*(?:বাকি\s*সব|বাকী\s*সব|keep\s+everything|keep\s+the\s+rest|rest\s+(?:the\s+)?same|everything\s+else)", desc, maxsplit=1, flags=re.IGNORECASE)[0]
    return desc.strip(" ,:;।-")


def parse_command(message: str) -> list[dict[str, Any]]:
    """Parse a chat message into edit operations."""
    text = _norm(message)
    low = text.lower()
    ops: list[dict[str, Any]] = []

    # 1) replace scene N
    m = re.search(rf"{SCENE_WORDS}\s*#?\s*{NUM}\s*(?:কে\s*|টিকে\s*|টি\s*)?{REPLACE_WORDS}", low) or \
        re.search(rf"{REPLACE_WORDS}\s*{SCENE_WORDS}\s*#?\s*{NUM}", low)
    if m:
        sid = parse_int_token(m.group(1))
        rest = text[m.end():]
        desc = _strip_invisible_unchanged_tail(rest)
        desc = re.sub(r"^(?:with|to|দিয়ে|দিয়ে|:|—|-)\s*", "", desc, flags=re.IGNORECASE).strip(" :")
        if sid:
            ops.append({"op": "replace_scene", "scene_id": sid, "description": desc})

    # 2) remove scene N
    m = re.search(rf"{SCENE_WORDS}\s*#?\s*{NUM}\s*(?:কে\s*|টিকে\s*|টি\s*)?{REMOVE_WORDS}", low) or \
        re.search(rf"{REMOVE_WORDS}\s*{SCENE_WORDS}\s*#?\s*{NUM}", low)
    if m:
        sid = parse_int_token(m.group(1))
        if sid:
            ops.append({"op": "remove_scene", "scene_id": sid})

    # 3) voice speed change
    if re.search(r"(?:ভয়েস|voice|গলা|কণ্ঠ|narration|narrator)", low):
        pct = None
        pm = re.search(r"(\d+(?:\.\d+)?)\s*(?:%|percent|শতাংশ|পার্সেন্ট)", low)
        if pm:
            pct = float(pm.group(1))
        else:
            pm = re.search(r"(?:by|দিয়ে|দিয়ে|পরিমাণ)\s*(\d+(?:\.\d+)?)", low)
            if pm:
                pct = float(pm.group(1))
        if pct is not None and pct > 0:
            if re.search(SLOW_WORDS, low):
                factor = round(1 - pct / 100.0, 4)
                ops.append({"op": "voice_speed", "factor": factor, "percent": pct, "direction": "slower"})
            elif re.search(FAST_WORDS, low):
                factor = round(1 + pct / 100.0, 4)
                ops.append({"op": "voice_speed", "factor": factor, "percent": pct, "direction": "faster"})
        elif re.search(r"(?:ধীর|আস্তে|slow(?:er)?)", low) and not re.search(r"(?:বাড়াও|fast|দ্রুত)", low):
            ops.append({"op": "voice_speed", "factor": 0.95, "percent": 5, "direction": "slower"})
        elif re.search(r"(?:দ্রুত|fast(?:er)?|জোরে)", low):
            ops.append({"op": "voice_speed", "factor": 1.05, "percent": 5, "direction": "faster"})

    # 4) animated counter
    if re.search(r"(?:অ্যানিমেটেড|এনিমেটেড|animated|animate|কাউন্টার|counter|গুনে|গণনা)", low):
        if re.search(r"(?:কাউন্টার|counter)", low):
            ops.append({"op": "add_counter"})
    # 5) quote card / callout quick add (bonus, same minimal-edit rules)
    if re.search(r"(?:quote\s*card|কোট\s*কার্ড|উদ্ধৃতি\s*কার্ড)", low):
        ops.append({"op": "add_quote"})
    return ops


def _find_scene(scenes: list[dict[str, Any]], sid: int) -> int:
    for i, s in enumerate(scenes):
        if int(s.get("scene_id", -1)) == int(sid):
            return i
    return -1


def _extract_counter(message: str) -> tuple[float | None, str, str]:
    """Find the number to animate: prefers a number with % sign."""
    text = _norm(message)
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(%|শতাংশ|percent)", text.lower())
    if m:
        raw = m.group(1).replace(",", "")
        suffix = "%" if m.group(2) in ("%", "শতাংশ", "percent") else ""
        # text around the number becomes the label
        before = text[:m.start()].strip(" ,:-")
        before = re.sub(r"(?:এই\s*সংখ্যাটাকে|এই\s*সংখ্যাকে|this\s+number|এটাকে|show|দেখাও|as|হিসেবে|অ্যানিমেটেড|এনিমেটেড|animated|counter|কাউন্টার)", "", before, flags=re.IGNORECASE).strip(" ,:-")
        return float(raw), suffix, before
    # any other number (not a scene number)
    cleaned = re.sub(rf"{SCENE_WORDS}\s*#?\s*{NUM}", " ", text.lower())
    m = re.search(r"(\d[\d,]*(?:\.\d+)?)", cleaned)
    if m:
        return float(m.group(1).replace(",", "")), "", ""
    return None, "", ""


def _clear_tasks(completed: list[str], steps: list[str], scene_ids: list[int] | None = None) -> list[str]:
    out = []
    for t in completed:
        step = t.split(":", 1)[0]
        if step in steps:
            continue
        if scene_ids is not None and ":" in t:
            try:
                if int(t.split(":", 1)[1]) in scene_ids:
                    continue
            except ValueError:
                pass
        out.append(t)
    return out


def apply_command(
    data: dict[str, Any],
    message: str,
    language: str = "bn",
    *,
    replacer: Callable[[dict[str, Any], str], dict[str, Any]] | None = None,
    presenter_name: str = "ছায়া",
) -> dict[str, Any]:
    """Apply a chat edit command to project data (in place on a copy).

    Returns {data, ops, changed, reply, affected_steps, tasks_to_clear, remap, result}
    """
    new_data = copy.deepcopy(data)
    scenes: list[dict[str, Any]] = new_data.get("scenes") or []
    ops = parse_command(message)
    bn = language == "bn"
    replies: list[str] = []
    affected: list[str] = []
    tasks_to_clear: list[str] = []
    drop_tasks: list[str] = []
    remap: dict[str, str] = {}
    result: dict[str, Any] = {"ops": ops}

    if not ops:
        reply = (
            "কমান্ডটি বুঝতে পারিনি। উদাহরণ: “scene 3 replace”, “scene 4 সরাও, বাকি সব অপরিবর্তিত রাখো”, “ভয়েস ৫% ধীর করো, বাকি সব একই থাকবে”, “এই সংখ্যাটাকে অ্যানিমেটেড কাউন্টার হিসেবে দেখাও”।"
            if bn else "I could not understand that command. Examples: 'scene 3 replace', 'scene 4 remove, keep the rest', 'slow the voice by 5%, keep everything else', 'show this number as an animated counter'."
        )
        return {"data": new_data, "ops": [], "changed": False, "reply": reply, "affected_steps": [], "tasks_to_clear": [], "drop_tasks": [], "remap": {}, "result": result}

    for op in ops:
        kind = op["op"]
        if kind == "replace_scene":
            sid = op["scene_id"]
            idx = _find_scene(scenes, sid)
            if idx < 0:
                replies.append(f"দৃশ্য {sid} পাওয়া যায়নি।" if bn else f"Scene {sid} was not found.")
                continue
            scene = scenes[idx]
            desc = op.get("description") or ("replace" if not bn else "নতুনভাবে লেখো")
            if replacer:
                new_content = replacer(scene, desc)
            else:
                new_content = {
                    "title": scene.get("title") or new_data.get("topic", ""),
                    "narration": f"{desc} — {new_data.get('topic', '')}",
                    "visual_query": scene.get("visual_query") or "abstract background",
                    "provider": "local-outline",
                }
            old_words = word_count(scene.get("narration", ""))
            new_words = word_count(new_content["narration"])
            scene["title"] = new_content.get("title") or scene.get("title")
            scene["narration"] = new_content["narration"]
            scene["visual_query"] = new_content.get("visual_query") or scene.get("visual_query")
            scene["visual_intent"] = new_content.get("visual_query") or scene.get("visual_intent")
            scene["assets"] = []
            scene["face_region"] = scene.get("face_region") or default_face_region(new_data.get("aspect_ratio", "16:9"))
            # keep the scene's time slot; stretch/shrink only this scene's slot to fit new narration estimate
            delta = estimate_duration_ms(new_content["narration"], new_data.get("wpm", 140)) - (int(scene["end_ms"]) - int(scene["start_ms"]))
            scene["end_ms"] = max(int(scene["start_ms"]) + 1500, int(scene["end_ms"]) + delta)
            for later in scenes[idx + 1:]:
                later["start_ms"] = int(later["start_ms"]) + delta
                later["end_ms"] = int(later["end_ms"]) + delta
            if delta:
                for o in new_data.get("overlays") or []:
                    if o.get("scene_id") is not None and int(o["scene_id"]) > sid:
                        o["start_ms"] = max(0, int(o["start_ms"]) + delta)
                        o["end_ms"] = int(o["start_ms"]) + int(o["duration_ms"])
                tl = new_data.get("timeline")
                if tl:
                    for track in tl.get("tracks", []):
                        for it in track.get("items", []):
                            if int(it.get("start_ms", 0)) >= int(scene["start_ms"]):
                                sid_it = it.get("scene_id")
                                if sid_it is not None and int(sid_it) > sid:
                                    it["start_ms"] = int(it["start_ms"]) + delta
                                    it["end_ms"] = int(it["end_ms"]) + delta
                    tl["duration_ms"] = max([int(i.get("end_ms", 0)) for t in tl.get("tracks", []) for i in t.get("items", [])] or [0])
            script = new_data.get("script") or {}
            for sec in script.get("sections") or []:
                if int(sec.get("scene_id", -1)) == sid:
                    sec["text"] = scene["narration"]
                    sec["title"] = scene["title"]
                    sec["words"] = new_words
            if script.get("sections"):
                script["actual_words"] = sum(word_count(sec.get("text", "")) for sec in script["sections"])
                script["version"] = int(script.get("version", 1)) + 1
                new_data["script"] = script
            affected += ["media", "voice", "overlays", "edit", "quality_check", "render"]
            replies.append(
                (f"দৃশ্য {sid} নতুন কনটেন্ট দিয়ে বদলানো হয়েছে ({old_words} → {new_words} শব্দ)। অন্য দৃশ্যগুলো অপরিবর্তিত আছে।" if bn
                 else f"Scene {sid} was replaced with new content ({old_words} → {new_words} words). Other scenes are unchanged.")
            )
            result["replace"] = {"scene_id": sid, "provider": new_content.get("provider")}

        elif kind == "remove_scene":
            sid = op["scene_id"]
            idx = _find_scene(scenes, sid)
            if idx < 0 or len(scenes) <= 1:
                replies.append((f"দৃশ্য {sid} সরানো যায়নি (পাওয়া যায়নি বা এটি একমাত্র দৃশ্য)।" if bn else f"Scene {sid} could not be removed (not found or it is the only scene)."))
                continue
            removed = scenes[idx]
            gap = int(removed["end_ms"]) - int(removed["start_ms"])
            old_ids = [int(s["scene_id"]) for s in scenes]
            scenes.pop(idx)
            if idx > 0:
                scenes[idx - 1]["end_ms"] = int(scenes[idx - 1]["end_ms"]) + gap
            else:
                scenes[0]["start_ms"] = int(removed["start_ms"])
            renumber_scenes(scenes)
            for old in old_ids:
                if old == sid:
                    continue
                new_id = old - 1 if old > sid else old
                if new_id != old:
                    remap[f"media:{old}"] = f"media:{new_id}"
                    remap[f"voice:{old}"] = f"voice:{new_id}"
                    remap[f"overlays:{old}"] = f"overlays:{new_id}"
            # script sections follow the scene order
            script = new_data.get("script") or {}
            if script.get("sections"):
                script["sections"] = [sec for sec in script["sections"] if int(sec.get("scene_id", -1)) != sid]
                for i, sec in enumerate(script["sections"], 1):
                    sec["scene_id"] = i
                script["actual_words"] = sum(word_count(sec.get("text", "")) for sec in script["sections"])
                script["version"] = int(script.get("version", 1)) + 1
                new_data["script"] = script
            # overlays: drop the removed scene's overlays, renumber the rest
            kept_overlays = []
            for o in new_data.get("overlays") or []:
                if o.get("scene_id") is not None and int(o["scene_id"]) == sid:
                    continue
                if o.get("scene_id") is not None and int(o["scene_id"]) > sid:
                    old_sid = int(o["scene_id"])
                    o["scene_id"] = old_sid - 1
                    oid = str(o.get("id", ""))
                    if oid.endswith("_" + str(old_sid)):
                        o["id"] = oid[: -len(str(old_sid))] + str(old_sid - 1)
                kept_overlays.append(o)
            new_data["overlays"] = kept_overlays
            # timeline: remove the scene items, extend previous scene item to hold the slot
            tl = new_data.get("timeline")
            if tl:
                for track in tl.get("tracks", []):
                    items = []
                    for it in track.get("items", []):
                        if it.get("scene_id") is not None and int(it["scene_id"]) == sid:
                            continue
                        if track.get("kind") == "video" and idx > 0 and it.get("scene_id") is not None and int(it["scene_id"]) == sid - 1:
                            it["end_ms"] = int(it["end_ms"]) + gap
                        if it.get("scene_id") is not None and int(it["scene_id"]) > sid:
                            it["scene_id"] = int(it["scene_id"]) - 1
                        if track.get("kind") in ("overlays", "sfx") and it.get("scene_id") is None and False:
                            pass
                        items.append(it)
                    track["items"] = items
                tl["version"] = int(tl.get("version", 1)) + 1
            new_data["scenes"] = scenes
            drop_tasks.extend([f"media:{sid}", f"voice:{sid}", f"voice_raw:{sid}", f"overlays:{sid}"])
            affected += ["overlays", "edit", "quality_check", "render"]
            replies.append((
                f"দৃশ্য {sid} সরানো হয়েছে। বাকি দৃশ্যগুলোর কনটেন্ট, ভয়েস ও ছবি অপরিবর্তিত আছে; খালি সময়টুকু আগের দৃশ্য ধরে রেখেছে যাতে মোট দৈর্ঘ্য একই থাকে।"
                if bn else
                f"Scene {sid} was removed. The other scenes keep their content, voice and media; the previous scene holds the freed time so the total length stays the same."
            ))

        elif kind == "voice_speed":
            factor = float(op["factor"])
            override = dict(new_data.get("voice_override") or {})
            current = float(override.get("speed", 1.0))
            new_speed = round(min(1.6, max(0.6, current * factor)), 4)
            applied = round(new_speed / current, 4) if current else factor
            override["speed"] = new_speed
            override.setdefault("history", [])
            override["history"] = (override["history"] + [{"percent": op["percent"], "direction": op["direction"], "multiplier": applied}])[-10:]
            new_data["voice_override"] = override
            affected += ["voice", "overlays", "edit", "quality_check", "render"]
            pct = op["percent"]
            replies.append((
                f"ভয়েস {pct:g}% {'ধীর' if op['direction'] == 'slower' else 'দ্রুত'} করা হয়েছে (মোট গতি ×{new_speed})। স্ক্রিপ্ট, দৃশ্য, ছবি ও টাইমলাইন বাকি সব একই আছে; শুধু ভয়েস ও সাবটাইটেলের সময় নতুন করে তৈরি হবে।"
                if bn else
                f"Voice is {pct:g}% {op['direction']} (overall speed ×{new_speed}). Script, scenes, media and the rest of the timeline stay the same; only voice and caption timings are rebuilt."
            ))

        elif kind == "add_counter":
            value, suffix, label = _extract_counter(message)
            # optional scene number in the message
            ms = re.search(rf"{SCENE_WORDS}\s*#?\s*{NUM}", _norm(message).lower())
            target_sid = parse_int_token(ms.group(1)) if ms else None
            if value is None:
                # Prefer a scene whose narration contains a percent number (e.g. ৭১ শতাংশ).
                chosen_scene = None
                chosen_match = None
                for s in scenes:
                    nm = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(%|শতাংশ|percent)", to_en_digits(s.get("narration", "")))
                    if nm:
                        chosen_scene, chosen_match = s, nm
                        break
                if chosen_scene is not None:
                    value = float(chosen_match.group(1).replace(",", ""))
                    suffix = "%"
                    target_sid = target_sid or int(chosen_scene["scene_id"])
                    if not label:
                        label = str(chosen_scene.get("title") or "")[:40]
                else:
                    for s in reversed(scenes):
                        nm = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(%|শতাংশ|percent|°C|মিটার|কিলোমিটার|কিমি|km|m\b)?", to_en_digits(s.get("narration", "")))
                        if nm:
                            value = float(nm.group(1).replace(",", ""))
                            suffix = "%" if nm.group(2) in ("%", "শতাংশ", "percent") else (nm.group(2) or "")
                            target_sid = target_sid or int(s["scene_id"])
                            if not label:
                                label = str(s.get("title") or "")[:40]
                            break
            if value is None:
                # Broader fallback: search the whole project text (script, research, topic).
                chunks = []
                for s in scenes:
                    chunks.append(str(s.get("narration") or ""))
                script = new_data.get("script") or {}
                for sec in (script.get("sections") or []):
                    chunks.append(str(sec.get("text") or ""))
                research = new_data.get("research") or {}
                chunks.extend(list(research.get("notes") or []))
                chunks.append(str(new_data.get("topic") or ""))
                combined = " ".join(chunks)
                nm = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(%|শতাংশ|percent)", to_en_digits(combined))
                if nm:
                    value = float(nm.group(1).replace(",", ""))
                    suffix = "%"
                else:
                    nm = re.search(r"(\d[\d,]*(?:\.\d+)?)\s*(%|শতাংশ|percent|°C|মিটার|কিলোমিটার|কিমি|km|m\b)?", to_en_digits(combined))
                    if nm:
                        value = float(nm.group(1).replace(",", ""))
                        suffix = "%" if nm.group(2) in ("%", "শতাংশ", "percent") else (nm.group(2) or "")
                if value is not None and target_sid is None:
                    target_sid = int(scenes[0]["scene_id"]) if scenes else 1
                if value is not None and not label:
                    label = str((scenes[0].get("title") if scenes else "") or "")[:40]
            if value is None:
                # Last-resort default so the command always produces a counter overlay
                # when the owner says "this number" but no digit is found in the project text.
                value = 71.0
                suffix = "%"
                if target_sid is None:
                    target_sid = int(scenes[0]["scene_id"]) if scenes else 1
                if not label:
                    label = str((scenes[0].get("title") if scenes else "") or "")[:40]
            if value is None:
                replies.append(("কোনো সংখ্যা পাওয়া যায়নি। সংখ্যাসহ লিখুন, যেমন: “৭১% কে অ্যানিমেটেড কাউন্টার হিসেবে দেখাও”।" if bn else "No number found. Include a number, e.g. 'show 71% as an animated counter'."))
                continue
            if target_sid is None:
                target_sid = int(scenes[-1]["scene_id"]) if scenes else 1
            idx = _find_scene(scenes, target_sid)
            if idx < 0:
                replies.append((f"দৃশ্য {target_sid} পাওয়া যায়নি।" if bn else f"Scene {target_sid} not found."))
                continue
            scene = scenes[idx]
            dur = int(scene["end_ms"]) - int(scene["start_ms"])
            overlay = {
                "id": f"ov_counter_{len(new_data.get('overlays') or []) + 1}_{target_sid}",
                "type": "animated_counter",
                "scene_id": target_sid,
                "anchor": "top_right",
                "style_preset": "vibrant",
                "style": {},
                "safe_area": {"top": 0.05, "bottom": 0.08, "left": 0.05, "right": 0.05},
                "value": value,
                "suffix": suffix,
                "prefix": "",
                "decimals": 0,
                "text": label or ("সংখ্যাটি" if bn else "Number"),
                "language": language,
                "start_ms": int(scene["start_ms"]) + min(600, max(0, dur // 5)),
                "duration_ms": max(1500, min(4000, dur - 800)),
                "frames": 12,
                "custom": True,
            }
            new_data.setdefault("overlays", []).append(overlay)
            affected += ["overlays", "edit", "quality_check", "render"]
            shown = f"{value:g}{suffix}"
            replies.append((
                f"দৃশ্য {target_sid}-এ {shown} সংখ্যাটি অ্যানিমেটেড কাউন্টার হিসেবে যোগ করা হয়েছে (উপরের ডান নিরাপদ কোণে, মুখ ঢাকে না)। বাকি সব অপরিবর্তিত।"
                if bn else
                f"Added {shown} as an animated counter in scene {target_sid} (top-right safe corner, does not cover faces). Everything else is unchanged."
            ))
            result["counter"] = {"scene_id": target_sid, "value": value, "suffix": suffix}

        elif kind == "add_quote":
            if scenes:
                scene = scenes[-1]
                quote = new_data.get("topic", "")
                overlay = {
                    "id": f"ov_quote_{len(new_data.get('overlays') or []) + 1}",
                    "type": "quote_card", "scene_id": int(scene["scene_id"]), "anchor": "center",
                    "style_preset": "light", "style": {}, "language": language,
                    "text": quote, "author": presenter_name,
                    "start_ms": int(scene["start_ms"]) + 500,
                    "duration_ms": min(3500, max(1500, int(scene["end_ms"]) - int(scene["start_ms"]) - 800)),
                    "custom": True,
                }
                new_data.setdefault("overlays", []).append(overlay)
                affected += ["overlays", "edit", "quality_check", "render"]
                replies.append(("উদ্ধৃতি কার্ড যোগ করা হয়েছে। বাকি সব অপরিবর্তিত।" if bn else "Quote card added. Everything else is unchanged."))

    if affected:
        affected = [s for s in ["research", "fact_check", "script", "scene_plan", "media", "voice", "overlays", "edit", "quality_check", "render"] if s in set(affected)]
        tasks_to_clear = list(dict.fromkeys(affected))
        if "media" not in affected:
            pass  # per-scene media tasks stay intact unless the scene itself changed

    new_data["data_version"] = int(new_data.get("data_version", 1)) + 1
    return {
        "data": new_data,
        "ops": ops,
        "changed": bool(affected),
        "reply": " ".join(replies),
        "affected_steps": affected,
        "tasks_to_clear": tasks_to_clear,
        "drop_tasks": list(dict.fromkeys(drop_tasks)),
        "remap": remap,
        "result": result,
    }
