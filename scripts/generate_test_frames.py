"""
Idempotent generator & DB seeder for 40 test photobooth frames (10 frames × 4 categories).

Specs:
- Exact canvas size: 1200×1800 px, PNG RGBA (transparent alpha = 0 inside all photo slots).
- Exact vertical 2:3 aspect ratio (width : height = 2 : 3) for EVERY photo slot.
- 4 categories × 10 frames = 40 frames:
    * daily      (Ngày thường)
    * christmas  (Giáng sinh)
    * tet        (Tết)
    * mid_autumn (Trung thu)
- Diverse slot counts per category (4 to 10 photos):
    2×4 photos, 1×5 photos, 2×6 photos, 1×7 photos, 2×8 photos, 1×9 photos, 1×10 photos.

Usage:
    python scripts/generate_test_frames.py
    python scripts/generate_test_frames.py --force-regen
    python scripts/generate_test_frames.py --upload-cloudinary
"""
from __future__ import annotations

import argparse
import io
import math
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

from PIL import Image, ImageDraw, ImageFont

# Ensure project root is importable when run directly as `python scripts/generate_test_frames.py`
ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from services.cloudinary_storage import is_cloudinary_configured, upload_frame_png
from services.database import init_db, upsert_default_frame
from services.storage import FRAMES_DIR, ensure_directories

OUT_W = 1200
OUT_H = 1800


# ---------- Exact 2:3 Photo Slot Layout Definitions (all integer px with sw * 3 == sh * 2) ----------

def _grid_slots(cols: int, rows: int, sw: int, sh: int, gap_x: int, gap_y: int, top_y: int) -> List[Tuple[int, int, int, int]]:
    assert sw * 3 == sh * 2, f"Slot {sw}x{sh} is not exact 2:3!"
    total_w = cols * sw + (cols - 1) * gap_x
    left_x = (OUT_W - total_w) // 2
    rects: List[Tuple[int, int, int, int]] = []
    for r in range(rows):
        for c in range(cols):
            x = left_x + c * (sw + gap_x)
            y = top_y + r * (sh + gap_y)
            rects.append((x, y, sw, sh))
    return rects


def _layout_4_classic() -> List[Tuple[int, int, int, int]]:
    # 2x2 Classic with refined gallery margin: 460x690 (2:3 exact)
    return _grid_slots(2, 2, 460, 690, gap_x=40, gap_y=40, top_y=170)


def _layout_4_large() -> List[Tuple[int, int, int, int]]:
    # 2x2 Large bold print: 480x720 (2:3 exact)
    return _grid_slots(2, 2, 480, 720, gap_x=36, gap_y=36, top_y=142)


def _layout_5_hero_trio() -> List[Tuple[int, int, int, int]]:
    # Row 1: 2 hero photos (500x750, 2:3 exact), Row 2: 3 photos (324x486, 2:3 exact)
    # Exact outer width match: 2*500 + 36 = 1036 == 3*324 + 2*32 = 1036!
    left_x = (OUT_W - 1036) // 2  # 82
    top_y = 200
    r1 = [(left_x, top_y, 500, 750), (left_x + 536, top_y, 500, 750)]
    y2 = top_y + 750 + 42
    r2 = [
        (left_x, y2, 324, 486),
        (left_x + 356, y2, 324, 486),
        (left_x + 712, y2, 324, 486),
    ]
    return r1 + r2


def _layout_6_double_strip() -> List[Tuple[int, int, int, int]]:
    # 2x3 Tall Life4Cuts double strip: 316x474 (2:3 exact)
    return _grid_slots(2, 3, 316, 474, gap_x=64, gap_y=28, top_y=142)


def _layout_6_studio_sheet() -> List[Tuple[int, int, int, int]]:
    # 3x2 Clean editorial studio sheet: 336x504 (2:3 exact)
    return _grid_slots(3, 2, 336, 504, gap_x=28, gap_y=44, top_y=310)


