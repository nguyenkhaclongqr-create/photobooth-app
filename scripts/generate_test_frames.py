"""
Boutique Mall-Standard (300 DPI) Photobooth Frame Generator (HTML/CSS/SVG + Google Fonts -> Playwright)
& Idempotent Pure-Python Database Seeder for Render.

Print Standards (300 DPI, Safe Margin >= 35px on all 4 edges):
- 3 Strip frames per category: 600 × 1800 px (2×6 inch, format_type="strip_2x6")
    1. 2 photos (1×2) — 1:1 square (480×480)
    2. 3 photos (1×3) — 4:3 landscape (480×360)
    3. 4 photos (1×4) — 4:3 landscape (480×360, classic Life4Cuts strip)
- 7 Sheet frames per category: 1200 × 1800 px (4×6 inch, format_type="sheet_4x6")
    4. 4 photos (2×2) — 2:3 portrait (468×702)
    5. 5 photos (1 large + 4 small) — 2:3 portrait (Hero 528×792 + 4× 252×378)
    6. 6 photos (2×3) — 3:4 portrait (360×480)
    7. 7 photos (1 large + 6 small) — 3:4 portrait (Hero 420×560 + 6× 300×400)
    8. 8 photos (2×4) — 4:3 landscape (440×330)
    9. 9 photos (3×3) — 3:4 portrait (324×432)
   10. 10 photos (2×5) — 4:3 landscape (384×288)

4 categories × 10 frames = 40 frames (daily, christmas, tet, mid_autumn).
All photo windows are 100% transparent (alpha = 0) via inline SVG <mask> + Playwright `omit_background=True`.
Pure-Python `seed_test_frames_db()` requires ZERO Playwright on Render!
"""
from __future__ import annotations

import argparse
import html as html_lib
import os
import sys
from pathlib import Path
from typing import Any, Dict, List, Optional, Tuple

ROOT_DIR = Path(__file__).resolve().parent.parent
if str(ROOT_DIR) not in sys.path:
    sys.path.insert(0, str(ROOT_DIR))

from services.database import Frame, SessionLocal, get_db_setting, init_db, set_db_setting, upsert_default_frame
from services.storage import FRAMES_DIR, ensure_directories

ASSET_REVISION = "pw2026v4_qa40"
SAFE_MARGIN = 36  # >= 35px safe margin for all text, logos, borders & motifs


# ---------- Exact Mall-Standard Layouts (ALL gaps strictly 20-28px, slot ratio 0.66..1.36) ----------

def _grid(
    canvas_w: int, cols: int, rows: int, sw: int, sh: int, gap_x: int, gap_y: int, top_y: int
) -> List[Tuple[int, int, int, int]]:
    total_w = cols * sw + (cols - 1) * gap_x
    left_x = (canvas_w - total_w) // 2
    rects: List[Tuple[int, int, int, int]] = []
    for r in range(rows):
        for c in range(cols):
            rects.append((left_x + c * (sw + gap_x), top_y + r * (sh + gap_y), sw, sh))
    return rects


# --- 3 STRIP LAYOUTS (600 x 1800, format_type="strip_2x6", width ~500px, margin >= 50px inside 36px border) ---

def _strip_2_1x2() -> List[Tuple[int, int, int, int]]:
    # 2 photos (1x2), exact 1:1 (500x500), side margin = 50px, gap = 28px
    return _grid(600, 1, 2, 500, 500, gap_x=0, gap_y=28, top_y=248)


def _strip_3_1x3() -> List[Tuple[int, int, int, int]]:
    # 3 photos (1x3), exact 4:3 (500x375), side margin = 50px, gap = 26px
    return _grid(600, 1, 3, 500, 375, gap_x=0, gap_y=26, top_y=198)


def _strip_4_1x4() -> List[Tuple[int, int, int, int]]:
    # 4 photos (1x4), exact 4:3 (496x372) — classic Life4Cuts strip, side margin = 52px, gap = 20px
    return _grid(600, 1, 4, 496, 372, gap_x=0, gap_y=20, top_y=104)


# --- 7 SHEET LAYOUTS (1200 x 1800, format_type="sheet_4x6", ALL gaps strictly 20-28px) ---

def _sheet_4_2x2() -> List[Tuple[int, int, int, int]]:
    # 4 photos (2x2), exact 3:4 portrait (510x680), gap = 28x28, margin = 76px
    return _grid(1200, 2, 2, 510, 680, gap_x=28, gap_y=28, top_y=172)


def _sheet_5_hero_4small() -> List[Tuple[int, int, int, int]]:
    # 5 photos (1 large Hero + 4 small 2x2), ALL clean ~3:4 portrait (0.75-0.76), gaps = 24px
    # Hero: 528x704 (exact 3:4), Right 2x2: 4x 258x340 (0.759), 2*340 + 24 = 704 exact!
    # Total width = 528 + 24 + (2*258 + 24) = 1092 -> left = 54px (>= 35px safe!)
    left_x = 54
    top_y = 438
    hero = [(left_x, top_y, 528, 704)]
    rx0 = left_x + 528 + 24
    smalls = [
        (rx0, top_y, 258, 340),
        (rx0 + 258 + 24, top_y, 258, 340),
        (rx0, top_y + 340 + 24, 258, 340),
        (rx0 + 258 + 24, top_y + 340 + 24, 258, 340),
    ]
    return hero + smalls


def _sheet_6_2x3() -> List[Tuple[int, int, int, int]]:
    # 6 photos (2x3, 2 cols x 3 rows), clean 4:5 portrait (384x480 = 0.80), gap = 28x24
    return _grid(1200, 2, 3, 384, 480, gap_x=28, gap_y=24, top_y=138)


