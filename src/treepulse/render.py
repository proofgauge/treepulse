"""High-DPI 2x supersampled Treemap and Sunburst frame renderer."""

from __future__ import annotations

import math
from collections.abc import Iterator

import numpy as np
from PIL import Image, ImageDraw

from .fonts import fit_text, load_font_for_text, measure_text
from .layout import (
    Rect,
    SunburstWedge,
    TreemapTile,
    compute_sunburst_layout,
    compute_treemap_layout,
    ease_out_cubic,
    sample_timeseries,
)
from .models import RenderConfig, Snapshot, TimeSeries
from .themes import (
    RGB,
    Theme,
    blend_rgb,
    contrast_text_color,
    delta_heatmap_color,
    get_theme,
    hex_to_rgb,
    hex_to_rgba,
    shade_for_rank,
)


def _make_background(width: int, height: int, theme: Theme, transparent: bool) -> Image.Image:
    """Create the base canvas (transparent RGBA or gradient + optional paper grain)."""
    if transparent:
        return Image.new("RGBA", (width, height), (0, 0, 0, 0))

    c_top = np.array(hex_to_rgb(theme.bg_primary), dtype=np.float32)
    c_bot = np.array(hex_to_rgb(theme.bg_secondary), dtype=np.float32)

    y_grad = np.linspace(0.0, 1.0, height, dtype=np.float32)[:, None, None]
    arr = c_top[None, None, :] * (1.0 - y_grad) + c_bot[None, None, :] * y_grad
    arr = np.broadcast_to(arr, (height, width, 3)).copy()

    if theme.paper_grain:
        rng = np.random.default_rng(42)
        noise = rng.normal(0.0, 3.2, size=(height, width, 1)).astype(np.float32)
        arr = np.clip(arr + noise, 0, 255)

    rgba = np.empty((height, width, 4), dtype=np.uint8)
    rgba[:, :, :3] = arr.astype(np.uint8)
    rgba[:, :, 3] = 255
    return Image.fromarray(rgba, mode="RGBA")


