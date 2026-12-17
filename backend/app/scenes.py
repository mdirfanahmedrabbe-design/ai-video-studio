"""Scene helpers shared by the pipeline and chat edit commands."""
from __future__ import annotations

import copy
import re
from typing import Any

BN_DIGITS = "০১২৩৪৫৬৭৮৯"
EN_DIGITS = "0123456789"
_NUM_WORDS = {
    "one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6, "seven": 7, "eight": 8, "nine": 9, "ten": 10,
    "এক": 1, "দুই": 2, "তিন": 3, "চার": 4, "পাঁচ": 5, "ছয়": 6, "সাত": 7, "আট": 8, "নয়": 9, "দশ": 10,
}


def bengali_digits(value: Any) -> str:
    return "".join(BN_DIGITS[int(c)] if c.isdigit() else c for c in str(value))


def to_en_digits(text: str) -> str:
    return "".join(EN_DIGITS[BN_DIGITS.index(c)] if c in BN_DIGITS else c for c in str(text or ""))


def parse_int_token(token: str) -> int | None:
    token = (token or "").strip().lower()
    token = to_en_digits(token)
    if token.isdigit():
        return int(token)
    return _NUM_WORDS.get(token)


def renumber_scenes(scenes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    for i, s in enumerate(scenes, 1):
        s["scene_id"] = i
    return scenes


def scene_voice_texts(scenes: list[dict[str, Any]]) -> list[str]:
    return [str(s.get("narration") or "") for s in scenes]


def face_regions_px(scenes: list[dict[str, Any]], width: int, height: int) -> dict[int, list[int]]:
    out: dict[int, list[int]] = {}
    for s in scenes:
        fr = s.get("face_region")
        if fr and len(fr) == 4:
            out[int(s["scene_id"])] = [int(fr[0] * width), int(fr[1] * height), int(fr[2] * width), int(fr[3] * height)]
    return out


def default_face_region(aspect_ratio: str) -> list[float]:
    return [0.34, 0.12, 0.32, 0.40] if aspect_ratio != "9:16" else [0.22, 0.14, 0.56, 0.28]


def deep_copy(data: Any) -> Any:
    return copy.deepcopy(data)
