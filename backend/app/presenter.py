"""Permanent presenter profile.

The presenter is an original AI studio host ("Chhaya" / "ছায়া") — not a real
person and not an existing channel character. The profile is saved once per
owner and reused across every project. Changing Gemini keys or models never
touches this profile; the pipeline always reads the voice settings from here
(or a project-level voice override created by an explicit chat edit).
"""
from __future__ import annotations

import copy
import json
from datetime import datetime, timezone
from typing import Any

from . import db

DEFAULT_PRESENTER: dict[str, Any] = {
    "id": "presenter_chhaya_original",
    "name": {"bn": "ছায়া", "en": "Chhaya"},
    "title": {"bn": "এআই স্টুডিও উপস্থাপক", "en": "AI Studio Host"},
    "origin": "Original AI studio presenter created for this studio. Not a real person or existing character.",
    "look": {
        "style": "original flat 2D cartoon host",
        "background": "#000000",
        "figure": "tall figure in a loose black hooded robe",
        "hood": "black hood with a rope tie hanging at the neck",
        "sash": "black waist sash",
        "pose": "arms spread slightly out to the sides with open hands",
        "face": "smooth dark faceless shadow with no eyes, mouth or nose",
        "badge": {"bn": "ছায়া", "en": "Chhaya"},
    },
    "voice": {
        "provider": "google-translate-tts",
        "voice_id": "bn-BD-free-female",
        "language": "bn",
        "speed": 1.0,
        "pitch": 1.0,
        "style": "warm-explainer",
        "emotion": "friendly",
        "output_format": "mp3",
    },
    "notes": {
        "bn": "বাংলার জন্য ফ্রি TTS-এ শুধু একটি ভয়েস পাওয়া যায় (Google Translate TTS, bn)। তাই এই ভয়েসটিই স্থায়ী রাখা হয়েছে।",
        "en": "Only one free Bangla TTS voice is available (Google Translate TTS, bn). It is kept as the permanent voice.",
    },
}


def _now() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def get_presenter(user_id: str) -> dict[str, Any]:
    row = db.query_one("SELECT profile_json FROM presenter WHERE user_id=?", (user_id,))
    if not row:
        profile = copy.deepcopy(DEFAULT_PRESENTER)
        save_presenter(user_id, profile)
        return profile
    try:
        profile = json.loads(row["profile_json"])
    except Exception:
        profile = copy.deepcopy(DEFAULT_PRESENTER)
    # fill any missing defaults without overriding saved values
    merged = copy.deepcopy(DEFAULT_PRESENTER)
    _deep_merge(merged, profile)
    return merged


def save_presenter(user_id: str, profile: dict[str, Any]) -> dict[str, Any]:
    merged = copy.deepcopy(DEFAULT_PRESENTER)
    _deep_merge(merged, profile or {})
    # permanent identity: id and voice_id stay fixed
    merged["id"] = DEFAULT_PRESENTER["id"]
    merged["voice"]["voice_id"] = DEFAULT_PRESENTER["voice"]["voice_id"]
    merged["voice"]["provider"] = DEFAULT_PRESENTER["voice"]["provider"]
    # keep numeric voice settings in safe ranges
    merged["voice"]["speed"] = round(min(1.6, max(0.6, float(merged["voice"].get("speed", 1.0)))), 3)
    merged["voice"]["pitch"] = round(min(1.5, max(0.7, float(merged["voice"].get("pitch", 1.0)))), 3)
    payload = json.dumps(merged, ensure_ascii=False)
    if db.is_postgres():
        db.execute(
            "INSERT INTO presenter (user_id, profile_json, updated_at) VALUES (?,?,?) "
            "ON CONFLICT (user_id) DO UPDATE SET profile_json=EXCLUDED.profile_json, updated_at=EXCLUDED.updated_at",
            (user_id, payload, _now()),
        )
    else:
        db.execute(
            "INSERT INTO presenter (user_id, profile_json, updated_at) VALUES (?,?,?) "
            "ON CONFLICT(user_id) DO UPDATE SET profile_json=excluded.profile_json, updated_at=excluded.updated_at",
            (user_id, payload, _now()),
        )
    return merged


def snapshot_for_project(user_id: str) -> dict[str, Any]:
    """Frozen copy of the presenter stored on a project at creation time."""
    profile = get_presenter(user_id)
    return {
        "id": profile["id"],
        "name": profile["name"],
        "title": profile["title"],
        "look": profile["look"],
        "voice": copy.deepcopy(profile["voice"]),
        "origin": profile["origin"],
    }


def _deep_merge(base: dict[str, Any], override: dict[str, Any]) -> None:
    for key, value in (override or {}).items():
        if isinstance(value, dict) and isinstance(base.get(key), dict):
            _deep_merge(base[key], value)
        else:
            base[key] = value