def _draw_rounded_rect_with_gradient(
    canvas: Image.Image,
    rect: Rect,
    base_rgb: RGB,
    radius: int,
    border_rgb: RGB | None = None,
    border_width: int = 1,
    neon_glow: bool = False,
) -> None:
    """Draw a softly shaded rounded rectangle tile directly onto the RGBA canvas."""
    x0 = int(round(rect.x))
    y0 = int(round(rect.y))
    x1 = int(round(rect.x2))
    y1 = int(round(rect.y2))
    w = x1 - x0
    h = y1 - y0
    if w < 2 or h < 2:
        return

    r = max(0, min(radius, w // 2, h // 2))

    if neon_glow:
        fill_top = blend_rgb(base_rgb, (10, 14, 28), 0.56)
        fill_bot = blend_rgb(base_rgb, (6, 9, 19), 0.76)
        outline_col = blend_rgb(base_rgb, (255, 255, 255), 0.25)
    else:
        fill_top = blend_rgb(base_rgb, (255, 255, 255), 0.07)
        fill_bot = blend_rgb(base_rgb, (0, 0, 0), 0.08)
        outline_col = border_rgb

    top_arr = np.array(fill_top, dtype=np.float32)
    bot_arr = np.array(fill_bot, dtype=np.float32)
    t = np.linspace(0.0, 1.0, h, dtype=np.float32)[:, None, None]
    grad = (top_arr[None, None, :] * (1.0 - t) + bot_arr[None, None, :] * t).astype(np.uint8)
    patch = np.empty((h, w, 4), dtype=np.uint8)
    patch[:, :, :3] = np.broadcast_to(grad, (h, w, 3))
    patch[:, :, 3] = 255

    mask = Image.new("L", (w, h), 0)
    mdraw = ImageDraw.Draw(mask)
    mdraw.rounded_rectangle([0, 0, w - 1, h - 1], radius=r, fill=255)

    tile_img = Image.fromarray(patch, mode="RGBA")
    tile_img.putalpha(mask)
    canvas.alpha_composite(tile_img, dest=(x0, y0))

    if outline_col is not None and border_width > 0:
        draw = ImageDraw.Draw(canvas)
        draw.rounded_rectangle(
            [x0, y0, x1 - 1, y1 - 1],
            radius=r,
            outline=(*outline_col, 235 if neon_glow else 160),
            width=border_width,
        )
        if neon_glow and w > 10 and h > 10:
            draw.line(
                [(x0 + r, y0 + border_width), (x1 - r - 1, y0 + border_width)],
                fill=(*blend_rgb(base_rgb, (255, 255, 255), 0.55), 190),
                width=max(1, border_width // 2),
            )


def _resolve_tile_color(
    theme: Theme,
    cat_index: int,
    item_index: int,
    group_size: int,
    explicit_color: str | None,
    group_color: str | None,
    delta: float | None,
    heatmap_mode: bool,
) -> RGB:
    if heatmap_mode and delta is not None:
        return delta_heatmap_color(delta, dark_mode=theme.dark_mode)
    if explicit_color:
        return hex_to_rgb(explicit_color)
    base_hex = group_color or theme.palette[cat_index % len(theme.palette)]
    base_rgb = hex_to_rgb(base_hex)
    return shade_for_rank(base_rgb, item_index, group_size, dark_mode=theme.dark_mode)


def _draw_tile_labels(
    draw: ImageDraw.ImageDraw,
    tile: TreemapTile,
    tile_rgb: RGB,
    ts: TimeSeries,
    theme: Theme,
    scale: int,
    show_delta: bool,
    neon_glow: bool,
) -> None:
    """Adaptive zero-overflow label layout inside a treemap tile."""
    r = tile.rect
    pad_x = max(5 * scale, min(12 * scale, r.w * 0.08))
    pad_y = max(4 * scale, min(10 * scale, r.h * 0.08))
    avail_w = r.w - 2.0 * pad_x
    avail_h = r.h - 2.0 * pad_y
    if avail_w < 26 * scale or avail_h < 14 * scale:
        return

    effective_bg = blend_rgb(tile_rgb, (8, 12, 24), 0.65) if neon_glow else tile_rgb
    fg = contrast_text_color(effective_bg)
    fg_sub = blend_rgb(fg, effective_bg, 0.22)

    label_text = tile.item.display_label
    share_str = f"{tile.share * 100:.1f}%"
    val_str = ts.format_value(tile.item.value)
    delta_str = ""
    if show_delta and tile.item.delta is not None:
        delta = tile.item.delta
        delta_str = f"{delta:+.2g}%" if 0 < abs(delta) < 0.1 else f"{delta:+.1f}%"

    area_factor = math.sqrt(max(1.0, avail_w * avail_h)) / (8.2 * scale)
    title_size = int(max(10 * scale, min(26 * scale, area_factor * scale, avail_h * 0.42)))
    title_font = load_font_for_text(label_text, theme.body_font_style, "bold", title_size)
    fitted_title = fit_text(label_text, title_font, avail_w)
    if not fitted_title:
        return
    _, th = measure_text(fitted_title, title_font)

    sub_size = max(9 * scale, int(title_size * 0.66))
    sub_font = load_font_for_text(val_str, theme.body_font_style, "semibold", sub_size)
    meta_size = max(8 * scale, int(title_size * 0.58))
    meta_font = load_font_for_text(share_str, theme.body_font_style, "regular", meta_size)

    line_gap = max(2 * scale, int(title_size * 0.2))

    lines: list[tuple[str, object, RGB]] = [(fitted_title, title_font, fg)]
    used_h = th

    if avail_h >= used_h + line_gap + sub_size * 1.15:
        combined = (
            share_str if val_str.strip() == share_str.strip() else f"{val_str}  ·  {share_str}"
        )
        cw, ch = measure_text(combined, sub_font)
        if cw <= avail_w:
            lines.append((combined, sub_font, fg_sub))
            used_h += line_gap + ch
        else:
            sw, sh = measure_text(share_str, sub_font)
            if sw <= avail_w:
                lines.append((share_str, sub_font, fg_sub))
                used_h += line_gap + sh

    if delta_str and avail_h >= used_h + line_gap + meta_size * 1.15:
        dw, dh = measure_text(delta_str, meta_font)
        if dw <= avail_w:
            if theme.default_heatmap:
                d_col = fg
            else:
                d_col = hex_to_rgb(
                    theme.positive_color if (tile.item.delta or 0) >= 0 else theme.negative_color
                )
            lines.append((delta_str, meta_font, d_col))
            used_h += line_gap + dh
    elif (
        tile.item.ticker
        and tile.item.name != tile.item.ticker
        and avail_h >= used_h + line_gap + meta_size * 1.15
    ):
        fitted_name = fit_text(tile.item.name, meta_font, avail_w)
        if fitted_name:
            _, nh = measure_text(fitted_name, meta_font)
            lines.append((fitted_name, meta_font, fg_sub))
            used_h += line_gap + nh

    cur_y = r.y + (r.h - used_h) * 0.48
    cx = r.x + r.w * 0.5
    for text, fnt, col in lines:
        lw, lh = measure_text(text, fnt)  # type: ignore[arg-type]
        tx = cx - lw * 0.5
        if theme.dark_mode:
            draw.text((tx, cur_y + scale), text, font=fnt, fill=(0, 0, 0, 90))
        draw.text((tx, cur_y), text, font=fnt, fill=(*col, 255))
        cur_y += lh + line_gap


def _draw_header_and_frame(
    canvas: Image.Image,
    ts: TimeSeries,
    snapshot: Snapshot,
    theme: Theme,
    scale: int,
    transparent: bool,
) -> tuple[float, float]:
    """Draw title, subtitle, period counter, total readout, and optional frame."""
    w, h = canvas.size
    draw = ImageDraw.Draw(canvas)
    margin_x = int(32 * scale)
    top_y = int(20 * scale)

    if theme.double_frame and not transparent:
        b_col = hex_to_rgba(theme.panel_border, 220)
        pad1 = int(10 * scale)
        pad2 = int(15 * scale)
        draw.rectangle([pad1, pad1, w - pad1, h - pad1], outline=b_col, width=max(1, 2 * scale))
        draw.rectangle([pad2, pad2, w - pad2, h - pad2], outline=b_col, width=max(1, scale))
        margin_x = int(38 * scale)
        top_y = int(26 * scale)

    title_size = int(26 * scale)
    sub_size = int(13 * scale)
    title_font = load_font_for_text(ts.title, theme.title_font_style, "bold", title_size)
    sub_font = load_font_for_text(ts.subtitle or " ", theme.body_font_style, "regular", sub_size)

    period_str = snapshot.period or ""
    total_str = f"Total {ts.format_value(snapshot.total)}"
    period_font = load_font_for_text(
        period_str or "0", theme.title_font_style, "bold", int(28 * scale)
    )
    total_font = load_font_for_text(total_str, theme.body_font_style, "semibold", int(13 * scale))

    pw, ph = measure_text(period_str, period_font) if period_str else (0, 0)
    tot_w, tot_h = measure_text(total_str, total_font)
    right_block_w = max(pw, tot_w) + int(24 * scale)

    max_title_w = w - 2 * margin_x - right_block_w
    fitted_title = fit_text(ts.title, title_font, max_title_w)
    draw.text(
        (margin_x, top_y),
        fitted_title,
        font=title_font,
        fill=hex_to_rgba(theme.title_color, 255),
    )
    _, th = measure_text(fitted_title, title_font)

    sub_text = ts.subtitle
    if snapshot.note:
        sub_text = f"{sub_text}  ·  {snapshot.note}" if sub_text else snapshot.note
    if sub_text:
        fitted_sub = fit_text(sub_text, sub_font, max_title_w)
        draw.text(
            (margin_x, top_y + th + int(5 * scale)),
            fitted_sub,
            font=sub_font,
            fill=hex_to_rgba(theme.subtitle_color, 255),
        )

    right_x = w - margin_x
    if period_str:
        draw.text(
            (right_x - pw, top_y - int(2 * scale)),
            period_str,
            font=period_font,
            fill=hex_to_rgba(theme.accent_color, 255),
        )
    draw.text(
        (right_x - tot_w, top_y + max(ph, th) + int(4 * scale)),
        total_str,
        font=total_font,
        fill=hex_to_rgba(theme.subtitle_color, 255),
    )

    header_bottom = top_y + max(th + sub_size + int(16 * scale), ph + tot_h + int(14 * scale))

    draw.line(
        [(margin_x, header_bottom), (w - margin_x, header_bottom)],
        fill=hex_to_rgba(theme.panel_border, 180),
        width=max(1, scale),
    )

    bottom_reserved = int(56 * scale) if theme.double_frame else int(50 * scale)
    return (float(header_bottom + int(12 * scale)), float(h - bottom_reserved))


def _draw_timeline_footer(
    canvas: Image.Image,
    ts: TimeSeries,
    progress: float,
    theme: Theme,
    scale: int,
    show_timeline: bool,
) -> None:
    """Draw the bottom timeline progress scrubber and optional source credit."""
    w, h = canvas.size
    draw = ImageDraw.Draw(canvas)
    margin_x = int(38 * scale) if theme.double_frame else int(32 * scale)
    footer_y = h - (int(36 * scale) if theme.double_frame else int(30 * scale))

    source_font = load_font_for_text(
        ts.source or " ", theme.body_font_style, "regular", int(11 * scale)
    )
    source_w = 0
    if ts.source:
        sw, sh = measure_text(ts.source, source_font)
        source_w = sw + int(24 * scale)
        draw.text(
            (w - margin_x - sw, footer_y - sh // 2),
            ts.source,
            font=source_font,
            fill=hex_to_rgba(theme.muted_color, 230),
        )

    if not show_timeline or len(ts.snapshots) <= 1:
        return

    track_x0 = margin_x
    track_x1 = w - margin_x - source_w
    if track_x1 - track_x0 < 120 * scale:
        return

    track_h = max(2, int(4 * scale))
    track_y = footer_y - int(4 * scale)
    draw.rounded_rectangle(
        [track_x0, track_y, track_x1, track_y + track_h],
        radius=track_h // 2,
        fill=hex_to_rgba(theme.timeline_track, 255),
    )

    clamped = max(0.0, min(1.0, progress))
    fill_x = track_x0 + (track_x1 - track_x0) * clamped
    if fill_x > track_x0 + 2:
        draw.rounded_rectangle(
            [track_x0, track_y, int(round(fill_x)), track_y + track_h],
            radius=track_h // 2,
            fill=hex_to_rgba(theme.timeline_fill, 255),
        )

    n = len(ts.snapshots)
    tick_font = load_font_for_text("2025", theme.body_font_style, "semibold", int(10 * scale))
    for i, snap in enumerate(ts.snapshots):
        frac = i / max(1, n - 1)
        tx = track_x0 + (track_x1 - track_x0) * frac
        active = frac <= clamped + 1e-4
        dot_r = int(4 * scale)
        dot_col = hex_to_rgba(theme.timeline_fill if active else theme.panel_border, 255)
        draw.ellipse(
            [
                tx - dot_r,
                track_y + track_h // 2 - dot_r,
                tx + dot_r,
                track_y + track_h // 2 + dot_r,
            ],
            fill=dot_col,
        )
        tw, _ = measure_text(snap.period, tick_font)
        lx = max(track_x0, min(track_x1 - tw, tx - tw * 0.5))
        draw.text(
            (lx, track_y + track_h + int(4 * scale)),
            snap.period,
            font=tick_font,
            fill=hex_to_rgba(theme.title_color if active else theme.muted_color, 235),
        )


def _render_treemap(
    canvas: Image.Image,
    ts: TimeSeries,
    snapshot: Snapshot,
    theme: Theme,
    config: RenderConfig,
    top_y: float,
    bottom_y: float,
    entrance: float,
) -> None:
    scale = config.supersample
    w, _ = canvas.size
    margin_x = float(38 * scale) if theme.double_frame else float(32 * scale)
    bounds = Rect(margin_x, top_y, w - 2.0 * margin_x, max(40.0, bottom_y - top_y))

    heatmap_mode = config.heatmap_mode if config.heatmap_mode is not None else theme.default_heatmap
    groups = compute_treemap_layout(
        snapshot,
        bounds,
        group_gap=float(7 * scale),
        tile_gap=float(3 * scale),
        header_height=float(24 * scale),
    )

    draw = ImageDraw.Draw(canvas)
    tile_counter = 0

    for g in groups:
        if g.rect.w < 4 or g.rect.h < 4:
            continue

        gx0, gy0, gx1, gy1 = (
            int(round(g.rect.x)),
            int(round(g.rect.y)),
            int(round(g.rect.x2)),
            int(round(g.rect.y2)),
        )
        draw.rounded_rectangle(
            [gx0, gy0, gx1, gy1],
            radius=theme.group_radius * scale,
            fill=hex_to_rgba(theme.panel_bg, 235 if not config.transparent else 210),
            outline=hex_to_rgba(theme.panel_border, 220),
            width=max(1, scale),
        )

        if g.header_rect.h >= 12 * scale:
            hx0, hy0, hx1, hy1 = (
                int(round(g.header_rect.x + scale)),
                int(round(g.header_rect.y + scale)),
                int(round(g.header_rect.x2 - scale)),
                int(round(g.header_rect.y2)),
            )
            draw.rounded_rectangle(
                [hx0, hy0, hx1, hy1],
                radius=max(1, (theme.group_radius - 1) * scale),
                fill=hex_to_rgba(theme.header_bg, 245),
            )
            accent_hex = g.color or theme.palette[g.category_index % len(theme.palette)]
            dot_r = int(3.5 * scale)
            dot_cx = hx0 + int(9 * scale)
            dot_cy = (hy0 + hy1) // 2
            draw.ellipse(
                [dot_cx - dot_r, dot_cy - dot_r, dot_cx + dot_r, dot_cy + dot_r],
                fill=hex_to_rgba(accent_hex, 255),
            )

            h_font = load_font_for_text(g.name, theme.body_font_style, "bold", int(11 * scale))
            share_text = f"{g.share * 100:.1f}%"
            s_font = load_font_for_text(
                share_text, theme.body_font_style, "semibold", int(10 * scale)
            )
            sw, sh = measure_text(share_text, s_font)

            show_share = (hx1 - hx0) > (sw + int(115 * scale))
            text_x0 = dot_cx + dot_r + int(6 * scale)
            max_name_w = (hx1 - text_x0 - int(8 * scale)) - (
                sw + int(10 * scale) if show_share else 0
            )
            label = fit_text(g.name.upper(), h_font, max_name_w)
            if label:
                _, lh = measure_text(label, h_font)
                draw.text(
                    (text_x0, dot_cy - lh // 2 - scale // 2),
                    label,
                    font=h_font,
                    fill=hex_to_rgba(theme.header_text, 255),
                )
            if show_share:
                draw.text(
                    (hx1 - sw - int(8 * scale), dot_cy - sh // 2 - scale // 2),
                    share_text,
                    font=s_font,
                    fill=hex_to_rgba(theme.muted_color, 240),
                )

        for tile in g.tiles:
            tile_counter += 1
            if tile.rect.w < 2 or tile.rect.h < 2:
                continue

            if entrance < 1.0:
                delay = min(0.45, (tile_counter % 14) * 0.03)
                local = ease_out_cubic((entrance - delay) / max(0.05, 1.0 - delay))
                if local <= 0.01:
                    continue
                s_factor = 0.84 + 0.16 * local
                cx = tile.rect.x + tile.rect.w * 0.5
                cy = tile.rect.y + tile.rect.h * 0.5
                nw = tile.rect.w * s_factor
                nh = tile.rect.h * s_factor
                draw_rect = Rect(cx - nw * 0.5, cy - nh * 0.5, nw, nh)
            else:
                draw_rect = tile.rect

            tile_rgb = _resolve_tile_color(
                theme=theme,
                cat_index=tile.category_index,
                item_index=tile.item_index,
                group_size=tile.group_size,
                explicit_color=tile.item.color,
                group_color=g.color,
                delta=tile.item.delta,
                heatmap_mode=heatmap_mode,
            )
            _draw_rounded_rect_with_gradient(
                canvas=canvas,
                rect=draw_rect,
                base_rgb=tile_rgb,
                radius=theme.tile_radius * scale,
                border_rgb=hex_to_rgb(theme.tile_border),
                border_width=max(1, scale if not theme.neon_glow else int(1.6 * scale)),
                neon_glow=theme.neon_glow,
            )
            if entrance >= 0.6:
                _draw_tile_labels(
                    draw=draw,
                    tile=TreemapTile(
                        item=tile.item,
                        rect=draw_rect,
                        share=tile.share,
                        category_index=tile.category_index,
                        item_index=tile.item_index,
                        group_size=tile.group_size,
                    ),
                    tile_rgb=tile_rgb,
                    ts=ts,
                    theme=theme,
                    scale=scale,
                    show_delta=config.show_delta,
                    neon_glow=theme.neon_glow,
                )


def _wedge_polygon(
    cx: float,
    cy: float,
    r_inner: float,
    r_outer: float,
    start_deg: float,
    end_deg: float,
    step_deg: float = 1.5,
) -> list[tuple[float, float]]:
    """Build an anti-aliased annular sector polygon (0 deg = 12 o'clock, clockwise)."""
    span = end_deg - start_deg
    if span <= 0.05:
        return []
    steps = max(2, int(math.ceil(span / step_deg)))
    outer_pts: list[tuple[float, float]] = []
    inner_pts: list[tuple[float, float]] = []
    for i in range(steps + 1):
        deg = start_deg + (span * i) / steps
        rad = math.radians(deg - 90.0)
        cos_a = math.cos(rad)
        sin_a = math.sin(rad)
        outer_pts.append((cx + r_outer * cos_a, cy + r_outer * sin_a))
        inner_pts.append((cx + r_inner * cos_a, cy + r_inner * sin_a))
    inner_pts.reverse()
    return outer_pts + inner_pts


def _paste_rotated_label(
    canvas: Image.Image,
    text: str,
    font: object,
    color: RGB,
    cx: float,
    cy: float,
    angle_deg: float,
    dark_shadow: bool,
) -> None:
    """Render crisp rotated text centered at (cx, cy) via alpha compositing."""
    tw, th = measure_text(text, font)  # type: ignore[arg-type]
    if tw <= 0 or th <= 0:
        return
    pad = 8
    patch = Image.new("RGBA", (tw + pad * 2, th + pad * 2), (0, 0, 0, 0))
    pdraw = ImageDraw.Draw(patch)
    if dark_shadow:
        pdraw.text((pad, pad + 2), text, font=font, fill=(0, 0, 0, 110))
    pdraw.text((pad, pad), text, font=font, fill=(*color, 255))

    rot = patch.rotate(angle_deg, resample=Image.Resampling.BICUBIC, expand=True)
    px = int(round(cx - rot.width * 0.5))
    py = int(round(cy - rot.height * 0.5))
    canvas.alpha_composite(rot, dest=(px, py))


def _render_sunburst(
    canvas: Image.Image,
    ts: TimeSeries,
    snapshot: Snapshot,
    theme: Theme,
    config: RenderConfig,
    top_y: float,
    bottom_y: float,
    entrance: float,
) -> None:
    scale = config.supersample
    w, _ = canvas.size
    margin_x = float(38 * scale) if theme.double_frame else float(32 * scale)
    avail_h = max(80.0, bottom_y - top_y)
    avail_w = w - 2.0 * margin_x

    show_side_legend = config.show_legend and (avail_w > avail_h * 1.18)
    legend_w = min(avail_w * 0.34, float(380 * scale)) if show_side_legend else 0.0
    chart_w = avail_w - (legend_w + float(24 * scale) if show_side_legend else 0.0)

    cx = margin_x + chart_w * 0.5
    cy = top_y + avail_h * 0.5
    max_r = min(chart_w, avail_h) * 0.475

    r_hole = max_r * 0.34
    r_inner_0 = r_hole + float(4 * scale)
    r_inner_1 = max_r * 0.65
    r_outer_0 = r_inner_1 + float(4 * scale)
    r_outer_1 = max_r

    if entrance < 1.0:
        e = ease_out_cubic(entrance)
        r_inner_1 = r_inner_0 + (r_inner_1 - r_inner_0) * e
        r_outer_0 = r_inner_1 + float(4 * scale)
        r_outer_1 = r_outer_0 + (max_r - r_outer_0) * e

    inner_wedges, outer_wedges = compute_sunburst_layout(snapshot)
    heatmap_mode = config.heatmap_mode if config.heatmap_mode is not None else theme.default_heatmap
    draw = ImageDraw.Draw(canvas)
    gap_col = (0, 0, 0, 0) if config.transparent else hex_to_rgba(theme.bg_primary, 255)

    def _draw_ring(wedges: list[SunburstWedge], r0: float, r1: float, is_outer: bool) -> None:
        if r1 <= r0 + 1:
            return
        ring_thickness = r1 - r0
        mid_r = (r0 + r1) * 0.5
        angular_gap = 0.65 if is_outer else 0.9

        for wedge in wedges:
            span = wedge.end_angle - wedge.start_angle
            if span <= 0.2:
                continue
            a0 = wedge.start_angle + min(angular_gap * 0.5, span * 0.18)
            a1 = wedge.end_angle - min(angular_gap * 0.5, span * 0.18)
            if a1 <= a0:
                continue

            if is_outer:
                rgb = _resolve_tile_color(
                    theme=theme,
                    cat_index=wedge.category_index,
                    item_index=wedge.item_index,
                    group_size=wedge.group_size,
                    explicit_color=wedge.color,
                    group_color=None,
                    delta=wedge.delta,
                    heatmap_mode=heatmap_mode,
                )
            else:
                base_hex = wedge.color or theme.palette[wedge.category_index % len(theme.palette)]
                rgb = hex_to_rgb(base_hex)

            fill_rgb = blend_rgb(rgb, (10, 14, 28), 0.45) if theme.neon_glow else rgb
            pts = _wedge_polygon(cx, cy, r0, r1, a0, a1)
            if len(pts) < 3:
                continue
            draw.polygon(pts, fill=(*fill_rgb, 255))
            if theme.neon_glow:
                outline_rgb = blend_rgb(rgb, (255, 255, 255), 0.35)
                draw.line(pts + [pts[0]], fill=(*outline_rgb, 230), width=max(1, int(1.5 * scale)))
            elif not config.transparent:
                draw.line(pts + [pts[0]], fill=gap_col, width=max(1, scale))

            if entrance < 0.7:
                continue
            arc_len = math.radians(a1 - a0) * mid_r
            if arc_len < 34 * scale or ring_thickness < 22 * scale:
                continue

            mid_deg = (a0 + a1) * 0.5
            mid_rad = math.radians(mid_deg - 90.0)
            lx = cx + mid_r * math.cos(mid_rad)
            ly = cy + mid_r * math.sin(mid_rad)

            font_size = int(min(13 * scale if not is_outer else 11 * scale, ring_thickness * 0.28))
            font_size = max(9 * scale, font_size)
            font = load_font_for_text(wedge.label, theme.body_font_style, "bold", font_size)

            tangential_space = arc_len * 0.84
            radial_space = ring_thickness * 0.82
            use_radial = is_outer and radial_space > tangential_space * 1.15 and span >= 9.0

            max_text_w = radial_space if use_radial else tangential_space
            fitted = fit_text(wedge.label, font, max_text_w)
            if not fitted or len(fitted) < 2:
                continue
            tw, th = measure_text(fitted, font)
            if not use_radial and (tw > tangential_space or th > ring_thickness * 0.75):
                continue
            if use_radial and (tw > radial_space or th > arc_len * 0.75):
                continue

            if use_radial:
                rot_angle = -(mid_deg - 90.0)
                if 180.0 < (mid_deg % 360.0) < 360.0:
                    rot_angle += 180.0
            else:
                rot_angle = -mid_deg
                if 90.0 < (mid_deg % 360.0) < 270.0:
                    rot_angle += 180.0

            fg = contrast_text_color(fill_rgb)
            _paste_rotated_label(
                canvas=canvas,
                text=fitted,
                font=font,
                color=fg,
                cx=lx,
                cy=ly,
                angle_deg=rot_angle,
                dark_shadow=theme.dark_mode,
            )

    _draw_ring(inner_wedges, r_inner_0, r_inner_1, is_outer=False)
    _draw_ring(outer_wedges, r_outer_0, r_outer_1, is_outer=True)

    med_r = r_hole - float(2 * scale)
    if med_r > 20 * scale:
        draw.ellipse(
            [cx - med_r, cy - med_r, cx + med_r, cy + med_r],
            fill=hex_to_rgba(theme.panel_bg, 245 if not config.transparent else 225),
            outline=hex_to_rgba(theme.panel_border, 230),
            width=max(1, int(1.5 * scale)),
        )
        p_text = snapshot.period or "TOTAL"
        t_text = ts.format_value(snapshot.total)
        cap_text = "TOTAL SHARE"

        p_font = load_font_for_text(
            p_text, theme.title_font_style, "bold", int(min(22 * scale, med_r * 0.34))
        )
        t_font = load_font_for_text(
            t_text, theme.body_font_style, "bold", int(min(18 * scale, med_r * 0.27))
        )
        c_font = load_font_for_text(
            cap_text, theme.body_font_style, "semibold", int(min(9 * scale, med_r * 0.14))
        )

        pw, ph = measure_text(p_text, p_font)
        tw, th = measure_text(t_text, t_font)
        cw, ch = measure_text(cap_text, c_font)
        total_stack = ph + th + ch + int(10 * scale)
        sy = cy - total_stack * 0.5

        draw.text(
            (cx - pw * 0.5, sy), p_text, font=p_font, fill=hex_to_rgba(theme.accent_color, 255)
        )
        draw.text(
            (cx - tw * 0.5, sy + ph + int(5 * scale)),
            t_text,
            font=t_font,
            fill=hex_to_rgba(theme.title_color, 255),
        )
        draw.text(
            (cx - cw * 0.5, sy + ph + th + int(10 * scale)),
            cap_text,
            font=c_font,
            fill=hex_to_rgba(theme.muted_color, 230),
        )

    if show_side_legend:
        lx0 = margin_x + chart_w + float(20 * scale)
        lx1 = w - margin_x
        ly0 = top_y + float(8 * scale)
        ly1 = bottom_y - float(8 * scale)
        draw.rounded_rectangle(
            [int(lx0), int(ly0), int(lx1), int(ly1)],
            radius=theme.group_radius * scale,
            fill=hex_to_rgba(theme.panel_bg, 235 if not config.transparent else 215),
            outline=hex_to_rgba(theme.panel_border, 220),
            width=max(1, scale),
        )

        pad = int(16 * scale)
        cur_y = int(ly0) + pad
        hdr_font = load_font_for_text(
            "CATEGORY BREAKDOWN", theme.body_font_style, "bold", int(11 * scale)
        )
        draw.text(
            (int(lx0) + pad, cur_y),
            "CATEGORY BREAKDOWN",
            font=hdr_font,
            fill=hex_to_rgba(theme.muted_color, 240),
        )
        cur_y += int(24 * scale)

        row_font = load_font_for_text(
            "Category", theme.body_font_style, "semibold", int(12 * scale)
        )
        val_font = load_font_for_text("10.0T", theme.body_font_style, "bold", int(11 * scale))
        inner_w = (lx1 - lx0) - 2 * pad

        sorted_groups = sorted(inner_wedges, key=lambda wg: wg.value, reverse=True)
        max_share = max((wg.share for wg in sorted_groups), default=1.0)
        for wg in sorted_groups[:6]:
            if cur_y + int(42 * scale) > ly1 - pad:
                break
            col_hex = wg.color or theme.palette[wg.category_index % len(theme.palette)]
            col_rgba = hex_to_rgba(col_hex, 255)

            sw_s = int(10 * scale)
            draw.rounded_rectangle(
                [
                    int(lx0) + pad,
                    cur_y + int(2 * scale),
                    int(lx0) + pad + sw_s,
                    cur_y + int(2 * scale) + sw_s,
                ],
                radius=int(2 * scale),
                fill=col_rgba,
            )

            v_fmt = ts.format_value(wg.value)
            s_fmt = f"{wg.share * 100:.1f}%"
            right_lbl = s_fmt if v_fmt.strip() == s_fmt.strip() else f"{v_fmt} ({s_fmt})"
            rw, _ = measure_text(right_lbl, val_font)
            name_lbl = fit_text(wg.name, row_font, inner_w - sw_s - rw - int(18 * scale))
            draw.text(
                (int(lx0) + pad + sw_s + int(8 * scale), cur_y),
                name_lbl,
                font=row_font,
                fill=hex_to_rgba(theme.title_color, 255),
            )
            draw.text(
                (int(lx1) - pad - rw, cur_y + scale),
                right_lbl,
                font=val_font,
                fill=hex_to_rgba(theme.subtitle_color, 255),
            )

            bar_y = cur_y + int(20 * scale)
            bar_h = int(5 * scale)
            draw.rounded_rectangle(
                [int(lx0) + pad, bar_y, int(lx1) - pad, bar_y + bar_h],
                radius=bar_h // 2,
                fill=hex_to_rgba(theme.timeline_track, 220),
            )
            bar_fill = int(inner_w * (wg.share / max(1e-6, max_share)))
            if bar_fill > 2:
                draw.rounded_rectangle(
                    [int(lx0) + pad, bar_y, int(lx0) + pad + bar_fill, bar_y + bar_h],
                    radius=bar_h // 2,
                    fill=col_rgba,
                )
            cur_y += int(38 * scale)

        if cur_y + int(70 * scale) < ly1 - pad:
            cur_y += int(8 * scale)
            draw.line(
                [(int(lx0) + pad, cur_y), (int(lx1) - pad, cur_y)],
                fill=hex_to_rgba(theme.panel_border, 160),
                width=max(1, scale),
            )
            cur_y += int(14 * scale)
            draw.text(
                (int(lx0) + pad, cur_y),
                "LARGEST CONSTITUENTS",
                font=hdr_font,
                fill=hex_to_rgba(theme.muted_color, 240),
            )
            cur_y += int(22 * scale)
            top_items = sorted(outer_wedges, key=lambda wg: wg.value, reverse=True)
            small_font = load_font_for_text(
                "Item", theme.body_font_style, "regular", int(11 * scale)
            )
            for item in top_items[:5]:
                if cur_y + int(22 * scale) > ly1 - pad:
                    break
                r_lbl = f"{item.share * 100:.1f}%"
                rw, _ = measure_text(r_lbl, val_font)
                l_lbl = fit_text(f"{item.name}", small_font, inner_w - rw - int(14 * scale))
                draw.text(
                    (int(lx0) + pad, cur_y),
                    l_lbl,
                    font=small_font,
                    fill=hex_to_rgba(theme.title_color, 240),
                )
                draw.text(
                    (int(lx1) - pad - rw, cur_y),
                    r_lbl,
                    font=val_font,
                    fill=hex_to_rgba(theme.accent_color, 245),
                )
                cur_y += int(22 * scale)


def render_frame(
    ts: TimeSeries,
    config: RenderConfig | None = None,
    *,
    progress: float = 1.0,
    entrance: float = 1.0,
) -> Image.Image:
    """Render a single anti-aliased RGBA frame at target width x height."""
    cfg = config or RenderConfig()
    theme = get_theme(cfg.theme)
    ss = max(1, int(cfg.supersample))
    hi_w = cfg.width * ss
    hi_h = cfg.height * ss

    if cfg.snapshot_index is not None:
        idx = cfg.snapshot_index
        if not 0 <= idx < len(ts.snapshots):
            raise ValueError(f"Snapshot index {idx} is out of range.")
        snapshot = ts.snapshots[idx]
        eff_progress = idx / max(1, len(ts.snapshots) - 1) if len(ts.snapshots) > 1 else 1.0
    else:
        snapshot, _ = sample_timeseries(ts, progress)
        eff_progress = progress

    canvas = _make_background(hi_w, hi_h, theme, transparent=cfg.transparent)
    top_y, bottom_y = _draw_header_and_frame(
        canvas=canvas,
        ts=ts,
        snapshot=snapshot,
        theme=theme,
        scale=ss,
        transparent=cfg.transparent,
    )

    if cfg.chart == "sunburst":
        _render_sunburst(canvas, ts, snapshot, theme, cfg, top_y, bottom_y, entrance=entrance)
    else:
        _render_treemap(canvas, ts, snapshot, theme, cfg, top_y, bottom_y, entrance=entrance)

    _draw_timeline_footer(
        canvas=canvas,
        ts=ts,
        progress=eff_progress,
        theme=theme,
        scale=ss,
        show_timeline=cfg.show_timeline,
    )

    if ss > 1:
        return canvas.resize((cfg.width, cfg.height), Image.Resampling.LANCZOS)
    return canvas


def frame_counts(ts: TimeSeries, cfg: RenderConfig) -> tuple[int, int, int]:
    """Return intro, interpolation and end hold lengths on the encoder time base."""
    fps = cfg.fps
    n_snaps = len(ts.snapshots)
    if not n_snaps:
        raise ValueError("TimeSeries has no snapshots.")
    if cfg.snapshot_index is not None:
        raise ValueError("An exact snapshot index is only available for a PNG.")
    if not math.isfinite(fps) or fps <= 0:
        raise ValueError("FPS must be positive and finite.")
    if not math.isfinite(cfg.duration_per_step) or cfg.duration_per_step <= 0:
        raise ValueError("Step duration must be positive and finite.")
    if any(not math.isfinite(h) or h < 0 for h in (cfg.hold_start, cfg.hold_end)):
        raise ValueError("Holds must be finite and non-negative.")

    # Keep at least one frame per snapshot, including both endpoints.
    duration = (n_snaps - 1) * cfg.duration_per_step if n_snaps > 1 else 1.5
    morph_frames = max(n_snaps, round(duration * fps))
    return round(cfg.hold_start * fps), morph_frames, round(cfg.hold_end * fps)


def _progress_steps(steps: int, count: int) -> Iterator[float]:
    """Assign each snapshot to the nearest frame and interpolate between those frames."""
    if steps == 0:
        for _ in range(count):
            yield 1.0
        return
    start = 0
    for i in range(steps):
        end = round((i + 1) * (count - 1) / steps)
        for f in range(start, end):
            yield (i + (f - start) / (end - start)) / steps
        start = end
    yield 1.0


def render_frames(ts: TimeSeries, config: RenderConfig | None = None) -> Iterator[Image.Image]:
    """Yield every animation frame for the time series."""
    cfg = config or RenderConfig()
    intro, active, outro = frame_counts(ts, cfg)
    total = intro + active + outro
    pop_frames = min(total, max(1, round(0.45 * cfg.fps))) if cfg.pop_in else 0
    steps = len(ts.snapshots) - 1
    positions = _progress_steps(steps, active)
    for f in range(total):
        entrance = (f + 1) / pop_frames if f < pop_frames else 1.0
        if f < intro:
            progress = 0.0 if steps else 1.0
        elif f < intro + active:
            progress = next(positions)
        else:
            progress = 1.0
        yield render_frame(ts, cfg, progress=progress, entrance=entrance)