def _layout_7_editorial() -> List[Tuple[int, int, int, int]]:
    # 2 + 3 + 2 symmetrical magazine layout, all 316x474 (2:3 exact)
    sw, sh, gx, gy = 316, 474, 34, 28
    top_y = 142
    row1_left = (OUT_W - (2 * sw + gx)) // 2
    row2_left = (OUT_W - (3 * sw + 2 * gx)) // 2
    y1 = top_y
    y2 = y1 + sh + gy
    y3 = y2 + sh + gy
    return [
        (row1_left, y1, sw, sh),
        (row1_left + sw + gx, y1, sw, sh),
        (row2_left, y2, sw, sh),
        (row2_left + sw + gx, y2, sw, sh),
        (row2_left + 2 * (sw + gx), y2, sw, sh),
        (row1_left, y3, sw, sh),
        (row1_left + sw + gx, y3, sw, sh),
    ]


def _layout_8_double_strip() -> List[Tuple[int, int, int, int]]:
    # 2x4 Double 4-cut strip: 234x351 (2:3 exact)
    return _grid_slots(2, 4, 234, 351, gap_x=64, gap_y=24, top_y=142)


def _layout_8_contact_sheet() -> List[Tuple[int, int, int, int]]:
    # 4x2 Film contact sheet: 246x369 (2:3 exact)
    return _grid_slots(4, 2, 246, 369, gap_x=24, gap_y=42, top_y=430)


def _layout_9_grid() -> List[Tuple[int, int, int, int]]:
    # 3x3 Full portrait grid: 316x474 (2:3 exact)
    return _grid_slots(3, 3, 316, 474, gap_x=30, gap_y=26, top_y=144)


def _layout_10_vertical_strip() -> List[Tuple[int, int, int, int]]:
    # 2x5 Tall strip: 188x282 (2:3 exact)
    return _grid_slots(2, 5, 188, 282, gap_x=60, gap_y=18, top_y=142)


def _layout_10_panorama_sheet() -> List[Tuple[int, int, int, int]]:
    # 5x2 Panorama contact sheet: 200x300 (2:3 exact)
    return _grid_slots(5, 2, 200, 300, gap_x=20, gap_y=40, top_y=500)


# 10 layout specs per category (covers 4, 5, 6, 7, 8, 9, 10 photos)
LAYOUT_SCHEDULE: List[Tuple[int, str, Any]] = [
    (4, "2×2", _layout_4_classic),
    (4, "2×2", _layout_4_large),
    (5, "2+3", _layout_5_hero_trio),
    (6, "2×3", _layout_6_double_strip),
    (6, "3×2", _layout_6_studio_sheet),
    (7, "2+3+2", _layout_7_editorial),
    (8, "2×4", _layout_8_double_strip),
    (8, "4×2", _layout_8_contact_sheet),
    (9, "3×3", _layout_9_grid),
    (10, "2×5", _layout_10_vertical_strip),
]

LAYOUT_SCHEDULE_ALT10: List[Tuple[int, str, Any]] = [
    *LAYOUT_SCHEDULE[:9],
    (10, "5×2", _layout_10_panorama_sheet),
]


# ---------- Theme Palettes & Editorial Copy (10 palettes × 4 categories = 40 unique frames) ----------

