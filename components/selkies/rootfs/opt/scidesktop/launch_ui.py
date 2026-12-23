#!/usr/bin/env python3
"""HiDPI-aware dark desktop cards for application launch progress and errors.

Renders crisp antialiased TrueType graphics with Pillow into a borderless,
centered Tk window so launch feedback stays clean across live Selkies DPI
transitions (e.g. 96 -> 192 DPI) and XRandR viewport resizes.
"""

from __future__ import annotations

import math
import os
import re
import signal
import sys
import time
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

BASE_DPI = 96.0
DPI_RANGE = (72, 384)
SPINNER_LOGICAL_WIDTH = 520
ERROR_LOGICAL_WIDTH = 580

SANS_REGULAR_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Regular.ttf",
)
SANS_BOLD_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
)
MONO_REGULAR_CANDIDATES = (
    "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
    "/usr/share/fonts/truetype/liberation/LiberationMono-Regular.ttf",
)

# Color palette aligned with SciDesktop's app.svg and dark desktop surface.
BG_CARD = (17, 24, 39)            # #111827
BG_LOG = (11, 17, 26)             # #0b111a
BORDER_CARD = (42, 54, 73)        # #2a3649
BORDER_ERROR = (76, 42, 52)       # #4c2a34
DIVIDER = (31, 41, 55)            # #1f2937
TRACK_BG = (30, 41, 59)           # #1e293b
ACCENT_START = (56, 189, 248)     # #38bdf8
ACCENT_END = (129, 140, 248)      # #818cf8
ACCENT_EMERALD = (52, 211, 153)   # #34d399
ACCENT_CYAN = (34, 211, 238)      # #22d3ee
BADGE_BG = (19, 34, 56)           # #132238
ERROR_RED = (248, 113, 113)       # #f87171
ERROR_BADGE_BG = (59, 23, 30)     # #3b171e
ERROR_TEXT = (252, 165, 165)      # #fca5a5
TEXT_PRIMARY = (248, 250, 252)    # #f8fafc
TEXT_SECONDARY = (226, 232, 240)  # #e2e8f0
TEXT_MUTED = (148, 163, 184)      # #94a3b8
TEXT_SUBTLE = (100, 116, 139)     # #64748b
BTN_BG = (51, 65, 85)             # #334155
BTN_HOVER = (71, 85, 105)         # #475569
CLOSE_HOVER_BG = (30, 41, 59)     # #1e293b

_FONT_PATH_CACHE: dict[str, str | None] = {}
_FONT_CACHE: dict[tuple[str, int], ImageFont.FreeTypeFont | ImageFont.ImageFont] = {}


def _find_font_path(kind: str) -> str | None:
    if kind in _FONT_PATH_CACHE:
        return _FONT_PATH_CACHE[kind]
    candidates = {
        "sans": SANS_REGULAR_CANDIDATES,
        "sans-bold": SANS_BOLD_CANDIDATES,
        "mono": MONO_REGULAR_CANDIDATES,
    }.get(kind, SANS_REGULAR_CANDIDATES)
    found = next((p for p in candidates if os.path.isfile(p)), None)
    _FONT_PATH_CACHE[kind] = found
    return found


def _load_font(kind: str, px_size: int) -> ImageFont.FreeTypeFont | ImageFont.ImageFont:
    size = max(8, int(round(px_size)))
    key = (kind, size)
    cached = _FONT_CACHE.get(key)
    if cached is not None:
        return cached
    path = _find_font_path(kind)
    if path:
        try:
            font = ImageFont.truetype(path, size=size)
            _FONT_CACHE[key] = font
            return font
        except OSError:
            pass
    font = ImageFont.load_default()
    _FONT_CACHE[key] = font
    return font


def _text_width(draw: ImageDraw.ImageDraw, text: str, font) -> float:
    try:
        return float(draw.textlength(text, font=font))
    except AttributeError:
        box = draw.textbbox((0, 0), text, font=font)
        return float(box[2] - box[0])


def _font_line_height(font, fallback: int) -> int:
    try:
        ascent, descent = font.getmetrics()
        return max(fallback, ascent + descent)
    except AttributeError:
        return fallback


def _ellipsize(draw: ImageDraw.ImageDraw, text: str, font, max_width: float) -> str:
    if max_width <= 0:
        return ""
    if _text_width(draw, text, font) <= max_width:
        return text
    ellipsis = "..."
    if _text_width(draw, ellipsis, font) > max_width:
        return ""
    lo, hi = 0, len(text)
    while lo < hi:
        mid = (lo + hi + 1) // 2
        if _text_width(draw, text[:mid].rstrip() + ellipsis, font) <= max_width:
            lo = mid
        else:
            hi = mid - 1
    return text[:lo].rstrip() + ellipsis


