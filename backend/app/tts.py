"""Free Bangla/English TTS with per-sentence timing.

Free provider: Google Translate TTS (keyless, unofficial free endpoint).
Only ONE free Bangla voice exists here (`bn-BD-free-female`); the studio says
so plainly in the UI and keeps that voice permanent via the presenter profile.

When TTS is disabled or the runtime is fully offline, the pipeline falls back
to an estimated-timing silent track so a render can still finish.
"""
from __future__ import annotations

import re
import unicodedata
from dataclasses import dataclass
from pathlib import Path
from typing import Any

from .config import settings

VOICE_ID = "bn-BD-free-female"
PROVIDER = "google-translate-tts"
MAX_CHUNK = 170


class TTSQuotaError(Exception):
    def __init__(self, message: str, retry_after: float = 60.0) -> None:
        super().__init__(message)
        self.retry_after = retry_after


class TTSNetworkError(Exception):
    def __init__(self, message: str, retry_after: float = 20.0) -> None:
        super().__init__(message)
        self.retry_after = retry_after


@dataclass
class SentenceTiming:
    index: int
    scene_id: int
    text: str
    start_ms: int
    end_ms: int
    audio_path: str | None = None

    def to_dict(self) -> dict[str, Any]:
        return {
            "index": self.index, "scene_id": self.scene_id, "text": self.text,
            "start_ms": self.start_ms, "end_ms": self.end_ms, "audio_path": self.audio_path,
        }


def voices() -> list[dict[str, Any]]:
    return [{
        "provider": PROVIDER, "voice_id": VOICE_ID, "language": "bn", "gender": "female",
        "label": {"bn": "ফ্রি বাংলা ভয়েস (একটিমাত্র)", "en": "Free Bangla voice (only one available)"},
        "note": "Google Translate TTS exposes a single free Bangla voice. It is saved as the permanent presenter voice.",
    }]


def word_count(text: str) -> int:
    return len([w for w in re.split(r"\s+", (text or "").strip()) if w])


def estimate_duration_ms(text: str, wpm: float = 140.0) -> int:
    words = word_count(text)
    return int(round(max(1, words) / wpm * 60_000))


def split_sentences(text: str, max_chars: int = MAX_CHUNK) -> list[str]:
    """Split narration into sentences (Bangla danda '।' and English punctuation)."""
    text = re.sub(r"\s+", " ", (text or "").strip())
    if not text:
        return []
    parts = re.split(r"(?<=[।!?\.])\s+", text)
    sentences: list[str] = []
    for part in parts:
        part = part.strip()
        if not part:
            continue
        if len(part) <= max_chars:
            sentences.append(part)
            continue
        # split long sentences at commas / spaces into TTS-sized chunks
        chunks: list[str] = []
        remaining = part
        while len(remaining) > max_chars:
            window = remaining[:max_chars]
            cut = max(window.rfind("، "), window.rfind(", "), window.rfind(" "), window.rfind("। "))
            if cut < 40:
                cut = max_chars - 1
            chunks.append(remaining[:cut + 1].strip())
            remaining = remaining[cut + 1:].strip()
        if remaining:
            chunks.append(remaining)
        sentences.extend(chunks)
    return sentences


def normalize_for_tts(text: str, language: str = "bn") -> str:
    text = unicodedata.normalize("NFC", text or "")
    text = re.sub(r"[\u200b\u200c\u200d\ufeff]", "", text)
    # percentage sign is read oddly by some TTS voices
    if language == "bn":
        text = text.replace("%", " শতাংশ").replace("°C", " ডিগ্রি সেলসিয়াস")
    else:
        text = text.replace("%", " percent").replace("°C", " degrees Celsius")
    return re.sub(r"\s+", " ", text).strip()


def synthesize_mp3(text: str, dest: Path, language: str = "bn") -> Path:
    """Fetch free TTS audio for one chunk. Raises TTSQuotaError / TTSNetworkError."""
    import httpx

    dest.parent.mkdir(parents=True, exist_ok=True)
    params = {
        "ie": "UTF-8", "tl": "bn" if language == "bn" else "en", "client": "tw-ob",
        "q": normalize_for_tts(text, language), "total": "1", "idx": "0", "textlen": str(len(text)),
    }
    headers = {
        "User-Agent": "Mozilla/5.0 (Linux; Android 13; Pixel 7) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120 Mobile Safari/537.36",
        "Referer": "https://translate.google.com/",
    }
    try:
        with httpx.Client(timeout=settings.tts_timeout, follow_redirects=True) as client:
            resp = client.get(settings.tts_url, params=params, headers=headers)
    except httpx.HTTPError as exc:
        raise TTSNetworkError(f"TTS network error: {exc}") from exc
    if resp.status_code in (429, 503):
        raise TTSQuotaError(f"TTS rate limited (HTTP {resp.status_code})", retry_after=45)
    if resp.status_code != 200:
        raise TTSNetworkError(f"TTS failed with HTTP {resp.status_code}")
    data = resp.content
    if len(data) < 400 or not (data[:3] == b"ID3" or data[0] == 0xFF):
        raise TTSNetworkError("TTS returned no audio")
    dest.write_bytes(data)
    return dest