THEME_CONFIGS: Dict[str, Dict[str, Any]] = {
    "daily": {
        "vn_name": "Ngày thường",
        "layout_schedule": LAYOUT_SCHEDULE,
        "palettes": [
            {"bg": "#FAF9F6", "fg": "#222222", "muted": "#7A7670", "accent": "#D5D0C6", "top": "LIFE 4 CUTS • SEOUL", "bot": "DAILY ARCHIVE 2026"},
            {"bg": "#EFECE4", "fg": "#24211E", "muted": "#7B746B", "accent": "#C9C0B3", "top": "WARM OAT STUDIO", "bot": "EVERYDAY MOMENTS"},
            {"bg": "#E9EFEA", "fg": "#1F3027", "muted": "#5E7166", "accent": "#B9CBBF", "top": "SOFT SAGE EDITION", "bot": "FRESH & MINIMAL"},
            {"bg": "#EAEFF5", "fg": "#1E2A38", "muted": "#627285", "accent": "#BAC8D8", "top": "MIST BLUE ARCHIVE", "bot": "CLEAN PORTRAIT"},
            {"bg": "#F6ECEE", "fg": "#382226", "muted": "#876A70", "accent": "#DEC4C9", "top": "DUSTY ROSE CUTS", "bot": "SOFT ROMANTIC"},
            {"bg": "#FFFFFF", "fg": "#1A1A1A", "muted": "#7A7670", "accent": "#DCD9D2", "top": "PURE GALLERY", "bot": "PHOTOBOOTH STUDIO"},
            {"bg": "#EDE6DA", "fg": "#2E261E", "muted": "#7D7265", "accent": "#C9BCA9", "top": "SAND LINEN PRESS", "bot": "TIMELESS STRIP"},
            {"bg": "#E8E7E4", "fg": "#232323", "muted": "#6E6D6A", "accent": "#C4C2BC", "top": "PEBBLE MONO", "bot": "MODERN CLASSIC"},
            {"bg": "#23201E", "fg": "#FAF8F5", "muted": "#B5AEA6", "accent": "#47413C", "top": "ESPRESSO NOIR", "bot": "STUDIO EDITION '26"},
            {"bg": "#18181A", "fg": "#FFFFFF", "muted": "#A1A1AA", "accent": "#3A3A40", "top": "BLACK LABEL", "bot": "MIDNIGHT LIFE4CUTS"},
        ],
    },
    "christmas": {
        "vn_name": "Giáng sinh",
        "layout_schedule": LAYOUT_SCHEDULE_ALT10,
        "palettes": [
            {"bg": "#8B1E2D", "fg": "#FFF8F0", "muted": "#F2C6CC", "accent": "#E8C07D", "top": "MERRY CHRISTMAS 2026", "bot": "WARM WINTER WISHES"},
            {"bg": "#1E4332", "fg": "#FAF7F0", "muted": "#BDD4C7", "accent": "#E6C782", "top": "PINE FOREST XMAS", "bot": "XMAS '26 • EDITION"},
            {"bg": "#F9F7F2", "fg": "#8B1E2D", "muted": "#4F6B5B", "accent": "#D8B376", "top": "SNOWY CREAM STUDIO", "bot": "MERRY CHRISTMAS 2026"},
            {"bg": "#E6F0FA", "fg": "#1B3B5A", "muted": "#5C7D9E", "accent": "#9AC0E3", "top": "ICE BLUE Y2K", "bot": "FROSTY XMAS '26"},
            {"bg": "#F5EFE0", "fg": "#3B2820", "muted": "#8B6F56", "accent": "#C89B54", "top": "CHAMPAGNE NOEL", "bot": "GOLDEN HOLIDAY"},
            {"bg": "#6E1D2A", "fg": "#FDF6EC", "muted": "#E4B9BF", "accent": "#DFB874", "top": "VELVET CRANBERRY", "bot": "SILENT NIGHT '26"},
            {"bg": "#E4EFEA", "fg": "#1E4332", "muted": "#587D6C", "accent": "#A6C4B5", "top": "FROSTED MINT", "bot": "WINTER MAGIC 2026"},
            {"bg": "#3B2822", "fg": "#FAF3E8", "muted": "#D4BCA8", "accent": "#D8A962", "top": "COCOA NOEL", "bot": "COZY CHRISTMAS"},
            {"bg": "#EAECEF", "fg": "#243040", "muted": "#687689", "accent": "#B4C0CE", "top": "SILVER FROST", "bot": "XMAS ARCHIVE '26"},
            {"bg": "#244F3C", "fg": "#FFFBF2", "muted": "#C2DBCE", "accent": "#E5C178", "top": "HOLLY & GOLD", "bot": "MERRY CHRISTMAS 2026"},
        ],
    },
    "tet": {
        "vn_name": "Tết",
        "layout_schedule": LAYOUT_SCHEDULE,
        "palettes": [
            {"bg": "#B91C1C", "fg": "#FFF6DE", "muted": "#F8CEB8", "accent": "#F2C96B", "top": "HAPPY NEW YEAR 2027", "bot": "TẾT ĐOÀN VIÊN"},
            {"bg": "#8E1919", "fg": "#FCEEC9", "muted": "#E8B7A5", "accent": "#E5B95C", "top": "CHÚC MỪNG NĂM MỚI", "bot": "XUÂN AN KHANG 2027"},
            {"bg": "#FDF7E7", "fg": "#9E1B1B", "muted": "#9B7A4B", "accent": "#D9A84E", "top": "GOLDEN IVORY TẾT", "bot": "HAPPY NEW YEAR 2027"},
            {"bg": "#FCECEF", "fg": "#8E2239", "muted": "#A86675", "accent": "#E79CB0", "top": "SẮC HOA ĐÀO", "bot": "TẾT ĐOÀN VIÊN 2027"},
            {"bg": "#E7F3EE", "fg": "#1D4D3D", "muted": "#5A8273", "accent": "#D6A74F", "top": "XUÂN XANH NGỌC", "bot": "VẠN SỰ NHƯ Ý"},
            {"bg": "#C89535", "fg": "#FFFDF7", "muted": "#FCEBC9", "accent": "#9E1B1B", "top": "HOÀNG KIM ĐÓN XUÂN", "bot": "HAPPY NEW YEAR 2027"},
            {"bg": "#FAF3E3", "fg": "#A61C1C", "muted": "#8C6F47", "accent": "#D8A54B", "top": "PHÚC LỘC THỌ", "bot": "TẾT SUM VẦY 2027"},
            {"bg": "#6B161A", "fg": "#FDECC8", "muted": "#E0B3AA", "accent": "#E6B95E", "top": "SƠN MÀI ĐỎ SON", "bot": "TẾT ĐOÀN VIÊN"},
            {"bg": "#FDF2DC", "fg": "#8C3B1A", "muted": "#A6764E", "accent": "#E6AE3E", "top": "SẮC MAI VÀNG", "bot": "XUÂN BÌNH AN 2027"},
            {"bg": "#DCECE5", "fg": "#1F4B3D", "muted": "#5C7D71", "accent": "#C93B3B", "top": "NGỌC BÍCH ĐẦU XUÂN", "bot": "HAPPY NEW YEAR 2027"},
        ],
    },
    "mid_autumn": {
        "vn_name": "Trung thu",
        "layout_schedule": LAYOUT_SCHEDULE_ALT10,
        "palettes": [
            {"bg": "#17223B", "fg": "#FDF3D7", "muted": "#A7B5D1", "accent": "#F2C14E", "top": "MID-AUTUMN 2026", "bot": "TRUNG THU ĐOÀN VIÊN"},
            {"bg": "#212D4E", "fg": "#FFF6DC", "muted": "#B0BEDB", "accent": "#F4C95D", "top": "FULL MOON NIGHT", "bot": "TRUNG THU 2026"},
            {"bg": "#B55233", "fg": "#FFF7EB", "muted": "#F2C9B8", "accent": "#F6D17A", "top": "ĐÈN LỒNG CAM ĐẤT", "bot": "MID-AUTUMN FESTIVAL"},
            {"bg": "#4A3224", "fg": "#FBF2E3", "muted": "#D4BEA8", "accent": "#E8B55D", "top": "NÂU GỖ ĐÊM TRĂNG", "bot": "TRUNG THU 2026"},
            {"bg": "#FCF6E8", "fg": "#24304B", "muted": "#857359", "accent": "#D99A36", "top": "MOONBEAM CREAM", "bot": "ĐÊM HỘI TRĂNG RẰM"},
            {"bg": "#D97724", "fg": "#FFFBF2", "muted": "#FCE0BF", "accent": "#FCE694", "top": "AMBER LANTERN", "bot": "MID-AUTUMN 2026"},
            {"bg": "#2A3347", "fg": "#FAF3E1", "muted": "#B5C0D4", "accent": "#EDC25E", "top": "TWILIGHT MOON", "bot": "TRUNG THU 2026"},
            {"bg": "#F4E4C1", "fg": "#4A3121", "muted": "#8A6D54", "accent": "#C96E2D", "top": "GOLDEN HARVEST", "bot": "MÙA TRĂNG TRÒN"},
            {"bg": "#8C422B", "fg": "#FDF5E6", "muted": "#E8C3B3", "accent": "#F3C969", "top": "AUTUMN CLAY", "bot": "MID-AUTUMN 2026"},
            {"bg": "#F7F1E3", "fg": "#1E2942", "muted": "#7C7465", "accent": "#D49B35", "top": "STARLIGHT IVORY", "bot": "TRUNG THU 2026"},
        ],
    },
}