def wrap_text(
    draw: ImageDraw.ImageDraw,
    text: str,
    font,
    max_width: float,
    max_lines: int = 2,
) -> list[str]:
    """Word-wrap text to pixel width, breaking long tokens cleanly and
    ellipsizing only if max_lines is exceeded."""
    cleaned = " ".join(text.split())
    if not cleaned:
        return []
    if max_width <= 8:
        return [cleaned[:1]]

    words = cleaned.split(" ")
    lines: list[str] = []
    cur = ""
    i = 0
    while i < len(words):
        word = words[i]
        candidate = f"{cur} {word}".strip() if cur else word
        if _text_width(draw, candidate, font) <= max_width:
            cur = candidate
            i += 1
            continue
        if cur:
            lines.append(cur)
            cur = ""
            if len(lines) >= max_lines:
                remaining = " ".join(words[i:])
                lines[-1] = _ellipsize(draw, f"{lines[-1]} {remaining}", font, max_width)
                return lines
            continue
        # Single word exceeds max_width: split by characters.
        lo, hi = 1, len(word)
        while lo < hi:
            mid = (lo + hi + 1) // 2
            if _text_width(draw, word[:mid], font) <= max_width:
                lo = mid
            else:
                hi = mid - 1
        chunk = word[:lo]
        rest = word[lo:]
        if len(lines) + 1 >= max_lines and rest:
            lines.append(_ellipsize(draw, word, font, max_width))
            return lines
        lines.append(chunk)
        words[i] = rest
    if cur:
        lines.append(cur)
    return lines[:max_lines]


def _lerp_color(c1: tuple[int, int, int], c2: tuple[int, int, int], t: float) -> tuple[int, int, int]:
    t = max(0.0, min(1.0, t))
    return (
        int(round(c1[0] + (c2[0] - c1[0]) * t)),
        int(round(c1[1] + (c2[1] - c1[1]) * t)),
        int(round(c1[2] + (c2[2] - c1[2]) * t)),
    )


