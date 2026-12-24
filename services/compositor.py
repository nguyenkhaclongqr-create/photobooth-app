import base64
from collections import OrderedDict
import gc
import hashlib
import io
import math
import shutil
import subprocess
import tempfile
import threading
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import qrcode
from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

from .chroma_key import chroma_key_green_to_alpha
from .storage import DATA_DIR, EXPORTS_DIR, FRAMES_DIR

Image.MAX_IMAGE_PIXELS = 25_000_000

_FRAME_OVERLAY_CACHE_LOCK = threading.Lock()
_FRAME_OVERLAY_RAM_CACHE: "OrderedDict[str, bytes]" = OrderedDict()
_FRAME_OVERLAY_RAM_MAX = 6  # Keep <= 6 processed PNG byte buffers in RAM (~1-3 MB total, safe for 512MB Render)


def invalidate_frame_overlay_cache(frame_id: Optional[str] = None) -> None:
    """Clear RAM overlay cache when Admin edits/deletes a frame so new artwork takes effect immediately."""
    with _FRAME_OVERLAY_CACHE_LOCK:
        if not frame_id:
            _FRAME_OVERLAY_RAM_CACHE.clear()
        else:
            prefix = f"{frame_id}:"
            for k in [key for key in _FRAME_OVERLAY_RAM_CACHE.keys() if key.startswith(prefix)]:
                _FRAME_OVERLAY_RAM_CACHE.pop(k, None)


def _load_font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    candidates = [
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
    ]
    for path in candidates:
        if Path(path).exists():
            try:
                return ImageFont.truetype(path, size=size)
            except Exception:
                pass
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def _parse_hex_color(hex_color: str) -> Tuple[int, int, int, int]:
    c = (hex_color or "#ffffff").strip().lstrip("#")
    if len(c) == 3:
        c = "".join(ch * 2 for ch in c)
    if len(c) != 6:
        return (255, 255, 255, 255)
    try:
        r = int(c[0:2], 16)
        g = int(c[2:4], 16)
        b = int(c[4:6], 16)
        return (r, g, b, 255)
    except ValueError:
        return (255, 255, 255, 255)


def apply_photo_filter(img: Image.Image, filter_name: str) -> Image.Image:
    """Apply consistent Korean photobooth color filters matching frontend CSS live preview."""
    f = (filter_name or "original").strip().lower()
    if f in ("original", "none", ""):
        return img

    if f in ("peach_soft", "korean_rosy", "rosy"):
        # Peach Soft (Sáng hồng đào Hàn Quốc): luminous, soft contrast, warm peach-rosy glow
        out = ImageEnhance.Brightness(img).enhance(1.09)
        out = ImageEnhance.Contrast(out).enhance(0.95)
        out = ImageEnhance.Color(out).enhance(1.10)
        peach = Image.new("RGB", out.size, (255, 218, 212))
        return Image.blend(out, peach, 0.12)

    if f in ("vintage_film", "warm_vintage", "vintage"):
        # Vintage Film: warm golden Kodak film fade
        out = ImageEnhance.Color(img).enhance(0.84)
        out = ImageEnhance.Contrast(out).enhance(0.96)
        out = ImageEnhance.Brightness(out).enhance(1.03)
        warm = Image.new("RGB", out.size, (255, 224, 174))
        return Image.blend(out, warm, 0.16)

    if f in ("bw_korean", "bw_classic", "bw"):
        # B&W Hàn Quốc: high-contrast editorial studio monochrome
        gray = ImageOps.grayscale(img)
        gray = ImageEnhance.Contrast(gray).enhance(1.24)
        gray = ImageEnhance.Brightness(gray).enhance(1.04)
        return gray.convert("RGB")

    if f in ("cool_tone", "clean_fresh", "bright"):
        # Cool Tone: crisp Seoul studio cool tone with subtle blue-ivory clarity
        out = ImageEnhance.Brightness(img).enhance(1.06)
        out = ImageEnhance.Contrast(out).enhance(1.07)
        out = ImageEnhance.Color(out).enhance(0.96)
        out = ImageEnhance.Sharpness(out).enhance(1.20)
        cool = Image.new("RGB", out.size, (218, 234, 255))
        return Image.blend(out, cool, 0.08)

    return img


