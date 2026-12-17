"""Text shaping (Bangla conjuncts + kar signs) and overlay rendering.

Uses HarfBuzz (uharfbuzz) for shaping and FreeType (freetype-py) for glyph
rasterization, so Bengali conjuncts, reph and kar signs render correctly in
the real exported video.
"""
from __future__ import annotations

import math
from functools import lru_cache
from pathlib import Path
from typing import Any

from PIL import Image, ImageDraw

from .config import settings

OVERLAY_TYPES = (
    "animated_counter",
    "callout",
    "lower_third",
    "captions",
    "title_card",
    "chapter_marker",
    "quote_card",
    "number_ticker",
    "progress_bar",
)

DEFAULT_SAFE_AREA = {"top": 0.05, "bottom": 0.08, "left": 0.05, "right": 0.05}

ANCHORS = (
    "top_left", "top_center", "top_right",
    "center_left", "center", "center_right",
    "bottom_left", "bottom_center", "bottom_right",
)


class ShapingError(RuntimeError):
    pass


@lru_cache(maxsize=64)
def _font(size: int, bold: bool):
    import freetype

    path = settings.font_bold if bold else settings.font_regular
    face = freetype.Face(str(path))
    face.set_pixel_sizes(0, int(size))
    return face


@lru_cache(maxsize=4)
def _hb_font(bold: bool):
    import uharfbuzz as hb

    path = settings.font_bold if bold else settings.font_regular
    face = hb.Face(hb.Blob.from_file_path(str(path)))
    return face


@lru_cache(maxsize=512)
def shape_line(text: str, size: int, bold: bool) -> tuple[tuple[tuple[int, int, int, int], ...], int]:
    """Shape one line. Returns ((gid, x_advance, x_offset, y_offset)..., width_px)."""
    import uharfbuzz as hb

    face = _hb_font(bold)
    font = hb.Font(face)
    font.scale = (int(size * 64), int(size * 64))
    buf = hb.Buffer()
    buf.add_str(text)
    buf.guess_segment_properties()
    hb.shape(font, buf, {"kern": True, "liga": True})
    glyphs = []
    width = 0
    for info, pos in zip(buf.glyph_infos, buf.glyph_positions):
        glyphs.append((int(info.codepoint), int(pos.x_advance), int(pos.x_offset), int(pos.y_offset)))
        width += int(pos.x_advance)
    return tuple(glyphs), width // 64


def text_width(text: str, size: int, bold: bool = False) -> int:
    return shape_line(text, size, bold)[1]


def _wrap(text: str, size: int, bold: bool, max_width: int) -> list[str]:
    lines: list[str] = []
    for paragraph in str(text).split("\n"):
        words = paragraph.split(" ")
        current = ""
        for word in words:
            candidate = word if not current else f"{current} {word}"
            if text_width(candidate, size, bold) <= max_width or not current:
                current = candidate
            else:
                lines.append(current)
                current = word
        lines.append(current)
    return lines or [""]


