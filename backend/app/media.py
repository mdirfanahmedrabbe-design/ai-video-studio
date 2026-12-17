"""Free stock media search, license validation and original fallback art.

Sources (free only):
  * Wikimedia Commons (API, no key)       - license taken from extmetadata
  * Openverse (API, no key, rate-limited) - CC0 / CC BY / CC BY-SA filtered
  * Pexels (optional, needs PEXELS_API_KEY)
  * Pollinations image generation (free, keyless) -> AI-generated original art
  * Bundled procedural 2D art generator (Pillow) -> original artwork, always works

Every asset carries an AssetLicense record. Unlicensed or blocked sources are
rejected before download.
"""
from __future__ import annotations

import html
import json
import math
import random
import re
import uuid
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlparse

from .config import settings
from .overlays import render_text

BLOCKED_HOSTS = (
    "youtube.com", "youtu.be", "tiktok.com", "instagram.com", "facebook.com", "fb.watch",
    "gettyimages.", "shutterstock.", "istockphoto.", "envato.", "storyblocks.", "artgrid.",
    "videoblocks.", "dreamstime.", "alamy.", "123rf.", "depositphotos.", "pinterest.",
    "xvideos.", "pornhub.",
)

FREE_LICENSE_PATTERNS = [
    r"^cc0", r"^cc[ -]?zero", r"public domain", r"^pd\b", r"^pd-", r"^cc[ -]by(-sa)?([ -]?\d\.\d)?$",
    r"^cc[ -]by(-sa)?-\d\.\d$", r"^cc[ -]by(-sa)?[ -]?\d\.\d[ -][a-z]{2}$", r"^attribution(-sharealike)?$",
    r"^pexels license$", r"^ai-generated original", r"^original", r"^pd-self$", r"^cc-by-sa-4\.0$",
]
RESTRICTED_LICENSE_PATTERN = r"(\bnc\b|non[- ]?commercial|\bnd\b|no[- ]?deriv|non[- ]?free|copyright|fair use|all rights reserved)"


class UnlicensedAssetError(ValueError):
    pass


class MediaFetchError(RuntimeError):
    pass


def now_iso() -> str:
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def is_blocked_url(url: str) -> bool:
    try:
        host = (urlparse(url).hostname or "").lower()
    except Exception:
        return True
    if not host:
        return True
    return any(b in host for b in BLOCKED_HOSTS)


def license_acceptable(license_name: str) -> tuple[bool, str]:
    name = (license_name or "").strip().lower()
    if not name:
        return False, "license name is empty"
    if re.search(RESTRICTED_LICENSE_PATTERN, name):
        return False, f"restricted license '{license_name}' (non-commercial / no-derivatives / copyrighted)"
    for pat in FREE_LICENSE_PATTERNS:
        if re.search(pat, name):
            return True, "ok"
    return False, f"unrecognized license '{license_name}'"


def validate_license_record(record: dict[str, Any]) -> list[str]:
    """Return a list of problems with an AssetLicense record (empty = valid)."""
    problems: list[str] = []
    required = [
        "asset_id", "source_name", "source_url", "creator", "license_name", "commercial_use",
        "attribution_required", "modification_allowed", "restrictions", "downloaded_at",
        "project_id", "verified_at",
    ]
    for key in required:
        if key not in record or record[key] is None:
            problems.append(f"missing field '{key}'")
    if record.get("source_url") and is_blocked_url(str(record["source_url"])):
        problems.append("source URL is from a blocked/copyrighted platform")
    ok, reason = license_acceptable(str(record.get("license_name") or ""))
    if not ok:
        problems.append(reason)
    if record.get("commercial_use") is not True:
        problems.append("commercial_use is not allowed")
    if record.get("modification_allowed") is not True:
        problems.append("modification is not allowed")
    return problems


def ensure_licensed(record: dict[str, Any]) -> None:
    problems = validate_license_record(record)
    if problems:
        raise UnlicensedAssetError("; ".join(problems))


def build_license(
    *,
    asset_id: str,
    source_name: str,
    source_url: str,
    creator: str,
    license_name: str,
    commercial_use: bool,
    attribution_required: bool,
    modification_allowed: bool,
    restrictions: str,
    project_id: str | None,
    downloaded_at: str | None = None,
) -> dict[str, Any]:
    return {
        "asset_id": asset_id,
        "source_name": source_name,
        "source_url": source_url,
        "creator": creator or "Unknown",
        "license_name": license_name,
        "commercial_use": bool(commercial_use),
        "attribution_required": bool(attribution_required),
        "modification_allowed": bool(modification_allowed),
        "restrictions": restrictions,
        "downloaded_at": downloaded_at or now_iso(),
        "project_id": project_id,
        "verified_at": now_iso(),
    }


