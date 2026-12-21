import base64
import io
import uuid
from pathlib import Path
from typing import Any, Dict, List, Tuple

import qrcode
from PIL import Image, ImageDraw, ImageEnhance, ImageOps

from .storage import EXPORTS_DIR, FRAMES_DIR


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


def _apply_filter(img: Image.Image, filter_name: str) -> Image.Image:
    if filter_name == "bw":
        gray = ImageOps.grayscale(img)
        gray = ImageEnhance.Contrast(gray).enhance(1.12)
        return gray.convert("RGB")
    if filter_name == "bright":
        img = ImageEnhance.Brightness(img).enhance(1.08)
        img = ImageEnhance.Color(img).enhance(1.08)
        img = ImageEnhance.Contrast(img).enhance(1.04)
        return img
    if filter_name == "vintage":
        img = ImageEnhance.Color(img).enhance(0.82)
        img = ImageEnhance.Contrast(img).enhance(1.06)
        # Warm tint overlay
        warm = Image.new("RGB", img.size, (255, 232, 200))
        return Image.blend(img, warm, 0.12)
    return img


def _make_rounded_mask(w: int, h: int, radius: int) -> Image.Image:
    mask = Image.new("L", (w, h), 0)
    draw = ImageDraw.Draw(mask)
    r = min(radius, w // 2, h // 2)
    draw.rounded_rectangle((0, 0, w, h), radius=r, fill=255)
    return mask


def compose_photobooth_image(
    photo_paths: List[Path],
    frame: Dict[str, Any],
    photo_filter: str = "none",
    target_width: int = 1200,
    target_height: int = 1800,
    dpi: int = 300,
) -> Tuple[str, Path]:
    """
    Composite selected photos into the transparent PNG frame at exact 1200x1800px, 300 DPI.
    Uses center-crop (ImageOps.fit with LANCZOS) so photos are never distorted.
    Returns (export_id, output_path).
    """
    EXPORTS_DIR.mkdir(parents=True, exist_ok=True)
    w_out = int(frame.get("output_width") or target_width or 1200)
    h_out = int(frame.get("output_height") or target_height or 1800)

    bg_rgba = _parse_hex_color(frame.get("bg_color", "#ffffff"))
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
            cropped = _apply_filter(cropped, photo_filter)

        cropped_rgba = cropped.convert("RGBA")
        if radius > 0:
            # Scale radius relative to 1200px width
            scaled_radius = max(1, round(radius * (w_out / 1200.0)))
            mask = _make_rounded_mask(sw, sh, scaled_radius)
            canvas.paste(cropped_rgba, (sx, sy), mask)
        else:
            canvas.paste(cropped_rgba, (sx, sy))

    # Overlay the transparent PNG frame on top
    frame_path = FRAMES_DIR / frame["filename"]
    if frame_path.exists():
        with Image.open(frame_path) as f_img:
            overlay = f_img.convert("RGBA")
            if overlay.size != (w_out, h_out):
                overlay = overlay.resize((w_out, h_out), Image.Resampling.LANCZOS)
            canvas = Image.alpha_composite(canvas, overlay)

    final_rgb = canvas.convert("RGB")
    export_id = uuid.uuid4().hex[:10]
    filename = f"photobooth_{export_id}.jpg"
    output_path = EXPORTS_DIR / filename

    final_rgb.save(
        output_path,
        format="JPEG",
        quality=95,
        subsampling=0,
        dpi=(dpi, dpi),
        optimize=True,
    )
    return export_id, output_path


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
