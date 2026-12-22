#!/usr/bin/env python3
"""Deterministic asset pipeline for italovienna-sketch/italovienna-sketch.

Prepares studio-calibrated panoramic masters in assets/raw/, synthesizes
seamless lightweight animated WebP cinemagraphs (and static PNG fallbacks),
and generates adaptive dark/light animated SVG title headers.
"""

from __future__ import annotations

import os
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw, ImageFilter

ROOT = Path(__file__).resolve().parent.parent
RAW_DIR = ROOT / "assets" / "raw"
ASSETS_DIR = ROOT / "assets"

RNG = np.random.default_rng(42)

MAX_HERO_WEBP_BYTES = 1_850_000
MAX_ARCADE_WEBP_BYTES = 1_450_000
MAX_SVG_BYTES = 8_000


def rgb_to_hsv_np(rgb: np.ndarray) -> tuple[np.ndarray, np.ndarray, np.ndarray]:
    """Convert float32 RGB [0..1] array to (H deg [0..360), S [0..1], V [0..1])."""
    r, g, b = rgb[..., 0], rgb[..., 1], rgb[..., 2]
    cmax = np.maximum(np.maximum(r, g), b)
    cmin = np.minimum(np.minimum(r, g), b)
    delta = cmax - cmin

    h = np.zeros_like(cmax)
    nonzero = delta > 1e-6

    mask_r = nonzero & (cmax == r)
    mask_g = nonzero & (cmax == g)
    mask_b = nonzero & (cmax == b)

    h[mask_r] = (60.0 * ((g[mask_r] - b[mask_r]) / delta[mask_r])) % 360.0
    h[mask_g] = 60.0 * ((b[mask_g] - r[mask_g]) / delta[mask_g] + 2.0)
    h[mask_b] = 60.0 * ((r[mask_b] - g[mask_b]) / delta[mask_b] + 4.0)

    s = np.where(cmax > 1e-6, delta / np.maximum(cmax, 1e-6), 0.0)
    v = cmax
    return h, s, v


def hsv_to_rgb_np(h: np.ndarray, s: np.ndarray, v: np.ndarray) -> np.ndarray:
    """Convert (H deg, S, V) arrays back to float32 RGB [0..1]."""
    c = v * s
    x = c * (1.0 - np.abs(((h / 60.0) % 2.0) - 1.0))
    m = v - c

    r = np.zeros_like(v)
    g = np.zeros_like(v)
    b = np.zeros_like(v)

    h_mod = h % 360.0
    conds = [
        (h_mod < 60.0, (c, x, 0)),
        ((h_mod >= 60.0) & (h_mod < 120.0), (x, c, 0)),
        ((h_mod >= 120.0) & (h_mod < 180.0), (0, c, x)),
        ((h_mod >= 180.0) & (h_mod < 240.0), (0, x, c)),
        ((h_mod >= 240.0) & (h_mod < 300.0), (x, 0, c)),
        (h_mod >= 300.0, (c, 0, x)),
    ]
    for mask, (rv, gv, bv) in conds:
        r = np.where(mask, rv, r)
        g = np.where(mask, gv, g)
        b = np.where(mask, bv, b)

    return np.stack([r + m, g + m, b + m], axis=-1)