# ---------- Font & Color Helpers ----------

def _hex_rgba(h: str, alpha: int = 255) -> Tuple[int, int, int, int]:
    c = h.strip().lstrip("#")
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), alpha)


def _load_font(size: int, bold: bool = False, serif: bool = False) -> ImageFont.ImageFont:
    if serif:
        # Times New Roman & DejaVu Serif have full Vietnamese Unicode diacritic coverage (Ế, Ầ, Ự, Đ...)
        candidates = [
            "C:/Windows/Fonts/timesbd.ttf" if bold else "C:/Windows/Fonts/times.ttf",
            "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf" if bold else "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
            "C:/Windows/Fonts/segoeuib.ttf" if bold else "C:/Windows/Fonts/segoeui.ttf",
        ]
    else:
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


# ---------- Crisp Minimalist Vector Motifs (drawn strictly in top/bottom safe margins) ----------

def _draw_4star(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, color: Tuple[int, int, int, int]) -> None:
    pts = []
    for i in range(8):
        ang = -math.pi / 2 + i * (math.pi / 4)
        rad = r if i % 2 == 0 else r * 0.28
        pts.append((cx + math.cos(ang) * rad, cy + math.sin(ang) * rad))
    draw.polygon(pts, fill=color)


def _draw_snowflake(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, color: Tuple[int, int, int, int]) -> None:
    w = max(2, int(round(r * 0.12)))
    for i in range(6):
        ang = i * (math.pi / 3)
        ex = cx + math.cos(ang) * r
        ey = cy + math.sin(ang) * r
        draw.line([(cx, cy), (ex, ey)], fill=color, width=w)
        # Small branch ticks
        bx = cx + math.cos(ang) * (r * 0.62)
        by = cy + math.sin(ang) * (r * 0.62)
        for sign in (-1, 1):
            tang = ang + sign * 0.65
            draw.line([(bx, by), (bx + math.cos(tang) * (r * 0.28), by + math.sin(tang) * (r * 0.28))], fill=color, width=max(1, w - 1))


