import base64
import hashlib
import io
import math
import uuid
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

import httpx
import qrcode
from PIL import Image, ImageDraw, ImageEnhance, ImageFont, ImageOps

from .storage import DATA_DIR, EXPORTS_DIR, FRAMES_DIR

Image.MAX_IMAGE_PIXELS = 25_000_000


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
    """Apply consistent photobooth color filters matching frontend CSS live preview."""
    f = (filter_name or "original").strip().lower()
    if f in ("original", "none", ""):
        return img

    if f in ("korean_rosy", "rosy"):
        # Sáng hồng Hàn Quốc: brighter, soft gentle contrast, warm rosy pink glow
        out = ImageEnhance.Brightness(img).enhance(1.09)
        out = ImageEnhance.Contrast(out).enhance(0.95)
        out = ImageEnhance.Color(out).enhance(1.12)
        rosy = Image.new("RGB", out.size, (255, 214, 228))
        return Image.blend(out, rosy, 0.11)

    if f in ("warm_vintage", "vintage"):
        # Vintage ấm: warm golden film fade
        out = ImageEnhance.Color(img).enhance(0.84)
        out = ImageEnhance.Contrast(out).enhance(0.96)
        out = ImageEnhance.Brightness(out).enhance(1.03)
        warm = Image.new("RGB", out.size, (255, 226, 178))
        return Image.blend(out, warm, 0.16)

    if f in ("bw_classic", "bw"):
        # Đen trắng tương phản cao sắc nét
        gray = ImageOps.grayscale(img)
        gray = ImageEnhance.Contrast(gray).enhance(1.22)
        gray = ImageEnhance.Brightness(gray).enhance(1.03)
        return gray.convert("RGB")

    if f in ("clean_fresh", "bright"):
        # Trong trẻo: crisp bright & sharp
        out = ImageEnhance.Brightness(img).enhance(1.07)
        out = ImageEnhance.Contrast(out).enhance(1.08)
        out = ImageEnhance.Color(out).enhance(1.06)
        out = ImageEnhance.Sharpness(out).enhance(1.25)
        return out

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


def _draw_footer_caption(canvas: Image.Image, footer_text: str, footer_color: str, bg_color: str) -> None:
    text = (footer_text or "").strip()
    if not text:
        return
    text = text[:60]
    w_out, h_out = canvas.size
    draw = ImageDraw.Draw(canvas)
    font = _load_font(max(26, round(w_out * 0.028)), bold=True)

    fc = (footer_color or "auto").lower()
    if fc == "light":
        fill = (255, 255, 255, 245)
        pill_bg = (15, 23, 42, 125)
    elif fc == "dark":
        fill = (15, 23, 42, 245)
        pill_bg = (255, 255, 255, 170)
    elif fc == "pink":
        fill = (219, 39, 119, 255)
        pill_bg = (255, 241, 247, 200)
    else:
        # Auto-contrast from frame bg_color luminance
        r, g, b, _ = _parse_hex_color(bg_color)
        lum = 0.299 * r + 0.587 * g + 0.114 * b
        if lum < 135:
            fill = (255, 255, 255, 245)
            pill_bg = (15, 23, 42, 130)
        else:
            fill = (15, 23, 42, 245)
            pill_bg = (255, 255, 255, 175)

    cx = w_out // 2
    cy = round(h_out * 0.968)
    bbox = draw.textbbox((cx, cy), text, font=font, anchor="mm")
    pad_x, pad_y = 26, 10
    draw.rounded_rectangle(
        [bbox[0] - pad_x, bbox[1] - pad_y, bbox[2] + pad_x, bbox[3] + pad_y],
        radius=24,
        fill=pill_bg,
    )
    draw.text((cx, cy), text, fill=fill, font=font, anchor="mm")


def _load_frame_overlay_image(frame: Dict[str, Any]) -> Optional[Image.Image]:
    """
    Load the transparent PNG frame overlay either from local disk (starter/local mode)
    or from a remote Cloudinary HTTPS secure_url (with local disk caching for speed).
    """
    fname = frame.get("filename") or ""
    if fname:
        local_path = FRAMES_DIR / fname
        if local_path.exists():
            with Image.open(local_path) as f_img:
                return f_img.convert("RGBA")

    url = (frame.get("raw_image_url") or frame.get("image_url") or "").strip()
    if url.startswith("http://") or url.startswith("https://"):
        cache_dir = DATA_DIR / "frame_cache"
        cache_dir.mkdir(parents=True, exist_ok=True)
        cache_key = hashlib.md5(url.encode("utf-8")).hexdigest()
        cache_path = cache_dir / f"{cache_key}.png"
        if not cache_path.exists():
            resp = httpx.get(url, timeout=20.0, follow_redirects=True)
            resp.raise_for_status()
            tmp = cache_path.with_suffix(".tmp.png")
            tmp.write_bytes(resp.content)
            tmp.replace(cache_path)
        with Image.open(cache_path) as f_img:
            return f_img.convert("RGBA")

    return None