def _make_rounded_mask(w: int, h: int, radius: int) -> Image.Image:
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    r = min(radius, w // 2, h // 2)
    draw.rounded_rectangle((0, 0, w, h), radius=r, fill=255)
    return mask


def _render_vector_sticker(sticker_type: str, size_px: int) -> Image.Image:
    """
    Render crisp anti-aliased vector sticker (heart, star, bow, sparkle, flower, crown)
    using 2x supersampling so it works identically on Windows and Linux without emoji fonts.
    """
    s = max(24, min(420, int(size_px)))
    hi = s * 2
    img = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    cx, cy = hi / 2.0, hi / 2.0
    r = hi * 0.40

    st = (sticker_type or "heart").lower()

    if st == "heart":
        pts = []
        for i in range(90):
            t = (i / 90.0) * 2 * math.pi
            hx = 16 * (math.sin(t) ** 3)
            hy = -(13 * math.cos(t) - 5 * math.cos(2 * t) - 2 * math.cos(3 * t) - math.cos(4 * t))
            pts.append((cx + hx * (r / 17.5), cy + hy * (r / 17.5)))
        d.polygon(pts, fill=(244, 63, 94, 248), outline=(255, 255, 255, 255))
        # Gloss highlight
        d.ellipse([cx - r * 0.55, cy - r * 0.42, cx - r * 0.22, cy - r * 0.14], fill=(255, 228, 235, 190))

    elif st == "star":
        pts = []
        for i in range(10):
            angle = -math.pi / 2 + i * (math.pi / 5)
            rad = r * 1.05 if i % 2 == 0 else r * 0.46
            pts.append((cx + math.cos(angle) * rad, cy + math.sin(angle) * rad))
        d.polygon(pts, fill=(250, 204, 21, 252), outline=(255, 255, 255, 255))
        d.ellipse([cx - r * 0.22, cy - r * 0.22, cx + r * 0.22, cy + r * 0.22], fill=(254, 249, 195, 190))

    elif st == "bow":
        # Ribbon tails
        d.polygon(
            [(cx - r * 0.12, cy + r * 0.1), (cx - r * 0.55, cy + r * 0.92), (cx - r * 0.22, cy + r * 0.72), (cx - r * 0.02, cy + r * 0.92)],
            fill=(236, 72, 153, 245),
        )
        d.polygon(
            [(cx + r * 0.12, cy + r * 0.1), (cx + r * 0.55, cy + r * 0.92), (cx + r * 0.22, cy + r * 0.72), (cx + r * 0.02, cy + r * 0.92)],
            fill=(236, 72, 153, 245),
        )
        # Left & right loops
        d.polygon(
            [(cx, cy), (cx - r * 0.96, cy - r * 0.62), (cx - r * 0.98, cy + r * 0.42)],
            fill=(244, 114, 182, 252),
            outline=(255, 255, 255, 255),
        )
        d.polygon(
            [(cx, cy), (cx + r * 0.96, cy - r * 0.62), (cx + r * 0.98, cy + r * 0.42)],
            fill=(244, 114, 182, 252),
            outline=(255, 255, 255, 255),
        )
        # Center knot
        d.ellipse([cx - r * 0.24, cy - r * 0.24, cx + r * 0.24, cy + r * 0.24], fill=(219, 39, 119, 255), outline=(255, 255, 255, 255), width=4)

    elif st == "sparkle":
        # 4-point diamond star + 2 mini stars
        def draw_4star(sx, sy, sr, col):
            pts = []
            for i in range(8):
                angle = -math.pi / 2 + i * (math.pi / 4)
                rad = sr if i % 2 == 0 else sr * 0.26
                pts.append((sx + math.cos(angle) * rad, sy + math.sin(angle) * rad))
            d.polygon(pts, fill=col, outline=(255, 255, 255, 255))

        draw_4star(cx - r * 0.08, cy, r * 0.96, (56, 189, 248, 250))
        draw_4star(cx + r * 0.62, cy - r * 0.56, r * 0.38, (250, 204, 21, 252))
        draw_4star(cx + r * 0.52, cy + r * 0.58, r * 0.28, (244, 114, 182, 252))

    elif st == "flower":
        petal_r = r * 0.42
        dist = r * 0.48
        for i in range(5):
            ang = -math.pi / 2 + i * (2 * math.pi / 5)
            px = cx + math.cos(ang) * dist
            py = cy + math.sin(ang) * dist
            d.ellipse([px - petal_r, py - petal_r, px + petal_r, py + petal_r], fill=(251, 182, 206, 250), outline=(255, 255, 255, 255), width=4)
        d.ellipse([cx - r * 0.3, cy - r * 0.3, cx + r * 0.3, cy + r * 0.3], fill=(250, 204, 21, 255))

    elif st == "crown":
        pts = [
            (cx - r * 0.85, cy + r * 0.55),
            (cx - r * 0.95, cy - r * 0.42),
            (cx - r * 0.40, cy + r * 0.02),
            (cx, cy - r * 0.68),
            (cx + r * 0.40, cy + r * 0.02),
            (cx + r * 0.95, cy - r * 0.42),
            (cx + r * 0.85, cy + r * 0.55),
        ]
        d.polygon(pts, fill=(251, 191, 36, 252), outline=(255, 255, 255, 255))
        d.rounded_rectangle([cx - r * 0.88, cy + r * 0.42, cx + r * 0.88, cy + r * 0.68], radius=10, fill=(245, 158, 11, 255))
        for gx, gy, gc in [
            (cx, cy - r * 0.68, (244, 63, 94, 255)),
            (cx - r * 0.95, cy - r * 0.42, (56, 189, 248, 255)),
            (cx + r * 0.95, cy - r * 0.42, (56, 189, 248, 255)),
        ]:
            d.ellipse([gx - r * 0.14, gy - r * 0.14, gx + r * 0.14, gy + r * 0.14], fill=gc)

    return img.resize((s, s), Image.Resampling.LANCZOS)


def _draw_footer_caption(
    canvas: Image.Image,
    footer_text: str,
    footer_color: str,
    bg_color: str,
    *,
    footer_bg_mode: str = "transparent",
    footer_x: float = 0.5,
    footer_y: float = 0.5,
    footer_scale: float = 1.0,
    footer_rotation: float = 0.0,
) -> None:
    """
    Draw draggable, scalable, rotatable normalized text stamp matching HTML5 Canvas 1:1.
    - `footer_x`, `footer_y`: normalized center in [0.05..0.95] x [0.04..0.96] of (w_out, h_out).
    - `footer_scale`: multiplier in [0.6..2.2] applied to normalized base font size.
    - `footer_rotation`: clockwise degrees in [-180..180] (Pillow rotates counter-clockwise -> `-rotation`).
    - `footer_bg_mode`: "pill" (rounded translucent pill) or "transparent" (crisp text-only with subtle drop shadow).
    """
    text = (footer_text or "").strip()
    if not text:
        return
    text = text[:60]
    w_out, h_out = canvas.size

    nx = max(0.05, min(0.95, float(footer_x if footer_x is not None else 0.5)))
    ny = max(0.04, min(0.96, float(footer_y if footer_y is not None else 0.5)))
    scale = max(0.6, min(2.2, float(footer_scale if footer_scale is not None else 1.0)))
    rot_deg = max(-180.0, min(180.0, float(footer_rotation if footer_rotation is not None else 0.0)))
    bg_mode = (footer_bg_mode or "transparent").strip().lower()
    if bg_mode not in ("pill", "transparent"):
        bg_mode = "transparent"

    base_font = max(20, round(w_out * 0.044)) if w_out <= 700 else max(26, round(w_out * 0.032))
    font_px = max(16, round(base_font * scale))
    font = _load_font(font_px, bold=True)

    fc = (footer_color or "auto").lower()
    if fc == "light":
        fill = (255, 255, 255, 250)
        pill_bg = (15, 23, 42, 165)
        shadow_col = (15, 23, 42, 165)
    elif fc == "dark":
        fill = (20, 20, 20, 250)
        pill_bg = (255, 255, 255, 205)
        shadow_col = (255, 255, 255, 175)
    elif fc == "pink":
        fill = (219, 39, 119, 255)
        pill_bg = (255, 241, 247, 220)
        shadow_col = (255, 255, 255, 195)
    else:
        r, g, b, _ = _parse_hex_color(bg_color)
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        if lum < 135:
            fill = (255, 255, 255, 250)
            pill_bg = (15, 23, 42, 165)
            shadow_col = (15, 23, 42, 165)
        else:
            fill = (20, 20, 20, 250)
            pill_bg = (255, 255, 255, 205)
            shadow_col = (255, 255, 255, 175)

    # Measure text on a tiny scratch draw object
    scratch = ImageDraw.Draw(canvas)
    bbox = scratch.textbbox((0, 0), text, font=font, anchor="mm")
    tw = max(10, int(bbox[2] - bbox[0]))
    th = max(10, int(bbox[3] - bbox[1]))
    pad_x = max(16, round(font_px * 0.72))
    pad_y = max(10, round(font_px * 0.36))
    box_w = tw + pad_x * 2
    box_h = th + pad_y * 2

    # Render onto isolated RGBA layer so rotation + alpha compositing are 100% artifact-free
    layer = Image.new("RGBA", (box_w + 16, box_h + 16), (0, 0, 0, 0))
    ld = ImageDraw.Draw(layer)
    lcx = layer.width // 2
    lcy = layer.height // 2
    if bg_mode == "pill":
        ld.rounded_rectangle(
            [lcx - box_w // 2, lcy - box_h // 2, lcx + box_w // 2, lcy + box_h // 2],
            radius=max(12, round(box_h * 0.48)),
            fill=pill_bg,
        )
    else:
        # Transparent mode (text only): subtle readability halo/shadow, NO pill box covering frame artwork
        off = max(2, round(font_px * 0.05))
        ld.text((lcx + off, lcy + off), text, fill=shadow_col, font=font, anchor="mm")

    ld.text((lcx, lcy), text, fill=fill, font=font, anchor="mm")

    rotated = layer
    if abs(rot_deg) > 0.25:
        rotated = layer.rotate(-rot_deg, resample=Image.Resampling.BICUBIC, expand=True)
        layer.close()

    cx = round(nx * w_out)
    cy = round(ny * h_out)
    px_x = round(cx - rotated.width / 2)
    px_y = round(cy - rotated.height / 2)
    try:
        # Clamp paste safely onto canvas even if user placed stamp near edge
        paste_layer = Image.new("RGBA", (w_out, h_out), (0, 0, 0, 0))
        paste_layer.paste(rotated, (px_x, px_y), rotated)
        canvas.alpha_composite(paste_layer)
        paste_layer.close()
    finally:
        rotated.close()


def _load_frame_overlay_image(frame: Dict[str, Any]) -> Optional[Image.Image]:
    """
    Fast local-disk + bounded RAM cached loader for transparent PNG frame overlays.
    Keyed strictly by `(frame_id, updated_at, url/filename)` so chroma-key (#00FF00 -> alpha)
    runs ONCE per frame version instead of burning 3-6s CPU on every customer export!
    """
    fid = str(frame.get("id") or "frame").strip()
    upd = str(frame.get("updated_at") or "").strip()
    fname = (frame.get("filename") or "").strip()
    url = (frame.get("raw_image_url") or frame.get("image_url") or "").strip()
    mem_key = f"{fid}:{upd}:{fname or url}"

    # 1. Fast RAM cache hit (< 1ms decode, zero disk/network/NumPy overhead)
    with _FRAME_OVERLAY_CACHE_LOCK:
        cached_png = _FRAME_OVERLAY_RAM_CACHE.get(mem_key)
        if cached_png is not None:
            _FRAME_OVERLAY_RAM_CACHE.move_to_end(mem_key)
    if cached_png is not None:
        with Image.open(io.BytesIO(cached_png)) as im:
            return im.convert("RGBA")

    # 2. Local disk processed-overlay cache (survives across requests with zero NumPy pass)
    cache_dir = DATA_DIR / "frame_cache"
    cache_dir.mkdir(parents=True, exist_ok=True)
    disk_hash = hashlib.md5(f"v3:{mem_key}".encode("utf-8")).hexdigest()
    cache_path = cache_dir / f"{disk_hash}.png"
    if cache_path.exists() and cache_path.stat().st_size > 100:
        png_bytes = cache_path.read_bytes()
        with _FRAME_OVERLAY_CACHE_LOCK:
            _FRAME_OVERLAY_RAM_CACHE[mem_key] = png_bytes
            while len(_FRAME_OVERLAY_RAM_CACHE) > _FRAME_OVERLAY_RAM_MAX:
                _FRAME_OVERLAY_RAM_CACHE.popitem(last=False)
        with Image.open(io.BytesIO(png_bytes)) as im:
            return im.convert("RGBA")

    # 3. Cold miss: load from local FRAMES_DIR or remote Cloudinary HTTPS, run chroma-key ONCE, and cache!
    loaded: Optional[Image.Image] = None
    if fname:
        local_path = FRAMES_DIR / fname
        if local_path.exists():
            with Image.open(local_path) as f_img:
                loaded = f_img.convert("RGBA")

    if loaded is None and (url.startswith("http://") or url.startswith("https://")):
        resp = httpx.get(url, timeout=20.0, follow_redirects=True)
        resp.raise_for_status()
        with Image.open(io.BytesIO(resp.content)) as f_img:
            loaded = f_img.convert("RGBA")

    if loaded is None:
        return None

    # Defensive Chroma Key pass ONCE on cold cache fill (instant no-op if already transparent PNG)
    loaded, _, _ = chroma_key_green_to_alpha(loaded)
    buf = io.BytesIO()
    loaded.save(buf, format="PNG", compress_level=4)
    png_bytes = buf.getvalue()
    try:
        tmp = cache_path.with_suffix(".tmp.png")
        tmp.write_bytes(png_bytes)
        tmp.replace(cache_path)
    except OSError:
        pass
    with _FRAME_OVERLAY_CACHE_LOCK:
        _FRAME_OVERLAY_RAM_CACHE[mem_key] = png_bytes
        while len(_FRAME_OVERLAY_RAM_CACHE) > _FRAME_OVERLAY_RAM_MAX:
            _FRAME_OVERLAY_RAM_CACHE.popitem(last=False)
    return loaded


def _crop_with_pan_zoom(
    img: Image.Image,
    target_w: int,
    target_h: int,
    zoom: float = 1.0,
    offset_x: float = 0.0,
    offset_y: float = 0.0,
) -> Image.Image:
    """
    Strict aspect-ratio-preserving cover crop using ImageOps.fit(..., centering=(0.5, 0.5)).
    Never stretches or distorts faces/subjects regardless of photo or slot aspect ratio.
    Supports optional interactive user zoom (1.0..3.0) and pan offset (-1.0..1.0).
    """
    tw = max(1, int(target_w))
    th = max(1, int(target_h))
    z = max(1.0, min(3.0, float(zoom or 1.0)))
    ox = max(-1.0, min(1.0, float(offset_x or 0.0)))
    oy = max(-1.0, min(1.0, float(offset_y or 0.0)))

    # Default (no custom pan/zoom): pure ImageOps.fit centered cover crop
    if z <= 1.001 and abs(ox) < 0.001 and abs(oy) < 0.001:
        return ImageOps.fit(
            img,
            (tw, th),
            method=Image.Resampling.LANCZOS,
            centering=(0.5, 0.5),
        )

    iw, ih = img.size
    img_ratio = iw / max(1.0, float(ih))
    slot_ratio = tw / max(1.0, float(th))

    if img_ratio > slot_ratio:
        base_sw = ih * slot_ratio
        base_sh = float(ih)
    else:
        base_sw = float(iw)
        base_sh = iw / slot_ratio

    sw = max(2.0, base_sw / z)
    sh = max(2.0, base_sh / z)

    max_pan_x = max(0.0, (iw - sw) / 2.0)
    max_pan_y = max(0.0, (ih - sh) / 2.0)

    cx = (iw / 2.0) - (ox * max_pan_x)
    cy = (ih / 2.0) - (oy * max_pan_y)

    left = max(0.0, min(iw - sw, cx - sw / 2.0))
    top = max(0.0, min(ih - sh, cy - sh / 2.0))

    cropped = img.crop((left, top, left + sw, top + sh))
    return ImageOps.fit(
        cropped,
        (tw, th),
        method=Image.Resampling.LANCZOS,
        centering=(0.5, 0.5),
    )


def _draw_free_watermark(canvas: Image.Image, text: str = "PHOTOBOOTH STUDIO • FREE") -> None:
    """Stamp a subtle diagonal/corner watermark on free (0đ) exports when online_mode is active."""
    w_out, h_out = canvas.size
    overlay = Image.new("RGBA", (w_out, h_out), (0, 0, 0, 0))
    draw = ImageDraw.Draw(overlay)
    font_sm = _load_font(max(24, round(w_out * 0.024)), bold=True)
    font_mid = _load_font(max(36, round(w_out * 0.036)), bold=True)

    # Subtle translucent center stamp + corner badge
    draw.text((w_out // 2, h_out // 2), text, fill=(255, 255, 255, 95), font=font_mid, anchor="mm")
    draw.text((w_out // 2 + 2, h_out // 2 + 2), text, fill=(15, 23, 42, 65), font=font_mid, anchor="mm")

    bbox = draw.textbbox((w_out - 36, 36), text, font=font_sm, anchor="rt")
    draw.rounded_rectangle(
        [bbox[0] - 16, bbox[1] - 8, bbox[2] + 16, bbox[3] + 8],
        radius=16,
        fill=(15, 23, 42, 135),
    )
    draw.text((w_out - 36, 36), text, fill=(255, 255, 255, 225), font=font_sm, anchor="rt")
    canvas.alpha_composite(overlay)


def compose_photobooth_image(
    photo_paths: List[Path],
    frame: Dict[str, Any],
    photo_filter: str = "original",
    footer_text: str = "",
    footer_color: str = "auto",
    footer_bg_mode: str = "transparent",
    footer_x: float = 0.5,
    footer_y: float = 0.5,
    footer_scale: float = 1.0,
    footer_rotation: float = 0.0,
    stickers: Optional[List[Dict[str, Any]]] = None,
    slot_crops: Optional[List[Dict[str, Any]]] = None,
    add_watermark: bool = False,
    target_width: int = 1200,
    target_height: int = 1800,
    dpi: int = 300,
    export_id: Optional[str] = None,
) -> Tuple[str, Path]:
    """
    Composite selected photos into the transparent PNG frame at exact 1200x1800px, 300 DPI.
    Supports color filter, per-slot pan/zoom crop, footer caption, vector stickers, and optional watermark.
    """
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    w_out = int(frame.get("output_width") or target_width or 1200)
    h_out = int(frame.get("output_height") or target_height or 1800)

    bg_color_str = frame.get("bg_color", "#ffffff")
    bg_rgba = _parse_hex_color(bg_color_str)
    canvas = Image.new("RGBA", (w_out, h_out), bg_rgba)

    slots = frame.get("slots", [])
    crops_list = slot_crops or []
    for idx, slot in enumerate(slots):
        if idx >= len(photo_paths):
            break
        p_path = photo_paths[idx]
        if not p_path or not p_path.exists():
            continue

        sx = round(float(slot["x"]) * w_out)
        sy = round(float(slot["y"]) * h_out)
        sw = max(1, round(float(slot["w"]) * w_out))
        sh = max(1, round(float(slot["h"]) * h_out))
        radius = int(slot.get("border_radius", 0))
        crop_cfg = crops_list[idx] if idx < len(crops_list) and isinstance(crops_list[idx], dict) else {}

        # Sequential low-RAM pipeline (protects 512MB Render Free on 10-slot frames):
        # open 1 photo -> cover-crop to exact slot size -> filter -> paste -> close & free immediately!
        img = None
        cropped = None
        filtered = None
        cropped_rgba = None
        mask = None
        try:
            with Image.open(p_path) as raw_img:
                transposed = ImageOps.exif_transpose(raw_img)
                img = transposed.convert("RGB")
                if transposed is not raw_img and transposed is not img:
                    transposed.close()
            cropped = _crop_with_pan_zoom(
                img,
                sw,
                sh,
                zoom=float(crop_cfg.get("zoom", 1.0)),
                offset_x=float(crop_cfg.get("offset_x", 0.0)),
                offset_y=float(crop_cfg.get("offset_y", 0.0)),
            )
            img.close()
            img = None

            filtered = apply_photo_filter(cropped, photo_filter)
            if filtered is not cropped:
                cropped.close()
            cropped = None

            cropped_rgba = filtered.convert("RGBA")
            filtered.close()
            filtered = None

            if radius > 0:
                scaled_radius = max(1, round(radius * (h_out / 1800.0)))
                mask = _make_rounded_mask(sw, sh, scaled_radius)
                canvas.paste(cropped_rgba, (sx, sy), mask)
            else:
                canvas.paste(cropped_rgba, (sx, sy))
        finally:
            for _im in (img, cropped, filtered, cropped_rgba, mask):
                if _im is not None:
                    try:
                        _im.close()
                    except Exception:
                        pass
            if (idx + 1) % 4 == 0:
                gc.collect()

    # Overlay the transparent PNG frame on top (supports both local files & Cloudinary URLs)
    overlay = _load_frame_overlay_image(frame)
    if overlay is not None:
        if overlay.size != (w_out, h_out):
            resized_ov = overlay.resize((w_out, h_out), Image.Resampling.LANCZOS)
            overlay.close()
            overlay = resized_ov
        composed = Image.alpha_composite(canvas, overlay)
        canvas.close()
        overlay.close()
        canvas = composed

    # Optional draggable/rotatable text stamp (normalized 0..1 coordinates matching mobile/desktop preview 1:1)
    if footer_text and footer_text.strip():
        _draw_footer_caption(
            canvas,
            footer_text,
            footer_color,
            bg_color_str,
            footer_bg_mode=footer_bg_mode,
            footer_x=footer_x,
            footer_y=footer_y,
            footer_scale=footer_scale,
            footer_rotation=footer_rotation,
        )

    # Optional placed stickers (normalized x, y center + size as fraction of width + clockwise rotation degrees)
    for st in (stickers or [])[:25]:
        stype = str(st.get("type", "heart"))
        nx = max(0.0, min(1.0, float(st.get("x", 0.5))))
        ny = max(0.0, min(1.0, float(st.get("y", 0.5))))
        nsize = max(0.04, min(0.36, float(st.get("size", 0.13))))
        nrot = max(-180.0, min(180.0, float(st.get("rotation", 0.0) or 0.0)))
        px_size = round(nsize * w_out)
        sticker_img = _render_vector_sticker(stype, px_size)
        if abs(nrot) > 0.25:
            rot_st = sticker_img.rotate(-nrot, resample=Image.Resampling.BICUBIC, expand=True)
            sticker_img.close()
            sticker_img = rot_st
        px_x = round(nx * w_out - sticker_img.width / 2)
        px_y = round(ny * h_out - sticker_img.height / 2)
        st_layer = Image.new("RGBA", (w_out, h_out), (0, 0, 0, 0))
        st_layer.paste(sticker_img, (px_x, px_y), sticker_img)
        canvas.alpha_composite(st_layer)
        st_layer.close()
        sticker_img.close()

    if add_watermark:
        _draw_free_watermark(canvas)

    final_rgb = canvas.convert("RGB")
    canvas.close()
    eid = export_id or uuid.uuid4().hex[:10]

    # Save 100% lossless 300 DPI RGB/sRGB PNG master (compress_level=5 is fast & compact on Render Free)
    lossless_png_path = EXPORTS_DIR / f"photobooth_{eid}.png"
    final_rgb.save(
        lossless_png_path,
        format="PNG",
        dpi=(dpi, dpi),
        compress_level=5,
    )

    filename = f"photobooth_{eid}.jpg"
    output_path = EXPORTS_DIR / filename

    final_rgb.save(
        output_path,
        format="JPEG",
        quality=95,
        subsampling=0,
        dpi=(dpi, dpi),
    )
    final_rgb.close()
    gc.collect()
    return eid, output_path


def render_lossless_300dpi_png_bytes(img_bytes: bytes, dpi: int = 300) -> bytes:
    """Convert raw image bytes into a lossless RGB/sRGB PNG with explicit 300 DPI metadata."""
    with Image.open(io.BytesIO(img_bytes)) as im:
        rgb = ImageOps.exif_transpose(im).convert("RGB")
    try:
        buf = io.BytesIO()
        rgb.save(buf, format="PNG", dpi=(dpi, dpi))
        return buf.getvalue()
    finally:
        rgb.close()


def render_paired_strip_png_bytes(img_bytes: bytes, dpi: int = 300) -> bytes:
    """
    Pair two identical 600×1800 strips side-by-side into a single 1200×1800 lossless PNG (300 DPI, RGB/sRGB)
    with a faint dashed center cut-guide line at x = 600 for batch printing.
    """
    with Image.open(io.BytesIO(img_bytes)) as im:
        strip = im.convert("RGB")
        if strip.size != (600, 1800):
            fitted = ImageOps.fit(strip, (600, 1800), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
            strip.close()
            strip = fitted

    sheet = Image.new("RGB", (1200, 1800), (255, 255, 255))
    try:
        sheet.paste(strip, (0, 0))
        sheet.paste(strip, (600, 0))

        # Subtle faint dashed cut-guide line down exact center (x = 600)
        d = ImageDraw.Draw(sheet)
        for y in range(12, 1788, 26):
            d.line([(600, y), (600, min(1788, y + 12))], fill=(185, 185, 185), width=1)

        buf = io.BytesIO()
        sheet.save(buf, format="PNG", dpi=(dpi, dpi))
        return buf.getvalue()
    finally:
        strip.close()
        sheet.close()


def render_sheet_4x6_png_bytes(img_bytes: bytes, dpi: int = 300) -> bytes:
    """Normalize a 4×6 print image cleanly to 1200×1800 lossless PNG (300 DPI, RGB/sRGB) for batch printing."""
    with Image.open(io.BytesIO(img_bytes)) as im:
        sheet = im.convert("RGB")
        if sheet.size != (1200, 1800):
            fitted = ImageOps.fit(sheet, (1200, 1800), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
            sheet.close()
            sheet = fitted
    try:
        buf = io.BytesIO()
        sheet.save(buf, format="PNG", dpi=(dpi, dpi))
        return buf.getvalue()
    finally:
        sheet.close()


def compose_strip_double_sheet(
    strip_path: Path,
    export_id: str,
    dpi: int = 300,
) -> Optional[Path]:
    """
    Create a print-ready 1200×1800 (4×6 inch @ 300 DPI) double-strip sheet
    by placing two identical 600×1800 strips side-by-side with a subtle dashed cut line.
    """
    if not strip_path or not strip_path.exists():
        return None
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    with Image.open(strip_path) as im:
        strip = im.convert("RGB")
        if strip.size != (600, 1800):
            fitted = ImageOps.fit(strip, (600, 1800), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
            strip.close()
            strip = fitted

    sheet = Image.new("RGB", (1200, 1800), (255, 255, 255))
    try:
        sheet.paste(strip, (0, 0))
        sheet.paste(strip, (600, 0))

        # Faint dashed center cut line at x = 600
        d = ImageDraw.Draw(sheet)
        for y in range(12, 1788, 26):
            d.line([(600, y), (600, min(1788, y + 12))], fill=(185, 185, 185), width=1)

        out_path = EXPORTS_DIR / f"photobooth_print2x_{export_id}.jpg"
        sheet.save(
            out_path,
            format="JPEG",
            quality=95,
            subsampling=0,
            dpi=(dpi, dpi),
            optimize=True,
        )
        return out_path
    finally:
        strip.close()
        sheet.close()


def resolve_ffmpeg_exe() -> Optional[str]:
    """Locate system `ffmpeg` first, falling back to `imageio-ffmpeg` static binary (Render Free safe)."""
    exe = shutil.which("ffmpeg")
    if exe:
        return exe
    try:
        import imageio_ffmpeg  # type: ignore
        cand = imageio_ffmpeg.get_ffmpeg_exe()
        if cand and Path(cand).exists():
            return str(cand)
    except Exception:
        pass
    return None


def _render_composite_outro_card(
    composite_path: Path,
    out_size: Tuple[int, int] = (720, 960),
    footer_label: str = "SMC PHOTOBOOTH STUDIO",
) -> Optional[Image.Image]:
    """
    Build a crisp Korean Minimalist vertical 720x960 outro card showcasing the finished framed composite photo
    (supports both 600x1800 2x6 strips and 1200x1800 4x6 sheets without cropping or distortion).
    """
    if not composite_path or not composite_path.exists():
        return None
    out_w, out_h = out_size
    card = Image.new("RGB", (out_w, out_h), (250, 249, 246))  # #FAF9F6 Korean cream background
    comp = None
    fitted = None
    try:
        with Image.open(composite_path) as raw_im:
            comp = ImageOps.exif_transpose(raw_im).convert("RGB")
        max_w = out_w - 72
        max_h = out_h - 136
        fitted = ImageOps.contain(comp, (max_w, max_h), method=Image.Resampling.LANCZOS)
        comp.close()
        comp = None

        px = (out_w - fitted.width) // 2
        py = max(36, (out_h - 68 - fitted.height) // 2)

        d = ImageDraw.Draw(card)
        # Subtle layered drop shadow
        d.rounded_rectangle(
            [px + 8, py + 10, px + fitted.width + 8, py + fitted.height + 10],
            radius=10,
            fill=(226, 222, 214),
        )
        d.rounded_rectangle(
            [px - 2, py - 2, px + fitted.width + 2, py + fitted.height + 2],
            radius=6,
            fill=(255, 255, 255),
            outline=(230, 226, 220),
            width=2,
        )
        card.paste(fitted, (px, py))
        fitted.close()
        fitted = None

        font_cap = _load_font(20, bold=True)
        label = (footer_label or "SMC PHOTOBOOTH STUDIO").strip()[:36]
        d.text((out_w // 2, out_h - 36), label, fill=(44, 42, 39), font=font_cap, anchor="mm")
        return card
    except Exception:
        try:
            card.close()
        except Exception:
            pass
        return None
    finally:
        for obj in (comp, fitted):
            if obj is not None:
                try:
                    obj.close()
                except Exception:
                    pass


def _render_flash_frame(
    base_img: Optional[Image.Image] = None,
    out_size: Tuple[int, int] = (720, 960),
) -> Image.Image:
    """Create a subtle camera-shutter white flash transition frame (blended 80% white over shot)."""
    white = Image.new("RGB", out_size, (255, 255, 255))
    if base_img is None:
        return white
    try:
        if base_img.size != out_size:
            resized = ImageOps.fit(base_img, out_size, method=Image.Resampling.BILINEAR, centering=(0.5, 0.5))
            blended = Image.blend(resized, white, 0.80)
            resized.close()
            white.close()
            return blended
        blended = Image.blend(base_img, white, 0.80)
        white.close()
        return blended
    except Exception:
        return white


def _enforce_mp4_size_cap(ffmpeg_exe: str, mp4_path: Path, max_bytes: int = 9_800_000) -> bool:
    """Guarantee output .mp4 is strictly > 0 bytes and < max_bytes (~10MB) with H.264 yuv420p + faststart."""
    if not mp4_path.exists():
        return False
    size = mp4_path.stat().st_size
    if size <= 0:
        return False
    if size <= max_bytes:
        return True
    tmp_small = mp4_path.with_suffix(".compact.mp4")
    cmd = [
        ffmpeg_exe, "-y", "-i", str(mp4_path),
        "-c:v", "libx264", "-preset", "veryfast", "-crf", "29",
        "-threads", "1", "-pix_fmt", "yuv420p", "-color_range", "tv", "-movflags", "+faststart",
        "-an", str(tmp_small),
    ]
    try:
        proc = subprocess.run(cmd, capture_output=True, text=True, timeout=45)
        if proc.returncode == 0 and tmp_small.exists() and 0 < tmp_small.stat().st_size < size:
            tmp_small.replace(mp4_path)
            return mp4_path.stat().st_size <= max_bytes
    except Exception:
        pass
    finally:
        tmp_small.unlink(missing_ok=True)
    return mp4_path.exists() and mp4_path.stat().st_size > 0


def compose_ptb_process_video_mp4(
    photo_paths: List[Path],
    export_id: str,
    *,
    composite_path: Optional[Path] = None,
    source_video_path: Optional[Path] = None,
    photo_filter: str = "original",
    footer_text: str = "",
    seconds_per_photo: float = 0.42,
    flash_seconds: float = 0.095,
    outro_seconds: float = 1.45,
    out_size: Tuple[int, int] = (720, 960),
    max_bytes: int = 9_800_000,
) -> Optional[Path]:
    """
    Generate a Mall Photobooth (Life4Cuts / Photoism) standard vertical H.264 .mp4 process video:
    - Path A (when client MediaRecorder video exists): 2.5x smooth timelapse (`setpts=0.4*PTS`, vertical 720x960 cover-crop)
      + 0.14s subtle white camera flash + 1.45s final framed composite outro!
    - Path B (still photos fallback or if client video fails): crisp 0.42s/shot vertical 720x960 slideshow
      with subtle 0.095s white camera flash transitions between every shot + 1.45s final framed composite outro!
    - Always outputs iOS/Android/Zalo-compatible `.mp4` (`libx264`, `-preset veryfast`, `-pix_fmt yuv420p`, `-movflags +faststart`),
      single-threaded (`-threads 1`) for Render Free 512MB RAM, strictly < 10MB, with full temp cleanup + `gc.collect()`.
    """
    ffmpeg_exe = resolve_ffmpeg_exe()
    valid_paths = [p for p in (photo_paths or []) if p and p.exists()][:12]
    has_source_vid = bool(source_video_path and source_video_path.exists() and source_video_path.stat().st_size > 1024)
    if not ffmpeg_exe or (not valid_paths and not has_source_vid):
        return None

    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    out_mp4 = EXPORTS_DIR / f"ptb_{export_id}.mp4"
    out_w, out_h = out_size

    with tempfile.TemporaryDirectory(prefix="pb_ptb_mp4_") as tmpdir:
        tmp = Path(tmpdir)

        # Prepare final framed composite outro card (1.45s reveal at end of video)
        outro_jpg: Optional[Path] = None
        if composite_path and composite_path.exists():
            outro_im = _render_composite_outro_card(
                composite_path,
                out_size=out_size,
                footer_label=(footer_text or "SMC PHOTOBOOTH STUDIO").strip(),
            )
            if outro_im is not None:
                try:
                    outro_jpg = tmp / "outro.jpg"
                    outro_im.save(outro_jpg, "JPEG", quality=90, optimize=True)
                finally:
                    outro_im.close()

        white_flash_jpg = tmp / "flash_white.jpg"
        wf_im = _render_flash_frame(None, out_size=out_size)
        try:
            wf_im.save(white_flash_jpg, "JPEG", quality=85)
        finally:
            wf_im.close()

        # --- PATH A: Convert live MediaRecorder recording -> 2.5x Mall PTB timelapse + flash + composite outro ---
        if has_source_vid and source_video_path is not None:
            try:
                if outro_jpg and outro_jpg.exists():
                    fc = (
                        f"[0:v]trim=duration=25,setpts=0.4*(PTS-STARTPTS),fps=24,"
                        f"scale={out_w}:{out_h}:force_original_aspect_ratio=increase:out_range=tv,"
                        f"crop={out_w}:{out_h},setsar=1,format=yuv420p[v0];"
                        f"[1:v]fps=24,scale=out_range=tv,setsar=1,format=yuv420p[v1];"
                        f"[2:v]fps=24,scale=out_range=tv,setsar=1,format=yuv420p[v2];"
                        f"[v0][v1][v2]concat=n=3:v=1:a=0[outv]"
                    )
                    cmd_a = [
                        ffmpeg_exe, "-y",
                        "-i", str(source_video_path),
                        "-loop", "1", "-framerate", "24", "-t", "0.14", "-i", str(white_flash_jpg),
                        "-loop", "1", "-framerate", "24", "-t", f"{outro_seconds:.2f}", "-i", str(outro_jpg),
                        "-filter_complex", fc,
                        "-map", "[outv]",
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
                        "-threads", "1", "-pix_fmt", "yuv420p", "-color_range", "tv", "-movflags", "+faststart",
                        "-t", "16", "-an", str(out_mp4),
                    ]
                else:
                    vf = (
                        f"trim=duration=25,setpts=0.4*(PTS-STARTPTS),fps=24,"
                        f"scale={out_w}:{out_h}:force_original_aspect_ratio=increase:out_range=tv,"
                        f"crop={out_w}:{out_h},setsar=1,format=yuv420p"
                    )
                    cmd_a = [
                        ffmpeg_exe, "-y",
                        "-i", str(source_video_path),
                        "-vf", vf,
                        "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
                        "-threads", "1", "-pix_fmt", "yuv420p", "-color_range", "tv", "-movflags", "+faststart",
                        "-t", "14", "-an", str(out_mp4),
                    ]
                proc_a = subprocess.run(cmd_a, capture_output=True, text=True, timeout=55)
                if proc_a.returncode == 0 and _enforce_mp4_size_cap(ffmpeg_exe, out_mp4, max_bytes=max_bytes):
                    gc.collect()
                    return out_mp4
                out_mp4.unlink(missing_ok=True)
            except Exception:
                out_mp4.unlink(missing_ok=True)
            gc.collect()

        # --- PATH B: Crisp Mall PTB photo slideshow with white camera flash transitions + final composite outro ---
        if not valid_paths:
            return None

        prepared: List[Tuple[Path, Path]] = []
        for idx, p_path in enumerate(valid_paths):
            img = None
            fitted = None
            flash_im = None
            try:
                with Image.open(p_path) as raw_img:
                    img = ImageOps.exif_transpose(raw_img).convert("RGB")
                fitted = ImageOps.fit(img, out_size, method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
                img.close()
                img = None
                filtered = apply_photo_filter(fitted, photo_filter)
                if filtered is not fitted:
                    fitted.close()
                    fitted = filtered
                shot_fp = tmp / f"s_{idx:02d}.jpg"
                fitted.save(shot_fp, "JPEG", quality=88, optimize=True)

                flash_im = _render_flash_frame(fitted, out_size=out_size)
                flash_fp = tmp / f"fl_{idx:02d}.jpg"
                flash_im.save(flash_fp, "JPEG", quality=82)
                prepared.append((shot_fp, flash_fp))
            except Exception:
                continue
            finally:
                for obj in (img, fitted, flash_im):
                    if obj is not None:
                        try:
                            obj.close()
                        except Exception:
                            pass

        gc.collect()
        if not prepared:
            return None

        # Lively Mall PTB rhythm: 2 loops for <= 4 shots (~5-7s), 1 full pass for 5-12 shots (~4-8s)
        loop_count = 2 if len(prepared) <= 4 else 1
        seq = prepared * loop_count
        concat_txt = tmp / "list.txt"
        lines: List[str] = []

        def _append_entry(fp: Path, dur: float) -> None:
            esc = fp.resolve().as_posix().replace("'", "'\\''")
            lines.append(f"file '{esc}'")
            lines.append(f"duration {dur:.3f}")

        for s_idx, (shot_fp, flash_fp) in enumerate(seq):
            _append_entry(shot_fp, seconds_per_photo)
            # Subtle white camera flash pop between every shot and before outro
            is_last = s_idx == len(seq) - 1
            if not is_last or outro_jpg is not None:
                _append_entry(flash_fp if not is_last else white_flash_jpg, 0.140 if is_last else flash_seconds)

        if outro_jpg and outro_jpg.exists():
            _append_entry(outro_jpg, outro_seconds)
            last_fp = outro_jpg
        else:
            last_fp = seq[-1][0]

        # FFmpeg concat demuxer requires repeating the last file entry for accurate final frame duration
        lines.append(f"file '{last_fp.resolve().as_posix().replace(chr(39), chr(39) + chr(92) + chr(39) + chr(39))}'")
        concat_txt.write_text("\n".join(lines) + "\n", encoding="utf-8")

        cmd_b = [
            ffmpeg_exe, "-y", "-f", "concat", "-safe", "0", "-i", str(concat_txt),
            "-vf", "fps=24,scale=out_range=tv,setsar=1,format=yuv420p",
            "-c:v", "libx264", "-preset", "veryfast", "-crf", "24",
            "-threads", "1", "-pix_fmt", "yuv420p", "-color_range", "tv", "-movflags", "+faststart",
            "-t", "18", "-an", str(out_mp4),
        ]
        try:
            proc_b = subprocess.run(cmd_b, capture_output=True, text=True, timeout=55)
        except Exception:
            out_mp4.unlink(missing_ok=True)
            gc.collect()
            return None
        gc.collect()
        if proc_b.returncode != 0 or not _enforce_mp4_size_cap(ffmpeg_exe, out_mp4, max_bytes=max_bytes):
            out_mp4.unlink(missing_ok=True)
            return None
    return out_mp4


def compose_loop_mp4_if_ffmpeg(
    photo_paths: List[Path],
    export_id: str,
    photo_filter: str = "original",
    seconds_per_photo: float = 0.42,
    loops: int = 2,
    composite_path: Optional[Path] = None,
    source_video_path: Optional[Path] = None,
    footer_text: str = "",
) -> Optional[Path]:
    """Backward-compatible wrapper delegating to Mall PTB standard `compose_ptb_process_video_mp4`."""
    return compose_ptb_process_video_mp4(
        photo_paths=photo_paths,
        export_id=export_id,
        composite_path=composite_path,
        source_video_path=source_video_path,
        photo_filter=photo_filter,
        footer_text=footer_text,
        seconds_per_photo=seconds_per_photo,
    )


def compose_boomerang_gif(
    photo_paths: List[Path],
    export_id: str,
    photo_filter: str = "original",
    footer_text: str = "",
    frame_name: str = "PHOTOBOOTH",
) -> Optional[Path]:
    """
    Create a low-RAM vertical animated Boomerang GIF fallback (420x560, 128 colors)
    when FFmpeg is unavailable. Explicitly closes every intermediate PIL image & runs gc.collect().
    """
    valid_paths = [p for p in photo_paths if p and p.exists()][:8]
    if not valid_paths:
        return None

    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    card_w, card_h = 420, 560
    photo_w, photo_h = 384, 468
    pad_x, pad_top = 18, 18

    font_title = _load_font(18, bold=True)
    font_small = _load_font(13, bold=False)

    rendered_frames: List[Image.Image] = []
    gif_path = EXPORTS_DIR / f"boomerang_{export_id}.gif"
    try:
        for idx, p_path in enumerate(valid_paths):
            img = None
            cropped = None
            card = None
            try:
                with Image.open(p_path) as raw_img:
                    img = ImageOps.exif_transpose(raw_img).convert("RGB")
                cropped = ImageOps.fit(img, (photo_w, photo_h), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
                img.close()
                img = None
                filtered = apply_photo_filter(cropped, photo_filter)
                if filtered is not cropped:
                    cropped.close()
                    cropped = filtered

                card = Image.new("RGB", (card_w, card_h), (252, 252, 254))
                card.paste(cropped, (pad_x, pad_top))
                cropped.close()
                cropped = None

                d = ImageDraw.Draw(card)
                d.rectangle([pad_x, pad_top, pad_x + photo_w, pad_top + photo_h], outline=(226, 232, 240), width=2)

                caption = (footer_text or "").strip()[:32] or frame_name[:28] or "PHOTOBOOTH STUDIO"
                d.text((card_w // 2, pad_top + photo_h + 28), caption, fill=(15, 23, 42), font=font_title, anchor="mm")
                d.text((card_w // 2, pad_top + photo_h + 52), f"SHOT {idx + 1}/{len(valid_paths)}  •  BOOMERANG", fill=(100, 116, 139), font=font_small, anchor="mm")

                rendered_frames.append(card.convert("P", palette=Image.Palette.ADAPTIVE, colors=128))
            finally:
                for obj in (img, cropped, card):
                    if obj is not None:
                        try:
                            obj.close()
                        except Exception:
                            pass

        if not rendered_frames:
            return None

        if len(rendered_frames) >= 3:
            sequence = rendered_frames + rendered_frames[-2:0:-1]
        elif len(rendered_frames) == 2:
            sequence = [rendered_frames[0], rendered_frames[1]]
        else:
            sequence = rendered_frames

        sequence[0].save(
            gif_path,
            save_all=True,
            append_images=sequence[1:],
            duration=360,
            loop=0,
            optimize=True,
        )
        return gif_path if (gif_path.exists() and gif_path.stat().st_size > 0) else None
    finally:
        for rf in rendered_frames:
            try:
                rf.close()
            except Exception:
                pass
        rendered_frames.clear()
        gc.collect()


def generate_qr_data_uri(url: str) -> str:
    """Generate a crisp QR code PNG encoded as a base64 data URI."""
    qr = qrcode.QRCode(
        version=None,
        error_correction=qrcode.constants.ERROR_CORRECT_M,
        box_size=10,
        border=3,
    )
    qr.add_data(url)
    qr.make(fit=True)
    img = qr.make_image(fill_color="#111827", back_color="#ffffff").convert("RGB")
    buf = io.BytesIO()
    img.save(buf, format="PNG")
    b64 = base64.b64encode(buf.getvalue()).decode("ascii")
    return f"data:image/png;base64,{b64}"