def _draw_blossom(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, petal_col: Tuple[int, int, int, int], center_col: Tuple[int, int, int, int]) -> None:
    pr = r * 0.42
    dist = r * 0.48
    for i in range(5):
        ang = -math.pi / 2 + i * (2 * math.pi / 5)
        px = cx + math.cos(ang) * dist
        py = cy + math.sin(ang) * dist
        draw.ellipse([px - pr, py - pr, px + pr, py + pr], fill=petal_col)
    cr = r * 0.25
    draw.ellipse([cx - cr, cy - cr, cx + cr, cy + cr], fill=center_col)


def _draw_crescent_moon(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, moon_col: Tuple[int, int, int, int], bg_col: Tuple[int, int, int, int]) -> None:
    draw.ellipse([cx - r, cy - r, cx + r, cy + r], fill=moon_col)
    draw.ellipse([cx - r * 0.55, cy - r * 1.05, cx + r * 1.15, cy + r * 0.72], fill=bg_col)


def _draw_lantern(draw: ImageDraw.ImageDraw, cx: float, cy: float, r: float, col: Tuple[int, int, int, int], trim: Tuple[int, int, int, int]) -> None:
    # Minimalist geometric Mid-Autumn lantern
    draw.line([(cx, cy - r * 1.35), (cx, cy - r * 0.75)], fill=trim, width=2)
    draw.rounded_rectangle([cx - r * 0.75, cy - r * 0.72, cx + r * 0.75, cy + r * 0.72], radius=int(r * 0.55), outline=col, width=3)
    draw.line([(cx, cy - r * 0.72), (cx, cy + r * 0.72)], fill=trim, width=2)
    draw.rectangle([cx - r * 0.34, cy - r * 0.82, cx + r * 0.34, cy - r * 0.68], fill=trim)
    draw.rectangle([cx - r * 0.34, cy + r * 0.68, cx + r * 0.34, cy + r * 0.82], fill=trim)
    draw.line([(cx, cy + r * 0.82), (cx, cy + r * 1.28)], fill=col, width=2)


