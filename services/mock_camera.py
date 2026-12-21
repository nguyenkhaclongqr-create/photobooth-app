import math
import random
from datetime import datetime
from pathlib import Path
from typing import Dict, List, Tuple

from PIL import Image, ImageDraw, ImageFont

from .database import upsert_default_frame
from .storage import FRAMES_DIR, HOT_FOLDER_DIR


def _load_font(size: int, bold: bool = False) -> ImageFont.ImageFont:
    candidates = [
        # Windows fonts
        "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        "C:/Windows/Fonts/arialbd.ttf" if bold else "C:/Windows/Fonts/arial.ttf",
        "C:/Windows/Fonts/calibrib.ttf" if bold else "C:/Windows/Fonts/calibri.ttf",
        # Linux (Render / Debian / Ubuntu) fonts
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf" if bold else "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
        "/usr/share/fonts/truetype/freefont/FreeSansBold.ttf" if bold else "/usr/share/fonts/truetype/freefont/FreeSans.ttf",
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


def _draw_gradient(size: Tuple[int, int], top_rgb: Tuple[int, int, int], bot_rgb: Tuple[int, int, int]) -> Image.Image:
    w, h = size
    img = Image.new("RGBA", (w, h))
    draw = ImageDraw.Draw(img)
    for y in range(h):
        t = y / max(1, h - 1)
        r = int(top_rgb[0] + (bot_rgb[0] - top_rgb[0]) * t)
        g = int(top_rgb[1] + (bot_rgb[1] - top_rgb[1]) * t)
        b = int(top_rgb[2] + (bot_rgb[2] - top_rgb[2]) * t)
        draw.line([(0, y), (w, y)], fill=(r, g, b, 255))
    return img


def _cut_transparent_slots(img: Image.Image, slots_px: List[Tuple[int, int, int, int]], border_color=None, border_w: int = 0) -> None:
    """Cut fully transparent (alpha=0) windows in a frame PNG so photos show cleanly underneath."""
    draw = ImageDraw.Draw(img)
    for (x, y, w, h) in slots_px:
        draw.rectangle([x, y, x + w, y + h], fill=(0, 0, 0, 0))
        if border_color and border_w > 0:
            draw.rectangle([x, y, x + w, y + h], outline=border_color, width=border_w)


def ensure_default_frames() -> None:
    """
    Guarantee the 3 built-in starter transparent 1200x1800 PNG frames exist on disk
    and are registered in the database (never lost on Render restarts).
    """
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)

    W, H = 1200, 1800

    # Common 2x2 photo layout coordinates (crisp 4-shot grid with spacious footer)
    slots_2x2_px = [
        (70, 90, 505, 675),
        (625, 90, 505, 675),
        (70, 815, 505, 675),
        (625, 815, 505, 675),
    ]
    slots_2x2_norm = [
        {"x": x / W, "y": y / H, "w": w / W, "h": h / H, "border_radius": 0}
        for (x, y, w, h) in slots_2x2_px
    ]

    font_title = _load_font(54, bold=True)
    font_sub = _load_font(28, bold=False)

    # --- Frame 1: Classic Minimal White ---
    f1_name = "starter_classic_white.png"
    if not (FRAMES_DIR / f1_name).exists():
        f1 = Image.new("RGBA", (W, H), (252, 252, 253, 255))
        _cut_transparent_slots(f1, slots_2x2_px, border_color=(226, 232, 240, 255), border_w=4)
        d1 = ImageDraw.Draw(f1)
        d1.line([(90, 1555), (1110, 1555)], fill=(203, 213, 225, 255), width=3)
        d1.text((W // 2, 1625), "PHOTOBOOTH STUDIO", fill=(15, 23, 42, 255), font=font_title, anchor="mm")
        d1.text((W // 2, 1690), "CAPTURED MEMORIES  •  2026", fill=(100, 116, 139, 255), font=font_sub, anchor="mm")
        f1.save(FRAMES_DIR / f1_name, "PNG")
    upsert_default_frame(
        frame_id="starter_classic_white",
        name="Classic White 4 Ô (Miễn phí)",
        filename=f1_name,
        slots=slots_2x2_norm,
        bg_color="#ffffff",
        price=0,
        is_premium=False,
        includes_video=False,
    )

    # --- Frame 2: Neon Party Night (5.000đ Basic 4 ảnh) ---
    f2_name = "starter_neon_party.png"
    if not (FRAMES_DIR / f2_name).exists():
        f2 = _draw_gradient((W, H), (15, 23, 42), (49, 16, 82))
        d2 = ImageDraw.Draw(f2)
        for cx, cy, r, col in [
            (60, 40, 140, (236, 72, 153, 55)),
            (1150, 1740, 190, (56, 189, 248, 55)),
            (1140, 80, 110, (168, 85, 247, 50)),
            (110, 1720, 130, (244, 114, 182, 45)),
        ]:
            d2.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col)
        _cut_transparent_slots(f2, slots_2x2_px, border_color=(244, 114, 182, 255), border_w=6)
        for sx, sy, sr in [(135, 1620, 18), (1065, 1620, 18), (200, 1695, 10), (1000, 1695, 10)]:
            d2.line([(sx - sr, sy), (sx + sr, sy)], fill=(56, 189, 248, 255), width=4)
            d2.line([(sx, sy - sr), (sx, sy + sr)], fill=(56, 189, 248, 255), width=4)
        d2.text((W // 2, 1615), "NEON PARTY NIGHT", fill=(255, 255, 255, 255), font=font_title, anchor="mm")
        d2.text((W // 2, 1685), "GOOD VIBES ONLY  ★  LIVE BOOTH", fill=(244, 114, 182, 255), font=font_sub, anchor="mm")
        f2.save(FRAMES_DIR / f2_name, "PNG")
    upsert_default_frame(
        frame_id="starter_neon_party",
        name="Neon Party 4 Ô",
        filename=f2_name,
        slots=slots_2x2_norm,
        bg_color="#0f172a",
        price=5000,
        is_premium=True,
        includes_video=False,
    )

    # --- Frame 3: Vintage Film Strip (10.000đ Khung Trend 4 ảnh) ---
    slots_film_px = [
        (140, 80, 920, 355),
        (140, 465, 920, 355),
        (140, 850, 920, 355),
        (140, 1235, 920, 355),
    ]
    slots_film_norm = [
        {"x": x / W, "y": y / H, "w": w / W, "h": h / H, "border_radius": 0}
        for (x, y, w, h) in slots_film_px
    ]
    f3_name = "starter_vintage_film.png"
    if not (FRAMES_DIR / f3_name).exists():
        f3 = Image.new("RGBA", (W, H), (24, 24, 27, 255))
        d3 = ImageDraw.Draw(f3)
        for sy in range(55, H - 180, 95):
            d3.rounded_rectangle([38, sy, 96, sy + 52], radius=10, fill=(244, 244, 245, 230))
            d3.rounded_rectangle([W - 96, sy, W - 38, sy + 52], radius=10, fill=(244, 244, 245, 230))
        _cut_transparent_slots(f3, slots_film_px, border_color=(250, 204, 21, 220), border_w=4)
        d3.text((W // 2, 1675), "KODAK STYLE  •  35MM BOOTH", fill=(250, 204, 21, 255), font=_load_font(44, bold=True), anchor="mm")
        d3.text((W // 2, 1735), "INSTANT FILM MEMORIES", fill=(212, 212, 216, 255), font=_load_font(24), anchor="mm")
        f3.save(FRAMES_DIR / f3_name, "PNG")
    upsert_default_frame(
        frame_id="starter_vintage_film",
        name="Film 35mm Trend 4 Ô",
        filename=f3_name,
        slots=slots_film_norm,
        bg_color="#18181b",
        price=10000,
        is_premium=True,
        includes_video=False,
    )

    # --- Frame 4: Full Combo 6 Ô + Video lặp CapCut (15.000đ) ---
    slots_6_px = [
        (70, 75, 505, 455),
        (625, 75, 505, 455),
        (70, 565, 505, 455),
        (625, 565, 505, 455),
        (70, 1055, 505, 455),
        (625, 1055, 505, 455),
    ]
    slots_6_norm = [
        {"x": x / W, "y": y / H, "w": w / W, "h": h / H, "border_radius": 0}
        for (x, y, w, h) in slots_6_px
    ]
    f4_name = "starter_combo_6slot.png"
    if not (FRAMES_DIR / f4_name).exists():
        f4 = _draw_gradient((W, H), (253, 242, 248), (238, 242, 255))
        _cut_transparent_slots(f4, slots_6_px, border_color=(236, 72, 153, 220), border_w=5)
        d4 = ImageDraw.Draw(f4)
        d4.text((W // 2, 1615), "FULL COMBO 6 SHOTS", fill=(190, 24, 93, 255), font=font_title, anchor="mm")
        d4.text((W // 2, 1682), "PREMIUM EDITION  •  6 PHOTOS + CAPCUT VIDEO", fill=(79, 70, 229, 255), font=font_sub, anchor="mm")
        f4.save(FRAMES_DIR / f4_name, "PNG")
    upsert_default_frame(
        frame_id="starter_combo_6slot",
        name="Full Combo 6 Ô + Video",
        filename=f4_name,
        slots=slots_6_norm,
        bg_color="#fdf2f8",
        price=15000,
        is_premium=True,
        includes_video=True,
    )


def _draw_mock_portrait(index: int, session_tag: str, palette: Tuple[Tuple[int, int, int], Tuple[int, int, int], Tuple[int, int, int]]) -> Image.Image:
    """Create a rich, high-res (1500x1125) studio-style mock photo so center-crop and preview look lively."""
    W, H = 1500, 1125
    top_c, bot_c, accent = palette
    img = _draw_gradient((W, H), top_c, bot_c).convert("RGB")
    draw = ImageDraw.Draw(img)

    # Soft studio bokeh circles
    rng = random.Random(f"{session_tag}-{index}")
    for _ in range(18):
        r = rng.randint(40, 190)
        cx = rng.randint(-50, W + 50)
        cy = rng.randint(-50, H + 50)
        overlay = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        od = ImageDraw.Draw(overlay)
        od.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(255, 255, 255, rng.randint(18, 45)))
        img = Image.alpha_composite(img.convert("RGBA"), overlay).convert("RGB")

    draw = ImageDraw.Draw(img)

    # Stylized studio silhouette / playful avatar centered nicely (great to verify center-crop!)
    cx, cy = W // 2, H // 2 + 20
    # Shoulders
    draw.ellipse([cx - 260, cy + 120, cx + 260, cy + 560], fill=(255, 255, 255))
    draw.ellipse([cx - 235, cy + 145, cx + 235, cy + 540], fill=accent)
    # Head
    head_r = 165
    draw.ellipse([cx - head_r, cy - head_r - 70, cx + head_r, cy + head_r - 70], fill=(255, 241, 226))
    # Hair arc
    draw.pieslice([cx - head_r - 10, cy - head_r - 105, cx + head_r + 10, cy + head_r - 135], 185, 355, fill=(38, 30, 44))
    # Eyes (different playful expressions per photo!)
    eye_y = cy - 85
    if index % 3 == 0:
        # Wink
        draw.ellipse([cx - 68, eye_y - 16, cx - 36, eye_y + 16], fill=(30, 30, 40))
        draw.arc([cx + 28, eye_y - 12, cx + 76, eye_y + 18], 180, 360, fill=(30, 30, 40), width=8)
    elif index % 3 == 1:
        # Happy eyes
        draw.arc([cx - 76, eye_y - 14, cx - 28, eye_y + 18], 180, 360, fill=(30, 30, 40), width=8)
        draw.arc([cx + 28, eye_y - 14, cx + 76, eye_y + 18], 180, 360, fill=(30, 30, 40), width=8)
    else:
        # Cool sunglasses
        draw.rounded_rectangle([cx - 105, eye_y - 28, cx - 12, eye_y + 28], radius=14, fill=(17, 24, 39))
        draw.rounded_rectangle([cx + 12, eye_y - 28, cx + 105, eye_y + 28], radius=14, fill=(17, 24, 39))
        draw.line([(cx - 14, eye_y - 6), (cx + 14, eye_y - 6)], fill=(17, 24, 39), width=8)

    # Rosy cheeks
    draw.ellipse([cx - 115, eye_y + 32, cx - 65, eye_y + 62], fill=(252, 165, 165))
    draw.ellipse([cx + 65, eye_y + 32, cx + 115, eye_y + 62], fill=(252, 165, 165))
    # Big smile
    draw.arc([cx - 65, eye_y + 28, cx + 65, eye_y + 115], 15, 165, fill=(190, 24, 93), width=10)

    # Geometric corner badge + label
    badge_font = _load_font(48, bold=True)
    sub_font = _load_font(30, bold=False)
    poses = ["POSE #1 • SAY CHEESE!", "POSE #2 • PEACE SIGN", "POSE #3 • COOL VIBES", "POSE #4 • BIG SMILE", "POSE #5 • PARTY TIME", "POSE #6 • BESTIES"]
    label = poses[(index - 1) % len(poses)]

    draw.rounded_rectangle([55, 48, 560, 138], radius=24, fill=(15, 23, 42))
    draw.text((85, 93), f"SHOT 0{index}", fill=(255, 255, 255), font=badge_font, anchor="lm")
    draw.text((310, 93), session_tag[-6:], fill=(250, 204, 21), font=sub_font, anchor="lm")

    draw.rounded_rectangle([W // 2 - 280, H - 125, W // 2 + 280, H - 45], radius=24, fill=(255, 255, 255))
    draw.text((W // 2, H - 85), label, fill=(15, 23, 42), font=sub_font, anchor="mm")

    # Subtle framing ring to verify aspect ratio integrity
    ring_r = 450
    for angle in range(0, 360, 15):
        rad = math.radians(angle)
        px = cx + int(math.cos(rad) * ring_r)
        py = cy + int(math.sin(rad) * ring_r)
        draw.ellipse([px - 5, py - 5, px + 5, py + 5], fill=(255, 255, 255))

    return img


def generate_mock_session(photo_count: int = 6) -> Dict[str, object]:
    """Create a new simulated camera session inside hot_folder/ with colorful test photos."""
    HOT_FOLDER_DIR.mkdir(parents=True, exist_ok=True)
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    session_name = f"Session_{ts}"
    session_dir = HOT_FOLDER_DIR / session_name
    suffix = 1
    while session_dir.exists():
        session_name = f"Session_{ts}_{suffix}"
        session_dir = HOT_FOLDER_DIR / session_name
        suffix += 1
    session_dir.mkdir(parents=True, exist_ok=True)

    palettes = [
        ((244, 63, 94), (251, 146, 60), (254, 215, 170)),
        ((59, 130, 246), (139, 92, 246), (196, 181, 253)),
        ((16, 185, 129), (6, 182, 212), (167, 243, 208)),
        ((236, 72, 153), (168, 85, 247), (251, 207, 232)),
        ((245, 158, 11), (239, 68, 68), (253, 230, 138)),
        ((99, 102, 241), (14, 165, 233), (186, 230, 253)),
    ]
    random.shuffle(palettes)

    created_files = []
    for i in range(1, max(4, min(12, photo_count)) + 1):
        img = _draw_mock_portrait(i, ts, palettes[(i - 1) % len(palettes)])
        fname = f"IMG_{i:02d}.jpg"
        img.save(session_dir / fname, "JPEG", quality=92)
        created_files.append(fname)

    return {
        "session_id": session_name,
        "photo_count": len(created_files),
        "files": created_files,
    }
