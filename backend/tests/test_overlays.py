"""Bangla shaping + overlay rendering tests (all 9 overlay types)."""
from __future__ import annotations

import pytest
from PIL import Image

from app import overlays as ov

W, H = 1280, 720


def _alpha_bbox(img: Image.Image):
    bbox = img.getchannel("A").getbbox()
    assert bbox is not None, "overlay rendered fully transparent"
    l, t, r, b = bbox
    return (l, t, r - l, b - t)


def test_bangla_conjuncts_and_kar_signs_are_shaped():
    # ক্ষ = ক + ্ + ষ -> one conjunct glyph after shaping (naive rendering would use 3 glyphs)
    glyphs, width = ov.shape_line("ক্ষ", 48, True)
    assert len(glyphs) == 1
    assert width > 0
    # মা (maa) keeps its kar sign as a separate mark; reph in কর্ম forms correctly
    glyphs_ma, _ = ov.shape_line("মা", 48, True)
    assert len(glyphs_ma) == 2
    glyphs_reph, _ = ov.shape_line("কর্ম", 48, True)
    assert 1 <= len(glyphs_reph) <= 3
    # a longer Bangla sentence renders non-empty
    img = ov.render_text("সমুদ্রের গভীরতা ৭১% অজানা রহস্যে ভরা", 44, bold=True)
    assert img.width > 200 and img.getchannel("A").getbbox() is not None
    # digits and percent survive shaping
    num = ov.counter_text({"value": 71, "suffix": "%", "language": "bn", "decimals": 0}, 1.0)
    assert num == "৭১%"
    assert ov.counter_text({"value": 71, "suffix": "%", "language": "en", "decimals": 0}, 1.0) == "71%"
    assert ov.counter_text({"value": 71, "suffix": "%", "language": "bn"}, 0.0) == "০%"


def test_all_overlay_types_render_png(tmp_path):
    cases = [
        {"type": "animated_counter", "value": 71, "suffix": "%", "text": "গভীরতার শতাংশ", "anchor": "top_right", "style_preset": "vibrant", "language": "bn"},
        {"type": "callout", "title": "মনে রাখুন", "text": "সমুদ্রের গড় গভীরতা প্রায় ৩৬৮৮ মিটার।", "anchor": "center_right", "style_preset": "ocean", "language": "bn"},
        {"type": "lower_third", "title": "ছায়া", "text": "এআই স্টুডিও উপস্থাপক", "anchor": "bottom_left", "style_preset": "news", "language": "bn"},
        {"type": "captions", "text": "প্রতিটি বাক্যের জন্য আলাদা সাবটাইটেল তৈরি হয়।", "anchor": "bottom_center", "language": "bn"},
        {"type": "title_card", "title": "সমুদ্রের গভীরতা", "subtitle": "ছায়া · এআই স্টুডিও", "anchor": "center", "style_preset": "vibrant", "language": "bn"},
        {"type": "chapter_marker", "number": 2, "text": "মহাসাগরের স্তর", "anchor": "top_left", "language": "bn"},
        {"type": "quote_card", "text": "সমুদ্র মানুষের অজানা রহস্যে ভরা।", "author": "ছায়া", "anchor": "center", "style_preset": "light", "language": "bn"},
        {"type": "number_ticker", "items": [{"label": "তাপমাত্রা", "value": 4, "suffix": "°C"}, {"label": "গভীরতা", "value": 11034, "suffix": " মি"}], "anchor": "bottom_center", "language": "bn"},
        {"type": "progress_bar", "anchor": "top_center", "fraction": 0.5, "language": "bn"},
    ]
    for i, case in enumerate(cases):
        overlay = ov.public_overlay({**case, "id": f"ov_{i}", "scene_id": 1, "start_ms": 0, "duration_ms": 3000})
        assert overlay["type"] in ov.OVERLAY_TYPES
        assert overlay["end_ms"] == 3000
        out = tmp_path / f"{overlay['type']}.png"
        img, bbox = ov.render_overlay(overlay, W, H, out_path=out)
        assert out.exists() and out.stat().st_size > 1000
        assert img.size == (W, H)
        bx, by, bw, bh = _alpha_bbox(img)
        assert 0 <= bx and 0 <= by and bx + bw <= W and by + bh <= H
        assert bbox == [bx, by, bw, bh]


def test_safe_area_is_respected():
    overlay = ov.public_overlay({"id": "c1", "type": "captions", "text": "নিরাপদ এলাকার ভেতরে থাকা ক্যাপশন", "anchor": "bottom_center", "start_ms": 0, "duration_ms": 2000,
                                 "safe_area": {"top": 0.06, "bottom": 0.10, "left": 0.05, "right": 0.05}})
    img, bbox = ov.render_overlay(overlay, W, H)
    x, y, w, h = bbox
    assert x >= int(0.05 * W) - 1
    assert x + w <= int(0.95 * W) + 1
    assert y + h <= int(0.90 * H) + 1
    assert y >= int(0.06 * H) - 1


def test_overlay_avoids_face_region():
    face = (int(0.34 * W), int(0.12 * H), int(0.32 * W), int(0.40 * H))
    # center anchor would sit on the face -> placement must move to a free anchor
    overlay = ov.public_overlay({"id": "q1", "type": "quote_card", "text": "মুখ ঢাকা পড়বে না এমন জায়গায় বসবে।", "author": "ছায়া", "anchor": "center", "start_ms": 0, "duration_ms": 3000})
    img, bbox = ov.render_overlay(overlay, W, H, avoid_regions=[face])
    x, y, w, h = bbox
    overlap_x = max(0, min(x + w, face[0] + face[2]) - max(x, face[0]))
    overlap_y = max(0, min(y + h, face[1] + face[3]) - max(y, face[1]))
    assert overlap_x * overlap_y == 0
    _alpha_bbox(img)


def test_counter_animation_frames_increase():
    overlay = ov.public_overlay({"id": "n1", "type": "animated_counter", "value": 100, "suffix": "%", "text": "শতাংশ", "anchor": "top_right", "language": "bn", "start_ms": 0, "duration_ms": 3000})
    widths = []
    for i in range(4):
        progress = i / 3
        img, _ = ov.render_overlay(overlay, W, H, progress=progress)
        widths.append(_alpha_bbox(img)[2])
    assert widths[-1] >= widths[0]


def test_overlay_frames_counts():
    assert ov.overlay_frames({"type": "captions"}) == 1
    assert ov.overlay_frames({"type": "animated_counter"}) == 12
    assert ov.overlay_frames({"type": "progress_bar"}) == 16


def test_unknown_type_falls_back_safely():
    overlay = ov.public_overlay({"id": "u1", "type": "does_not_exist", "text": "নমুনা লেখা", "anchor": "bad_anchor", "start_ms": 0, "duration_ms": 1000})
    img, bbox = ov.render_overlay(overlay, W, H)
    _alpha_bbox(img)
    assert bbox[2] > 0 and bbox[3] > 0