def license_from_name(license_name: str) -> dict[str, Any]:
    """Derive commercial_use / attribution_required / modification_allowed from a license name."""
    low = (license_name or "").lower()
    commercial = not re.search(r"\bnc\b|non[- ]?commercial", low)
    modification = not re.search(r"\bnd\b|no[- ]?deriv", low)
    attribution = not re.search(r"^cc0|public domain|^pd\b|^pd-", low)
    return {
        "commercial_use": commercial,
        "modification_allowed": modification,
        "attribution_required": attribution,
    }


def _strip_html(text: str) -> str:
    text = re.sub(r"<[^>]+>", "", str(text or ""))
    return html.unescape(text).strip()


def _httpx_get(url: str, *, params: dict[str, Any] | None = None, headers: dict[str, str] | None = None,
               timeout: float | None = None, max_bytes: int = 20_000_000):
    import httpx

    with httpx.Client(timeout=timeout or settings.http_timeout, follow_redirects=True) as client:
        with client.stream("GET", url, params=params, headers=headers) as resp:
            if resp.status_code != 200:
                resp.read()
                return resp.status_code, dict(resp.headers), b""
            chunks = []
            total = 0
            for chunk in resp.iter_bytes():
                total += len(chunk)
                if total > max_bytes:
                    raise MediaFetchError("file too large")
                chunks.append(chunk)
            return 200, dict(resp.headers), b"".join(chunks)


def search_wikimedia(query: str, limit: int = 6) -> list[dict[str, Any]]:
    params = {
        "action": "query", "generator": "search", "gsrsearch": f"{query} filetype:bitmap",
        "gsrnamespace": "6", "gsrlimit": str(max(2, min(limit, 12))), "prop": "imageinfo",
        "iiprop": "url|extmetadata|size|mime", "iiurlwidth": "1600", "format": "json",
    }
    status, _, body = _httpx_get(
        "https://commons.wikimedia.org/w/api.php", params=params,
        headers={"User-Agent": settings.wiki_user_agent}, timeout=20,
    )
    if status != 200:
        raise MediaFetchError(f"Wikimedia API returned HTTP {status}")
    try:
        data = json.loads(body.decode("utf-8"))
    except Exception as exc:
        raise MediaFetchError("Wikimedia API returned invalid JSON") from exc
    pages = ((data.get("query") or {}).get("pages") or {}).values()
    out: list[dict[str, Any]] = []
    for page in sorted(pages, key=lambda p: p.get("index", 99)):
        infos = page.get("imageinfo") or []
        if not infos:
            continue
        info = infos[0]
        mime = str(info.get("mime") or "")
        if not mime.startswith("image/") or "svg" in mime:
            continue
        meta = info.get("extmetadata") or {}
        license_name = _strip_html((meta.get("LicenseShortName") or {}).get("value") or "")
        if not license_name:
            license_name = _strip_html((meta.get("UsageTerms") or {}).get("value") or "")
        creator = _strip_html((meta.get("Artist") or {}).get("value") or "") or "Wikimedia Commons contributor"
        if len(creator) > 120:
            creator = creator[:117] + "..."
        file_url = info.get("thumburl") or info.get("url")
        out.append({
            "source_name": "Wikimedia Commons",
            "source_url": info.get("descriptionurl") or page.get("title"),
            "file_url": file_url,
            "title": page.get("title", ""),
            "creator": creator,
            "license_name": license_name,
            "restrictions": _strip_html((meta.get("Restrictions") or {}).get("value") or ""),
            "width": info.get("thumbwidth") or info.get("width"),
            "height": info.get("thumbheight") or info.get("height"),
        })
    return out


def search_openverse(query: str, limit: int = 6) -> list[dict[str, Any]]:
    params = {
        "q": query, "license_type": "commercial,modification", "page_size": str(max(1, min(limit, 10))),
        "mature": "false",
    }
    status, _, body = _httpx_get(
        "https://api.openverse.org/v1/images/", params=params,
        headers={"User-Agent": settings.wiki_user_agent}, timeout=20,
    )
    if status != 200:
        raise MediaFetchError(f"Openverse API returned HTTP {status}")
    data = json.loads(body.decode("utf-8"))
    out: list[dict[str, Any]] = []
    for r in data.get("results") or []:
        code = str(r.get("license") or "").lower()
        version = str(r.get("license_version") or "").strip()
        if code in ("cc0", "pdm"):
            license_name = "CC0 1.0" if code == "cc0" else "Public Domain Mark"
        elif code in ("by", "by-sa"):
            license_name = f"CC {'BY-SA' if code == 'by-sa' else 'BY'} {version or '4.0'}"
        else:
            continue
        out.append({
            "source_name": "Openverse",
            "source_url": r.get("foreign_landing_url") or r.get("url"),
            "file_url": r.get("url"),
            "title": r.get("title") or "",
            "creator": r.get("creator") or "Openverse contributor",
            "license_name": license_name,
            "restrictions": "",
            "width": r.get("width"),
            "height": r.get("height"),
        })
    return out