def desaturate_blue_cyan(rgb: np.ndarray, factor: float = 0.12, shift_forest_jacket: bool = False) -> tuple[np.ndarray, float]:
    """Suppress accidental cyan/blue/purple cast toward neutral AISI 304 steel.

    When shift_forest_jacket=True (dark studio cool rim light), gently rotates
    dark cool-pine fabric hues (162..200 deg, low value) into true matte deep
    forest green (~148 deg, matching #14532D) instead of draining them to grey.
    """
    h, s, v = rgb_to_hsv_np(rgb)

    if shift_forest_jacket:
        # Only rotate low/mid luminance pine-green fabric/hood shadows, never bright cyan or steel
        fabric = (h >= 160.0) & (h <= 202.0) & (s >= 0.12) & (v <= 0.48)
        f_w = (
            np.clip((h - 158.0) / 8.0, 0.0, 1.0)
            * np.clip((204.0 - h) / 8.0, 0.0, 1.0)
            * np.clip((0.50 - v) / 0.10, 0.0, 1.0)
            * np.clip((s - 0.10) / 0.08, 0.0, 1.0)
        )
        target_h = 149.0  # authentic deep forest emerald (#14532D is ~144 deg)
        h = np.where(fabric, h * (1.0 - 0.88 * f_w) + target_h * (0.88 * f_w), h)
        # Keep rich tailored forest-green presence comparable to light mode
        s = np.where(fabric, np.clip(s * (1.0 + 0.18 * f_w), 0.0, 0.62), s)

    # Neutralize remaining cyan/blue/purple (176..295 deg) toward brushed steel
    in_band = (h >= 174.0) & (h <= 295.0)
    ramp_low = np.clip((h - 170.0) / 10.0, 0.0, 1.0)
    ramp_high = np.clip((300.0 - h) / 10.0, 0.0, 1.0)
    weight = np.where(in_band, np.minimum(ramp_low, ramp_high), 0.0)

    strong_cyan_pct = float(np.mean(in_band & (s > 0.25) & (v > 0.20)) * 100.0)

    s_out = s * (1.0 - weight * (1.0 - factor))
    out = np.clip(hsv_to_rgb_np(h, s_out, v), 0.0, 1.0)
    return out, strong_cyan_pct


def apply_static_grain(rgb: np.ndarray, strength: float = 0.0065) -> np.ndarray:
    """Add delicate monochromatic film grain once on the base plate."""
    noise = RNG.normal(0.0, strength, size=(rgb.shape[0], rgb.shape[1], 1)).astype(np.float32)
    return np.clip(rgb + noise, 0.0, 1.0)


