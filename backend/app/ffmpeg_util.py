"""FFmpeg helpers. Uses FFMPEG_BINARY or the static binary shipped by imageio-ffmpeg."""
from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
from pathlib import Path


class FfmpegError(RuntimeError):
    pass


def ffmpeg_bin() -> str:
    env = os.environ.get("FFMPEG_BINARY")
    if env and Path(env).exists():
        return env
    found = shutil.which("ffmpeg")
    if found:
        return found
    try:
        import imageio_ffmpeg

        return imageio_ffmpeg.get_ffmpeg_exe()
    except Exception as exc:  # pragma: no cover
        raise FfmpegError(
            "FFmpeg was not found. Install ffmpeg or `pip install imageio-ffmpeg`."
        ) from exc


def run_ffmpeg(args: list[str], *, timeout: int = 600, cwd: str | None = None) -> str:
    cmd = [ffmpeg_bin(), "-hide_banner", "-loglevel", "error", "-y", *args]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=timeout, cwd=cwd)
    except subprocess.TimeoutExpired as exc:
        raise FfmpegError(f"FFmpeg timed out after {timeout}s") from exc
    if proc.returncode != 0:
        raise FfmpegError((proc.stderr or proc.stdout or "ffmpeg failed")[-1200:])
    return proc.stderr or ""