def render_text(
    text: str,
    size: int,
    *,
    bold: bool = False,
    color: tuple[int, int, int, int] = (255, 255, 255, 255),
    max_width: int | None = None,
    align: str = "left",
    line_gap: float = 0.28,
    shadow: bool = False,
) -> Image.Image:
    """Render text (possibly wrapped) to an RGBA image with correct shaping."""
    size = max(8, int(size))
    lines = _wrap(text, size, bold, max_width) if max_width else str(text).split("\n")
    line_h = int(size * (1.0 + line_gap))
    pad = max(4, size // 5)
    widths = [text_width(line, size, bold) for line in lines]
    if max_width:
        img_w = min(max_width, max(widths) if widths else 1) + pad * 2
    else:
        img_w = (max(widths) if widths else 1) + pad * 2
    img_h = line_h * len(lines) + pad * 2
    img = Image.new("RGBA", (max(img_w, 1), max(img_h, 1)), (0, 0, 0, 0))
    y_base = pad + int(size * 0.82)

    def draw_lines(offset_x: int, offset_y: int, fill: tuple[int, int, int, int]) -> None:
        for idx, line in enumerate(lines):
            glyphs, w = shape_line(line, size, bold)
            if align == "center":
                x = (img_w - w) // 2
            elif align == "right":
                x = img_w - pad - w
            else:
                x = pad
            baseline = y_base + idx * line_h + offset_y
            for gid, adv, xo, yo in glyphs:
                if gid == 0:
                    x += adv // 64
                    continue
                face = _font(size, bold)
                face.load_glyph(gid, 0)  # no hinting, keep outline
                face.glyph.render(0)  # FT_RENDER_MODE_NORMAL
                bitmap = face.glyph.bitmap
                if bitmap.width and bitmap.rows:
                    tile = Image.frombytes("L", (bitmap.width, bitmap.rows), bytes(bitmap.buffer))
                    pen_x = x + offset_x + face.glyph.bitmap_left + xo // 64
                    pen_y = baseline + offset_y - face.glyph.bitmap_top + yo // 64
                    glyph_img = Image.new("RGBA", tile.size, fill[:3] + (0,))
                    alpha = tile.point(lambda v, a=fill[3]: (v * a) // 255)
                    glyph_img.putalpha(alpha)
                    img.alpha_composite(glyph_img, (pen_x, pen_y)) if pen_x >= 0 and pen_y >= 0 else img.paste(
                        glyph_img, (pen_x, pen_y), glyph_img
                    )
                x += adv // 64

    if shadow:
        draw_lines(2, 2, (0, 0, 0, 150))
    draw_lines(0, 0, color)
    return img


def _rgba(hex_color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    h = (hex_color or "#ffffff").lstrip("#")
    if len(h) == 3:
        h = "".join(c * 2 for c in h)
    try:
        return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16), alpha)
    except Exception:
        return (255, 255, 255, alpha)


def _num(value: Any) -> int:
    try:
        return int(round(float(value)))
    except Exception:
        return 0


def ease_out(progress: float) -> float:
    p = min(1.0, max(0.0, progress))
    return 1 - (1 - p) ** 3


BN_DIGITS = "০১২৩৪৫৬৭৮৯"


def to_bangla_digits(text: str) -> str:
    return "".join(BN_DIGITS[int(c)] if c.isdigit() else c for c in str(text))


def counter_text(overlay: dict[str, Any], progress: float | None = None) -> str:
    p = 1.0 if progress is None else ease_out(progress)
    value = overlay.get("value", 0)
    prefix = overlay.get("prefix", "") or ""
    suffix = overlay.get("suffix", "") or ""
    decimals = int(overlay.get("decimals", 0) or 0)
    shown = float(value) * p
    if decimals > 0:
        num = f"{shown:,.{decimals}f}"
    else:
        num = f"{int(round(shown)):,}"
    bn = (overlay.get("language") or "bn") == "bn"
    text = f"{prefix}{num}{suffix}"
    return to_bangla_digits(text) if bn else text


STYLE_PRESETS: dict[str, dict[str, Any]] = {
    "dark": {"bg": "#0b1220", "fg": "#ffffff", "accent": "#f59e0b", "opacity": 0.86},
    "light": {"bg": "#ffffff", "fg": "#0b1220", "accent": "#2563eb", "opacity": 0.92},
    "vibrant": {"bg": "#4c1d95", "fg": "#ffffff", "accent": "#fde047", "opacity": 0.9},
    "news": {"bg": "#7f1d1d", "fg": "#ffffff", "accent": "#fbbf24", "opacity": 0.92},
    "ocean": {"bg": "#0c4a6e", "fg": "#ecfeff", "accent": "#22d3ee", "opacity": 0.88},
}


def _style(overlay: dict[str, Any]) -> dict[str, Any]:
    style = dict(STYLE_PRESETS.get(str(overlay.get("style_preset") or "dark"), STYLE_PRESETS["dark"]))
    style.update({k: v for k, v in (overlay.get("style") or {}).items() if v is not None})
    style.setdefault("font_size", 46)
    style.setdefault("bold", True)
    style.setdefault("radius", 18)
    style.setdefault("padding", 20)
    style.setdefault("max_width", 0.84)
    return style


def safe_box(width: int, height: int, safe_area: dict[str, Any] | None) -> tuple[int, int, int, int]:
    sa = dict(DEFAULT_SAFE_AREA)
    sa.update({k: v for k, v in (safe_area or {}).items() if v is not None})
    # values < 1 are fractions of the frame, values >= 1 are pixels
    left = sa["left"] * width if sa["left"] < 1 else sa["left"]
    right = sa["right"] * width if sa["right"] < 1 else sa["right"]
    top = sa["top"] * height if sa["top"] < 1 else sa["top"]
    bottom = sa["bottom"] * height if sa["bottom"] < 1 else sa["bottom"]
    return int(left), int(top), int(width - right), int(height - bottom)


def _intersects(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> bool:
    ax, ay, aw, ah = a
    bx, by, bw, bh = b
    return ax < bx + bw and ax + aw > bx and ay < by + bh and ay + ah > by


def _place(anchor: str, content_w: int, content_h: int, width: int, height: int,
           safe: tuple[int, int, int, int]) -> tuple[int, int]:
    left, top, right, bottom = safe
    if anchor == "top_left":
        return left, top
    if anchor == "top_center":
        return left + (right - left - content_w) // 2, top
    if anchor == "top_right":
        return right - content_w, top
    if anchor == "center_left":
        return left, top + (bottom - top - content_h) // 2
    if anchor == "center":
        return left + (right - left - content_w) // 2, top + (bottom - top - content_h) // 2
    if anchor == "center_right":
        return right - content_w, top + (bottom - top - content_h) // 2
    if anchor == "bottom_left":
        return left, bottom - content_h
    if anchor == "bottom_center":
        return left + (right - left - content_w) // 2, bottom - content_h
    if anchor == "bottom_right":
        return right - content_w, bottom - content_h
    return left + (right - left - content_w) // 2, bottom - content_h


def _fallback_anchors(anchor: str) -> list[str]:
    if anchor.startswith("bottom"):
        return ["top_center", "center_right", "top_right", "center_left"]
    if anchor.startswith("top"):
        return ["bottom_center", "center_right", "bottom_right", "center_left"]
    if anchor.startswith("center"):
        return ["bottom_center", "top_center", "bottom_right", "top_left"]
    return ["bottom_center", "top_center"]


def _compose(overlay: dict[str, Any], width: int, height: int, progress: float | None) -> tuple[Image.Image, tuple[int, int]]:
    """Build the overlay content image. Returns (image, offset hint relative to anchor)."""
    kind = overlay.get("type", "callout")
    st = _style(overlay)
    fs = int(st["font_size"])
    pad = int(st["padding"])
    radius = int(st["radius"])
    max_w = int(width * float(st["max_width"]))
    bg = _rgba(st["bg"], int(255 * float(st["opacity"])))
    fg = _rgba(st["fg"])
    accent = _rgba(st["accent"])
    language = overlay.get("language", "bn")

    if kind == "animated_counter":
        number = render_text(counter_text(overlay, progress), int(fs * 1.9), bold=True, color=fg)
        label = overlay.get("text") or overlay.get("label") or ""
        label_img = render_text(label, fs, bold=True, color=accent, max_width=max_w - pad * 2, align="center") if label else None
        cw = max(number.width, label_img.width if label_img else 0) + pad * 2
        ch = number.height + (label_img.height + 4 if label_img else 0) + pad * 2
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=radius, fill=bg, outline=accent, width=3)
        y = pad
        if label_img:
            img.alpha_composite(label_img, ((cw - label_img.width) // 2, y))
            y += label_img.height + 4
        img.alpha_composite(number, ((cw - number.width) // 2, y))
        return img, (0, 0)

    if kind == "callout":
        title = overlay.get("title") or overlay.get("heading") or ""
        body = overlay.get("text") or overlay.get("body") or ""
        inner_w = max_w - pad * 2 - 18
        t_img = render_text(title, int(fs * 0.9), bold=True, color=accent, max_width=inner_w) if title else None
        b_img = render_text(body, fs, bold=False, color=fg, max_width=inner_w) if body else None
        cw = max([im.width for im in (t_img, b_img) if im] or [fs * 6]) + pad * 2 + 18
        ch = sum(im.height for im in (t_img, b_img) if im) + (6 if t_img and b_img else 0) + pad * 2
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=radius, fill=bg)
        d.rounded_rectangle([0, 0, 14, ch - 1], radius=min(radius, 7), fill=accent)
        y = pad
        if t_img:
            img.alpha_composite(t_img, (pad + 12, y))
            y += t_img.height + 6
        if b_img:
            img.alpha_composite(b_img, (pad + 12, y))
        return img, (0, 0)

    if kind == "lower_third":
        name = overlay.get("title") or overlay.get("name") or ""
        role = overlay.get("text") or overlay.get("subtitle") or ""
        inner_w = max_w - pad * 2 - 16
        n_img = render_text(name, fs, bold=True, color=fg, max_width=inner_w)
        r_img = render_text(role, int(fs * 0.72), bold=False, color=accent, max_width=inner_w) if role else None
        cw = max(n_img.width, r_img.width if r_img else 0) + pad * 2 + 16
        ch = n_img.height + (r_img.height if r_img else 0) + pad
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=radius, fill=bg)
        d.rectangle([0, 0, 10, ch - 1], fill=accent)
        img.alpha_composite(n_img, (pad + 12, 8))
        if r_img:
            img.alpha_composite(r_img, (pad + 12, 8 + n_img.height))
        return img, (0, 0)

    if kind == "captions":
        text = overlay.get("text") or ""
        t_img = render_text(text, fs, bold=bool(st.get("bold", True)), color=fg, max_width=max_w - pad * 2, align="center")
        cw = t_img.width + pad * 2
        ch = t_img.height + pad
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=max(8, radius // 2), fill=bg)
        img.alpha_composite(t_img, (pad, pad // 2))
        return img, (0, 0)

    if kind == "title_card":
        title = overlay.get("title") or overlay.get("text") or ""
        sub = overlay.get("subtitle") or ""
        t_img = render_text(title, int(fs * 1.7), bold=True, color=fg, max_width=max_w - pad * 2, align="center")
        s_img = render_text(sub, int(fs * 0.8), bold=False, color=accent, max_width=max_w - pad * 2, align="center") if sub else None
        cw = max(t_img.width, s_img.width if s_img else 0) + pad * 3
        ch = t_img.height + (s_img.height + 4 if s_img else 0) + pad * 2
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=radius, fill=bg)
        d.rounded_rectangle([cw // 2 - 70, 10, cw // 2 + 70, 16], radius=3, fill=accent)
        img.alpha_composite(t_img, ((cw - t_img.width) // 2, pad))
        if s_img:
            img.alpha_composite(s_img, ((cw - s_img.width) // 2, pad + t_img.height + 4))
        return img, (0, 0)

    if kind == "chapter_marker":
        number = overlay.get("number")
        title = overlay.get("text") or overlay.get("title") or ""
        prefix = overlay.get("prefix") or ("অধ্যায়" if language == "bn" else "Chapter")
        label = f"{prefix} {number}  •  {title}" if number not in (None, "") else title
        t_img = render_text(label, fs, bold=True, color=fg, max_width=max_w - pad * 3)
        cw = t_img.width + pad * 2 + 14
        ch = t_img.height + pad
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=ch // 2, fill=bg, outline=accent, width=2)
        d.ellipse([pad // 2, ch // 2 - 7, pad // 2 + 14, ch // 2 + 7], fill=accent)
        img.alpha_composite(t_img, (pad + 12, pad // 2))
        return img, (0, 0)

    if kind == "quote_card":
        quote = overlay.get("text") or ""
        author = overlay.get("author") or overlay.get("subtitle") or ""
        inner_w = max_w - pad * 2 - 30
        q_img = render_text(f"“{quote}”", fs, bold=False, color=fg, max_width=inner_w, align="left")
        a_img = render_text(f"— {author}", int(fs * 0.72), bold=True, color=accent, max_width=inner_w, align="right") if author else None
        cw = max(q_img.width, a_img.width if a_img else 0) + pad * 2 + 30
        ch = q_img.height + (a_img.height if a_img else 0) + pad * 2
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=radius, fill=bg, outline=accent, width=3)
        img.alpha_composite(q_img, (pad + 15, pad))
        if a_img:
            img.alpha_composite(a_img, (cw - pad - a_img.width, pad + q_img.height))
        return img, (0, 0)

    if kind == "number_ticker":
        items = overlay.get("items") or []
        if not items and overlay.get("text"):
            items = [{"label": overlay.get("text"), "value": overlay.get("value", 0), "suffix": overlay.get("suffix", "")}]
        shown = int(math.ceil(len(items) * (1.0 if progress is None else max(0.05, ease_out(progress)))))
        shown = max(1, min(len(items), shown)) if items else 0
        parts = []
        is_bn = (overlay.get("language") or "bn") == "bn"
        for it in items[:shown]:
            val = it.get("value", "")
            try:
                val = f"{int(round(float(val))):,}"
            except Exception:
                val = str(val)
            if is_bn:
                val = to_bangla_digits(val)
            parts.append(f"{it.get('label', '')} {val}{it.get('suffix', '')}".strip())
        text = overlay.get("separator", "   •   ").join(parts) or overlay.get("text") or ""
        t_img = render_text(text, int(fs * 0.9), bold=True, color=fg, max_width=max_w - pad * 2, align="center")
        cw = t_img.width + pad * 2
        ch = t_img.height + pad
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=radius, fill=bg)
        d.rectangle([0, ch - 6, int(cw * (1.0 if progress is None else min(1.0, max(0.03, progress)))), ch - 1], fill=accent)
        img.alpha_composite(t_img, (pad, pad // 2))
        return img, (0, 0)

    if kind == "progress_bar":
        fraction = overlay.get("fraction")
        if fraction is None:
            fraction = progress if progress is not None else 0.0
        fraction = min(1.0, max(0.0, float(fraction)))
        cw = int(width * float(overlay.get("bar_width", 0.9)))
        ch = 16
        img = Image.new("RGBA", (cw, ch), (0, 0, 0, 0))
        d = ImageDraw.Draw(img)
        d.rounded_rectangle([0, 0, cw - 1, ch - 1], radius=8, fill=_rgba(st["bg"], 150))
        filled = max(ch, int(cw * fraction))
        d.rounded_rectangle([0, 0, filled - 1, ch - 1], radius=8, fill=accent)
        label = overlay.get("text")
        if label:
            l_img = render_text(label, int(fs * 0.6), bold=True, color=fg)
            out = Image.new("RGBA", (max(cw, l_img.width), ch + l_img.height + 4), (0, 0, 0, 0))
            out.alpha_composite(img, (0, 0))
            out.alpha_composite(l_img, ((out.width - l_img.width) // 2, ch + 4))
            return out, (0, 0)
        return img, (0, 0)

    # unknown type -> plain caption box
    t_img = render_text(str(overlay.get("text") or kind), fs, bold=True, color=fg, max_width=max_w - pad * 2)
    img = Image.new("RGBA", (t_img.width + pad * 2, t_img.height + pad), (0, 0, 0, 0))
    ImageDraw.Draw(img).rounded_rectangle([0, 0, img.width - 1, img.height - 1], radius=radius, fill=bg)
    img.alpha_composite(t_img, (pad, pad // 2))
    return img, (0, 0)


def render_overlay(
    overlay: dict[str, Any],
    width: int,
    height: int,
    *,
    out_path: str | Path | None = None,
    avoid_regions: list[tuple[int, int, int, int]] | None = None,
    progress: float | None = None,
    safe_area: dict[str, Any] | None = None,
) -> tuple[Image.Image, list[int]]:
    """Render one overlay to a full-frame transparent RGBA image.

    The overlay is placed inside the safe area at its anchor. If it would
    overlap one of avoid_regions (for example the presenter's face region),
    the next free anchor is used. Returns (frame_image, bbox).
    """
    content, _ = _compose(overlay, width, height, progress)
    safe = safe_box(width, height, safe_area if safe_area is not None else overlay.get("safe_area"))
    anchor = str(overlay.get("anchor") or "bottom_center")
    if anchor not in ANCHORS:
        anchor = "bottom_center"
    candidates = [anchor] + [a for a in _fallback_anchors(anchor) if a != anchor]
    chosen: tuple[int, int] | None = None
    bbox: tuple[int, int, int, int] | None = None
    for cand in candidates:
        x, y = _place(cand, content.width, content.height, width, height, safe)
        # clamp into the frame in case content is wider than the safe box
        x = max(0, min(x, width - content.width))
        y = max(0, min(y, height - content.height))
        box = (x, y, content.width, content.height)
        if avoid_regions and any(_intersects(box, reg) for reg in avoid_regions):
            continue
        chosen, bbox = (x, y), box
        break
    if chosen is None or bbox is None:
        # Nothing is free: place at the position with the least overlap area.
        best = None
        for cand in candidates:
            x, y = _place(cand, content.width, content.height, width, height, safe)
            x = max(0, min(x, width - content.width))
            y = max(0, min(y, height - content.height))
            box = (x, y, content.width, content.height)
            overlap = 0
            for reg in avoid_regions or []:
                ox = max(0, min(box[0] + box[2], reg[0] + reg[2]) - max(box[0], reg[0]))
                oy = max(0, min(box[1] + box[3], reg[1] + reg[3]) - max(box[1], reg[1]))
                overlap += ox * oy
            if best is None or overlap < best[0]:
                best = (overlap, (x, y), box)
        assert best is not None
        chosen, bbox = best[1], best[2]

    frame = Image.new("RGBA", (width, height), (0, 0, 0, 0))
    frame.alpha_composite(content, chosen)
    if out_path:
        Path(out_path).parent.mkdir(parents=True, exist_ok=True)
        frame.save(out_path, "PNG")
    return frame, list(bbox)


def overlay_frames(overlay: dict[str, Any]) -> int:
    """How many animation frames an overlay needs in the video."""
    kind = overlay.get("type")
    if kind in ("animated_counter", "number_ticker"):
        return int(overlay.get("frames") or 12)
    if kind == "progress_bar":
        return int(overlay.get("frames") or 16)
    return 1


def public_overlay(overlay: dict[str, Any]) -> dict[str, Any]:
    """Normalize an overlay dict to the documented schema."""
    kind = overlay.get("type") or "callout"
    out = {
        "id": overlay.get("id") or f"ov_{kind}",
        "type": kind,
        "scene_id": overlay.get("scene_id"),
        "anchor": overlay.get("anchor") or ("bottom_center" if kind in ("captions", "quote_card") else "bottom_left"),
        "style_preset": overlay.get("style_preset") or "dark",
        "style": overlay.get("style") or {},
        "safe_area": overlay.get("safe_area") or dict(DEFAULT_SAFE_AREA),
        "start_ms": _num(overlay.get("start_ms")),
        "duration_ms": max(300, _num(overlay.get("duration_ms") or 3000)),
        "text": overlay.get("text") or "",
        "title": overlay.get("title") or "",
        "language": overlay.get("language") or "bn",
    }
    for key in ("value", "prefix", "suffix", "decimals", "items", "author", "number", "subtitle", "fraction", "progress_scope", "frames"):
        if overlay.get(key) is not None:
            out[key] = overlay[key]
    out["end_ms"] = out["start_ms"] + out["duration_ms"]
    return out