def compose_photobooth_image(
    photo_paths: List[Path],
    frame: Dict[str, Any],
    photo_filter: str = "original",
    footer_text: str = "",
    footer_color: str = "auto",
    stickers: Optional[List[Dict[str, Any]]] = None,
    target_width: int = 1200,
    target_height: int = 1800,
    dpi: int = 300,
    export_id: Optional[str] = None,
) -> Tuple[str, Path]:
    """
    Composite selected photos into the transparent PNG frame at exact 1200x1800px, 300 DPI.
    Supports color filter, footer caption, and placed vector stickers.
    """
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    w_out = int(frame.get("output_width") or target_width or 1200)
    h_out = int(frame.get("output_height") or target_height or 1800)

    bg_color_str = frame.get("bg_color", "#ffffff")
    bg_rgba = _parse_hex_color(bg_color_str)
    canvas = Image.new("RGBA", (w_out, h_out), bg_rgba)

    slots = frame.get("slots", [])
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

        with Image.open(p_path) as raw_img:
            img = ImageOps.exif_transpose(raw_img).convert("RGB")
            cropped = ImageOps.fit(
                img,
                (sw, sh),
                method=Image.Resampling.LANCZOS,
                centering=(0.5, 0.5),
            )
            cropped = apply_photo_filter(cropped, photo_filter)

        cropped_rgba = cropped.convert("RGBA")
        if radius > 0:
            scaled_radius = max(1, round(radius * (w_out / 1200.0)))
            mask = _make_rounded_mask(sw, sh, scaled_radius)
            canvas.paste(cropped_rgba, (sx, sy), mask)
        else:
            canvas.paste(cropped_rgba, (sx, sy))

    # Overlay the transparent PNG frame on top (supports both local files & Cloudinary URLs)
    overlay = _load_frame_overlay_image(frame)
    if overlay is not None:
        if overlay.size != (w_out, h_out):
            overlay = overlay.resize((w_out, h_out), Image.Resampling.LANCZOS)
        canvas = Image.alpha_composite(canvas, overlay)

    # Optional footer caption
    if footer_text and footer_text.strip():
        _draw_footer_caption(canvas, footer_text, footer_color, bg_color_str)

    # Optional placed stickers (normalized x, y center + size as fraction of width)
    for st in (stickers or [])[:25]:
        stype = str(st.get("type", "heart"))
        nx = max(0.0, min(1.0, float(st.get("x", 0.5))))
        ny = max(0.0, min(1.0, float(st.get("y", 0.5))))
        nsize = max(0.04, min(0.30, float(st.get("size", 0.11))))
        px_size = round(nsize * w_out)
        sticker_img = _render_vector_sticker(stype, px_size)
        px_x = round(nx * w_out - px_size / 2)
        px_y = round(ny * h_out - px_size / 2)
        canvas.alpha_composite(sticker_img, dest=(px_x, px_y))

    final_rgb = canvas.convert("RGB")
    eid = export_id or uuid.uuid4().hex[:10]
    filename = f"photobooth_{eid}.jpg"
    output_path = EXPORTS_DIR / filename

    final_rgb.save(
        output_path,
        format="JPEG",
        quality=95,
        subsampling=0,
        dpi=(dpi, dpi),
        optimize=True,
    )
    return eid, output_path


def compose_boomerang_gif(
    photo_paths: List[Path],
    export_id: str,
    photo_filter: str = "original",
    footer_text: str = "",
    frame_name: str = "PHOTOBOOTH",
) -> Optional[Path]:
    """
    Create a vertical Story/TikTok-ready animated Boomerang GIF looping back-and-forth
    across the selected photos (e.g. 1 -> 2 -> 3 -> 4 -> 3 -> 2).
    """
    valid_paths = [p for p in photo_paths if p and p.exists()]
    if not valid_paths:
        return None

    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    card_w, card_h = 540, 720
    photo_w, photo_h = 492, 600
    pad_x, pad_top = 24, 24

    font_title = _load_font(22, bold=True)
    font_small = _load_font(16, bold=False)

    rendered_frames: List[Image.Image] = []
    for idx, p_path in enumerate(valid_paths):
        with Image.open(p_path) as raw_img:
            img = ImageOps.exif_transpose(raw_img).convert("RGB")
            cropped = ImageOps.fit(img, (photo_w, photo_h), method=Image.Resampling.LANCZOS, centering=(0.5, 0.5))
            cropped = apply_photo_filter(cropped, photo_filter)

        card = Image.new("RGB", (card_w, card_h), (252, 252, 254))
        card.paste(cropped, (pad_x, pad_top))
        d = ImageDraw.Draw(card)
        d.rectangle([pad_x, pad_top, pad_x + photo_w, pad_top + photo_h], outline=(226, 232, 240), width=2)

        caption = (footer_text or "").strip()[:36] or frame_name[:32] or "PHOTOBOOTH STUDIO"
        d.text((card_w // 2, pad_top + photo_h + 38), caption, fill=(15, 23, 42), font=font_title, anchor="mm")
        d.text((card_w // 2, pad_top + photo_h + 68), f"SHOT {idx + 1}/{len(valid_paths)}  •  BOOMERANG", fill=(100, 116, 139), font=font_small, anchor="mm")

        rendered_frames.append(card.convert("P", palette=Image.Palette.ADAPTIVE, colors=256))

    # Build smooth boomerang bounce sequence
    if len(rendered_frames) >= 3:
        sequence = rendered_frames + rendered_frames[-2:0:-1]
    elif len(rendered_frames) == 2:
        sequence = [rendered_frames[0], rendered_frames[1]]
    else:
        sequence = rendered_frames

    gif_path = EXPORTS_DIR / f"boomerang_{export_id}.gif"
    sequence[0].save(
        gif_path,
        save_all=True,
        append_images=sequence[1:],
        duration=340,
        loop=0,
        optimize=True,
    )
    return gif_path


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