def _sheet_7_hero_6small() -> List[Tuple[int, int, int, int]]:
    # 7 photos (1 large Hero top-center + 6 small 3x2 below), ALL exact 3:4 portrait, ALL gaps = 24px!
    # Hero: 420x560 (3:4), Bottom 3x2: 6x 324x432 (3:4), total width = 1020 (left = 90px)
    hero = [((1200 - 420) // 2, 134, 420, 560)]
    bottom = _grid(1200, 3, 2, 324, 432, gap_x=24, gap_y=24, top_y=718)
    return hero + bottom


def _sheet_8_2x4() -> List[Tuple[int, int, int, int]]:
    # 8 photos (2x4, 2 wide cols x 4 rows), exact 4:3 landscape (488x366 = 1.333), gap = 26x20
    # Total width = 1002 (left = 99px), total height = 1524 (top = 118..1642)
    return _grid(1200, 2, 4, 488, 366, gap_x=26, gap_y=20, top_y=118)


def _sheet_9_3x3() -> List[Tuple[int, int, int, int]]:
    # 9 photos (3x3), exact 3:4 portrait (342x456), gap = 24x24, left = 63px
    return _grid(1200, 3, 3, 342, 456, gap_x=24, gap_y=24, top_y=164)


def _sheet_10_2x5() -> List[Tuple[int, int, int, int]]:
    # 10 photos (2x5, 2 cols x 5 rows), exact 4:3 landscape (388x291), gap = 26x20
    return _grid(1200, 2, 5, 388, 291, gap_x=26, gap_y=20, top_y=114)


# 10 standardized layouts per category: 3 strips (600x1800) + 7 sheets (1200x1800)
LAYOUT_SCHEDULE: List[Dict[str, Any]] = [
    {"shots": 2, "tag": "1×2", "w": 600, "h": 1800, "fmt": "strip_2x6", "fn": _strip_2_1x2},
    {"shots": 3, "tag": "1×3", "w": 600, "h": 1800, "fmt": "strip_2x6", "fn": _strip_3_1x3},
    {"shots": 4, "tag": "1×4", "w": 600, "h": 1800, "fmt": "strip_2x6", "fn": _strip_4_1x4},
    {"shots": 4, "tag": "2×2", "w": 1200, "h": 1800, "fmt": "sheet_4x6", "fn": _sheet_4_2x2},
    {"shots": 5, "tag": "1+4", "w": 1200, "h": 1800, "fmt": "sheet_4x6", "fn": _sheet_5_hero_4small},
    {"shots": 6, "tag": "2×3", "w": 1200, "h": 1800, "fmt": "sheet_4x6", "fn": _sheet_6_2x3},
    {"shots": 7, "tag": "1+6", "w": 1200, "h": 1800, "fmt": "sheet_4x6", "fn": _sheet_7_hero_6small},
    {"shots": 8, "tag": "2×4", "w": 1200, "h": 1800, "fmt": "sheet_4x6", "fn": _sheet_8_2x4},
    {"shots": 9, "tag": "3×3", "w": 1200, "h": 1800, "fmt": "sheet_4x6", "fn": _sheet_9_3x3},
    {"shots": 10, "tag": "2×5", "w": 1200, "h": 1800, "fmt": "sheet_4x6", "fn": _sheet_10_2x5},
]


# ---------- 40 Curated Luxury Styles (10 × 4 Categories) ----------

THEME_CONFIGS: Dict[str, Dict[str, Any]] = {
    "daily": {
        "vn_name": "Ngày thường",
        "styles": [
            {
                "bg_hex": "#FAF9F6",
                "bg_css": "radial-gradient(circle at 20% 10%, #FFFFFF 0%, #FAF8F3 58%, #F1ECE3 100%)",
                "fg": "#1F1E1C", "muted": "#7A756D", "accent": "#CFC8BC", "slot_border": "#DDD7CC",
                "rx": 6, "variant": "editorial_double",
                "kicker": "LIFE 4 CUTS", "title": "Daily Archive", "script": "everyday beauty", "year": "2026",
            },
            {
                "bg_hex": "#1B1B1D",
                "bg_css": "linear-gradient(180deg, #1E1E21 0%, #151517 50%, #1C1B1E 100%)",
                "fg": "#F5F2EB", "muted": "#A39E95", "accent": "#D49B54", "slot_border": "#3A3733",
                "rx": 0, "variant": "vintage_film",
                "kicker": "PORTRA 400 • 35MM", "title": "FILM STRIP", "script": "", "year": "ISO 400",
            },
            {
                "bg_hex": "#EFECE4",
                "bg_css": "linear-gradient(155deg, #F6F3EC 0%, #ECE7DC 52%, #E2DACB 100%)",
                "fg": "#24201B", "muted": "#7A7165", "accent": "#BFB5A4", "slot_border": "#C9C0B0",
                "rx": 4, "variant": "gallery_mat",
                "kicker": "SEOUL STUDIO", "title": "LIFE 4 CUTS", "script": "", "year": "2026",
            },
            {
                "bg_hex": "#EAF0EB",
                "bg_css": "radial-gradient(circle at 80% 18%, #F6FAF7 0%, #E7EFE8 58%, #DAE6DC 100%)",
                "fg": "#1E3026", "muted": "#5C7165", "accent": "#ACC2B3", "slot_border": "#BDD0C3",
                "rx": 12, "variant": "soft_matcha",
                "kicker": "SOFT MATCHA EDITION", "title": "Fresh & Minimal", "script": "seoul morning", "year": "2026",
            },
            {
                "bg_hex": "#F7ECEF",
                "bg_css": "radial-gradient(circle at 50% 0%, #FFF8FA 0%, #F6EAEF 60%, #ECDCE2 100%)",
                "fg": "#3B222A", "muted": "#8A6B74", "accent": "#D8B6C0", "slot_border": "#E0C2CB",
                "rx": 14, "variant": "romantic_blush",
                "kicker": "DUSTY ROSE ATELIER", "title": "Soft Romantic", "script": "with love", "year": "2026",
            },
            {
                "bg_hex": "#EBF0F6",
                "bg_css": "linear-gradient(170deg, #F5F8FC 0%, #E9EFF6 55%, #DCE5F0 100%)",
                "fg": "#1C2836", "muted": "#607286", "accent": "#B0C2D6", "slot_border": "#C1D0E0",
                "rx": 8, "variant": "editorial_double",
                "kicker": "COOL MIST GALLERY", "title": "CLEAN PORTRAIT", "script": "", "year": "ISSUE 06",
            },
            {
                "bg_hex": "#FFFFFF",
                "bg_css": "linear-gradient(180deg, #FFFFFF 0%, #FAF9F7 100%)",
                "fg": "#141414", "muted": "#73706B", "accent": "#222222", "slot_border": "#E5E2DC",
                "rx": 2, "variant": "magazine_spread",
                "kicker": "THE STUDIO MAGAZINE", "title": "MONOCHROME EDIT", "script": "", "year": "VOL. 07",
            },
            {
                "bg_hex": "#2A211C",
                "bg_css": "radial-gradient(circle at 25% 15%, #3B2E27 0%, #271E19 60%, #1C1511 100%)",
                "fg": "#FAF4EA", "muted": "#C4B5A5", "accent": "#C9A574", "slot_border": "#4D3E35",
                "rx": 8, "variant": "editorial_double",
                "kicker": "ESPRESSO ROAST STUDIO", "title": "Café & Polaroid", "script": "warm aroma", "year": "2026",
            },
            {
                "bg_hex": "#ECE5D9",
                "bg_css": "radial-gradient(circle at 80% 85%, #F7F2E9 0%, #EAE2D4 60%, #DFD5C3 100%)",
                "fg": "#2C241B", "muted": "#7C7061", "accent": "#BFA98E", "slot_border": "#CFC2AE",
                "rx": 6, "variant": "gallery_mat",
                "kicker": "SAND LINEN PRESS", "title": "TIMELESS CUTS", "script": "", "year": "NO.09",
            },
            {
                "bg_hex": "#161618",
                "bg_css": "radial-gradient(circle at 50% 15%, #26262A 0%, #151517 65%, #0F0F11 100%)",
                "fg": "#FFFFFF", "muted": "#9E9EA6", "accent": "#D4D4DC", "slot_border": "#36363C",
                "rx": 4, "variant": "vintage_film",
                "kicker": "BLACK LABEL • 35MM", "title": "MIDNIGHT STUDIO", "script": "", "year": "EDITION '26",
            },
        ],
    },
    "christmas": {
        "vn_name": "Giáng sinh",
        "styles": [
            {
                "bg_hex": "#7E1B28",
                "bg_css": "radial-gradient(circle at 50% 12%, #9E2637 0%, #7A1926 55%, #55101A 100%)",
                "fg": "#FFF8EE", "muted": "#F2C6CD", "accent": "#E8C37D", "slot_border": "#E5C17B",
                "rx": 8, "variant": "xmas_luxury",
                "kicker": "XMAS '26", "title": "MERRY CHRISTMAS", "script": "Warm & Merry", "year": "2026",
            },
            {
                "bg_hex": "#183D2D",
                "bg_css": "radial-gradient(circle at 20% 10%, #265943 0%, #173B2B 58%, #0E271C 100%)",
                "fg": "#FCF8EE", "muted": "#BCD5C6", "accent": "#E6C47A", "slot_border": "#DFBC72",
                "rx": 8, "variant": "xmas_pine",
                "kicker": "PINE & GOLD", "title": "XMAS '26", "script": "Peace & Joy", "year": "DEC 25",
            },
            {
                "bg_hex": "#FAF7F2",
                "bg_css": "radial-gradient(circle at 50% 0%, #FFFFFF 0%, #F9F5EE 60%, #EFE8DC 100%)",
                "fg": "#821D2A", "muted": "#506D5C", "accent": "#D4AE6A", "slot_border": "#DFC496",
                "rx": 10, "variant": "xmas_ribbon",
                "kicker": "SNOW STUDIO", "title": "XMAS '26", "script": "", "year": "2026",
            },
            {
                "bg_hex": "#DDECF9",
                "bg_css": "linear-gradient(145deg, #F5FAFF 0%, #D9EBF9 42%, #C3DDF5 74%, #E9F3FC 100%)",
                "fg": "#143152", "muted": "#4F7196", "accent": "#7EAAD6", "slot_border": "#FFFFFF",
                "rx": 14, "variant": "xmas_y2k_chrome",
                "kicker": "FROSTED CHROME • Y2K", "title": "XMAS '26", "script": "Ice Sparkle", "year": "WINTER",
            },
            {
                "bg_hex": "#F5EFE2",
                "bg_css": "radial-gradient(circle at 80% 15%, #FFFDF8 0%, #F4ECE0 58%, #E7DAC4 100%)",
                "fg": "#3B2820", "muted": "#876B52", "accent": "#C7994E", "slot_border": "#D6B47B",
                "rx": 8, "variant": "xmas_luxury",
                "kicker": "CHAMPAGNE NOEL", "title": "MERRY CHRISTMAS 2026", "script": "Golden Holiday", "year": "2026",
            },
            {
                "bg_hex": "#5E1522",
                "bg_css": "radial-gradient(circle at 50% 85%, #842032 0%, #591420 55%, #3B0B14 100%)",
                "fg": "#FDF6EC", "muted": "#E3B6BE", "accent": "#E4BF7B", "slot_border": "#D9B26C",
                "rx": 10, "variant": "xmas_ribbon",
                "kicker": "VELVET CRANBERRY", "title": "SILENT NIGHT", "script": "Merry & Bright", "year": "XMAS '26",
            },
            {
                "bg_hex": "#E3EFEA",
                "bg_css": "linear-gradient(160deg, #F2F9F6 0%, #DFEDE7 55%, #CEE2D9 100%)",
                "fg": "#1A3E2F", "muted": "#537969", "accent": "#98BCAE", "slot_border": "#FFFFFF",
                "rx": 10, "variant": "xmas_pine",
                "kicker": "FROSTED MINT STUDIO", "title": "WINTER MAGIC", "script": "Snowfall Wishes", "year": "2026",
            },
            {
                "bg_hex": "#33221C",
                "bg_css": "radial-gradient(circle at 30% 20%, #4A332A 0%, #31201A 60%, #201410 100%)",
                "fg": "#FBF3E8", "muted": "#D3B9A4", "accent": "#DDA95E", "slot_border": "#B88A4B",
                "rx": 8, "variant": "xmas_luxury",
                "kicker": "COZY COCOA & CINNAMON", "title": "WARM & MERRY", "script": "Christmas Eve", "year": "2026",
            },
            {
                "bg_hex": "#E8ECF1",
                "bg_css": "linear-gradient(150deg, #FFFFFF 0%, #E7ECF2 50%, #D5DEE8 100%)",
                "fg": "#1F2C3D", "muted": "#627387", "accent": "#9DB0C4", "slot_border": "#FFFFFF",
                "rx": 6, "variant": "xmas_y2k_chrome",
                "kicker": "SILVER FROST ARCHIVE", "title": "MERRY CHRISTMAS 2026", "script": "Snowflakes", "year": "'26",
            },
            {
                "bg_hex": "#214B39",
                "bg_css": "radial-gradient(circle at 50% 0%, #2F6850 0%, #1F4736 60%, #143024 100%)",
                "fg": "#FFFBF2", "muted": "#C2DBCE", "accent": "#EAC67C", "slot_border": "#E5BE71",
                "rx": 8, "variant": "xmas_pine",
                "kicker": "HOLLY & GOLD EDITION", "title": "MERRY CHRISTMAS 2026", "script": "", "year": "DEC",
            },
        ],
    },
    "tet": {
        "vn_name": "Tết",
        "styles": [
            {
                "bg_hex": "#A61919",
                "bg_css": "radial-gradient(circle at 50% 12%, #C92626 0%, #9E1717 55%, #710E0E 100%)",
                "fg": "#FFF5DB", "muted": "#F7CCA8", "accent": "#F2C96B", "slot_border": "#EBC062",
                "rx": 8, "variant": "tet_imperial",
                "kicker": "TẾT 2027", "title": "TẾT ĐOÀN VIÊN", "script": "Xuân An Khang", "year": "2027",
            },
            {
                "bg_hex": "#FDF7E8",
                "bg_css": "radial-gradient(circle at 50% 0%, #FFFFFF 0%, #FCF5E4 60%, #F2E5C9 100%)",
                "fg": "#9A1919", "muted": "#967443", "accent": "#D6A144", "slot_border": "#E0B96B",
                "rx": 10, "variant": "tet_mai_branch",
                "kicker": "XUÂN 2027", "title": "XUÂN AN KHANG", "script": "Tết Bình An", "year": "2027",
            },
            {
                "bg_hex": "#7D1418",
                "bg_css": "radial-gradient(circle at 20% 85%, #A31D22 0%, #781317 55%, #510B0E 100%)",
                "fg": "#FDEEC8", "muted": "#E8B7A5", "accent": "#E8BC5F", "slot_border": "#DEB054",
                "rx": 6, "variant": "tet_lantern",
                "kicker": "NEW YEAR 2027", "title": "TẾT ĐOÀN VIÊN", "script": "", "year": "2027",
            },
            {
                "bg_hex": "#FCECF0",
                "bg_css": "radial-gradient(circle at 80% 10%, #FFF9FB 0%, #FBEAEF 55%, #F2D7DF 100%)",
                "fg": "#8C1F38", "muted": "#A36070", "accent": "#E18CA3", "slot_border": "#E9A9BA",
                "rx": 14, "variant": "tet_peach",
                "kicker": "SẮC HOA ĐÀO • XUÂN 2027", "title": "TẾT ĐOÀN VIÊN", "script": "Đào Thắm Ngày Xuân", "year": "2027",
            },
            {
                "bg_hex": "#E3F1EB",
                "bg_css": "linear-gradient(155deg, #F3FAF7 0%, #E0EFE9 55%, #CDE3DA 100%)",
                "fg": "#184A3B", "muted": "#537C6D", "accent": "#D4A146", "slot_border": "#DFB86B",
                "rx": 10, "variant": "tet_imperial",
                "kicker": "NGỌC BÍCH ĐẦU XUÂN", "title": "HAPPY NEW YEAR 2027", "script": "Vạn Sự Như Ý", "year": "2027",
            },
            {
                "bg_hex": "#C28E2F",
                "bg_css": "linear-gradient(145deg, #DFB35C 0%, #C38E31 48%, #9B6C1D 100%)",
                "fg": "#FFFDF6", "muted": "#FCEBC9", "accent": "#8E1616", "slot_border": "#FFF2CC",
                "rx": 8, "variant": "tet_lantern",
                "kicker": "VÀNG ĐỒNG KIM LOẠI", "title": "HAPPY NEW YEAR 2027", "script": "Phát Tài Phát Lộc", "year": "2027",
            },
            {
                "bg_hex": "#FAF2E1",
                "bg_css": "radial-gradient(circle at 20% 20%, #FFFDF8 0%, #F9F0DD 60%, #EDE0C4 100%)",
                "fg": "#A31A1A", "muted": "#8A6C44", "accent": "#D49E42", "slot_border": "#DBB366",
                "rx": 8, "variant": "tet_mai_branch",
                "kicker": "PHÚC • LỘC • THỌ", "title": "TẾT SUM VẦY", "script": "Sum Họp Bên Nhau", "year": "2027",
            },
            {
                "bg_hex": "#611217",
                "bg_css": "radial-gradient(circle at 50% 15%, #841A21 0%, #5E1116 60%, #3E090D 100%)",
                "fg": "#FDEBC5", "muted": "#DFB0A6", "accent": "#E8BC5D", "slot_border": "#D9AC4F",
                "rx": 6, "variant": "tet_imperial",
                "kicker": "SƠN MÀI ĐỎ SON", "title": "TẾT ĐOÀN VIÊN", "script": "Chúc Mừng Năm Mới", "year": "2027",
            },
            {
                "bg_hex": "#FDF1DA",
                "bg_css": "linear-gradient(170deg, #FFFBF0 0%, #FBF0D6 55%, #F2DFB5 100%)",
                "fg": "#8A3615", "muted": "#A27148", "accent": "#E0A432", "slot_border": "#E5B756",
                "rx": 10, "variant": "tet_mai_branch",
                "kicker": "SẮC MAI VÀNG RỰC RỠ", "title": "XUÂN AN KHANG", "script": "May Mắn Đủ Đầy", "year": "2027",
            },
            {
                "bg_hex": "#D7EAE2",
                "bg_css": "radial-gradient(circle at 80% 80%, #ECF7F2 0%, #D5E8E0 58%, #C0DCD0 100%)",
                "fg": "#1A4639", "muted": "#55796D", "accent": "#BE2E2E", "slot_border": "#D9A852",
                "rx": 8, "variant": "tet_lantern",
                "kicker": "XUÂN XANH NGỌC BÍCH", "title": "HAPPY NEW YEAR 2027", "script": "", "year": "2027",
            },
        ],
    },
    "mid_autumn": {
        "vn_name": "Trung thu",
        "styles": [
            {
                "bg_hex": "#16203A",
                "bg_css": "radial-gradient(circle at 50% 10%, #263866 0%, #16213D 55%, #0D1426 100%)",
                "fg": "#FDF2D3", "muted": "#A7B7D6", "accent": "#F5C656", "slot_border": "#E5BA54",
                "rx": 10, "variant": "moon_indigo",
                "kicker": "MID-AUTUMN", "title": "TRUNG THU", "script": "Đêm Hội Trăng Rằm", "year": "2026",
            },
            {
                "bg_hex": "#AE4C2E",
                "bg_css": "radial-gradient(circle at 50% 15%, #CB603D 0%, #A9482B 58%, #7E321B 100%)",
                "fg": "#FFF7EB", "muted": "#F2C7B5", "accent": "#F8D27C", "slot_border": "#F0C66E",
                "rx": 10, "variant": "moon_lantern",
                "kicker": "TRUNG THU", "title": "MID-AUTUMN 2026", "script": "Ánh Trăng Ấm Áp", "year": "2026",
            },
            {
                "bg_hex": "#FCF5E6",
                "bg_css": "radial-gradient(circle at 50% 0%, #FFFFFF 0%, #FBF3E2 60%, #F0E2C5 100%)",
                "fg": "#212E4B", "muted": "#826F53", "accent": "#D89A34", "slot_border": "#E1B86B",
                "rx": 10, "variant": "moon_cloud",
                "kicker": "FULL MOON", "title": "TRUNG THU", "script": "", "year": "2026",
            },
            {
                "bg_hex": "#1E2B4D",
                "bg_css": "radial-gradient(circle at 82% 12%, #314578 0%, #1D2A4A 58%, #111A30 100%)",
                "fg": "#FFF6DC", "muted": "#B0C0DE", "accent": "#F6CC63", "slot_border": "#E6BE5C",
                "rx": 8, "variant": "moon_lantern",
                "kicker": "FULL MOON NIGHT", "title": "MID-AUTUMN 2026", "script": "Mùa Trăng Đoàn Viên", "year": "2026",
            },
            {
                "bg_hex": "#452D20",
                "bg_css": "radial-gradient(circle at 25% 15%, #61412F 0%, #432B1E 58%, #2B1A12 100%)",
                "fg": "#FCF2E2", "muted": "#D3BCA5", "accent": "#EBB85E", "slot_border": "#C99B50",
                "rx": 8, "variant": "moon_cloud",
                "kicker": "NÂU GỖ TRẦM ẤM", "title": "TRUNG THU 2026", "script": "Đêm Trăng Thanh", "year": "2026",
            },
            {
                "bg_hex": "#D47321",
                "bg_css": "linear-gradient(155deg, #E8903A 0%, #CE6D1D 52%, #A65011 100%)",
                "fg": "#FFFBF2", "muted": "#FCE0BF", "accent": "#FDE99B", "slot_border": "#F8D77E",
                "rx": 10, "variant": "moon_lantern",
                "kicker": "MẬT ONG & ĐÈN LỒNG", "title": "MID-AUTUMN 2026", "script": "Rước Đèn Tháng Tám", "year": "2026",
            },
            {
                "bg_hex": "#252E42",
                "bg_css": "linear-gradient(175deg, #323F5C 0%, #232C40 55%, #161D2C 100%)",
                "fg": "#FAF2E0", "muted": "#B5C1D6", "accent": "#F0C562", "slot_border": "#D9B258",
                "rx": 8, "variant": "moon_indigo",
                "kicker": "TWILIGHT STARLIGHT", "title": "TRUNG THU", "script": "Under the Full Moon", "year": "2026",
            },
            {
                "bg_hex": "#F3E2BE",
                "bg_css": "radial-gradient(circle at 80% 20%, #FCF3DE 0%, #F2DFB8 58%, #E4CA96 100%)",
                "fg": "#472E1E", "muted": "#876950", "accent": "#C46627", "slot_border": "#D49B54",
                "rx": 10, "variant": "moon_cloud",
                "kicker": "VÀNG TRĂNG MẬT ONG", "title": "MÙA TRĂNG TRÒN", "script": "Trọn Vẹn Sum Vầy", "year": "2026",
            },
            {
                "bg_hex": "#853C26",
                "bg_css": "radial-gradient(circle at 50% 85%, #A64E33 0%, #803924 58%, #5A2515 100%)",
                "fg": "#FDF4E5", "muted": "#E8C1B0", "accent": "#F4CA69", "slot_border": "#E3B85B",
                "rx": 8, "variant": "moon_lantern",
                "kicker": "AUTUMN CLAY EDITION", "title": "MID-AUTUMN 2026", "script": "Trung Thu Ấm Áp", "year": "2026",
            },
            {
                "bg_hex": "#F7F0E1",
                "bg_css": "radial-gradient(circle at 20% 80%, #FFFDF8 0%, #F6EFE0 60%, #EAE0CA 100%)",
                "fg": "#1C2842", "muted": "#7A7162", "accent": "#D49833", "slot_border": "#DFB86B",
                "rx": 10, "variant": "moon_indigo",
                "kicker": "STARLIGHT IVORY", "title": "TRUNG THU 2026", "script": "", "year": "2026",
            },
        ],
    },
}


# ---------- Crisp Inline SVG Illustrations (Respecting Safe Margin >= 35px) ----------

def _svg_snowflake(cx: float, cy: float, r: float, color: str) -> str:
    lines = []
    for deg in (0, 60, 120):
        lines.append(
            f'<g transform="translate({cx},{cy}) rotate({deg})">'
            f'<line x1="0" y1="{-r}" x2="0" y2="{r}" stroke="{color}" stroke-width="2.1" stroke-linecap="round"/>'
            f'<polyline points="{-r*0.26},{-r*0.64} 0,{-r*0.44} {r*0.26},{-r*0.64}" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>'
            f'<polyline points="{-r*0.26},{r*0.64} 0,{r*0.44} {r*0.26},{r*0.64}" fill="none" stroke="{color}" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round"/>'
            f'</g>'
        )
    lines.append(f'<circle cx="{cx}" cy="{cy}" r="{r*0.14}" fill="{color}"/>')
    return "".join(lines)


def _svg_sparkle(cx: float, cy: float, r: float, color: str) -> str:
    return (
        f'<path d="M {cx} {cy-r} Q {cx} {cy} {cx+r} {cy} '
        f'Q {cx} {cy} {cx} {cy+r} Q {cx} {cy} {cx-r} {cy} '
        f'Q {cx} {cy} {cx} {cy-r} Z" fill="{color}"/>'
    )


def _svg_ribbon_bow(cx: float, cy: float, s: float, color: str) -> str:
    return (
        f'<g transform="translate({cx},{cy}) scale({s})" fill="none" stroke="{color}" stroke-width="2.4" stroke-linecap="round" stroke-linejoin="round">'
        f'<path d="M 0 0 C -18 -18, -36 -8, -28 8 C -22 18, -8 8, 0 0 Z" fill="{color}" fill-opacity="0.18"/>'
        f'<path d="M 0 0 C 18 -18, 36 -8, 28 8 C 22 18, 8 8, 0 0 Z" fill="{color}" fill-opacity="0.18"/>'
        f'<path d="M -4 4 C -12 16, -18 26, -24 34"/>'
        f'<path d="M 4 4 C 12 16, 18 26, 24 34"/>'
        f'<circle cx="0" cy="0" r="5" fill="{color}"/>'
        f'</g>'
    )


def _svg_blossom(cx: float, cy: float, r: float, petal: str, center: str) -> str:
    petals = []
    for deg in (0, 72, 144, 216, 288):
        petals.append(
            f'<ellipse cx="0" cy="{-r*0.52}" rx="{r*0.33}" ry="{r*0.44}" fill="{petal}" transform="translate({cx},{cy}) rotate({deg})"/>'
        )
    petals.append(f'<circle cx="{cx}" cy="{cy}" r="{r*0.24}" fill="{center}"/>')
    return "".join(petals)


def _svg_blossom_branch(x: float, y: float, flip: bool, scale: float, branch_col: str, petal_col: str, center_col: str) -> str:
    sx = -scale if flip else scale
    return (
        f'<g transform="translate({x},{y}) scale({sx},{scale})">'
        f'<path d="M 0 12 Q 32 -4, 78 6 Q 104 12, 126 0" fill="none" stroke="{branch_col}" stroke-width="2.4" stroke-linecap="round" opacity="0.72"/>'
        f'<path d="M 42 3 Q 56 -14, 72 -18" fill="none" stroke="{branch_col}" stroke-width="1.9" stroke-linecap="round" opacity="0.65"/>'
        f'{_svg_blossom(28, 4, 16, petal_col, center_col)}'
        f'{_svg_blossom(72, -14, 12, petal_col, center_col)}'
        f'{_svg_blossom(104, 6, 14, petal_col, center_col)}'
        f'<circle cx="128" cy="-1" r="4" fill="{petal_col}"/>'
        f'</g>'
    )


def _svg_lantern(cx: float, cy: float, s: float, body_col: str, trim_col: str) -> str:
    return (
        f'<g transform="translate({cx},{cy}) scale({s})">'
        f'<line x1="0" y1="-30" x2="0" y2="-16" stroke="{trim_col}" stroke-width="2"/>'
        f'<rect x="-7" y="-17" width="14" height="5" rx="2" fill="{trim_col}"/>'
        f'<ellipse cx="0" cy="0" rx="16" ry="14" fill="{body_col}" fill-opacity="0.22" stroke="{body_col}" stroke-width="2.2"/>'
        f'<ellipse cx="0" cy="0" rx="8" ry="14" fill="none" stroke="{trim_col}" stroke-width="1.3" opacity="0.85"/>'
        f'<line x1="0" y1="-14" x2="0" y2="14" stroke="{trim_col}" stroke-width="1.3" opacity="0.85"/>'
        f'<rect x="-7" y="13" width="14" height="5" rx="2" fill="{trim_col}"/>'
        f'<line x1="0" y1="18" x2="0" y2="30" stroke="{body_col}" stroke-width="2" stroke-linecap="round"/>'
        f'</g>'
    )


def _svg_full_moon_cloud(cx: float, cy: float, r: float, moon_col: str, cloud_col: str) -> str:
    return (
        f'<g transform="translate({cx},{cy})">'
        f'<circle cx="0" cy="0" r="{r*1.42}" fill="{moon_col}" opacity="0.16"/>'
        f'<circle cx="0" cy="0" r="{r}" fill="{moon_col}"/>'
        f'<path d="M {-r*1.25} {r*0.56} Q {-r*0.75} {r*0.18} {-r*0.18} {r*0.42} '
        f'Q {r*0.38} {r*0.08} {r*1.05} {r*0.44} Q {r*1.45} {r*0.46} {r*1.45} {r*0.70} '
        f'L {-r*1.25} {r*0.70} Z" fill="{cloud_col}" opacity="0.88"/>'
        f'</g>'
    )


def _svg_asian_corners(cw: int, ch: int, color: str) -> str:
    m = 42  # >= 35px safe margin
    parts = []
    for (tx, ty, sx, sy) in [
        (m, m, 1, 1),
        (cw - m, m, -1, 1),
        (m, ch - m, 1, -1),
        (cw - m, ch - m, -1, -1),
    ]:
        parts.append(
            f'<g transform="translate({tx},{ty}) scale({sx},{sy})" fill="none" stroke="{color}" stroke-width="1.9">'
            f'<path d="M 0 32 L 0 0 L 32 0"/>'
            f'<path d="M 9 23 L 9 9 L 23 9"/>'
            f'<rect x="9" y="9" width="7" height="7" fill="{color}" fill-opacity="0.28"/>'
            f'</g>'
        )
    return "".join(parts)


def _svg_film_sprockets(cw: int, ch: int, color: str) -> str:
    # Positioned strictly >= 36px from outer edge and completely outside photo slots
    is_strip = cw <= 700
    w_hole = 8 if is_strip else 18
    h_hole = 18 if is_strip else 28
    x_l = 36
    x_r = cw - 36 - w_hole
    holes = []
    for y in range(60, ch - 60, 56):
        holes.append(f'<rect x="{x_l}" y="{y}" width="{w_hole}" height="{h_hole}" rx="3" fill="{color}" opacity="0.24"/>')
        holes.append(f'<rect x="{x_r}" y="{y}" width="{w_hole}" height="{h_hole}" rx="3" fill="{color}" opacity="0.24"/>')
    return "".join(holes)


def _build_theme_decor_svg(
    category: str, cw: int, ch: int, st: Dict[str, Any], top_cy: int, bot_cy: int
) -> str:
    is_strip = cw <= 700
    accent = st["accent"]
    fg = st["fg"]
    bg_hex = st["bg_hex"]
    variant = st["variant"]

    m_out = 36  # Strictly >= 35px safe margin!
    m_in = 46
    side_icon_x = 76 if is_strip else 108
    icon_scale = 0.72 if is_strip else 1.0

    items: List[str] = []

    if variant == "vintage_film":
        items.append(_svg_film_sprockets(cw, ch, "#FFFFFF"))
        line_x = 47 if is_strip else 62
        items.append(f'<line x1="{line_x}" y1="{m_out}" x2="{line_x}" y2="{ch-m_out}" stroke="{accent}" stroke-width="1.2" opacity="0.45"/>')
        items.append(f'<line x1="{cw-line_x}" y1="{m_out}" x2="{cw-line_x}" y2="{ch-m_out}" stroke="{accent}" stroke-width="1.2" opacity="0.45"/>')
    elif category == "daily":
        items.append(f'<rect x="{m_out}" y="{m_out}" width="{cw-2*m_out}" height="{ch-2*m_out}" rx="10" fill="none" stroke="{accent}" stroke-width="1.6" opacity="0.85"/>')
        items.append(f'<rect x="{m_in}" y="{m_in}" width="{cw-2*m_in}" height="{ch-2*m_in}" rx="6" fill="none" stroke="{accent}" stroke-width="0.9" opacity="0.45"/>')
        if variant in ("romantic_blush", "soft_matcha"):
            items.append(_svg_sparkle(side_icon_x, top_cy, 11 * icon_scale, accent))
            items.append(_svg_sparkle(cw - side_icon_x, top_cy, 11 * icon_scale, accent))
            items.append(_svg_sparkle(side_icon_x, bot_cy, 13 * icon_scale, accent))
            items.append(_svg_sparkle(cw - side_icon_x, bot_cy, 13 * icon_scale, accent))
        else:
            for (cx, cy) in [(side_icon_x, top_cy), (cw - side_icon_x, top_cy)]:
                items.append(f'<line x1="{cx-9}" y1="{cy}" x2="{cx+9}" y2="{cy}" stroke="{accent}" stroke-width="1.4"/>')
                items.append(f'<line x1="{cx}" y1="{cy-9}" x2="{cx}" y2="{cy+9}" stroke="{accent}" stroke-width="1.4"/>')

    elif category == "christmas":
        items.append(f'<rect x="{m_out}" y="{m_out}" width="{cw-2*m_out}" height="{ch-2*m_out}" rx="12" fill="none" stroke="{accent}" stroke-width="2" opacity="0.85"/>')
        items.append(f'<rect x="{m_in}" y="{m_in}" width="{cw-2*m_in}" height="{ch-2*m_in}" rx="8" fill="none" stroke="{accent}" stroke-width="1" stroke-dasharray="4 6" opacity="0.55"/>')
        items.append(_svg_snowflake(side_icon_x, top_cy, 22 * icon_scale, accent))
        items.append(_svg_snowflake(cw - side_icon_x, top_cy, 22 * icon_scale, accent))
        if not is_strip:
            items.append(_svg_sparkle(side_icon_x + 54, top_cy - 12, 9, fg))
            items.append(_svg_sparkle(cw - side_icon_x - 54, top_cy + 10, 9, fg))
        if variant == "xmas_ribbon":
            items.append(_svg_ribbon_bow(side_icon_x, bot_cy, 0.85 * icon_scale, accent))
            items.append(_svg_ribbon_bow(cw - side_icon_x, bot_cy, 0.85 * icon_scale, accent))
        else:
            items.append(_svg_snowflake(side_icon_x, bot_cy, 23 * icon_scale, accent))
            items.append(_svg_snowflake(cw - side_icon_x, bot_cy, 23 * icon_scale, accent))

    elif category == "tet":
        items.append(f'<rect x="{m_out}" y="{m_out}" width="{cw-2*m_out}" height="{ch-2*m_out}" rx="8" fill="none" stroke="{accent}" stroke-width="2.1" opacity="0.9"/>')
        items.append(_svg_asian_corners(cw, ch, accent))
        if variant == "tet_lantern" or is_strip:
            items.append(_svg_blossom(side_icon_x, top_cy, 18 * icon_scale, accent, fg))
            items.append(_svg_blossom(cw - side_icon_x, top_cy, 18 * icon_scale, accent, fg))
            if not is_strip:
                items.append(_svg_lantern(side_icon_x + 48, top_cy + 4, 0.85, accent, fg))
                items.append(_svg_lantern(cw - side_icon_x - 48, top_cy + 4, 0.85, accent, fg))
            items.append(_svg_blossom(side_icon_x, bot_cy, 20 * icon_scale, accent, fg))
            items.append(_svg_blossom(cw - side_icon_x, bot_cy, 20 * icon_scale, accent, fg))
        else:
            items.append(_svg_blossom_branch(72, top_cy - 6, False, 0.95, fg, accent, fg))
            items.append(_svg_blossom_branch(cw - 72, top_cy - 6, True, 0.95, fg, accent, fg))
            items.append(_svg_blossom(side_icon_x, bot_cy, 22, accent, fg))
            items.append(_svg_blossom(cw - side_icon_x, bot_cy, 22, accent, fg))

    elif category == "mid_autumn":
        items.append(f'<rect x="{m_out}" y="{m_out}" width="{cw-2*m_out}" height="{ch-2*m_out}" rx="12" fill="none" stroke="{accent}" stroke-width="1.8" opacity="0.82"/>')
        items.append(f'<rect x="{m_in}" y="{m_in}" width="{cw-2*m_in}" height="{ch-2*m_in}" rx="8" fill="none" stroke="{accent}" stroke-width="0.9" opacity="0.42"/>')
        items.append(_svg_full_moon_cloud(side_icon_x, top_cy, 19 * icon_scale, accent, bg_hex))
        items.append(_svg_lantern(cw - side_icon_x, top_cy + 2, 0.85 * icon_scale, accent, fg))
        items.append(_svg_sparkle(side_icon_x, bot_cy, 16 * icon_scale, accent))
        items.append(_svg_sparkle(cw - side_icon_x, bot_cy, 16 * icon_scale, accent))

    return "".join(items)


def _build_frame_html(
    category: str,
    cw: int,
    ch: int,
    st: Dict[str, Any],
    rects: List[Tuple[int, int, int, int]],
    layout_tag: str,
) -> str:
    is_strip = cw <= 700
    rx = int(st.get("rx", 8))
    min_y = min(y for (_, y, _, _) in rects)
    max_y = max(y + sh for (_, y, _, sh) in rects)

    # Swap styles 5 and 8 so Soft Romantic is an iconic 8-cut 2x4 frame as well!
    # Strictly respect Safe Margin >= 36px for top header & bottom footer AND keep icons completely outside slots!
    top_cy = max(SAFE_MARGIN + 24, min(min_y - 26, min_y // 2 + 12))
    bot_space = ch - max_y
    bot_cy = min(ch - SAFE_MARGIN - 44, max(max_y + 36, max_y + bot_space // 2))

    cutout_rects = "\n".join(
        f'<rect x="{x}" y="{y}" width="{w}" height="{h}" rx="{rx}" ry="{rx}" fill="black" />'
        for (x, y, w, h) in rects
    )

    slot_outlines = []
    for i, (x, y, w, h) in enumerate(rects, 1):
        slot_outlines.append(
            f'<rect x="{x-1}" y="{y-1}" width="{w+2}" height="{h+2}" rx="{rx+1}" ry="{rx+1}" '
            f'fill="none" stroke="{st["slot_border"]}" stroke-width="2" />'
        )
        if st["variant"] == "vintage_film":
            slot_outlines.append(
                f'<text x="{x+w-4}" y="{y-6}" text-anchor="end" fill="{st["accent"]}" '
                f'font-family="Plus Jakarta Sans, sans-serif" font-size="12" font-weight="700" letter-spacing="1.4">{i:02d}A</text>'
            )

    decor_svg = _build_theme_decor_svg(category, cw, ch, st, top_cy, bot_cy)

    kicker = html_lib.escape(st["kicker"])
    title = html_lib.escape(st["title"])
    script_txt = html_lib.escape(st.get("script") or "")
    fmt_label = "2×6 STRIP" if is_strip else "4×6 STUDIO"
    meta_line = html_lib.escape(f"{fmt_label}  •  {len(rects)} CUTS ({layout_tag})  •  {st['year']}")

    title_font = "'Playfair Display', Georgia, serif"
    if category == "daily" and st["variant"] in ("gallery_mat", "magazine_spread"):
        title_font = "'Cormorant Garamond', 'Playfair Display', serif"

    if is_strip:
        header_side = 104
        header_fs = "15px"
        footer_side = 56
        title_fs = "34px" if bot_space >= 200 else "28px"
        meta_fs = "11.5px"
        script_fs = "25px"
    else:
        header_side = 150
        header_fs = "21px"
        footer_side = 150
        title_fs = "46px" if bot_space >= 170 else "34px"
        meta_fs = "15.5px"
        script_fs = "30px"

    script_block = (
        f'<div class="bot-script">{script_txt}</div>'
        if (script_txt and bot_space >= 180)
        else ""
    )

    return f"""<!DOCTYPE html>
<html lang="vi">
<head>
  <meta charset="UTF-8" />
  <link rel="preconnect" href="https://fonts.googleapis.com" />
  <link rel="preconnect" href="https://fonts.gstatic.com" crossorigin />
  <link href="https://fonts.googleapis.com/css2?family=Be+Vietnam+Pro:wght@400;500;600;700&family=Cormorant+Garamond:ital,wght@0,600;0,700;1,600&family=Dancing+Script:wght@600;700&family=Playfair+Display:ital,wght@0,600;0,700;1,600&family=Plus+Jakarta+Sans:wght@500;600;700&display=swap" rel="stylesheet" />
  <style>
    * {{ box-sizing: border-box; margin: 0; padding: 0; }}
    html, body {{
      width: {cw}px;
      height: {ch}px;
      overflow: hidden;
      background: transparent !important;
    }}
    .stage {{
      position: relative;
      width: {cw}px;
      height: {ch}px;
      background: transparent;
    }}
    .masked-surface {{
      position: absolute;
      inset: 0;
      background: {st["bg_css"]};
      mask: url(#slotCutouts);
      -webkit-mask: url(#slotCutouts);
    }}
    .grain-layer {{
      position: absolute;
      inset: 0;
      opacity: 0.046;
      mix-blend-mode: multiply;
      pointer-events: none;
    }}
    .top-header {{
      position: absolute;
      left: {header_side}px;
      right: {header_side}px;
      top: {top_cy - 20}px;
      height: 40px;
      display: flex;
      align-items: center;
      justify-content: center;
      font-family: 'Be Vietnam Pro', 'Plus Jakarta Sans', sans-serif;
      font-size: {header_fs};
      font-weight: 700;
      letter-spacing: 0.20em;
      color: {st["muted"]};
      text-transform: uppercase;
      white-space: nowrap;
    }}
    .bot-footer {{
      position: absolute;
      left: {footer_side}px;
      right: {footer_side}px;
      top: {max_y + 8}px;
      bottom: {SAFE_MARGIN + 8}px;
      display: flex;
      flex-direction: column;
      align-items: center;
      justify-content: center;
      gap: 4px;
      text-align: center;
    }}
    .bot-script {{
      font-family: 'Dancing Script', cursive;
      font-size: {script_fs};
      font-weight: 600;
      color: {st["accent"]};
      line-height: 1.05;
    }}
    .bot-title {{
      font-family: {title_font};
      font-size: {title_fs};
      font-weight: 700;
      letter-spacing: 0.04em;
      color: {st["fg"]};
      line-height: 1.12;
    }}
    .bot-meta {{
      font-family: 'Be Vietnam Pro', 'Plus Jakarta Sans', sans-serif;
      font-size: {meta_fs};
      font-weight: 600;
      letter-spacing: 0.16em;
      color: {st["muted"]};
      margin-top: 4px;
      text-transform: uppercase;
    }}
    .svg-overlay {{
      position: absolute;
      inset: 0;
      width: {cw}px;
      height: {ch}px;
      pointer-events: none;
    }}
  </style>
</head>
<body>
  <div class="stage">
    <svg width="0" height="0" style="position:absolute;">
      <defs>
        <mask id="slotCutouts" maskUnits="userSpaceOnUse" x="0" y="0" width="{cw}" height="{ch}">
          <rect x="0" y="0" width="{cw}" height="{ch}" fill="white" />
          {cutout_rects}
        </mask>
        <filter id="paperNoise">
          <feTurbulence type="fractalNoise" baseFrequency="0.82" numOctaves="3" stitchTiles="stitch" />
        </filter>
      </defs>
    </svg>

    <div class="masked-surface">
      <svg class="grain-layer" width="{cw}" height="{ch}">
        <rect width="100%" height="100%" filter="url(#paperNoise)" />
      </svg>
      <svg class="svg-overlay" viewBox="0 0 {cw} {ch}">
        {decor_svg}
      </svg>
      <div class="top-header">{kicker}</div>
      <div class="bot-footer">
        {script_block}
        <div class="bot-title">{title}</div>
        <div class="bot-meta">{meta_line}</div>
      </div>
    </div>

    <svg class="svg-overlay" viewBox="0 0 {cw} {ch}">
      {"".join(slot_outlines)}
    </svg>
  </div>
</body>
</html>"""


# ---------- Manifest Builder (Shared by Playwright Renderer & Pure-Python DB Seeder) ----------

def build_40_frame_specs() -> List[Dict[str, Any]]:
    specs: List[Dict[str, Any]] = []
    for category, cfg in THEME_CONFIGS.items():
        vn_name = cfg["vn_name"]
        styles = cfg["styles"]
        for i in range(10):
            idx = i + 1
            lay = LAYOUT_SCHEDULE[i]
            cw, ch, fmt = lay["w"], lay["h"], lay["fmt"]
            shot_count, layout_tag = lay["shots"], lay["tag"]
            st = styles[i]
            rects = lay["fn"]()
            assert len(rects) == shot_count

            fmt_suffix = " (Strip)" if fmt == "strip_2x6" else ""
            norm_slots = [
                {
                    "index": s_i + 1,
                    "x": round(x / float(cw), 6),
                    "y": round(y / float(ch), 6),
                    "w": round(sw / float(cw), 6),
                    "h": round(sh / float(ch), 6),
                    "border_radius": int(st.get("rx", 8)),
                }
                for s_i, (x, y, sw, sh) in enumerate(rects)
            ]
            specs.append({
                "frame_id": f"tpl_{category}_{idx:02d}",
                "filename": f"tpl_{category}_{idx:02d}.png",
                "name": f"{vn_name} {idx:02d} - {shot_count} ảnh{fmt_suffix}",
                "category": category,
                "format_type": fmt,
                "width": cw,
                "height": ch,
                "idx": idx,
                "shot_count": shot_count,
                "layout_tag": layout_tag,
                "bg_color": st["bg_hex"],
                "style": st,
                "rects": rects,
                "slots": norm_slots,
            })
    return specs


# ---------- Pure-Python Idempotent DB Seeder (Called by FastAPI lifespan on Render) ----------

def seed_test_frames_db(clean_old_first: bool = False) -> List[Dict[str, Any]]:
    """
    Idempotently seed all 40 mall-standard frames (12 strip_2x6 + 28 sheet_4x6) into DB.
    Never touches Admin-uploaded custom frames (`is_default == False` or non-`tpl_` IDs).
    """
    ensure_directories()
    init_db()
    specs = build_40_frame_specs()
    valid_ids = {s["frame_id"] for s in specs}

    needs_rev_refresh = clean_old_first or (get_db_setting("test_frames_asset_rev", "") != ASSET_REVISION)

    if needs_rev_refresh:
        with SessionLocal() as db:
            old_rows = db.query(Frame).filter(Frame.id.like("tpl_%")).all()
            for r in old_rows:
                db.delete(r)
            db.commit()
    else:
        with SessionLocal() as db:
            old_rows = db.query(Frame).filter(Frame.id.like("tpl_%")).all()
            for r in old_rows:
                if r.id not in valid_ids:
                    db.delete(r)
            db.commit()

    seeded: List[Dict[str, Any]] = []
    for sp in specs:
        fpath = FRAMES_DIR / sp["filename"]
        if not fpath.exists():
            continue
        rec = upsert_default_frame(
            frame_id=sp["frame_id"],
            name=sp["name"],
            filename=sp["filename"],
            slots=sp["slots"],
            bg_color=sp["bg_color"],
            width=sp["width"],
            height=sp["height"],
            price=0,
            is_premium=False,
            includes_video=(sp["shot_count"] >= 6),
            category=sp["category"],
            format_type=sp["format_type"],
        )
        seeded.append(rec)

    if len(seeded) == len(specs):
        set_db_setting("test_frames_asset_rev", ASSET_REVISION)
    return seeded


def generate_and_seed_test_frames(
    force_regen: bool = False,
    upload_to_cloudinary: bool = False,
) -> List[Dict[str, Any]]:
    if force_regen:
        render_all_40_frames_playwright(clean_old_first=True)
    return seed_test_frames_db(clean_old_first=False)


# ---------- Playwright Headless Chromium Renderer ----------

def _find_chrome_executable() -> Optional[str]:
    candidates = [
        os.environ.get("CHROME_EXECUTABLE_PATH", "").strip(),
        r"C:\Program Files\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files (x86)\Google\Chrome\Application\chrome.exe",
        r"C:\Program Files\Microsoft\Edge\Application\msedge.exe",
        "/usr/bin/chromium",
        "/usr/bin/google-chrome",
    ]
    for c in candidates:
        if c and Path(c).exists():
            return c
    return None


def render_all_40_frames_playwright(clean_old_first: bool = True) -> List[Dict[str, Any]]:
    """
    Render all 40 boutique HTML/CSS/SVG + Google Fonts templates at exact 600×1800 & 1200×1800
    RGBA PNG with `omit_background=True` via Playwright headless Chromium, then seed DB.
    """
    from playwright.sync_api import sync_playwright

    ensure_directories()
    FRAMES_DIR.mkdir(parents=True, exist_ok=True)

    if clean_old_first:
        for old_p in FRAMES_DIR.glob("tpl_*.png"):
            old_p.unlink(missing_ok=True)

    specs = build_40_frame_specs()
    exe_path = _find_chrome_executable()
    launch_kwargs: Dict[str, Any] = {"headless": True}
    if exe_path:
        launch_kwargs["executable_path"] = exe_path

    with sync_playwright() as p:
        browser = p.chromium.launch(**launch_kwargs)
        context = browser.new_context(viewport={"width": 1200, "height": 1800}, device_scale_factor=1)
        page = context.new_page()

        for i, sp in enumerate(specs, 1):
            cw, ch = sp["width"], sp["height"]
            page.set_viewport_size({"width": cw, "height": ch})
            html_doc = _build_frame_html(
                category=sp["category"],
                cw=cw,
                ch=ch,
                st=sp["style"],
                rects=sp["rects"],
                layout_tag=sp["layout_tag"],
            )
            page.set_content(html_doc, wait_until="networkidle", timeout=30000)
            page.evaluate("async () => { await document.fonts.ready; }")

            dest = FRAMES_DIR / sp["filename"]
            page.screenshot(
                path=str(dest),
                type="png",
                omit_background=True,
                clip={"x": 0, "y": 0, "width": cw, "height": ch},
            )
            print(f"[{i:02d}/40] Rendered {sp['filename']} ({cw}x{ch} {sp['format_type']} • {sp['name']})")

        context.close()
        browser.close()

    return seed_test_frames_db(clean_old_first=clean_old_first)


def main() -> None:
    parser = argparse.ArgumentParser(description="Mall-Standard 300 DPI HTML/CSS/SVG + Playwright 40-frame generator")
    parser.add_argument("--render", action="store_true", help="Render all 40 RGBA PNG frames via Playwright Chromium")
    parser.add_argument("--seed-only", action="store_true", help="Only idempotently seed DB from existing PNG files")
    args = parser.parse_args()

    if args.seed_only:
        res = seed_test_frames_db(clean_old_first=False)
    else:
        res = render_all_40_frames_playwright(clean_old_first=True)

    summary: Dict[str, Dict[str, int]] = {}
    for r in res:
        c = r.get("category", "daily")
        f = r.get("format_type", "sheet_4x6")
        summary.setdefault(c, {"strip_2x6": 0, "sheet_4x6": 0})
        summary[c][f] = summary[c].get(f, 0) + 1
    print(f"Done! Seeded {len(res)} mall-standard frames: {summary}")


if __name__ == "__main__":
    main()