def search_pexels(query: str, limit: int = 6) -> list[dict[str, Any]]:
    import os

    key = os.environ.get("PEXELS_API_KEY", "")
    if not key:
        raise MediaFetchError("PEXELS_API_KEY is not configured")
    status, _, body = _httpx_get(
        "https://api.pexels.com/v1/search",
        params={"query": query, "per_page": str(max(1, min(limit, 10))), "orientation": "landscape"},
        headers={"Authorization": key}, timeout=20,
    )
    if status != 200:
        raise MediaFetchError(f"Pexels API returned HTTP {status}")
    data = json.loads(body.decode("utf-8"))
    out = []
    for p in data.get("photos") or []:
        src = (p.get("src") or {}).get("large2x") or (p.get("src") or {}).get("large")
        out.append({
            "source_name": "Pexels", "source_url": p.get("url"), "file_url": src,
            "title": p.get("alt") or "", "creator": p.get("photographer") or "Pexels contributor",
            "license_name": "Pexels License", "restrictions": "Do not resell unmodified copies; no implying endorsement",
            "width": p.get("width"), "height": p.get("height"),
        })
    return out


def _looks_like_image(data: bytes) -> bool:
    if len(data) < 500:
        return False
    return (
        data[:3] == b"\xff\xd8\xff" or data[:8] == b"\x89PNG\r\n\x1a\n"
        or data[:4] == b"RIFF" and data[8:12] == b"WEBP"
    )


def make_asset_record(*, asset_id: str, project_id: str | None, kind: str, local_path: str | None,
                      url: str | None, license_record: dict[str, Any], width: int | None = None,
                      height: int | None = None, duration_ms: int | None = None,
                      meta: dict[str, Any] | None = None) -> dict[str, Any]:
    return {
        "id": asset_id,
        "project_id": project_id,
        "kind": kind,
        "url": url,
        "local_path": local_path,
        "width": width,
        "height": height,
        "duration_ms": duration_ms,
        "meta": meta or {},
        "license": license_record,
        "created_at": now_iso(),
    }


def _save_image_bytes(data: bytes, dest: Path) -> tuple[int, int]:
    from PIL import Image
    import io

    img = Image.open(io.BytesIO(data))
    img = img.convert("RGB")
    dest.parent.mkdir(parents=True, exist_ok=True)
    img.save(dest, "JPEG", quality=90)
    return img.size


def fetch_stock_image(source: dict[str, Any], dest: Path, *, project_id: str | None, asset_id: str) -> dict[str, Any]:
    """Download one stock candidate after license validation."""
    file_url = str(source.get("file_url") or "")
    if not file_url or is_blocked_url(file_url) or is_blocked_url(str(source.get("source_url") or "")):
        raise UnlicensedAssetError("blocked or invalid media URL")
    info = license_from_name(source["license_name"])
    license_record = build_license(
        asset_id=asset_id, source_name=source["source_name"], source_url=str(source["source_url"]),
        creator=source.get("creator") or "Unknown", license_name=source["license_name"],
        commercial_use=info["commercial_use"], attribution_required=info["attribution_required"],
        modification_allowed=info["modification_allowed"],
        restrictions=source.get("restrictions") or ("ShareAlike: credit required" if info["attribution_required"] else ""),
        project_id=project_id,
    )
    ensure_licensed(license_record)
    status, headers, data = _httpx_get(
        file_url, headers={"User-Agent": settings.wiki_user_agent}, timeout=40, max_bytes=15_000_000
    )
    if status != 200 or not _looks_like_image(data):
        raise MediaFetchError(f"download failed (HTTP {status})")
    width, height = _save_image_bytes(data, dest)
    return make_asset_record(
        asset_id=asset_id, project_id=project_id, kind="image", local_path=str(dest), url=str(source["source_url"]),
        license_record=license_record, width=width, height=height,
        meta={"title": source.get("title", ""), "query": source.get("query", ""), "origin": source["source_name"]},
    )


