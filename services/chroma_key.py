"""
Auto Chroma Key (#00FF00) removal + Green-Spill Suppression + Automatic Photo Slot Detection.
Implemented with Pillow + NumPy (no heavy OpenCV/SciPy dependency, fast on Render & Windows).
"""
from collections import deque
import gc
from io import BytesIO
from typing import Any, Dict, List, Optional, Tuple

import numpy as np
from PIL import Image, ImageOps

Image.MAX_IMAGE_PIXELS = 25_000_000

MAX_FRAME_UPLOAD_BYTES = 10 * 1024 * 1024  # 10 MB
MAX_FRAME_DIMENSION = 5000
MAX_FRAME_PROCESS_HEIGHT = 1800  # Cap height to 1800px BEFORE chroma-key to protect 512MB Render Free RAM
MAX_FRAME_PROCESS_WIDTH = 1800
MIN_FRAME_DIMENSION = 100
ALLOWED_FRAME_FORMATS = {"PNG", "JPEG", "WEBP"}


def _rgb_to_hsv_arrays(r: np.ndarray, g: np.ndarray, b: np.ndarray) -> Tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Vectorized RGB (0..255 float32) -> HSV (H in degrees 0..360, S in 0..1, V in 0..1)."""
    rf = r / 255.0
    gf = g / 255.0
    bf = b / 255.0

    cmax = np.maximum(np.maximum(rf, gf), bf)
    cmin = np.minimum(np.minimum(rf, gf), bf)
    delta = cmax - cmin

    h = np.zeros_like(cmax)
    nonzero = delta > 1e-6

    r_max = nonzero & (cmax == rf)
    g_max = nonzero & (cmax == gf) & (~r_max)
    b_max = nonzero & (cmax == bf) & (~r_max) & (~g_max)

    h[r_max] = (60.0 * (((gf[r_max] - bf[r_max]) / delta[r_max]) % 6.0))
    h[g_max] = (60.0 * (((bf[g_max] - rf[g_max]) / delta[g_max]) + 2.0))
    h[b_max] = (60.0 * (((rf[b_max] - gf[b_max]) / delta[b_max]) + 4.0))

    s = np.where(cmax > 1e-6, delta / np.maximum(cmax, 1e-6), 0.0)
    v = cmax
    return h, s, v


def _dilate_mask(mask: np.ndarray, iterations: int = 1) -> np.ndarray:
    """Fast 3x3 binary dilation using pure NumPy slicing."""
    out = mask.astype(bool, copy=True)
    for _ in range(max(0, iterations)):
        padded = np.pad(out, 1, mode="constant", constant_values=False)
        out = (
            padded[:-2, :-2] | padded[:-2, 1:-1] | padded[:-2, 2:]
            | padded[1:-1, :-2] | padded[1:-1, 1:-1] | padded[1:-1, 2:]
            | padded[2:, :-2] | padded[2:, 1:-1] | padded[2:, 2:]
        )
    return out


def _erode_mask(mask: np.ndarray, iterations: int = 1) -> np.ndarray:
    """Fast 3x3 binary erosion using pure NumPy slicing."""
    out = mask.astype(bool, copy=True)
    for _ in range(max(0, iterations)):
        padded = np.pad(out, 1, mode="constant", constant_values=False)
        out = (
            padded[:-2, :-2] & padded[:-2, 1:-1] & padded[:-2, 2:]
            & padded[1:-1, :-2] & padded[1:-1, 1:-1] & padded[1:-1, 2:]
            & padded[2:, :-2] & padded[2:, 1:-1] & padded[2:, 2:]
        )
    return out


def _find_connected_components_downsampled(
    binary_mask: np.ndarray,
    max_side: int = 360,
    min_area_ratio: float = 0.012,
    max_area_ratio: float = 0.88,
    min_dim_ratio: float = 0.06,
) -> Tuple[List[Dict[str, int]], np.ndarray]:
    """
    Find large connected components on a downsampled binary mask (super fast in pure Python + NumPy),
    and return:
      1. List of full-res pixel bounding boxes: {'x0', 'y0', 'x1', 'y1', 'area_ratio'}
      2. Full-res boolean mask keeping ONLY the accepted large components (for safe chroma key).
    """
    h_full, w_full = binary_mask.shape
    if h_full == 0 or w_full == 0 or not np.any(binary_mask):
        return [], np.zeros_like(binary_mask, dtype=bool)

    scale = min(1.0, float(max_side) / float(max(h_full, w_full)))
    dw = max(1, int(round(w_full * scale)))
    dh = max(1, int(round(h_full * scale)))

    # Downsample binary mask cleanly via Pillow NEAREST
    small_img = Image.fromarray((binary_mask.astype(np.uint8) * 255), mode="L").resize(
        (dw, dh), Image.Resampling.NEAREST
    )
    small = np.asarray(small_img) > 127

    visited = np.zeros((dh, dw), dtype=np.bool_)
    accepted_small = np.zeros((dh, dw), dtype=np.bool_)
    total_small = float(dw * dh)
    raw_boxes: List[Dict[str, Any]] = []

    ys, xs = np.nonzero(small)
    for start_y, start_x in zip(ys.tolist(), xs.tolist()):
        if visited[start_y, start_x]:
            continue
        q = deque([(start_y, start_x)])
        visited[start_y, start_x] = True
        pixels: List[Tuple[int, int]] = []
        min_x = max_x = start_x
        min_y = max_y = start_y

        while q:
            cy, cx = q.popleft()
            pixels.append((cy, cx))
            if cx < min_x:
                min_x = cx
            if cx > max_x:
                max_x = cx
            if cy < min_y:
                min_y = cy
            if cy > max_y:
                max_y = cy

            if cy > 0 and small[cy - 1, cx] and not visited[cy - 1, cx]:
                visited[cy - 1, cx] = True
                q.append((cy - 1, cx))
            if cy + 1 < dh and small[cy + 1, cx] and not visited[cy + 1, cx]:
                visited[cy + 1, cx] = True
                q.append((cy + 1, cx))
            if cx > 0 and small[cy, cx - 1] and not visited[cy, cx - 1]:
                visited[cy, cx - 1] = True
                q.append((cy, cx - 1))
            if cx + 1 < dw and small[cy, cx + 1] and not visited[cy, cx + 1]:
                visited[cy, cx + 1] = True
                q.append((cy, cx + 1))

        area_ratio = len(pixels) / total_small
        bw_ratio = (max_x - min_x + 1) / float(dw)
        bh_ratio = (max_y - min_y + 1) / float(dh)

        if area_ratio < min_area_ratio or area_ratio > max_area_ratio:
            continue
        if bw_ratio < min_dim_ratio or bh_ratio < min_dim_ratio:
            continue

        # Mark accepted pixels on small mask
        for py, px in pixels:
            accepted_small[py, px] = True

        # Map bounding box back to full resolution with a small margin to refine tightly
        pad_x = max(2, int(round(w_full / dw)) + 1)
        pad_y = max(2, int(round(h_full / dh)) + 1)
        fx0 = max(0, int(min_x * w_full / dw) - pad_x)
        fy0 = max(0, int(min_y * h_full / dh) - pad_y)
        fx1 = min(w_full, int((max_x + 1) * w_full / dw) + pad_x)
        fy1 = min(h_full, int((max_y + 1) * h_full / dh) + pad_y)

        # Refine to exact full-res bounds inside this ROI
        roi = binary_mask[fy0:fy1, fx0:fx1]
        ry, rx = np.nonzero(roi)
        if len(rx) == 0:
            continue
        exact_x0 = fx0 + int(rx.min())
        exact_x1 = fx0 + int(rx.max()) + 1
        exact_y0 = fy0 + int(ry.min())
        exact_y1 = fy0 + int(ry.max()) + 1

        raw_boxes.append({
            "x0": exact_x0,
            "y0": exact_y0,
            "x1": exact_x1,
            "y1": exact_y1,
            "area_ratio": area_ratio,
        })

    if not raw_boxes:
        return [], np.zeros_like(binary_mask, dtype=bool)

    # Upsample accepted_small back to full resolution & intersect with original binary_mask
    accepted_up = Image.fromarray((accepted_small.astype(np.uint8) * 255), mode="L").resize(
        (w_full, h_full), Image.Resampling.NEAREST
    )
    accepted_full = _dilate_mask(np.asarray(accepted_up) > 127, iterations=2) & binary_mask
    return raw_boxes, accepted_full


def chroma_key_green_to_alpha(rgba_img: Image.Image) -> Tuple[Image.Image, bool, Optional[np.ndarray]]:
    """
    Detect vivid chroma-key green (#00FF00) photo windows and turn them cleanly transparent (alpha = 0)
    with tolerance, smooth anti-aliasing edge feathering, and green-spill suppression (despill).

    If the image is already a transparent PNG with no large #00FF00 green-screen windows,
    returns the original image completely untouched (chroma_applied = False).
    """
    rgba = rgba_img.convert("RGBA")
    arr = np.asarray(rgba, dtype=np.uint8).copy()
    r = arr[:, :, 0].astype(np.float32)
    g = arr[:, :, 1].astype(np.float32)
    b = arr[:, :, 2].astype(np.float32)
    a = arr[:, :, 3].astype(np.float32)

    opaque = a > 30.0
    if not np.any(opaque):
        return rgba, False, None

    h, s, v = _rgb_to_hsv_arrays(r, g, b)
    max_rb = np.maximum(r, b)
    green_excess = g - max_rb

    # Strict vivid chroma green (#00FF00 with tolerance for JPEG compression & slight shade shifts)
    core_green = (
        opaque
        & (g >= 135.0)
        & (green_excess >= 52.0)
        & (h >= 78.0)
        & (h <= 158.0)
        & (s >= 0.42)
        & (v >= 0.50)
    )

    if not np.any(core_green):
        return rgba, False, None

    # Validate connected components so small decorative green artwork is NEVER damaged
    boxes, validated_green = _find_connected_components_downsampled(
        core_green,
        max_side=360,
        min_area_ratio=0.012,
        max_area_ratio=0.88,
        min_dim_ratio=0.06,
    )
    if not boxes:
        return rgba, False, None

    # Build a soft-key edge band around validated green windows for anti-aliasing & JPEG fringe cleanup
    edge_band = _dilate_mask(validated_green, iterations=4) & (~validated_green) & opaque

    # Clear core green pixels cleanly to transparent
    arr[validated_green, 0] = 0
    arr[validated_green, 1] = 0
    arr[validated_green, 2] = 0
    arr[validated_green, 3] = 0

    # Feather & despill anti-aliased fringe pixels right around the green boundary
    if np.any(edge_band):
        fringe_excess = green_excess[edge_band]
        fringe_g = g[edge_band]
        fringe_max_rb = max_rb[edge_band]
        fringe_h = h[edge_band]
        fringe_a = a[edge_band]

        # Pixels with green bleed along the border
        is_greenish = (fringe_excess > 12.0) & (fringe_h >= 65.0) & (fringe_h <= 165.0)
        if np.any(is_greenish):
            # Smooth alpha attenuation as green_excess rises from 18 -> 72
            attenuation = np.clip((fringe_excess - 18.0) / 54.0, 0.0, 1.0)
            new_alpha = np.where(is_greenish, fringe_a * (1.0 - attenuation), fringe_a)

            # Green spill suppression: clamp green channel to max(R, B) so no neon green halo stays
            new_g = np.where(is_greenish, np.minimum(fringe_g, fringe_max_rb), fringe_g)

            # Zero out RGB where pixel becomes nearly transparent
            almost_gone = new_alpha < 12.0
            new_alpha = np.where(almost_gone, 0.0, new_alpha)

            ey, ex = np.nonzero(edge_band)
            arr[ey, ex, 1] = np.clip(new_g, 0, 255).astype(np.uint8)
            arr[ey, ex, 3] = np.clip(new_alpha, 0, 255).astype(np.uint8)

    result_img = Image.fromarray(arr, mode="RGBA")
    return result_img, True, validated_green


def detect_slots_from_frame(
    rgba_img: Image.Image,
    green_mask: Optional[np.ndarray] = None,
    bleed_px: int = 2,
) -> List[Dict[str, Any]]:
    """
    Auto-detect normalized photo slot bounding boxes (x, y, w, h in 0..1)
    from either the chroma-key green mask or existing transparent alpha holes in the PNG.
    Sorted in natural reading order (top-to-bottom rows, left-to-right columns).
    """
    rgba = rgba_img.convert("RGBA")
    w_full, h_full = rgba.size
    if w_full <= 0 or h_full <= 0:
        return []

    if green_mask is not None and np.any(green_mask):
        hole_mask = green_mask.astype(bool)
    else:
        alpha = np.asarray(rgba, dtype=np.uint8)[:, :, 3]
        hole_mask = alpha < 96

    if not np.any(hole_mask):
        return []

    # Slight erosion separates adjacent slots that barely touch by 1px, then find components
    boxes, _ = _find_connected_components_downsampled(
        hole_mask,
        max_side=360,
        min_area_ratio=0.015,
        max_area_ratio=0.85,
        min_dim_ratio=0.07,
    )

    if not boxes:
        return []

    # Exclude outer-canvas background transparency (components covering all 4 borders)
    filtered = []
    for b in boxes:
        touches_all_sides = (
            b["x0"] <= 2 and b["y0"] <= 2 and b["x1"] >= w_full - 2 and b["y1"] >= h_full - 2
        )
        if touches_all_sides:
            continue
        filtered.append(b)

    if not filtered:
        return []

    # Expand each slot by a tiny bleed (+2px) so customer photos tuck cleanly behind the anti-aliased frame edge
    norm_slots: List[Dict[str, Any]] = []
    for b in filtered:
        x0 = max(0, b["x0"] - bleed_px)
        y0 = max(0, b["y0"] - bleed_px)
        x1 = min(w_full, b["x1"] + bleed_px)
        y1 = min(h_full, b["y1"] + bleed_px)

        nx = x0 / float(w_full)
        ny = y0 / float(h_full)
        nw = max(0.02, (x1 - x0) / float(w_full))
        nh = max(0.02, (y1 - y0) / float(h_full))
        norm_slots.append({
            "x": round(nx, 6),
            "y": round(ny, 6),
            "w": round(min(1.0 - nx, nw), 6),
            "h": round(min(1.0 - ny, nh), 6),
            "border_radius": 0,
            "_cy": ny + nh / 2.0,
            "_cx": nx + nw / 2.0,
        })

    # Sort in reading order: group into horizontal rows (centers within 8% height), then left-to-right
    norm_slots.sort(key=lambda s: (s["_cy"], s["_cx"]))
    rows: List[List[Dict[str, Any]]] = []
    for slot in norm_slots:
        placed = False
        for row in rows:
            avg_cy = sum(r["_cy"] for r in row) / len(row)
            if abs(slot["_cy"] - avg_cy) <= 0.08:
                row.append(slot)
                placed = True
                break
        if not placed:
            rows.append([slot])

    ordered: List[Dict[str, Any]] = []
    for row in rows:
        row.sort(key=lambda s: s["_cx"])
        for s in row:
            ordered.append({
                "index": len(ordered) + 1,
                "x": s["x"],
                "y": s["y"],
                "w": s["w"],
                "h": s["h"],
                "border_radius": 0,
            })

    return ordered[:12]


def process_uploaded_frame_image(raw_bytes: bytes, remove_green: bool = True) -> Dict[str, Any]:
    """
    Strictly validate and process an uploaded frame image (PNG/JPG/WEBP):
    - Enforces 10 MB size cap & Pillow format/pixel decompression bomb limits
    - Optionally runs Auto Chroma Key (#00FF00 -> transparent alpha = 0 + despill)
    - Auto-detects photo window bounding boxes (slots)
    - Re-encodes cleanly to RGBA .PNG bytes
    """
    if not raw_bytes:
        raise ValueError("File ảnh trống")
    if len(raw_bytes) > MAX_FRAME_UPLOAD_BYTES:
        raise ValueError("File khung ảnh quá lớn (tối đa 10MB)")

    # Structural verification pass
    try:
        with Image.open(BytesIO(raw_bytes)) as probe:
            fmt = (probe.format or "").upper()
            if fmt not in ALLOWED_FRAME_FORMATS:
                raise ValueError("Chỉ chấp nhận file khung định dạng PNG, JPG hoặc WEBP hợp lệ")
            probe.verify()
    except ValueError:
        raise
    except Image.DecompressionBombError:
        raise ValueError("File ảnh có độ phân giải quá lớn (nghi ngờ decompression bomb)")
    except Exception as exc:
        raise ValueError(f"File ảnh bị hỏng hoặc không hợp lệ: {exc}")

    # Full decode + dimension bounds + EXIF normalize + RGBA conversion
    try:
        with Image.open(BytesIO(raw_bytes)) as img:
            img = ImageOps.exif_transpose(img)
            w, h = img.size
            if w < MIN_FRAME_DIMENSION or h < MIN_FRAME_DIMENSION:
                raise ValueError(
                    f"Kích thước khung quá nhỏ (tối thiểu {MIN_FRAME_DIMENSION}×{MIN_FRAME_DIMENSION}px)"
                )
            if w > MAX_FRAME_DIMENSION or h > MAX_FRAME_DIMENSION:
                raise ValueError(
                    f"Kích thước khung quá lớn (tối đa {MAX_FRAME_DIMENSION}×{MAX_FRAME_DIMENSION}px)"
                )
            # Resize BEFORE chroma-key (#00FF00) & slot detection so height <= 1800px (prevents 512MB Render Free OOM)
            if h > MAX_FRAME_PROCESS_HEIGHT or w > MAX_FRAME_PROCESS_WIDTH:
                scale = min(
                    MAX_FRAME_PROCESS_HEIGHT / float(h),
                    MAX_FRAME_PROCESS_WIDTH / float(w),
                )
                new_w = max(MIN_FRAME_DIMENSION, int(round(w * scale)))
                new_h = max(MIN_FRAME_DIMENSION, int(round(h * scale)))
                img = img.resize((new_w, new_h), Image.Resampling.LANCZOS)
            rgba = img.convert("RGBA")
    except ValueError:
        raise
    except Image.DecompressionBombError:
        raise ValueError("File ảnh có độ phân giải quá lớn")
    except Exception as exc:
        raise ValueError(f"Không thể xử lý file ảnh khung: {exc}")

    chroma_applied = False
    green_mask = None
    if remove_green:
        rgba, chroma_applied, green_mask = chroma_key_green_to_alpha(rgba)

    detected_slots = detect_slots_from_frame(rgba, green_mask=green_mask)

    png_buf = BytesIO()
    # compress_level=6 is fast & compact in RAM on Render Free (avoids slow optimize=True brute-force filter scan)
    rgba.save(png_buf, format="PNG", compress_level=6)
    png_bytes = png_buf.getvalue()
    out_w, out_h = rgba.width, rgba.height
    rgba.close()
    del green_mask
    gc.collect()

    return {
        "png_bytes": png_bytes,
        "width": out_w,
        "height": out_h,
        "chroma_applied": chroma_applied,
        "detected_slots": detected_slots,
    }
