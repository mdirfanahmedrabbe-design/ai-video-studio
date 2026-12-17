"""FFmpeg renderer: multi-track timeline -> MP4 (H.264 + AAC, no watermark).

Pipeline per scene:
  image (looped) + scene voice WAV + rendered overlay PNG frames (with
  enable='between(t,start,end)' windows) -> segment.mp4
Then segments are concatenated, credits end card (when attribution is needed)
is appended, voice + original music bed (ducked) + SFX are mixed, and the
final MP4 is muxed with faststart.
"""
from __future__ import annotations

import os
import shutil
import wave
from pathlib import Path
from typing import Any

from . import ffmpeg_util as ff
from .overlays import overlay_frames, render_overlay, render_text, safe_box
from .skills_builtin import _aspect_dims


def produce_overlay_frames(overlay: dict[str, Any], width: int, height: int, out_dir: str | Path,
                           *, scene_start_ms: int, scene_end_ms: int, total_ms: int,
                           avoid_regions: list[tuple[int, int, int, int]] | None = None) -> dict[str, Any]:
    """Render overlay animation frames to PNG. Returns updated overlay fields."""
    out_dir = Path(out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    for old in out_dir.glob("frame_*.png"):
        old.unlink()
    count = overlay_frames(overlay)
    paths: list[str] = []
    bbox: list[int] | None = None
    kind = overlay.get("type")
    start = int(overlay.get("start_ms", 0))
    duration = max(300, int(overlay.get("duration_ms", 3000)))
    scene_dur = max(1, scene_end_ms - scene_start_ms)
    scale = max(1.0, width / 1280.0)
    for i in range(count):
        if kind in ("animated_counter", "number_ticker"):
            progress = i / (count - 1) if count > 1 else 1.0
        elif kind == "progress_bar":
            scope = overlay.get("progress_scope") or "scene"
            frac = overlay.get("fraction")
            if frac is not None:
                progress = float(frac)
            elif scope == "video" and total_ms > 0:
                t = start + duration * (i / max(1, count - 1) if count > 1 else 1.0)
                progress = min(1.0, max(0.0, t / total_ms))
            else:
                t_local = (start - scene_start_ms) + duration * (i / max(1, count - 1) if count > 1 else 1.0)
                progress = min(1.0, max(0.0, t_local / scene_dur))
        else:
            progress = None
        frame_ov = dict(overlay)
        # scale style sizes with output resolution
        style = dict(overlay.get("style") or {})
        base_size = int(style.get("font_size") or (46 if width >= 1280 else 34))
        style["font_size"] = int(round(base_size * scale * 0.78)) if width >= 1280 else base_size
        style.setdefault("padding", int(round(20 * scale)))
        style.setdefault("radius", int(round(18 * scale)))
        frame_ov["style"] = style
        path = out_dir / f"frame_{i:02d}.png"
        _, box = render_overlay(frame_ov, width, height, out_path=path, avoid_regions=avoid_regions, progress=progress)
        bbox = box if bbox is None else bbox
        paths.append(str(path))
    updated = dict(overlay)
    updated["frames"] = paths
    updated["frames_dir"] = str(out_dir)
    updated["frame_count"] = len(paths)
    updated["bbox"] = bbox
    updated["end_ms"] = start + duration
    return updated


def _run(cmd: list[str], timeout: int = 1200) -> None:
    ff.run_ffmpeg(cmd, timeout=timeout)


def _build_scene_segment(
    *, image_path: str, audio_path: str | None, duration_ms: int, width: int, height: int, fps: int,
    preset: str, crf: int, overlays: list[dict[str, Any]], scene_start_ms: int, scene_end_ms: int,
    out_path: Path, work_dir: Path, index: int,
) -> None:
    dur = max(0.3, duration_ms / 1000.0)
    cmd: list[str] = ["-loop", "1", "-framerate", str(fps), "-t", f"{dur:.3f}", "-i", image_path]
    if audio_path and Path(audio_path).exists():
        cmd += ["-i", audio_path]
    else:
        cmd += ["-f", "lavfi", "-t", f"{dur:.3f}", "-i", "anullsrc=r=44100:cl=mono"]
    audio_idx = 1
    filter_parts: list[str] = [
        f"[0:v]scale={width}:{height}:force_original_aspect_ratio=increase,crop={width}:{height},setsar=1,fps={fps},format=yuv420p[base0]"
    ]
    cur = "base0"
    input_idx = 2
    step = 0
    for ov in overlays:
        frames = ov.get("frames") or []
        if isinstance(frames, str):
            frames = [frames]
        count = len(frames)
        start = int(ov.get("start_ms", 0))
        duration = max(300, int(ov.get("duration_ms", 3000)))
        frame_dur = duration / max(1, count)
        for k, frame_path in enumerate(frames):
            if not frame_path or not Path(frame_path).exists():
                continue
            g_start = start + k * frame_dur
            g_end = g_start + frame_dur if count > 1 else start + duration
            # local (scene-relative) seconds, clamped to the scene window
            local_start = (g_start - scene_start_ms) / 1000.0
            local_end = (g_end - scene_start_ms) / 1000.0
            if k == count - 1:
                local_end = (start + duration - scene_start_ms) / 1000.0
            local_start = max(0.0, local_start)
            local_end = min(dur, local_end)
            if local_end <= local_start:
                continue
            cmd += ["-loop", "1", "-framerate", str(fps), "-t", f"{dur:.3f}", "-i", str(frame_path)]
            nxt = f"v{step + 1}"
            filter_parts.append(
                f"[{cur}][{input_idx}:v]overlay=0:0:format=auto:enable='between(t,{local_start:.3f},{local_end:.3f})'[{nxt}]"
            )
            cur = nxt
            input_idx += 1
            step += 1
    filter_parts.append(f"[{audio_idx}:a]aresample=44100,aformat=channel_layouts=stereo,apad[aout]")
    seg_path = work_dir / f"seg_{index:04d}.mp4"
    cmd += [
        "-filter_complex", ";".join(filter_parts),
        "-map", f"[{cur}]", "-map", "[aout]",
        "-t", f"{dur:.3f}", "-r", str(fps),
        "-c:v", "libx264", "-preset", preset, "-crf", str(crf), "-pix_fmt", "yuv420p", "-g", str(fps * 2),
        "-c:a", "aac", "-b:a", "128k", "-ar", "44100", "-ac", "2",
        "-video_track_timescale", "90000",
        str(seg_path),
    ]
    _run(cmd, timeout=900)
    if not seg_path.exists():
        raise ff.FfmpegError(f"segment {index} was not created")
    try:
        os.replace(seg_path, out_path)
    except OSError:
        shutil.copyfile(seg_path, out_path)


def _make_credits_card(path: Path, width: int, height: int, lines: list[str], language: str = "bn") -> None:
    from PIL import Image, ImageDraw

    img = Image.new("RGB", (width, height), (9, 14, 28))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, width, int(height * 0.012)], fill=(245, 158, 11))
    title = "Credits / ক্রেডিট" if language == "bn" else "Credits"
    t_img = render_text(title, max(34, int(width * 0.045)), bold=True, color=(245, 158, 11, 255), align="center")
    img.paste(t_img, ((width - t_img.width) // 2, int(height * 0.09)), t_img)
    y = int(height * 0.09) + t_img.height + int(height * 0.02)
    size = max(18, int(width * 0.021))
    for line in lines[:12]:
        l_img = render_text(line, size, bold=False, color=(235, 240, 250, 255), max_width=int(width * 0.86), align="center")
        if y + l_img.height > height - int(height * 0.08):
            break
        img.paste(l_img, ((width - l_img.width) // 2, y), l_img)
        y += l_img.height + 8
    foot = render_text("AI Video Production Studio", max(14, int(width * 0.016)), bold=True, color=(148, 163, 184, 255), align="center")
    img.paste(foot, ((width - foot.width) // 2, height - int(height * 0.07)), foot)
    path.parent.mkdir(parents=True, exist_ok=True)
    img.save(path, "PNG")


def _mix_audio(narration_wav: Path, total_ms: int, work_dir: Path, *, mood: str = "calm",
               sfx_cues: list[dict[str, Any]] | None = None, music: bool = True) -> Path:
    mix_path = work_dir / "mix.wav"
    cmd: list[str] = ["-i", str(narration_wav)]
    filters: list[str] = []
    voice_label = "voice0"
    filters.append(f"[0:a]aresample=44100,aformat=channel_layouts=stereo,volume=1.0[{voice_label}]")
    inputs = 1
    sfx_labels: list[str] = []
    if sfx_cues:
        whoosh = ff.make_sfx(work_dir / "sfx_whoosh.wav", "whoosh", 600)
        pop = ff.make_sfx(work_dir / "sfx_pop.wav", "pop", 350)
        for i, cue in enumerate(sfx_cues[:12]):
            src = pop if cue.get("sfx") == "pop" else whoosh
            cmd += ["-i", str(src)]
            delay = max(0, int(cue.get("start_ms", 0)))
            label = f"sfx{i}"
            filters.append(f"[{inputs}:a]aresample=44100,aformat=channel_layouts=stereo,adelay={delay}|{delay},volume=0.35[{label}]")
            sfx_labels.append(label)
            inputs += 1
    if sfx_labels:
        filters.append(f"[{voice_label}]{''.join('[' + s + ']' for s in sfx_labels)}amix=inputs={len(sfx_labels) + 1}:duration=longest:normalize=0[vmix]")
        voice_final = "vmix"
    else:
        voice_final = voice_label
    if music:
        music_wav = ff.make_music_bed(work_dir / "music.wav", total_ms, mood)
        cmd += ["-i", str(music_wav)]
        music_idx = inputs
        filters.append(f"[{music_idx}:a]aresample=44100,aformat=channel_layouts=stereo,volume=0.16,atrim=0:{total_ms / 1000.0:.3f}[mus]")
        filters.append(f"[mus][{voice_final}]sidechaincompress=threshold=0.02:ratio=6:attack=20:release=400[duck]")
        filters.append(f"[{voice_final}][duck]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.95[aout]")
    else:
        filters.append(f"[{voice_final}]alimiter=limit=0.95[aout]")
    cmd += ["-filter_complex", ";".join(filters), "-map", "[aout]", "-t", f"{total_ms / 1000.0:.3f}",
            "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(mix_path)]
    try:
        _run(cmd, timeout=600)
    except ff.FfmpegError:
        # fallback: plain mix without ducking
        filters_fallback = [f for f in filters if "sidechaincompress" not in f and "amix=inputs=2:duration=longest:normalize=0,alimiter" not in f]
        if music:
            filters_fallback.append(f"[mus]volume=1.0[mus2]")
            filters_fallback.append(f"[{voice_final}][mus2]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.95[aout]")
        else:
            filters_fallback.append(f"[{voice_final}]alimiter=limit=0.95[aout]")
        cmd2 = cmd[:1 + 2] + [x for x in cmd[3:] if False]
        # rebuild command cleanly
        cmd2 = ["-i", str(narration_wav)]
        if music:
            cmd2 += ["-i", str(work_dir / "music.wav")]
        # skip SFX in the fallback path for reliability
        filters_fallback = [f"[0:a]aresample=44100,aformat=channel_layouts=stereo,volume=1.0[voice0]"]
        if music:
            filters_fallback.append("[1:a]aresample=44100,aformat=channel_layouts=stereo,volume=0.16[mus2]")
            filters_fallback.append("[voice0][mus2]amix=inputs=2:duration=longest:normalize=0,alimiter=limit=0.95[aout]")
        else:
            filters_fallback.append("[voice0]alimiter=limit=0.95[aout]")
        cmd2 += ["-filter_complex", ";".join(filters_fallback), "-map", "[aout]", "-t", f"{total_ms / 1000.0:.3f}",
                 "-ar", "44100", "-ac", "2", "-c:a", "pcm_s16le", str(mix_path)]
        _run(cmd2, timeout=600)
    return mix_path


def render_final(
    project: dict[str, Any],
    data: dict[str, Any],
    work_dir: str | Path,
    out_path: str | Path,
    *,
    width: int | None = None,
    height: int | None = None,
    fps: int = 25,
    preset: str = "veryfast",
    crf: int = 23,
    music: bool = True,
    sfx: bool = True,
    progress: Any = None,
) -> dict[str, Any]:
    """Render the final MP4. Returns render info dict."""
    work = Path(work_dir)
    work.mkdir(parents=True, exist_ok=True)
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    aspect = project.get("aspect_ratio", "16:9")
    if width is None or height is None:
        dims = _aspect_dims({"base_height": int(project.get("render_height") or 1080), "aspect_ratio": aspect})
        width, height = dims["width"], dims["height"]

    scenes: list[dict[str, Any]] = data.get("scenes") or []
    overlays: list[dict[str, Any]] = data.get("overlays") or []
    timeline = data.get("timeline") or {}
    if not scenes:
        raise ValueError("no scenes to render")

    seg_dir = work / "segments"
    if seg_dir.exists():
        shutil.rmtree(seg_dir)
    seg_dir.mkdir(parents=True, exist_ok=True)

    # 1) per-scene segments
    seg_paths: list[Path] = []
    for i, scene in enumerate(scenes):
        sid = int(scene["scene_id"])
        start, end = int(scene["start_ms"]), int(scene["end_ms"])
        dur = max(300, end - start)
        images = scene.get("assets") or []
        image_path = images[0].get("local_path") if images else None
        if not image_path or not Path(image_path).exists():
            image_path = data.get("_fallback_images", {}).get(str(sid))
        if not image_path or not Path(image_path).exists():
            raise FileNotFoundError(f"scene {sid} has no image asset to render")
        scene_overlays = [o for o in overlays if o.get("scene_id") is not None and int(o["scene_id"]) == sid]
        # overlays with scene_id None (global progress bar) are added to every scene
        scene_overlays += [o for o in overlays if o.get("scene_id") is None]
        seg_out = seg_dir / f"seg_{i:04d}.mp4"
        _build_scene_segment(
            image_path=str(image_path), audio_path=scene.get("audio_path"), duration_ms=dur,
            width=width, height=height, fps=fps, preset=preset, crf=crf, overlays=scene_overlays,
            scene_start_ms=start, scene_end_ms=end, out_path=seg_out, work_dir=work, index=i,
        )
        seg_paths.append(seg_out)
        if progress:
            progress(i + 1, len(scenes) + 1, f"rendered scene {sid}")
    total_main_ms = max(int(s.get("end_ms", 0)) for s in scenes)

    # 2) credits end card when attribution is required
    credits = data.get("credits") or []
    credits_ms = 0
    if credits:
        credits_png = work / "credits_card.png"
        _make_credits_card(credits_png, width, height, credits, project.get("language", "bn"))
        credits_ms = int(min(9000, max(3500, 2200 + 700 * min(len(credits), 10))))
        seg_out = seg_dir / f"seg_{len(seg_paths):04d}.mp4"
        _build_scene_segment(
            image_path=str(credits_png), audio_path=None, duration_ms=credits_ms,
            width=width, height=height, fps=fps, preset=preset, crf=crf, overlays=[],
            scene_start_ms=0, scene_end_ms=credits_ms, out_path=seg_out, work_dir=work, index=len(seg_paths),
        )
        seg_paths.append(seg_out)

    # 3) concat video segments
    concat_list = work / "concat.txt"
    with open(concat_list, "w", encoding="utf-8") as fh:
        for p in seg_paths:
            fh.write(f"file '{str(p.resolve()).replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'\n")
    video_track = work / "video_track.mp4"
    _run(["-f", "concat", "-safe", "0", "-i", str(concat_list), "-c", "copy", str(video_track)], timeout=600)

    # 4) narration track (one WAV per scene, silence when missing)
    narration_parts: list[Path] = []
    for i, scene in enumerate(scenes):
        p = scene.get("audio_path")
        dur = int(scene["end_ms"]) - int(scene["start_ms"])
        if p and Path(p).exists():
            narration_parts.append(Path(p))
        else:
            narration_parts.append(ff.write_wav_silence_raw(work / f"silence_{i}.wav", dur))
    narration_wav = ff.wav_concat(work / "narration.wav", narration_parts)

    # 5) mix audio
    total_ms = total_main_ms + credits_ms
    narration_full = narration_wav
    if credits_ms:
        narration_full = ff.wav_concat(work / "narration_full.wav", [narration_wav, ff.write_wav_silence_raw(work / "silence_credits.wav", credits_ms)])
    sfx_cues: list[dict[str, Any]] = []
    if sfx:
        for track in timeline.get("tracks") or []:
            if track.get("kind") == "sfx":
                sfx_cues = track.get("items") or []
    mix = _mix_audio(narration_full, total_ms, work, mood=data.get("music_mood") or "calm", sfx_cues=sfx_cues, music=music)

    # 6) final mux
    if out_path.exists():
        out_path.unlink()
    _run([
        "-i", str(video_track), "-i", str(mix),
        "-map", "0:v:0", "-map", "1:a:0",
        "-c:v", "copy", "-c:a", "aac", "-b:a", "144k", "-ar", "44100", "-ac", "2",
        "-movflags", "+faststart", "-t", f"{total_ms / 1000.0:.3f}",
        str(out_path),
    ], timeout=600)
    if progress:
        progress(len(scenes) + 1, len(scenes) + 1, "muxed final mp4")

    info = ff.media_info(out_path)
    return {
        "video_path": str(out_path),
        "width": info.get("width", width),
        "height": info.get("height", height),
        "duration_ms": info.get("duration_ms", total_ms),
        "main_duration_ms": total_main_ms,
        "credits_duration_ms": credits_ms,
        "video_codec": info.get("video_codec", "h264"),
        "audio_codec": info.get("audio_codec", "aac"),
        "size_bytes": out_path.stat().st_size,
        "fps": fps,
        "watermark": False,
        "aspect_ratio": aspect,
        "credits_card": bool(credits),
        "render_settings": {
            "width": width, "height": height, "fps": fps, "video_codec": "libx264", "pix_fmt": "yuv420p",
            "audio_codec": "aac", "audio_bitrate": "144k", "preset": preset, "crf": crf,
            "format": "mp4", "watermark": False, "faststart": True, "music": music, "sfx": sfx,
        },
    }