def generate_ai_image(prompt: str, dest: Path, width: int, height: int, *, project_id: str | None,
                      asset_id: str, seed: int = 7) -> dict[str, Any]:
    """Original AI-generated illustration via Pollinations (free, keyless)."""
    url = f"{settings.pollinations_image_url}/{quote(prompt[:300])}"
    params = {"width": str(width), "height": str(height), "seed": str(seed), "nologo": "true", "model": "flux"}
    status, _, data = _httpx_get(url, params=params, timeout=90, max_bytes=15_000_000)
    if status != 200 or not _looks_like_image(data):
        raise MediaFetchError(f"image generation failed (HTTP {status})")
    w, h = _save_image_bytes(data, dest)
    license_record = build_license(
        asset_id=asset_id, source_name="Pollinations.ai (AI image generation)", source_url=f"{url}?seed={seed}",
        creator="AI image generator (Pollinations, free tier)", license_name="AI-generated original",
        commercial_use=True, attribution_required=False, modification_allowed=True,
        restrictions="AI generated for this project; no third-party copyrighted material requested",
        project_id=project_id,
    )
    ensure_licensed(license_record)
    return make_asset_record(
        asset_id=asset_id, project_id=project_id, kind="image", local_path=str(dest), url=license_record["source_url"],
        license_record=license_record, width=w, height=h,
        meta={"prompt": prompt, "origin": "pollinations-ai-image", "seed": seed},
    )


PALETTES = [
    ("#0b1e3a", "#155e75", "#22d3ee", "#fde68a"),
    ("#2e1065", "#6d28d9", "#f472b6", "#fde047"),
    ("#052e16", "#15803d", "#84cc16", "#fef9c3"),
    ("#431407", "#c2410c", "#fb923c", "#ffedd5"),
    ("#1e1b4b", "#3730a3", "#818cf8", "#e0e7ff"),
    ("#3b0764", "#a21caf", "#f0abfc", "#fae8ff"),
    ("#082f49", "#0369a1", "#38bdf8", "#e0f2fe"),
    ("#422006", "#a16207", "#facc15", "#fefce8"),
]


def _hex(c: str) -> tuple[int, int, int]:
    c = c.lstrip("#")
    return int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16)