def build_rounded_border_overlay(
    size: tuple[int, int],
    radius: int,
    border_rgb: tuple[int, int, int],
    border_alpha: int = 255,
) -> tuple[Image.Image, Image.Image]:
    """Return (alpha_mask_L, border_rgba_overlay) with 4x supersampled anti-aliasing."""
    w, h = size
    ss = 4
    mask_hi = Image.new("L", (w * ss, h * ss), 0)
    draw_m = ImageDraw.Draw(mask_hi)
    draw_m.rounded_rectangle([0, 0, w * ss - 1, h * ss - 1], radius=radius * ss, fill=255)
    mask = mask_hi.resize((w, h), Image.Resampling.LANCZOS)

    border_hi = Image.new("RGBA", (w * ss, h * ss), (0, 0, 0, 0))
    draw_b = ImageDraw.Draw(border_hi)
    draw_b.rounded_rectangle(
        [ss // 2, ss // 2, w * ss - 1 - ss // 2, h * ss - 1 - ss // 2],
        radius=radius * ss,
        outline=(*border_rgb, border_alpha),
        width=ss,
    )
    border = border_hi.resize((w, h), Image.Resampling.LANCZOS)
    return mask, border


def prepare_masters() -> dict[str, Path]:
    """Crop panoramic bands cleanly, calibrate palette, and save assets/raw/*.png."""
    RAW_DIR.mkdir(parents=True, exist_ok=True)
    ASSETS_DIR.mkdir(parents=True, exist_ok=True)

    # 1. Dark Hero: inner photographic strip is y=190..566 (h=376), x=36..1344 (w=1308) -> 1600x460 (ratio 3.478)
    src_dark = Image.open(RAW_DIR / "_src_hero_dark.jpg").convert("RGB")
    crop_dark = src_dark.crop((36, 190, 1344, 566)).resize((1600, 460), Image.Resampling.LANCZOS)
    arr_d = np.asarray(crop_dark, dtype=np.float32) / 255.0
    arr_d, cyan_d = desaturate_blue_cyan(arr_d, factor=0.10, shift_forest_jacket=True)

    # Gently lift near-black left negative space toward GitHub Dark #0D1117 (13, 17, 23) so zero dark seam
    target_dark = np.array([13.0, 17.0, 23.0], dtype=np.float32) / 255.0
    h, w, _ = arr_d.shape
    xx = np.linspace(0.0, 1.0, w, dtype=np.float32)[None, :, None]
    left_zone = np.clip((0.50 - xx) / 0.16, 0.0, 1.0)
    lum_d = arr_d.mean(axis=2, keepdims=True)
    bg_weight_d = left_zone * np.clip((0.08 - lum_d) / 0.05, 0.0, 1.0)
    arr_d = arr_d * (1.0 - 0.88 * bg_weight_d) + target_dark * (0.88 * bg_weight_d)
    # Subtle overall shadow floor lift matching obsidian surface (stops pure #000 crushed edge on right too)
    arr_d = np.maximum(arr_d, target_dark * 0.65)
    arr_d = apply_static_grain(arr_d, strength=0.0055)

    raw_dark_path = RAW_DIR / "hero-doom-dark.png"
    Image.fromarray((arr_d * 255.0).round().astype(np.uint8), "RGB").save(raw_dark_path, optimize=True)
    print(f"[RAW] hero-doom-dark.png: 1600x460 (pre-calib strong cyan={cyan_d:.3f}%)")

    # 2. Light Hero: exact same inner crop box for pixel-aligned theme switching
    src_light = Image.open(RAW_DIR / "_src_hero_light.jpg").convert("RGB")
    crop_light = src_light.crop((36, 190, 1344, 566)).resize((1600, 460), Image.Resampling.LANCZOS)
    arr_l = np.asarray(crop_light, dtype=np.float32) / 255.0
    arr_l, cyan_l = desaturate_blue_cyan(arr_l, factor=0.10)

    # Gently brighten dull studio paper on the light backdrop toward crisp #F4F7F6 while keeping faint grid lines
    lum_l = arr_l.mean(axis=2, keepdims=True)
    sat_l = arr_l.max(axis=2, keepdims=True) - arr_l.min(axis=2, keepdims=True)
    paper_mask = np.clip((lum_l - 0.80) / 0.12, 0.0, 1.0) * np.clip((0.08 - sat_l) / 0.05, 0.0, 1.0)
    # Linear gentle lift of paper region from ~0.92 toward ~0.97 without blowing out the subtle grid lines
    lifted = np.clip((arr_l - 0.80) * 1.15 + 0.825, 0.0, 0.992)
    arr_l = arr_l * (1.0 - paper_mask) + lifted * paper_mask
    # Ensure exact neutral/clean paper tone in left negative space while preserving faint grid texture
    paper_tint = np.array([247.0, 249.0, 250.0], dtype=np.float32) / 255.0
    grid_preserve = np.clip((0.91 - lum_l) / 0.06, 0.0, 1.0)
    left_paper = left_zone * paper_mask * (1.0 - 0.7 * grid_preserve)
    arr_l = arr_l * (1.0 - 0.45 * left_paper) + paper_tint * (0.45 * left_paper)
    arr_l = apply_static_grain(arr_l, strength=0.0035)

    raw_light_path = RAW_DIR / "hero-doom-light.png"
    Image.fromarray((arr_l * 255.0).round().astype(np.uint8), "RGB").save(raw_light_path, optimize=True)
    print(f"[RAW] hero-doom-light.png: 1600x460 (pre-calib strong cyan={cyan_l:.3f}%)")

    # 3. Arcade Strip: exact 1400x240 panoramic band keeping 52px headroom above tallest hard hat (y=318) and emerald floor LEDs (y=480..483)
    src_arc = Image.open(RAW_DIR / "_src_arcade.jpg").convert("RGB")
    crop_arc = src_arc.crop((0, 266, 1344, 496)).resize((1400, 240), Image.Resampling.NEAREST)
    arr_a = np.asarray(crop_arc, dtype=np.float32) / 255.0
    arr_a, cyan_a = desaturate_blue_cyan(arr_a, factor=0.08)

    raw_arc_path = RAW_DIR / "arcade-strip-green.png"
    Image.fromarray((arr_a * 255.0).round().astype(np.uint8), "RGB").save(raw_arc_path, optimize=True)
    print(f"[RAW] arcade-strip-green.png: {crop_arc.size[0]}x{crop_arc.size[1]} (pre-calib strong cyan={cyan_a:.3f}%)")

    return {
        "dark": raw_dark_path,
        "light": raw_light_path,
        "arcade": raw_arc_path,
    }


def save_webp_under_limit(
    frames: list[Image.Image],
    out_path: Path,
    duration_ms: int,
    max_bytes: int,
    qualities: tuple[int, ...] = (86, 80, 74, 68),
) -> tuple[tuple[int, int], int, int]:
    """Encode animated WebP stepping quality (then size if needed) until <= max_bytes."""
    for q in qualities:
        frames[0].save(
            out_path,
            format="WEBP",
            save_all=True,
            append_images=frames[1:],
            duration=duration_ms,
            loop=0,
            quality=q,
            method=4,
            minimize_size=True,
        )
        size_b = out_path.stat().st_size
        if size_b <= max_bytes:
            return frames[0].size, size_b, q

    # Fallback: resize to 1280px wide maintaining aspect ratio
    w0, h0 = frames[0].size
    new_w = 1280
    new_h = int(round(h0 * new_w / w0))
    resized = [f.resize((new_w, new_h), Image.Resampling.LANCZOS) for f in frames]
    for q in (82, 74, 66):
        resized[0].save(
            out_path,
            format="WEBP",
            save_all=True,
            append_images=resized[1:],
            duration=duration_ms,
            loop=0,
            quality=q,
            method=4,
            minimize_size=True,
        )
        size_b = out_path.stat().st_size
        if size_b <= max_bytes:
            return (new_w, new_h), size_b, q

    raise RuntimeError(f"Could not compress {out_path} below {max_bytes} bytes")


def render_hero_cinemagraph(
    raw_path: Path,
    out_webp: Path,
    out_png: Path,
    mode: str,
) -> None:
    """Synthesize subtle luxury studio cinemagraph for dark or light hero."""
    base_rgb = np.asarray(Image.open(raw_path).convert("RGB"), dtype=np.float32)
    h, w, _ = base_rgb.shape

    if mode == "dark":
        accent_rgb = np.array([34.0, 197.0, 94.0], dtype=np.float32)   # #22C55E
        border_rgb = (33, 38, 45)                                      # #21262D
        tick_rgb = np.array([71.0, 85.0, 105.0], dtype=np.float32)     # brushed slate ticks
        ring_base_alpha = 0.55
        glow_peak = 0.22
        line_peak = 0.80
        sheen_peak = 13.0
        matte_bg = np.array([13.0, 17.0, 23.0], dtype=np.float32)      # #0D1117
    else:
        accent_rgb = np.array([21.0, 128.0, 61.0], dtype=np.float32)   # #15803D
        border_rgb = (208, 215, 222)                                   # #D0D7DE
        tick_rgb = np.array([148.0, 163.0, 184.0], dtype=np.float32)   # crisp drafting ticks
        ring_base_alpha = 0.42
        glow_peak = 0.14
        line_peak = 0.65
        sheen_peak = 9.0
        matte_bg = np.array([255.0, 255.0, 255.0], dtype=np.float32)   # #FFFFFF

    # Coordinate grids
    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u = xx / w
    v = yy / h

    # Static metallic highlight mask (right half: mask, steel valve, aluminum/graphite table edge)
    lum = base_rgb.mean(axis=2) / 255.0
    sat = (base_rgb.max(axis=2) - base_rgb.min(axis=2)) / 255.0
    if mode == "dark":
        metal_raw = np.clip((lum - 0.16) / 0.34, 0.0, 1.0) * np.clip((0.18 - sat) / 0.14, 0.0, 1.0)
    else:
        # Exclude bright paper backdrop (lum > 0.84); isolate brushed steel mask/valve/tabletop
        metal_raw = (
            np.clip((lum - 0.22) / 0.28, 0.0, 1.0)
            * np.clip((0.83 - lum) / 0.10, 0.0, 1.0)
            * np.clip((0.14 - sat) / 0.10, 0.0, 1.0)
        )
    right_gate = np.clip((u - 0.48) / 0.12, 0.0, 1.0)
    metal_mask_img = Image.fromarray((metal_raw * right_gate * 255.0).astype(np.uint8), "L").filter(
        ImageFilter.GaussianBlur(radius=3.0)
    )
    metal_mask = np.asarray(metal_mask_img, dtype=np.float32) / 255.0

    # Exact mechanical valve/table CAD metrology scan region (measured: valve x=0.613..0.787, laser y=0.813..0.859)
    x_min, x_max = 0.57 * w, 0.82 * w
    y_min, y_max = 0.72 * h, 0.90 * h
    tx = np.clip((xx - x_min) / (x_max - x_min), 0.0, 1.0)
    ty = np.clip((yy - y_min) / (y_max - y_min), 0.0, 1.0)
    wx = np.clip(np.sin(np.pi * tx), 0.0, 1.0) ** 1.6
    wy = np.clip(np.sin(np.pi * ty), 0.0, 1.0) ** 1.2
    scan_window = (wx * wy).astype(np.float32)

    # Static architectural corner ticks (1px, 12px long, inset 18px) + left datum line beside dot
    static_layer = base_rgb.copy()
    tick_len = 12
    inset = 18
    corners = [
        ((inset, inset), (1, 1)),
        ((w - 1 - inset, inset), (-1, 1)),
        ((inset, h - 1 - inset), (1, -1)),
        ((w - 1 - inset, h - 1 - inset), (-1, -1)),
    ]
    for (cx, cy), (dx, dy) in corners:
        for i in range(tick_len):
            static_layer[cy, cx + i * dx] = static_layer[cy, cx + i * dx] * 0.35 + tick_rgb * 0.65
            static_layer[cy + i * dy, cx] = static_layer[cy + i * dy, cx] * 0.35 + tick_rgb * 0.65
    # Subtle static 28px horizontal 1px rule next to status dot at (42, 42)
    dot_x, dot_y = 42, 42
    static_layer[dot_y, dot_x + 14 : dot_x + 42] = (
        static_layer[dot_y, dot_x + 14 : dot_x + 42] * 0.45 + tick_rgb * 0.55
    )

    # Dot distance field
    dist_dot = np.sqrt((xx - dot_x) ** 2 + (yy - dot_y) ** 2)
    dot_core = np.clip(3.6 - dist_dot, 0.0, 1.0)

    # Rounded alpha mask + 1px architectural border (composited onto exact GitHub page matte for crisp WebP)
    alpha_mask, border_rgba = build_rounded_border_overlay((w, h), radius=8, border_rgb=border_rgb)
    mask_f = (np.asarray(alpha_mask, dtype=np.float32) / 255.0)[..., None]
    border_arr = np.asarray(border_rgba, dtype=np.float32)
    b_alpha = (border_arr[..., 3:4] / 255.0)
    b_rgb = border_arr[..., :3]

    # Diagonal coordinate for specular sheen across right half
    diag = (u - 0.48) * 1.15 + (v - 0.10) * 0.42

    n_frames = 60
    duration_ms = 58  # 3.48s exact seamless loop (~17.2 fps)
    frames: list[Image.Image] = []

    for i in range(n_frames):
        t = i / n_frames  # [0, 1) exact periodic
        frame = static_layer.copy()

        # Layer A: Soft diagonal specular sheen on brushed metal highlights
        if t < 0.72:
            ts = t / 0.72
            env = np.sin(np.pi * ts) ** 2
            center = -0.18 + 1.05 * ts
            band = np.exp(-((diag - center) ** 2) / (2.0 * (0.068 ** 2)))
            sheen = (band * metal_mask * env * sheen_peak)[..., None]
            frame += sheen

        # Layer B: 1px emerald CAD metrology scan beam over valve manifold
        y_mid = 0.81 * h
        y_amp = 0.075 * h
        y_scan = y_mid + y_amp * np.sin(2.0 * np.pi * t)
        dy = np.abs(yy - y_scan)
        line_alpha = np.exp(-(dy ** 2) / (2.0 * (0.72 ** 2))) * scan_window * line_peak
        glow_alpha = np.exp(-(dy ** 2) / (2.0 * (4.2 ** 2))) * scan_window * glow_peak
        total_scan = np.clip(line_alpha + glow_alpha, 0.0, 0.90)[..., None]
        frame = frame * (1.0 - total_scan) + accent_rgb * total_scan

        # Layer C: Gentle breathing emerald status dot + expanding halo ring
        breath = 0.5 - 0.5 * np.cos(2.0 * np.pi * t)  # 0..1 smooth periodic
        ring_r = 4.2 + 5.8 * breath
        ring_alpha = np.exp(-((dist_dot - ring_r) ** 2) / (2.0 * (0.95 ** 2))) * (1.0 - breath) * ring_base_alpha
        dot_a = np.clip(dot_core * (0.85 + 0.15 * (1.0 - breath)) + ring_alpha, 0.0, 1.0)[..., None]
        frame = frame * (1.0 - dot_a) + accent_rgb * dot_a

        # Apply rounded corners cleanly over GitHub page background matte + 1px hairline border
        frame = np.clip(frame, 0.0, 255.0)
        frame = frame * mask_f + matte_bg * (1.0 - mask_f)
        frame = frame * (1.0 - b_alpha) + b_rgb * b_alpha

        frames.append(Image.fromarray(np.clip(frame, 0.0, 255.0).round().astype(np.uint8), "RGB"))

    # Save crisp static fallback PNG at clean mid-sweep aesthetic (t = 0.25)
    frames[n_frames // 4].save(out_png, optimize=True)

    # Save animated WebP strictly under 1.85 MB
    dims, size_b, q = save_webp_under_limit(
        frames, out_webp, duration_ms=duration_ms, max_bytes=MAX_HERO_WEBP_BYTES
    )
    print(
        f"[ANIM] {out_webp.name}: {dims[0]}x{dims[1]}, {n_frames} frames @ {duration_ms}ms "
        f"({n_frames*duration_ms/1000:.2f}s), q={q}, {size_b/1024:.1f} KB "
        f"(fallback {out_png.name}: {out_png.stat().st_size/1024:.1f} KB)"
    )


def render_arcade_animation(raw_path: Path, out_webp: Path, out_png: Path) -> None:
    """Add crisp subtle emerald LED pulse and steel catwalk shimmer to pixel diorama."""
    base_rgb = np.asarray(Image.open(raw_path).convert("RGB"), dtype=np.float32)
    h, w, _ = base_rgb.shape

    h_deg, s_val, v_val = rgb_to_hsv_np(base_rgb / 255.0)
    # Isolate bright emerald indicator pixels (LEDs, tablet wireframe gear, console screen)
    green_mask = (
        (h_deg >= 102.0)
        & (h_deg <= 170.0)
        & (s_val > 0.28)
        & (v_val > 0.22)
    ).astype(np.float32)
    green_soft = np.asarray(
        Image.fromarray((green_mask * 255.0).astype(np.uint8), "L").filter(ImageFilter.GaussianBlur(radius=1.2)),
        dtype=np.float32,
    ) / 255.0

    yy, xx = np.mgrid[0:h, 0:w].astype(np.float32)
    u = xx / w
    # Catwalk steel deck plane strictly along floor grating/LED beam (y in 0.78..0.98 for 1400x240 framing)
    floor_mask = np.clip((yy - 0.78 * h) / (0.04 * h), 0.0, 1.0) * np.clip((0.98 * h - yy) / (0.03 * h), 0.0, 1.0)
    emerald = np.array([34.0, 197.0, 94.0], dtype=np.float32)

    # Border & rounded mask (neutral dark slate border that reads crisp on BOTH dark & light GitHub pages)
    alpha_mask, border_rgba = build_rounded_border_overlay((w, h), radius=6, border_rgb=(48, 54, 61))
    # Preserve transparent rounded corners cleanly in PNG fallback and dark/light friendly matte?
    # Use transparent RGBA on PNG and encode WebP in RGBA so corners blend identically on dark (#0D1117) and light (#FFFFFF)!
    n_frames = 44
    duration_ms = 70  # 3.08s seamless loop
    border_arr = np.asarray(border_rgba, dtype=np.float32)
    b_a = border_arr[..., 3:4] / 255.0
    b_rgb = border_arr[..., :3]
    mask_u8 = np.asarray(alpha_mask, dtype=np.uint8)

    frames: list[Image.Image] = []
    for i in range(n_frames):
        t = i / n_frames
        frame = base_rgb.copy()

        # Subtle sinusoidal pulse (+-20% luminance) strictly on emerald indicator pixels
        pulse = 1.0 + 0.22 * np.sin(2.0 * np.pi * t)
        boost_factor = 1.0 + (pulse - 1.0) * green_soft[..., None]
        frame = frame * boost_factor

        # Ultra-delicate emerald shimmer sweeping horizontally along the catwalk beam
        env = np.sin(np.pi * t) ** 2
        center_x = -0.10 + 1.20 * t
        shimmer = np.exp(-((u - center_x) ** 2) / (2.0 * (0.045 ** 2))) * floor_mask * env * 0.11
        frame = frame * (1.0 - shimmer[..., None]) + emerald * shimmer[..., None]

        # Composite 1px border
        frame = np.clip(frame, 0.0, 255.0)
        frame = frame * (1.0 - b_a) + b_rgb * b_a
        rgba = np.dstack([np.clip(frame, 0.0, 255.0).round().astype(np.uint8), mask_u8])
        frames.append(Image.fromarray(rgba, "RGBA"))

    frames[n_frames // 4].save(out_png, optimize=True)
    dims, size_b, q = save_webp_under_limit(
        frames,
        out_webp,
        duration_ms=duration_ms,
        max_bytes=MAX_ARCADE_WEBP_BYTES,
        qualities=(88, 82, 76, 70),
    )
    print(
        f"[ANIM] {out_webp.name}: {dims[0]}x{dims[1]}, {n_frames} frames @ {duration_ms}ms "
        f"({n_frames*duration_ms/1000:.2f}s), q={q}, {size_b/1024:.1f} KB "
        f"(fallback {out_png.name}: {out_png.stat().st_size/1024:.1f} KB)"
    )


def build_title_svgs() -> None:
    """Write featherweight adaptive dark/light animated SVG header bars (< 8 KB)."""
    configs = {
        "dark": {
            "path": ASSETS_DIR / "banner-title-dark.svg",
            "title": "#F0F6FC",
            "subtitle": "#CBD5E1",
            "meta": "#94A3B8",
            "accent": "#22C55E",
            "rule": "#21262D",
        },
        "light": {
            "path": ASSETS_DIR / "banner-title-light.svg",
            "title": "#0F172A",
            "subtitle": "#334155",
            "meta": "#475569",
            "accent": "#15803D",
            "rule": "#D0D7DE",
        },
    }

    for mode, c in configs.items():
        # viewBox 600x94 balances desktop scale (~38px title) with crisp 390px mobile readability (~16.4px title)
        svg = f"""<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 600 94" width="600" height="94" role="img" aria-label="Ítalo Viana — Mecânica Industrial e IA Aplicada, Brasília, DF. 1º Lugar no Grand Prix SENAI de Inovação.">
  <style>
    .sans {{
      font-family: Inter, -apple-system, BlinkMacSystemFont, "Segoe UI", Roboto, Helvetica, Arial, sans-serif;
    }}
    .ring {{
      transform-box: fill-box;
      transform-origin: center;
      animation: pulse 3.2s ease-in-out infinite;
    }}
    .datum {{
      stroke-dasharray: 116;
      stroke-dashoffset: 0;
      animation: draw 4.4s ease-in-out infinite;
    }}
    @keyframes pulse {{
      0%, 100% {{ transform: scale(1); opacity: 0.45; }}
      50% {{ transform: scale(2.1); opacity: 0; }}
    }}
    @keyframes draw {{
      0% {{ stroke-dashoffset: 116; opacity: 0.35; }}
      22%, 78% {{ stroke-dashoffset: 0; opacity: 1; }}
      100% {{ stroke-dashoffset: -116; opacity: 0.35; }}
    }}
    @media (prefers-reduced-motion: reduce) {{
      .ring, .datum {{ animation: none; }}
    }}
  </style>

  <text x="2" y="39" class="sans" font-size="27.5" font-weight="700" letter-spacing="-0.5" fill="{c['title']}">Ítalo Viana</text>
  <text x="598" y="36" class="sans" font-size="12.5" font-weight="500" text-anchor="end" fill="{c['meta']}">1º Lugar · Grand Prix SENAI de Inovação</text>

  <circle cx="9" cy="64" r="3.5" fill="{c['accent']}" class="ring"/>
  <circle cx="9" cy="64" r="3.5" fill="{c['accent']}"/>
  <text x="21" y="69" class="sans" font-size="15.5" font-weight="400" fill="{c['subtitle']}">Mecânica Industrial &amp; IA Aplicada · Brasília, DF</text>

  <line x1="2" y1="87" x2="598" y2="87" stroke="{c['rule']}" stroke-width="1"/>
  <line x1="2" y1="87" x2="118" y2="87" stroke="{c['accent']}" stroke-width="1.5" class="datum"/>
</svg>
"""
        c["path"].write_text(svg, encoding="utf-8")
        sz = c["path"].stat().st_size
        assert sz <= MAX_SVG_BYTES, f"{c['path'].name} exceeded {MAX_SVG_BYTES} bytes: {sz}"
        print(f"[SVG]  {c['path'].name}: 600x94, {sz} bytes")


def verify_post_calibration() -> None:
    """Confirm final output assets carry zero strong cyan/blue neon pixels."""
    for name in ("hero-doom-dark.png", "hero-doom-light.png", "arcade-strip-green.png"):
        arr = np.asarray(Image.open(ASSETS_DIR / name).convert("RGB"), dtype=np.float32) / 255.0
        h, s, v = rgb_to_hsv_np(arr)
        strong_cyan = float(np.mean((h >= 175.0) & (h <= 295.0) & (s > 0.25) & (v > 0.20)) * 100.0)
        assert strong_cyan < 0.05, f"Unexpected cyan/blue detected in {name}: {strong_cyan:.3f}%"
        print(f"[CHK]  {name}: strong cyan/blue/purple pixels = {strong_cyan:.4f}%")


def main() -> None:
    masters = prepare_masters()
    render_hero_cinemagraph(
        masters["dark"],
        ASSETS_DIR / "hero-doom-dark.webp",
        ASSETS_DIR / "hero-doom-dark.png",
        mode="dark",
    )
    render_hero_cinemagraph(
        masters["light"],
        ASSETS_DIR / "hero-doom-light.webp",
        ASSETS_DIR / "hero-doom-light.png",
        mode="light",
    )
    render_arcade_animation(
        masters["arcade"],
        ASSETS_DIR / "arcade-strip-green.webp",
        ASSETS_DIR / "arcade-strip-green.png",
    )
    build_title_svgs()
    verify_post_calibration()


if __name__ == "__main__":
    main()