def audio_duration_ms(path: str | Path) -> int:
    """Duration of an audio/video file in ms (parsed from ffmpeg output)."""
    cmd = [ffmpeg_bin(), "-hide_banner", "-i", str(path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    text = (proc.stderr or "") + (proc.stdout or "")
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if not m:
        raise FfmpegError(f"Could not read duration of {path}")
    h, mi, s = int(m.group(1)), int(m.group(2)), float(m.group(3))
    return int(round((h * 3600 + mi * 60 + s) * 1000))


def media_info(path: str | Path) -> dict:
    """Basic stream info (width/height/codec/duration) by parsing ffmpeg -i."""
    cmd = [ffmpeg_bin(), "-hide_banner", "-i", str(path)]
    proc = subprocess.run(cmd, capture_output=True, text=True, timeout=60)
    text = (proc.stderr or "") + (proc.stdout or "")
    info: dict = {}
    m = re.search(r"Duration:\s*(\d+):(\d+):(\d+(?:\.\d+)?)", text)
    if m:
        info["duration_ms"] = int(round((int(m.group(1)) * 3600 + int(m.group(2)) * 60 + float(m.group(3))) * 1000))
    v = re.search(r"Video:.*?,\s*(\d{2,5})x(\d{2,5})", text)
    if v:
        info["width"], info["height"] = int(v.group(1)), int(v.group(2))
    vm = re.search(r"Video:\s*([a-zA-Z0-9_]+)", text)
    if vm:
        info["video_codec"] = vm.group(1)
    am = re.search(r"Audio:\s*([a-zA-Z0-9_]+)", text)
    if am:
        info["audio_codec"] = am.group(1)
    return info


def make_silence_wav(duration_ms: int, dest: str | Path, sample_rate: int = 24000) -> Path:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    seconds = max(0.2, duration_ms / 1000.0)
    run_ffmpeg([
        "-f", "lavfi", "-i", f"anullsrc=r={sample_rate}:cl=mono",
        "-t", f"{seconds:.3f}", "-c:a", "pcm_s16le", str(dest),
    ], timeout=120)
    return dest


def make_music_bed(dest: str | Path, duration_ms: int, mood: str = "calm") -> Path:
    """Original ambient music bed synthesized with FFmpeg (no third-party audio).

    Two detuned sine pads + slow tremolo, very low volume, faded in/out.
    """
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    seconds = max(2.0, duration_ms / 1000.0)
    chords = {
        "calm": (130.81, 164.81, 196.00),
        "warm": (146.83, 185.00, 220.00),
        "bright": (174.61, 220.00, 261.63),
        "deep": (98.00, 123.47, 146.83),
    }.get(mood, (130.81, 164.81, 196.00))
    f1, f2, f3 = chords
    expr = (
        f"0.10*sin(2*PI*{f1}*t)+0.07*sin(2*PI*{f2}*t)+0.05*sin(2*PI*{f3}*t)"
        f"+0.03*sin(2*PI*{f1 / 2}*t)"
    )
    fade_out = max(0.0, seconds - 2.5)
    run_ffmpeg([
        "-f", "lavfi", "-i", f"aevalsrc={expr}:s=24000:c=mono:d={seconds:.3f}",
        "-af", f"tremolo=f=0.15:d=0.35,afade=t=in:st=0:d=1.5,afade=t=out:st={fade_out:.3f}:d=2.5,volume=0.9",
        "-c:a", "pcm_s16le", str(dest),
    ], timeout=180)
    return dest


def make_sfx(dest: str | Path, kind: str = "whoosh", duration_ms: int = 700) -> Path:
    """Original sound effect synthesized with FFmpeg (CC0/original)."""
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    seconds = max(0.2, duration_ms / 1000.0)
    if kind == "ding":
        expr = "0.32*sin(2*PI*880*t)*exp(-4.5*t)+0.18*sin(2*PI*1320*t)*exp(-6*t)"
        run_ffmpeg(["-f", "lavfi", "-i", f"aevalsrc={expr}:s=24000:c=mono:d={seconds:.3f}", "-c:a", "pcm_s16le", str(dest)], timeout=60)
    elif kind == "pop":
        expr = "0.35*sin(2*PI*(220+520*t)*t)*exp(-9*t)"
        run_ffmpeg(["-f", "lavfi", "-i", f"aevalsrc={expr}:s=24000:c=mono:d={seconds:.3f}", "-c:a", "pcm_s16le", str(dest)], timeout=60)
    else:  # whoosh: filtered noise sweep
        run_ffmpeg([
            "-f", "lavfi", "-i", f"anoisesrc=d={seconds:.3f}:c=pink:r=24000:a=0.5",
            "-af", f"highpass=f=300,lowpass=f=2400,afade=t=in:st=0:d={seconds / 2:.3f},afade=t=out:st={seconds / 2:.3f}:d={seconds / 2:.3f},volume=0.6",
            "-c:a", "pcm_s16le", str(dest),
        ], timeout=60)
    return dest


def wav_concat(dest: str | Path, parts: list[str | Path]) -> Path:
    """Concatenate WAV files with identical format by joining PCM frames."""
    import wave

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    if not parts:
        return make_silence_wav(250, dest)
    with wave.open(str(dest), "wb") as out:
        params_set = False
        for p in parts:
            with wave.open(str(p), "rb") as w:
                if not params_set:
                    out.setparams(w.getparams())
                    params_set = True
                out.writeframes(w.readframes(w.getnframes()))
    return dest


def convert_audio_to_wav(src: str | Path, dest: str | Path, *, atempo: float = 1.0, pitch: float = 1.0,
                         sample_rate: int = 24000) -> Path:
    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    filters: list[str] = []
    if abs(pitch - 1.0) > 1e-3:
        filters.append(f"asetrate={int(sample_rate * pitch)}")
        filters.append(f"aresample={sample_rate}")
        filters.append(f"atempo={1.0 / pitch:.4f}")
    tempo = max(0.5, min(2.0, atempo))
    if abs(tempo - 1.0) > 1e-3:
        filters.append(f"atempo={tempo:.4f}")
    args = ["-i", str(src)]
    if filters:
        args += ["-af", ",".join(filters)]
    args += ["-ar", str(sample_rate), "-ac", "1", "-c:a", "pcm_s16le", str(dest)]
    run_ffmpeg(args, timeout=120)
    return dest


def write_wav_silence_raw(dest: str | Path, duration_ms: int, sample_rate: int = 24000) -> Path:
    import wave

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    n = int(sample_rate * duration_ms / 1000)
    with wave.open(str(dest), "wb") as w:
        w.setnchannels(1)
        w.setsampwidth(2)
        w.setframerate(sample_rate)
        w.writeframes(b"\x00\x00" * n)
    return dest


def ffprobe_like(path: str | Path) -> dict:
    try:
        return media_info(path)
    except Exception:
        return {}