def _draw_horizontal_gradient(
    img: Image.Image,
    box: tuple[int, int, int, int],
    c1: tuple[int, int, int],
    c2: tuple[int, int, int],
    radius: int = 0,
) -> None:
    x0, y0, x1, y1 = box
    w = max(1, x1 - x0)
    h = max(1, y1 - y0)
    grad = Image.new("RGB", (w, h))
    gdraw = ImageDraw.Draw(grad)
    denom = max(1, w - 1)
    for x in range(w):
        col = _lerp_color(c1, c2, x / denom)
        gdraw.line([(x, 0), (x, h - 1)], fill=col)
    if radius > 0:
        mask = Image.new("L", (w, h), 0)
        mdraw = ImageDraw.Draw(mask)
        mdraw.rounded_rectangle([0, 0, w - 1, h - 1], radius=min(radius, h // 2, w // 2), fill=255)
        img.paste(grad, (x0, y0), mask)
    else:
        img.paste(grad, (x0, y0))


def _draw_app_badge(draw: ImageDraw.ImageDraw, x: int, y: int, size: int) -> None:
    """Draw a crisp scaled version of SciDesktop's app.svg icon."""
    s = size / 24.0
    r = max(2, round(4.0 * s))
    stroke = max(1, round(1.5 * s))
    draw.rounded_rectangle(
        [x + round(1 * s), y + round(1 * s), x + size - round(1 * s), y + size - round(1 * s)],
        radius=r,
        fill=BADGE_BG,
        outline=ACCENT_START,
        width=stroke,
    )
    # Top bar
    draw.rounded_rectangle(
        [x + round(5 * s), y + round(5.5 * s), x + round(19 * s), y + round(8.5 * s)],
        radius=max(1, round(1 * s)),
        fill=ACCENT_START,
    )
    # Left pane
    draw.rounded_rectangle(
        [x + round(5 * s), y + round(10.5 * s), x + round(11 * s), y + round(18.5 * s)],
        radius=max(1, round(1.2 * s)),
        fill=ACCENT_END,
    )
    # Right top tile
    draw.rounded_rectangle(
        [x + round(13 * s), y + round(10.5 * s), x + round(19 * s), y + round(13.7 * s)],
        radius=max(1, round(1 * s)),
        fill=ACCENT_EMERALD,
    )
    # Right bottom tile
    draw.rounded_rectangle(
        [x + round(13 * s), y + round(15.3 * s), x + round(19 * s), y + round(18.5 * s)],
        radius=max(1, round(1 * s)),
        fill=ACCENT_CYAN,
    )


def _draw_error_badge(draw: ImageDraw.ImageDraw, x: int, y: int, size: int) -> None:
    s = size / 24.0
    r = max(2, round(4.0 * s))
    stroke = max(1, round(1.5 * s))
    draw.rounded_rectangle(
        [x + round(1 * s), y + round(1 * s), x + size - round(1 * s), y + size - round(1 * s)],
        radius=r,
        fill=ERROR_BADGE_BG,
        outline=ERROR_RED,
        width=stroke,
    )
    cx = x + size // 2
    bar_w = max(2, round(2.4 * s))
    draw.rounded_rectangle(
        [cx - bar_w // 2, y + round(6 * s), cx + (bar_w - bar_w // 2), y + round(13.5 * s)],
        radius=max(1, bar_w // 2),
        fill=ERROR_RED,
    )
    dot_r = max(1, round(1.4 * s))
    dot_y = y + round(17 * s)
    draw.ellipse([cx - dot_r, dot_y - dot_r, cx + dot_r, dot_y + dot_r], fill=ERROR_RED)


def _draw_close_button(
    draw: ImageDraw.ImageDraw,
    box: tuple[int, int, int, int],
    hovered: bool,
    scale: float,
) -> None:
    x0, y0, x1, y1 = box
    if hovered:
        draw.ellipse([x0, y0, x1, y1], fill=CLOSE_HOVER_BG)
    pad = max(4, round((x1 - x0) * 0.30))
    color = TEXT_SECONDARY if hovered else TEXT_SUBTLE
    w = max(1, round(1.6 * scale))
    draw.line([(x0 + pad, y0 + pad), (x1 - pad, y1 - pad)], fill=color, width=w)
    draw.line([(x1 - pad, y0 + pad), (x0 + pad, y1 - pad)], fill=color, width=w)


def compute_card_width(
    screen_w: int,
    dpi: float,
    logical_width: int,
    *,
    screen_h: int = 0,
    logical_height: int = 0,
) -> tuple[int, float]:
    """Compute physical card width and effective UI scale clamped to viewport."""
    raw_scale = max(0.75, min(4.0, float(dpi) / BASE_DPI))
    scale = raw_scale
    if screen_w > 0:
        scale = min(scale, max(0.55, (screen_w * 0.88) / float(logical_width)))
    if screen_h > 0 and logical_height > 0:
        scale = min(scale, max(0.55, (screen_h * 0.80) / float(logical_height)))
    card_w = max(260, round(logical_width * scale))
    eff_scale = max(0.55, card_w / float(logical_width))
    return card_w, eff_scale


def _make_badge_icon(kind: str, size: int = 48) -> Image.Image:
    """Render a crisp RGBA window icon for the IceWM taskbar."""
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    draw = ImageDraw.Draw(img)
    if kind == "error":
        _draw_error_badge(draw, 0, 0, size)
    else:
        _draw_app_badge(draw, 0, 0, size)
    return img


def _paint_progress_bar(
    img: Image.Image,
    bar_box: tuple[int, int, int, int],
    phase: float,
    scale: float,
) -> None:
    """Repaint only the indeterminate progress bar track and animated pill."""
    bar_x0, y, bar_x1, y1 = bar_box
    bar_h = max(1, y1 - y)
    bar_r = max(2, bar_h // 2)
    draw = ImageDraw.Draw(img)
    draw.rectangle([bar_x0, y, bar_x1, y1], fill=BG_CARD)
    draw.rounded_rectangle([bar_x0, y, bar_x1, y1], radius=bar_r, fill=TRACK_BG)
    track_w = max(1, bar_x1 - bar_x0)
    pill_w = max(round(36 * scale), round(track_w * 0.34))
    travel = max(0, track_w - pill_w)
    pos = 0.5 - 0.5 * math.cos(phase * 2.0 * math.pi)
    pill_x0 = bar_x0 + round(travel * pos)
    pill_x1 = min(bar_x1, pill_x0 + pill_w)
    _draw_horizontal_gradient(img, (pill_x0, y, pill_x1, y1), ACCENT_START, ACCENT_END, radius=bar_r)


def render_spinner_card(
    label: str,
    stage: str,
    activity: str,
    elapsed_str: str,
    *,
    phase: float = 0.0,
    width: int = SPINNER_LOGICAL_WIDTH,
    scale: float = 1.0,
    close_hovered: bool = False,
    max_height: int = 0,
) -> tuple[Image.Image, dict[str, tuple[int, int, int, int]]]:
    """Render the dark desktop launch-progress card as a Pillow RGB image."""
    s = max(0.55, float(scale))
    card_w = max(260, int(width))
    pad_x = round(24 * s)
    pad_top = round(20 * s)
    pad_bottom = round(18 * s)
    accent_h = max(2, round(3 * s))

    font_eyebrow = _load_font("sans-bold", round(10 * s))
    font_title = _load_font("sans-bold", round(16 * s))
    font_stage = _load_font("sans-bold", round(13 * s))
    font_meta = _load_font("sans", round(11.5 * s))
    font_elapsed = _load_font("mono", round(11.5 * s))
    font_hint = _load_font("sans", round(10.5 * s))

    # Measure pass on a tiny scratch canvas to compute exact dynamic height.
    scratch = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    icon_size = round(38 * s)
    icon_gap = round(14 * s)
    close_size = round(26 * s)
    close_gap = round(10 * s)
    inner_w = card_w - 2 * pad_x

    title_max_w = max(80, inner_w - icon_size - icon_gap - close_size - close_gap)
    title_lines = wrap_text(scratch, label or "Application", font_title, title_max_w, max_lines=2)
    stage_lines = wrap_text(scratch, stage or "Starting application...", font_stage, inner_w, max_lines=2)
    hint_text = (
        "First launch streams from CVMFS and may take a few minutes. "
        "Subsequent launches are cached and start much faster."
    )
    hint_lines = wrap_text(scratch, hint_text, font_hint, inner_w, max_lines=3)

    lh_eyebrow = _font_line_height(font_eyebrow, round(13 * s))
    lh_title = _font_line_height(font_title, round(20 * s))
    lh_stage = _font_line_height(font_stage, round(17 * s))
    lh_meta = _font_line_height(font_meta, round(15 * s))
    lh_hint = _font_line_height(font_hint, round(14 * s))

    header_text_h = lh_eyebrow + round(4 * s) + len(title_lines) * lh_title + max(0, len(title_lines) - 1) * round(2 * s)
    header_h = max(icon_size, header_text_h)
    bar_h = max(5, round(6 * s))
    gap_header_bar = round(18 * s)
    gap_bar_stage = round(16 * s)
    stage_h = len(stage_lines) * lh_stage + max(0, len(stage_lines) - 1) * round(2 * s)
    gap_stage_meta = round(7 * s)
    gap_meta_div = round(14 * s)
    gap_div_hint = round(12 * s)
    hint_h = len(hint_lines) * lh_hint + max(0, len(hint_lines) - 1) * round(2 * s)

    card_h = (
        accent_h
        + pad_top
        + header_h
        + gap_header_bar
        + bar_h
        + gap_bar_stage
        + stage_h
        + gap_stage_meta
        + lh_meta
        + gap_meta_div
        + 1
        + gap_div_hint
        + hint_h
        + pad_bottom
    )

    img = Image.new("RGB", (card_w, card_h), BG_CARD)
    draw = ImageDraw.Draw(img)

    # Top accent gradient strip
    _draw_horizontal_gradient(img, (0, 0, card_w, accent_h), ACCENT_START, ACCENT_END)

    # Header
    y = accent_h + pad_top
    icon_y = y + max(0, (header_h - icon_size) // 2)
    _draw_app_badge(draw, pad_x, icon_y, icon_size)

    text_x = pad_x + icon_size + icon_gap
    ty = y
    draw.text((text_x, ty), "LAUNCHING APPLICATION", fill=ACCENT_START, font=font_eyebrow)
    ty += lh_eyebrow + round(4 * s)
    for line in title_lines:
        draw.text((text_x, ty), line, fill=TEXT_PRIMARY, font=font_title)
        ty += lh_title + round(2 * s)

    close_box = (
        card_w - pad_x - close_size,
        y,
        card_w - pad_x,
        y + close_size,
    )
    _draw_close_button(draw, close_box, hovered=close_hovered, scale=s)

    # Animated indeterminate progress bar
    y += header_h + gap_header_bar
    bar_box = (pad_x, y, card_w - pad_x, y + bar_h)
    _paint_progress_bar(img, bar_box, phase, s)

    # Stage text
    y += bar_h + gap_bar_stage
    for line in stage_lines:
        draw.text((pad_x, y), line, fill=TEXT_SECONDARY, font=font_stage)
        y += lh_stage + round(2 * s)
    if stage_lines:
        y -= round(2 * s)

    # Telemetry row (activity on left, elapsed on right)
    y += gap_stage_meta
    elapsed_clean = elapsed_str or "0:00"
    elapsed_w = _text_width(draw, elapsed_clean, font_elapsed)
    act_max_w = max(40.0, inner_w - elapsed_w - round(16 * s))
    act_text = _ellipsize(draw, activity or "Starting...", font_meta, act_max_w)
    draw.text((pad_x, y), act_text, fill=TEXT_MUTED, font=font_meta)
    draw.text((card_w - pad_x - round(elapsed_w), y), elapsed_clean, fill=TEXT_SECONDARY, font=font_elapsed)

    # Divider + footer note
    y += lh_meta + gap_meta_div
    draw.line([(pad_x, y), (card_w - pad_x, y)], fill=DIVIDER, width=1)
    y += 1 + gap_div_hint
    for line in hint_lines:
        draw.text((pad_x, y), line, fill=TEXT_SUBTLE, font=font_hint)
        y += lh_hint + round(2 * s)

    # Crisp 1px card border (left, right, bottom; top covered by accent bar)
    draw.rectangle([0, 0, card_w - 1, card_h - 1], outline=BORDER_CARD, width=1)
    _draw_horizontal_gradient(img, (0, 0, card_w, accent_h), ACCENT_START, ACCENT_END)

    if max_height > 0 and card_h > max_height and s > 0.56:
        fit_scale = max(0.55, s * (max_height / float(card_h)) * 0.98)
        if fit_scale < s - 0.01:
            return render_spinner_card(
                label, stage, activity, elapsed_str,
                phase=phase,
                width=max(260, round(SPINNER_LOGICAL_WIDTH * fit_scale)),
                scale=fit_scale,
                close_hovered=close_hovered,
                max_height=0,
            )

    return img, {"close": close_box, "bar": bar_box}


def render_error_card(
    label: str,
    exit_code: str,
    log_lines: list[str],
    *,
    width: int = ERROR_LOGICAL_WIDTH,
    scale: float = 1.0,
    close_hovered: bool = False,
    button_hovered: bool = False,
    max_height: int = 0,
    max_log_rows: int = 14,
) -> tuple[Image.Image, dict[str, tuple[int, int, int, int]]]:
    """Render the dark desktop launch-error dialog card as a Pillow RGB image."""
    s = max(0.55, float(scale))
    card_w = max(280, int(width))
    pad_x = round(24 * s)
    pad_top = round(20 * s)
    pad_bottom = round(18 * s)
    accent_h = max(2, round(3 * s))

    font_eyebrow = _load_font("sans-bold", round(10 * s))
    font_title = _load_font("sans-bold", round(15.5 * s))
    font_mono = _load_font("mono", round(11 * s))
    font_btn = _load_font("sans-bold", round(12 * s))
    font_hint = _load_font("sans", round(10.5 * s))

    scratch = ImageDraw.Draw(Image.new("RGB", (1, 1)))
    icon_size = round(38 * s)
    icon_gap = round(14 * s)
    close_size = round(26 * s)
    close_gap = round(10 * s)
    inner_w = card_w - 2 * pad_x

    title_max_w = max(80, inner_w - icon_size - icon_gap - close_size - close_gap)
    title_lines = wrap_text(scratch, f"Could not start {label or 'application'}", font_title, title_max_w, max_lines=2)

    log_pad = round(12 * s)
    log_inner_w = max(100, inner_w - 2 * log_pad)
    wrapped_log: list[str] = []
    source_lines = log_lines if log_lines else ["No error output was captured."]
    for raw in source_lines[-12:]:
        parts = wrap_text(scratch, raw, font_mono, log_inner_w, max_lines=2)
        wrapped_log.extend(parts or [""])
    wrapped_log = wrapped_log[-max(3, max_log_rows):]

    lh_eyebrow = _font_line_height(font_eyebrow, round(13 * s))
    lh_title = _font_line_height(font_title, round(20 * s))
    lh_mono = _font_line_height(font_mono, round(15 * s))
    lh_btn = _font_line_height(font_btn, round(16 * s))

    header_text_h = lh_eyebrow + round(4 * s) + len(title_lines) * lh_title + max(0, len(title_lines) - 1) * round(2 * s)
    header_h = max(icon_size, header_text_h)
    log_box_h = 2 * log_pad + max(3, len(wrapped_log)) * (lh_mono + round(2 * s))
    btn_h = max(round(32 * s), lh_btn + round(14 * s))
    btn_w = round(92 * s)

    gap_header_log = round(16 * s)
    gap_log_footer = round(16 * s)

    card_h = accent_h + pad_top + header_h + gap_header_log + log_box_h + gap_log_footer + btn_h + pad_bottom
    img = Image.new("RGB", (card_w, card_h), BG_CARD)
    draw = ImageDraw.Draw(img)

    # Header
    y = accent_h + pad_top
    icon_y = y + max(0, (header_h - icon_size) // 2)
    _draw_error_badge(draw, pad_x, icon_y, icon_size)

    text_x = pad_x + icon_size + icon_gap
    ty = y
    draw.text((text_x, ty), f"LAUNCH FAILED · EXIT CODE {exit_code or '1'}", fill=ERROR_RED, font=font_eyebrow)
    ty += lh_eyebrow + round(4 * s)
    for line in title_lines:
        draw.text((text_x, ty), line, fill=TEXT_PRIMARY, font=font_title)
        ty += lh_title + round(2 * s)

    close_box = (card_w - pad_x - close_size, y, card_w - pad_x, y + close_size)
    _draw_close_button(draw, close_box, hovered=close_hovered, scale=s)

    # Monospace log panel
    y += header_h + gap_header_log
    log_box = [pad_x, y, card_w - pad_x, y + log_box_h]
    draw.rounded_rectangle(log_box, radius=max(4, round(6 * s)), fill=BG_LOG, outline=DIVIDER, width=1)
    ly = y + log_pad
    for line in wrapped_log:
        draw.text((pad_x + log_pad, ly), line, fill=TEXT_SECONDARY if log_lines else TEXT_SUBTLE, font=font_mono)
        ly += lh_mono + round(2 * s)

    # Footer row
    y += log_box_h + gap_log_footer
    hint_y = y + max(0, (btn_h - _font_line_height(font_hint, round(14 * s))) // 2)
    draw.text((pad_x, hint_y), "Press Esc or Enter to dismiss", fill=TEXT_SUBTLE, font=font_hint)

    btn_box = (card_w - pad_x - btn_w, y, card_w - pad_x, y + btn_h)
    draw.rounded_rectangle(
        btn_box,
        radius=max(4, round(6 * s)),
        fill=BTN_HOVER if button_hovered else BTN_BG,
        outline=BORDER_CARD,
        width=1,
    )
    btn_label = "Close"
    tw = _text_width(draw, btn_label, font_btn)
    tx = btn_box[0] + round((btn_w - tw) / 2)
    ty_btn = btn_box[1] + max(0, (btn_h - lh_btn) // 2)
    draw.text((tx, ty_btn), btn_label, fill=TEXT_PRIMARY, font=font_btn)

    # Border & top red accent bar
    draw.rectangle([0, 0, card_w - 1, card_h - 1], outline=BORDER_ERROR, width=1)
    draw.rectangle([0, 0, card_w, accent_h], fill=ERROR_RED)

    if max_height > 0 and card_h > max_height:
        if s > 0.56:
            fit_scale = max(0.55, s * (max_height / float(card_h)) * 0.96)
            if fit_scale < s - 0.01:
                return render_error_card(
                    label, exit_code, log_lines,
                    width=max(280, round(ERROR_LOGICAL_WIDTH * fit_scale)),
                    scale=fit_scale,
                    close_hovered=close_hovered,
                    button_hovered=button_hovered,
                    max_height=max_height,
                    max_log_rows=max_log_rows,
                )
        if max_log_rows > 3:
            overflow_rows = max(1, math.ceil((card_h - max_height) / max(1, lh_mono + round(2 * s))))
            return render_error_card(
                label, exit_code, log_lines,
                width=card_w,
                scale=s,
                close_hovered=close_hovered,
                button_hovered=button_hovered,
                max_height=0,
                max_log_rows=max(3, len(wrapped_log) - overflow_rows),
            )

    return img, {"close": close_box, "button": btn_box}


class _X11DisplayInfo:
    """Query live XRandR screen size and Xft.dpi."""

    def __init__(self) -> None:
        self._d = None
        self._resources = None
        self._xatom_string = None
        try:
            self._init_xlib()
        except Exception:
            self._d = None

    def _init_xlib(self) -> None:
        try:
            from Xlib import Xatom, display as xdisplay
        except ImportError:
            import selkies
            selkies_dir = str(Path(selkies.__file__).parent)
            if selkies_dir not in sys.path:
                sys.path.insert(0, selkies_dir)
            from Xlib import Xatom, display as xdisplay
        self._d = xdisplay.Display()
        self._resources = self._d.intern_atom("RESOURCE_MANAGER")
        self._xatom_string = Xatom.STRING

    def metrics(self, fallback_w: int, fallback_h: int) -> tuple[int, int, float]:
        w, h, dpi = fallback_w, fallback_h, BASE_DPI
        if self._d is None:
            return w, h, dpi
        try:
            root = self._d.screen().root
            geom = root.get_geometry()
            if geom.width > 0 and geom.height > 0:
                w, h = int(geom.width), int(geom.height)
            prop = root.get_full_property(self._resources, self._xatom_string)
            if prop and isinstance(prop.value, bytes):
                text = prop.value.decode("utf-8", errors="replace")
                found = re.findall(r"^Xft\.dpi:\s*(\S+)", text, re.M)
                if found:
                    val = float(found[-1])
                    if DPI_RANGE[0] <= val <= DPI_RANGE[1]:
                        dpi = val
        except Exception:
            pass
        return w, h, dpi

    def close(self) -> None:
        if self._d is not None:
            try:
                self._d.close()
            except Exception:
                pass
            self._d = None


def _point_in_box(x: int, y: int, box: tuple[int, int, int, int] | None) -> bool:
    if not box:
        return False
    return box[0] <= x <= box[2] and box[1] <= y <= box[3]


def _pid_alive(pid: int) -> bool:
    if pid <= 0:
        return True
    try:
        os.kill(pid, 0)
        return True
    except ProcessLookupError:
        return False
    except PermissionError:
        return True


def run_gui_spinner(
    label: str,
    log_path: str,
    offset: int,
    root_pid: int = 0,
    allow_eessi: bool = True,
    *,
    role: str = "scidesktop-launch-status",
) -> int:
    """Display the animated HiDPI splash card until SIGTERM, dismissal, or root exit."""
    import tkinter as tk
    from PIL import ImageTk
    from launch_status import ProcessTracker, format_elapsed, read_trusted_progress, sanitize_text

    safe_label = sanitize_text(label, max_len=100) or "application"
    tracker = ProcessTracker(root_pid, label=safe_label, mode="gui")
    xinfo = _X11DisplayInfo()

    stop_flag = {"stop": False}

    def _handle_signal(_signum, _frame):
        stop_flag["stop"] = True

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    root = tk.Tk(className=role)
    root.withdraw()
    root.title(f"Starting {safe_label}")
    root.configure(bg="#111827")
    root.resizable(False, False)

    canvas = tk.Label(root, bd=0, highlightthickness=0, bg="#111827")
    canvas.pack()

    root.update_idletasks()
    try:
        icon_photo = ImageTk.PhotoImage(_make_badge_icon("app", 48))
        root.iconphoto(True, icon_photo)
    except Exception:
        icon_photo = None

    state = {
        "snap": tracker.sample(""),
        "last_sample": 0.0,
        "last_metrics": 0.0,
        "screen_w": root.winfo_screenwidth(),
        "screen_h": root.winfo_screenheight(),
        "dpi": BASE_DPI,
        "phase": 0.0,
        "close_hovered": False,
        "hitboxes": {},
        "base_key": None,
        "base_img": None,
        "base_scale": 1.0,
        "photo": None,
        "icon_photo": icon_photo,
        "last_geom": None,
        "user_moved": False,
        "drag_origin": None,
        "win_origin": None,
    }

    def _dismiss(_event=None):
        stop_flag["stop"] = True
        try:
            root.destroy()
        except tk.TclError:
            pass

    def _on_motion(event):
        hovered = _point_in_box(event.x, event.y, state["hitboxes"].get("close"))
        if hovered != state["close_hovered"]:
            state["close_hovered"] = hovered
            canvas.configure(cursor="hand2" if hovered else "")

    def _on_leave(_event):
        if state["close_hovered"]:
            state["close_hovered"] = False
            canvas.configure(cursor="")

    def _on_press(event):
        if _point_in_box(event.x, event.y, state["hitboxes"].get("close")):
            return
        state["drag_origin"] = (event.x_root, event.y_root)
        state["win_origin"] = (root.winfo_x(), root.winfo_y())

    def _on_drag(event):
        if state["drag_origin"] is None or state["win_origin"] is None:
            return
        dx = event.x_root - state["drag_origin"][0]
        dy = event.y_root - state["drag_origin"][1]
        if abs(dx) > 2 or abs(dy) > 2:
            state["user_moved"] = True
        nx = state["win_origin"][0] + dx
        ny = state["win_origin"][1] + dy
        if state["last_geom"]:
            cw, ch, _, _ = state["last_geom"]
            state["last_geom"] = (cw, ch, nx, ny)
            root.geometry(f"{cw}x{ch}+{nx}+{ny}")

    def _on_release(event):
        state["drag_origin"] = None
        state["win_origin"] = None
        if _point_in_box(event.x, event.y, state["hitboxes"].get("close")):
            _dismiss()

    canvas.bind("<Motion>", _on_motion)
    canvas.bind("<Leave>", _on_leave)
    canvas.bind("<ButtonPress-1>", _on_press)
    canvas.bind("<B1-Motion>", _on_drag)
    canvas.bind("<ButtonRelease-1>", _on_release)
    root.bind("<Escape>", _dismiss)
    root.protocol("WM_DELETE_WINDOW", _dismiss)

    def _tick():
        if stop_flag["stop"] or (root_pid > 0 and not _pid_alive(root_pid)):
            stop_flag["stop"] = True
            try:
                root.destroy()
            except tk.TclError:
                pass
            return
        try:
            now = time.monotonic()
            if now - state["last_metrics"] >= 0.25 or state["last_metrics"] == 0.0:
                state["last_metrics"] = now
                sw, sh, dpi = xinfo.metrics(root.winfo_screenwidth(), root.winfo_screenheight())
                if (sw, sh, dpi) != (state["screen_w"], state["screen_h"], state["dpi"]):
                    state["screen_w"], state["screen_h"], state["dpi"] = sw, sh, dpi
                    # Re-center if screen geometry or DPI changed (e.g. Selkies connect).
                    state["user_moved"] = False

            if now - state["last_sample"] >= 0.25 or state["last_sample"] == 0.0:
                state["last_sample"] = now
                marker = (
                    read_trusted_progress(log_path, offset=offset, allow_eessi=True, allow_scidesktop=False)
                    if allow_eessi and not tracker.has_app_activity()
                    else ""
                )
                state["snap"] = tracker.sample(marker, now=now)

            card_w, eff_scale = compute_card_width(
                state["screen_w"], state["dpi"], SPINNER_LOGICAL_WIDTH,
                screen_h=state["screen_h"], logical_height=230,
            )
            taskbar_px = round(48 * max(1.0, state["dpi"] / BASE_DPI))
            usable_h = max(180, state["screen_h"] - taskbar_px)
            max_card_h = max(160, usable_h - round(24 * eff_scale))
            snap = state["snap"]
            elapsed_str = format_elapsed(snap["elapsed"])
            base_key = (
                safe_label, snap["stage"], snap["activity"], elapsed_str,
                card_w, round(eff_scale, 3), max_card_h, state["close_hovered"],
            )
            if base_key != state["base_key"] or state["base_img"] is None:
                base_img, hitboxes = render_spinner_card(
                    safe_label,
                    snap["stage"],
                    snap["activity"],
                    elapsed_str,
                    phase=state["phase"],
                    width=card_w,
                    scale=eff_scale,
                    close_hovered=state["close_hovered"],
                    max_height=max_card_h,
                )
                state["base_key"] = base_key
                state["base_img"] = base_img
                state["base_scale"] = base_img.size[0] / float(SPINNER_LOGICAL_WIDTH)
                state["hitboxes"] = hitboxes
                img = base_img
            else:
                img = state["base_img"].copy()
                _paint_progress_bar(img, state["hitboxes"]["bar"], state["phase"], state["base_scale"])

            state["phase"] = (state["phase"] + 0.036) % 1.0

            photo = ImageTk.PhotoImage(img)
            canvas.configure(image=photo)
            state["photo"] = photo

            cw, ch = img.size
            if state["user_moved"] and state["last_geom"]:
                _, _, ux, uy = state["last_geom"]
                x = max(0, min(ux, max(0, state["screen_w"] - cw)))
                y = max(0, min(uy, max(0, usable_h - ch)))
            else:
                x = max(0, (state["screen_w"] - cw) // 2)
                y = max(0, (usable_h - ch) // 2)
            geom = (cw, ch, x, y)
            if geom != state["last_geom"]:
                state["last_geom"] = geom
                root.geometry(f"{cw}x{ch}+{x}+{y}")

            root.after(85, _tick)
        except Exception:
            stop_flag["stop"] = True
            try:
                root.destroy()
            except tk.TclError:
                pass

    try:
        _tick()
        if not stop_flag["stop"]:
            root.deiconify()
            root.mainloop()
    finally:
        xinfo.close()
    return 0


def run_gui_error(
    label: str,
    exit_code: str,
    log_path: str,
    offset: int = 0,
    *,
    role: str = "scidesktop-launch-error",
) -> int:
    """Display a centered HiDPI dark error dialog with the log tail."""
    import tkinter as tk
    from PIL import ImageTk
    from launch_status import read_log_tail, sanitize_text

    safe_label = sanitize_text(label, max_len=100) or "application"
    safe_rc = sanitize_text(exit_code, max_len=16) or "1"
    tail = read_log_tail(log_path, offset=offset, max_lines=14)
    xinfo = _X11DisplayInfo()

    stop_flag = {"stop": False}

    def _handle_signal(_signum, _frame):
        stop_flag["stop"] = True

    signal.signal(signal.SIGTERM, _handle_signal)
    signal.signal(signal.SIGINT, _handle_signal)

    root = tk.Tk(className=role)
    root.withdraw()
    root.title(f"Could not start {safe_label}")
    root.configure(bg="#111827")
    root.resizable(False, False)

    canvas = tk.Label(root, bd=0, highlightthickness=0, bg="#111827")
    canvas.pack()

    root.update_idletasks()
    try:
        icon_photo = ImageTk.PhotoImage(_make_badge_icon("error", 48))
        root.iconphoto(True, icon_photo)
    except Exception:
        icon_photo = None

    opened_at = time.monotonic()
    state = {
        "screen_w": root.winfo_screenwidth(),
        "screen_h": root.winfo_screenheight(),
        "dpi": BASE_DPI,
        "close_hovered": False,
        "button_hovered": False,
        "hitboxes": {},
        "photo": None,
        "icon_photo": icon_photo,
        "last_geom": None,
        "needs_render": True,
    }

    def _dismiss(_event=None):
        stop_flag["stop"] = True
        try:
            root.destroy()
        except tk.TclError:
            pass

    def _dismiss_on_return(_event=None):
        # Ignore stray Enter keystrokes aimed at a terminal right as the error maps.
        if time.monotonic() - opened_at < 1.0:
            return
        _dismiss()

    def _render():
        card_w, eff_scale = compute_card_width(
            state["screen_w"], state["dpi"], ERROR_LOGICAL_WIDTH,
            screen_h=state["screen_h"], logical_height=420,
        )
        taskbar_px = round(48 * max(1.0, state["dpi"] / BASE_DPI))
        usable_h = max(200, state["screen_h"] - taskbar_px)
        max_card_h = max(180, usable_h - round(24 * eff_scale))
        img, hitboxes = render_error_card(
            safe_label,
            safe_rc,
            tail,
            width=card_w,
            scale=eff_scale,
            close_hovered=state["close_hovered"],
            button_hovered=state["button_hovered"],
            max_height=max_card_h,
        )
        state["hitboxes"] = hitboxes
        photo = ImageTk.PhotoImage(img)
        canvas.configure(image=photo)
        state["photo"] = photo
        cw, ch = img.size
        x = max(0, (state["screen_w"] - cw) // 2)
        y = max(0, (usable_h - ch) // 2)
        geom = (cw, ch, x, y)
        if geom != state["last_geom"]:
            state["last_geom"] = geom
            root.geometry(f"{cw}x{ch}+{x}+{y}")
        state["needs_render"] = False

    def _on_motion(event):
        ch = _point_in_box(event.x, event.y, state["hitboxes"].get("close"))
        bh = _point_in_box(event.x, event.y, state["hitboxes"].get("button"))
        if ch != state["close_hovered"] or bh != state["button_hovered"]:
            state["close_hovered"] = ch
            state["button_hovered"] = bh
            canvas.configure(cursor="hand2" if (ch or bh) else "")
            state["needs_render"] = True

    def _on_leave(_event):
        if state["close_hovered"] or state["button_hovered"]:
            state["close_hovered"] = False
            state["button_hovered"] = False
            canvas.configure(cursor="")
            state["needs_render"] = True

    def _on_release(event):
        if _point_in_box(event.x, event.y, state["hitboxes"].get("close")) or _point_in_box(
            event.x, event.y, state["hitboxes"].get("button")
        ):
            _dismiss()

    canvas.bind("<Motion>", _on_motion)
    canvas.bind("<Leave>", _on_leave)
    canvas.bind("<ButtonRelease-1>", _on_release)
    root.bind("<Escape>", _dismiss)
    root.bind("<Return>", _dismiss_on_return)
    root.protocol("WM_DELETE_WINDOW", _dismiss)

    def _tick():
        if stop_flag["stop"]:
            try:
                root.destroy()
            except tk.TclError:
                pass
            return
        try:
            sw, sh, dpi = xinfo.metrics(root.winfo_screenwidth(), root.winfo_screenheight())
            if (sw, sh, dpi) != (state["screen_w"], state["screen_h"], state["dpi"]):
                state["screen_w"], state["screen_h"], state["dpi"] = sw, sh, dpi
                state["needs_render"] = True
            if state["needs_render"]:
                _render()
            root.after(150, _tick)
        except Exception:
            stop_flag["stop"] = True
            try:
                root.destroy()
            except tk.TclError:
                pass

    try:
        _tick()
        if not stop_flag["stop"]:
            root.deiconify()
            root.mainloop()
    finally:
        xinfo.close()
    return 0