def make_original_art(dest: Path, width: int, height: int, *, title: str, subtitle: str, seed: int,
                      language: str = "bn", project_id: str | None = None, asset_id: str | None = None,
                      motif: str = "waves") -> dict[str, Any]:
    """Generate an original 2D illustrated scene card (bundled generator, no network)."""
    from PIL import Image, ImageDraw, ImageFilter

    dest = Path(dest)
    dest.parent.mkdir(parents=True, exist_ok=True)
    rnd = random.Random(seed)
    palette = PALETTES[seed % len(PALETTES)]
    top, mid, accent, light = (_hex(c) for c in palette)

    base = Image.new("RGB", (width, height), top)
    px = base.load()
    for y in range(height):
        t = y / max(1, height - 1)
        if t < 0.55:
            k = t / 0.55
            col = tuple(int(top[i] * (1 - k) + mid[i] * k) for i in range(3))
        else:
            k = (t - 0.55) / 0.45
            col = tuple(int(mid[i] * (1 - k * 0.7) + top[i] * (k * 0.7)) for i in range(3))
        for x in range(width):
            px[x, y] = col
    draw = ImageDraw.Draw(base, "RGBA")

    # soft light orb / sun
    orb_r = int(min(width, height) * rnd.uniform(0.10, 0.18))
    ox, oy = int(width * rnd.uniform(0.62, 0.86)), int(height * rnd.uniform(0.16, 0.30))
    for r in range(orb_r, 0, -3):
        a = int(120 * (1 - r / orb_r) ** 2) + 12
        draw.ellipse([ox - r, oy - r, ox + r, oy + r], fill=light + (a,))

    # layered hills / waves at the bottom
    layers = 4
    for li in range(layers):
        base_y = height * (0.60 + li * 0.085) + rnd.uniform(-20, 20)
        amp = height * rnd.uniform(0.035, 0.07)
        freq = rnd.uniform(1.2, 2.6)
        phase = rnd.uniform(0, math.tau)
        pts = [(0, height)]
        for x in range(0, width + 12, 12):
            y = base_y + math.sin((x / width) * math.tau * freq + phase) * amp + math.sin(x / width * 9 + li) * amp * 0.25
            pts.append((x, y))
        pts.append((width, height))
        shade = tuple(int(mid[i] * (0.35 + li * 0.14) + top[i] * (0.65 - li * 0.14)) for i in range(3))
        draw.polygon(pts, fill=shade + (235,))

    # floating particles
    for _ in range(26):
        x = rnd.randint(0, width)
        y = rnd.randint(0, int(height * 0.62))
        r = rnd.randint(2, max(3, width // 160))
        draw.ellipse([x - r, y - r, x + r, y + r], fill=light + (rnd.randint(40, 130),))

    # motif-specific geometric accents
    if motif in ("waves", "ocean", "water"):
        for k in range(5):
            yy = height * (0.78 + k * 0.045)
            draw.arc([-width * 0.2 + k * 40, yy - 40, width * 0.7 + k * 40, yy + 60], 200, 340,
                     fill=accent + (120,), width=max(3, width // 300))
    elif motif in ("space", "sky"):
        for _ in range(60):
            x, y = rnd.randint(0, width), rnd.randint(0, int(height * 0.6))
            draw.ellipse([x, y, x + 3, y + 3], fill=(255, 255, 255, rnd.randint(90, 220)))
    elif motif in ("city", "tech"):
        for _ in range(12):
            bw = rnd.randint(int(width * 0.03), int(width * 0.07))
            bh = rnd.randint(int(height * 0.12), int(height * 0.38))
            bx = rnd.randint(0, max(1, width - bw))
            draw.rectangle([bx, height * 0.78 - bh, bx + bw, height * 0.78], fill=top + (200,))
            for wy in range(int(height * 0.78 - bh + 14), int(height * 0.78 - 10), 22):
                for wx in range(bx + 8, bx + bw - 8, 16):
                    if rnd.random() < 0.55:
                        draw.rectangle([wx, wy, wx + 6, wy + 9], fill=light + (200,))
    else:
        for _ in range(7):
            cx, cy = rnd.randint(0, width), rnd.randint(int(height * 0.15), int(height * 0.6))
            rr = rnd.randint(int(width * 0.03), int(width * 0.09))
            draw.ellipse([cx - rr, cy - rr * 0.7, cx + rr, cy + rr * 0.7], outline=accent + (70,), width=3)

    # vignette (cheap: dark border rectangles with alpha)
    vign = Image.new("L", (width, height), 0)
    vd = ImageDraw.Draw(vign)
    for i in range(24):
        a = int(90 * (1 - i / 24) ** 2)
        vd.rectangle([i * width // 220, i * height // 160, width - i * width // 220, height - i * height // 160], outline=a, width=6)
    vign = vign.filter(ImageFilter.GaussianBlur(14))
    dark = Image.new("RGB", (width, height), (0, 0, 0))
    base = Image.composite(dark, base, vign.point(lambda v: v // 3))

    # title text (shaped Bangla/English)
    title_size = max(28, int(width * 0.058))
    title_img = render_text(title, title_size, bold=True, color=(255, 255, 255, 240), max_width=int(width * 0.82), align="left", shadow=True)
    base_rgba = base.convert("RGBA")
    base_rgba.alpha_composite(title_img, (int(width * 0.07), int(height * 0.07)))
    if subtitle:
        sub_img = render_text(subtitle, max(18, int(width * 0.026)), bold=False, color=light + (235,),
                              max_width=int(width * 0.78), align="left", shadow=True)
        base_rgba.alpha_composite(sub_img, (int(width * 0.07), int(height * 0.07) + title_img.height - 6))
    base_rgba.convert("RGB").save(dest, "JPEG", quality=92)

    asset_id = asset_id or ("asset_" + uuid.uuid4().hex[:10])
    license_record = build_license(
        asset_id=asset_id, source_name="AI Video Production Studio (bundled 2D art generator)",
        source_url=f"bundled://original-art-generator/{asset_id}", creator="AI Video Production Studio (original generated artwork)",
        license_name="Original generated artwork", commercial_use=True, attribution_required=False,
        modification_allowed=True, restrictions="Original procedural illustration generated for this project",
        project_id=project_id,
    )
    ensure_licensed(license_record)
    return make_asset_record(
        asset_id=asset_id, project_id=project_id, kind="image", local_path=str(dest), url=license_record["source_url"],
        license_record=license_record, width=width, height=height,
        meta={"origin": "bundled-2d-art", "seed": seed, "title": title, "motif": motif},
    )


def credits_lines(assets: list[dict[str, Any]]) -> list[str]:
    """Attribution lines for every asset that requires credit."""
    lines: list[str] = []
    seen: set[str] = set()
    for a in assets:
        lic = a.get("license") or {}
        if not lic.get("attribution_required"):
            continue
        key = f"{lic.get('source_url')}|{lic.get('creator')}"
        if key in seen:
            continue
        seen.add(key)
        lines.append(f"{a.get('meta', {}).get('title') or lic.get('source_name')} — {lic.get('creator')} · {lic.get('license_name')} · {lic.get('source_name')}")
    return lines