def _render_single_frame(
    category: str,
    idx_1based: int,
    palette: Dict[str, str],
    rects: List[Tuple[int, int, int, int]],
    layout_tag: str,
) -> Image.Image:
    """Render a crisp 1200x1800 RGBA PNG frame with transparent (alpha=0) exact-2:3 photo windows."""
    bg_col = _hex_rgba(palette["bg"], 255)
    fg_col = _hex_rgba(palette["fg"], 255)
    muted_col = _hex_rgba(palette["muted"], 255)
    accent_col = _hex_rgba(palette["accent"], 255)

    img = Image.new("RGBA", (OUT_W, OUT_H), bg_col)
    draw = ImageDraw.Draw(img)

    # Outer minimalist editorial frame hairline
    draw.rectangle([26, 26, OUT_W - 27, OUT_H - 27], outline=accent_col, width=2)

    # Compute exact top/bottom safe zones from rects so decorations NEVER overlap slots
    min_y = min(y for (_, y, _, _) in rects)
    max_y = max(y + sh for (_, y, _, sh) in rects)

    top_center_y = max(62, min_y // 2 + 6)
    bot_center_y = min(OUT_H - 76, max_y + (OUT_H - max_y) // 2)

    font_top = _load_font(26, bold=True, serif=False)
    font_bot_main = _load_font(42, bold=True, serif=True)
    font_bot_sub = _load_font(21, bold=False, serif=False)

    # Top header text
    draw.text((OUT_W // 2, top_center_y), palette["top"], fill=muted_col, font=font_top, anchor="mm")

    # Theme-specific minimalist vector accents in corners/margins
    if category == "daily":
        # Subtle Life4Cuts corner crop L-marks
        m = 46
        L = 22
        for (cx, cy, dx, dy) in [
            (m, m, 1, 1),
            (OUT_W - m, m, -1, 1),
            (m, OUT_H - m, 1, -1),
            (OUT_W - m, OUT_H - m, -1, -1),
        ]:
            draw.line([(cx, cy), (cx + dx * L, cy)], fill=accent_col, width=3)
            draw.line([(cx, cy), (cx, cy + dy * L)], fill=accent_col, width=3)
        draw.ellipse([OUT_W // 2 - 220, top_center_y - 4, OUT_W // 2 - 212, top_center_y + 4], fill=accent_col)
        draw.ellipse([OUT_W // 2 + 212, top_center_y - 4, OUT_W // 2 + 220, top_center_y + 4], fill=accent_col)

    elif category == "christmas":
        _draw_snowflake(draw, 94, top_center_y, 24, accent_col)
        _draw_snowflake(draw, OUT_W - 94, top_center_y, 24, accent_col)
        _draw_4star(draw, 152, top_center_y - 12, 11, fg_col)
        _draw_4star(draw, OUT_W - 152, top_center_y + 10, 11, fg_col)
        _draw_snowflake(draw, 108, bot_center_y, 26, accent_col)
        _draw_snowflake(draw, OUT_W - 108, bot_center_y, 26, accent_col)

    elif category == "tet":
        # Minimalist apricot/peach blossoms
        _draw_blossom(draw, 98, top_center_y, 24, accent_col, fg_col)
        _draw_blossom(draw, OUT_W - 98, top_center_y, 24, accent_col, fg_col)
        _draw_blossom(draw, 152, top_center_y + 10, 13, accent_col, fg_col)
        _draw_blossom(draw, OUT_W - 152, top_center_y - 10, 13, accent_col, fg_col)
        _draw_blossom(draw, 108, bot_center_y, 28, accent_col, fg_col)
        _draw_blossom(draw, OUT_W - 108, bot_center_y, 28, accent_col, fg_col)

    elif category == "mid_autumn":
        _draw_crescent_moon(draw, 98, top_center_y, 24, accent_col, bg_col)
        _draw_4star(draw, 146, top_center_y - 10, 12, accent_col)
        _draw_4star(draw, OUT_W - 146, top_center_y + 8, 10, accent_col)
        _draw_lantern(draw, OUT_W - 98, top_center_y, 20, accent_col, fg_col)
        _draw_4star(draw, 108, bot_center_y, 18, accent_col)
        _draw_4star(draw, OUT_W - 108, bot_center_y, 18, accent_col)

    # Bottom footer title + layout badge
    bot_space = OUT_H - max_y
    if bot_space >= 150:
        draw.text((OUT_W // 2, bot_center_y - 18), palette["bot"], fill=fg_col, font=font_bot_main, anchor="mm")
        sub_label = f"PHOTOBOOTH STUDIO  •  {len(rects)} CUTS ({layout_tag})  •  NO.{idx_1based:02d}"
        draw.text((OUT_W // 2, bot_center_y + 24), sub_label, fill=muted_col, font=font_bot_sub, anchor="mm")
    else:
        draw.text((OUT_W // 2, bot_center_y), palette["bot"], fill=fg_col, font=_load_font(34, bold=True, serif=True), anchor="mm")

    # Punch EVERY photo slot cleanly transparent (alpha = 0) + subtle hairline frame outside slot
    clear_box = Image.new("RGBA", (1, 1), (0, 0, 0, 0))
    for (x, y, sw, sh) in rects:
        # Outer thin border 2px outside the transparent hole so it frames photos cleanly
        draw.rectangle([x - 2, y - 2, x + sw + 1, y + sh + 1], outline=accent_col, width=2)
        # Paste pure transparent RGBA rectangle directly (replaces alpha to 0!)
        hole = clear_box.resize((sw, sh), Image.Resampling.NEAREST)
        img.paste(hole, (x, y))

    return img


def generate_and_seed_test_frames(
    force_regen: bool = False,
    upload_to_cloudinary: bool = False,
) -> List[Dict[str, Any]]:
    """
    Idempotently generate 40 test frames (10 × 4 categories, 1200x1800 RGBA PNG, exact 2:3 slots)
    into frames_assets/ (or Cloudinary when upload_to_cloudinary=True and configured)
    and upsert all 40 records into the database.
    """
    ensure_directories()
    init_db()
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)

    use_cloud = bool(upload_to_cloudinary and is_cloudinary_configured())
    seeded: List[Dict[str, Any]] = []

    for category, cfg in THEME_CONFIGS.items():
        vn_name = cfg["vn_name"]
        schedule = cfg["layout_schedule"]
        palettes = cfg["palettes"]

        for i in range(10):
            idx = i + 1
            shot_count, layout_tag, layout_fn = schedule[i]
            palette = palettes[i]
            rects = layout_fn()
            assert len(rects) == shot_count, f"Layout mismatch for {category} #{idx}"

            frame_id = f"tpl_{category}_{idx:02d}"
            filename = f"tpl_{category}_{idx:02d}.png"
            file_path = FRAMES_DIR / filename
            frame_name = f"{vn_name} {idx:02d} - {shot_count} ảnh"

            # Normalized 0..1 slots matching exact punched holes
            norm_slots = [
                {
                    "index": s_i + 1,
                    "x": round(x / float(OUT_W), 6),
                    "y": round(y / float(OUT_H), 6),
                    "w": round(sw / float(OUT_W), 6),
                    "h": round(sh / float(OUT_H), 6),
                    "border_radius": 0,
                }
                for s_i, (x, y, sw, sh) in enumerate(rects)
            ]

            if force_regen or not file_path.exists():
                img = _render_single_frame(category, idx, palette, rects, layout_tag)
                img.save(file_path, format="PNG", optimize=True)

            cloud_url: Optional[str] = None
            cloud_pid: Optional[str] = None
            if use_cloud:
                try:
                    up = upload_frame_png(file_path.read_bytes(), remove_green=False)
                    if up.get("storage") == "cloudinary":
                        cloud_url = up.get("image_url")
                        cloud_pid = up.get("cloudinary_public_id")
                except Exception:
                    cloud_url = None
                    cloud_pid = None

            rec = upsert_default_frame(
                frame_id=frame_id,
                name=frame_name,
                filename=filename,
                slots=norm_slots,
                bg_color=palette["bg"],
                width=OUT_W,
                height=OUT_H,
                price=0,
                is_premium=False,
                includes_video=(shot_count >= 6),
                category=category,
                image_url=cloud_url,
                cloudinary_public_id=cloud_pid,
            )
            seeded.append(rec)

    return seeded


def main() -> None:
    parser = argparse.ArgumentParser(description="Generate & seed 40 test photobooth frames (1200x1800 RGBA PNG)")
    parser.add_argument("--force-regen", action="store_true", help="Regenerate all 40 PNG files even if already present")
    parser.add_argument("--upload-cloudinary", action="store_true", help="Upload generated PNGs to Cloudinary if configured")
    args = parser.parse_args()

    results = generate_and_seed_test_frames(
        force_regen=args.force_regen,
        upload_to_cloudinary=args.upload_cloudinary,
    )
    by_cat: Dict[str, int] = {}
    for r in results:
        c = r.get("category", "daily")
        by_cat[c] = by_cat.get(c, 0) + 1
    print(f"Seeded {len(results)} test frames (1200x1800 RGBA PNG): {by_cat}")


if __name__ == "__main__":
    main()
