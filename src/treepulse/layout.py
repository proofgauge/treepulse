"""Squarified treemap, multi-ring sunburst layout, and temporal interpolation."""

from __future__ import annotations

import math
from dataclasses import dataclass

from .models import CategoryGroup, LeafItem, Snapshot, TimeSeries


@dataclass(slots=True)
class Rect:
    x: float
    y: float
    w: float
    h: float

    @property
    def x2(self) -> float:
        return self.x + self.w

    @property
    def y2(self) -> float:
        return self.y + self.h

    @property
    def area(self) -> float:
        return max(0.0, self.w) * max(0.0, self.h)


@dataclass(slots=True)
class TreemapTile:
    item: LeafItem
    rect: Rect
    share: float
    category_index: int
    item_index: int
    group_size: int


@dataclass(slots=True)
class TreemapGroupLayout:
    name: str
    rect: Rect
    header_rect: Rect
    body_rect: Rect
    total: float
    share: float
    category_index: int
    color: str | None
    tiles: list[TreemapTile]


@dataclass(slots=True)
class SunburstWedge:
    name: str
    label: str
    category: str
    value: float
    share: float
    delta: float | None
    start_angle: float  # degrees, 0 = 12 o'clock, clockwise
    end_angle: float
    ring: int  # 0 = inner category ring, 1 = outer leaf ring
    category_index: int
    item_index: int
    group_size: int
    color: str | None = None


def ease_in_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    if t < 0.5:
        return 4.0 * t * t * t
    return 1.0 - ((-2.0 * t + 2.0) ** 3) / 2.0


def ease_out_cubic(t: float) -> float:
    t = max(0.0, min(1.0, t))
    return 1.0 - (1.0 - t) ** 3


def _worst_aspect(row: list[float], short_side: float) -> float:
    if not row or short_side <= 0:
        return float("inf")
    s = sum(row)
    if s <= 0:
        return float("inf")
    r_max = max(row)
    r_min = min(row)
    if r_min <= 0:
        return float("inf")
    s2 = s * s
    w2 = short_side * short_side
    if s2 == 0 or w2 * r_min == 0:
        return float("inf")
    return max((w2 * r_max) / s2, s2 / (w2 * r_min))


def squarify(values: list[float], rect: Rect) -> list[Rect]:
    """Bruls-Huizing-van Wijk squarified treemap layout preserving input order."""
    n = len(values)
    indexed = [(i, max(0.0, float(v))) for i, v in enumerate(values)]
    total = math.fsum(v for _, v in indexed)
    if total <= 0 or rect.w <= 0 or rect.h <= 0:
        # A category can be smaller than the inter-tile gap while it fades.
        # Retain one empty rectangle per item so indices still match.
        return [Rect(rect.x, rect.y, 0.0, 0.0) for _ in range(n)]

    # Normalize values to match rectangle area
    order = sorted(indexed, key=lambda pair: pair[1], reverse=True)
    areas = [(i, (v / total) * rect.area) for i, v in order if v > 0]

    result: list[Rect] = [Rect(rect.x, rect.y, 0.0, 0.0) for _ in range(n)]
    rx, ry, rw, rh = rect.x, rect.y, rect.w, rect.h

    def _layout_row(row_items: list[tuple[int, float]]) -> None:
        nonlocal rx, ry, rw, rh
        row_area = sum(a for _, a in row_items)
        if row_area <= 0 or rw <= 0 or rh <= 0:
            return
        if rw >= rh:
            # Lay out vertically along the left edge
            col_w = min(rw, row_area / rh)
            cy = ry
            for orig_idx, area in row_items:
                item_h = area / col_w if col_w > 0 else 0.0
                result[orig_idx] = Rect(rx, cy, col_w, item_h)
                cy += item_h
            rx += col_w
            rw = max(0.0, rw - col_w)
        else:
            # Lay out horizontally along the top edge
            row_h = min(rh, row_area / rw)
            cx = rx
            for orig_idx, area in row_items:
                item_w = area / row_h if row_h > 0 else 0.0
                result[orig_idx] = Rect(cx, ry, item_w, row_h)
                cx += item_w
            ry += row_h
            rh = max(0.0, rh - row_h)

    current_row: list[tuple[int, float]] = []
    for item in areas:
        short_side = min(rw, rh)
        if short_side <= 0:
            break
        if not current_row:
            current_row.append(item)
            continue
        cur_vals = [a for _, a in current_row]
        next_vals = cur_vals + [item[1]]
        if _worst_aspect(next_vals, short_side) <= _worst_aspect(cur_vals, short_side):
            current_row.append(item)
        else:
            _layout_row(current_row)
            current_row = [item]
    if current_row:
        _layout_row(current_row)

    return result


def compute_treemap_layout(
    snapshot: Snapshot,
    bounds: Rect,
    *,
    group_gap: float = 6.0,
    tile_gap: float = 3.0,
    header_height: float = 26.0,
) -> list[TreemapGroupLayout]:
    """Compute nested hierarchical squarified treemap geometry."""
    valid_groups = [g for g in snapshot.groups if g.total > 0]
    if not valid_groups or bounds.w <= 0 or bounds.h <= 0:
        return []

    total = math.fsum(g.total for g in valid_groups)
    group_rects = squarify([g.total for g in valid_groups], bounds)
    layouts: list[TreemapGroupLayout] = []

    for g_idx, (group, raw_rect) in enumerate(zip(valid_groups, group_rects, strict=True)):
        half_gap = group_gap * 0.5
        gx = raw_rect.x + half_gap
        gy = raw_rect.y + half_gap
        gw = max(0.0, raw_rect.w - group_gap)
        gh = max(0.0, raw_rect.h - group_gap)
        g_rect = Rect(gx, gy, gw, gh)

        # Only reserve header if group is tall & wide enough
        eff_header = header_height if (gh >= header_height * 2.1 and gw >= 54.0) else 0.0
        header_rect = Rect(gx, gy, gw, eff_header)
        pad = tile_gap
        body_rect = Rect(
            gx + pad,
            gy + eff_header + pad,
            max(0.0, gw - 2.0 * pad),
            max(0.0, gh - eff_header - 2.0 * pad),
        )

        valid_items = [it for it in group.items if it.value > 0]
        item_rects = squarify([it.value for it in valid_items], body_rect)
        tiles: list[TreemapTile] = []
        for i_idx, (item, r) in enumerate(zip(valid_items, item_rects, strict=True)):
            t_half = tile_gap * 0.5
            inset = Rect(
                r.x + t_half,
                r.y + t_half,
                max(0.0, r.w - tile_gap),
                max(0.0, r.h - tile_gap),
            )
            tiles.append(
                TreemapTile(
                    item=item,
                    rect=inset,
                    share=(item.value / total) if total > 0 else 0.0,
                    category_index=g_idx,
                    item_index=i_idx,
                    group_size=len(valid_items),
                )
            )

        layouts.append(
            TreemapGroupLayout(
                name=group.name,
                rect=g_rect,
                header_rect=header_rect,
                body_rect=body_rect,
                total=group.total,
                share=(group.total / total) if total > 0 else 0.0,
                category_index=g_idx,
                color=group.color,
                tiles=tiles,
            )
        )
    return layouts


def compute_sunburst_layout(
    snapshot: Snapshot,
    *,
    start_angle_deg: float = 0.0,
) -> tuple[list[SunburstWedge], list[SunburstWedge]]:
    """Compute inner (category) and outer (leaf) radial wedge angles."""
    valid_groups = [g for g in snapshot.groups if g.total > 0]
    total = math.fsum(g.total for g in valid_groups)
    if total <= 0:
        return ([], [])

    inner_wedges: list[SunburstWedge] = []
    outer_wedges: list[SunburstWedge] = []
    cur_angle = start_angle_deg

    for g_idx, group in enumerate(valid_groups):
        g_span = (group.total / total) * 360.0
        g_end = cur_angle + g_span
        inner_wedges.append(
            SunburstWedge(
                name=group.name,
                label=group.name,
                category=group.name,
                value=group.total,
                share=group.total / total,
                delta=None,
                start_angle=cur_angle,
                end_angle=g_end,
                ring=0,
                category_index=g_idx,
                item_index=0,
                group_size=len(valid_groups),
                color=group.color,
            )
        )

        valid_items = sorted(
            [it for it in group.items if it.value > 0],
            key=lambda x: x.value,
            reverse=True,
        )
        item_angle = cur_angle
        for i_idx, item in enumerate(valid_items):
            span = (item.value / group.total) * g_span if group.total > 0 else 0.0
            i_end = item_angle + span
            outer_wedges.append(
                SunburstWedge(
                    name=item.name,
                    label=item.display_label,
                    category=group.name,
                    value=item.value,
                    share=item.value / total,
                    delta=item.delta,
                    start_angle=item_angle,
                    end_angle=i_end,
                    ring=1,
                    category_index=g_idx,
                    item_index=i_idx,
                    group_size=len(valid_items),
                    color=item.color or group.color,
                )
            )
            item_angle = i_end

        cur_angle = g_end

    return (inner_wedges, outer_wedges)


def interpolate_snapshots(snap_a: Snapshot, snap_b: Snapshot, t: float) -> Snapshot:
    """Smoothly interpolate values and deltas between two snapshots."""
    if not 0 <= t <= 1:
        raise ValueError("Interpolation time must be between 0 and 1.")
    if t == 0:
        return snap_a
    if t == 1:
        return snap_b
    eased = ease_in_out_cubic(t)
    nearest = snap_a if eased < 0.5 else snap_b
    groups_a = {g.name: g for g in snap_a.groups}
    groups_b = {g.name: g for g in snap_b.groups}
    merged_groups: list[CategoryGroup] = []
    for cat in groups_a | groups_b:
        group_a = groups_a.get(cat)
        group_b = groups_b.get(cat)
        group = (group_a or group_b) if eased < 0.5 else (group_b or group_a)
        assert group is not None
        map_a = {it.id: it for it in group_a.items} if group_a else {}
        map_b = {it.id: it for it in group_b.items} if group_b else {}
        all_ids = map_a | map_b
        merged_items: list[LeafItem] = []
        for item_id in all_ids:
            ia = map_a.get(item_id)
            ib = map_b.get(item_id)
            ref = (ia or ib) if eased < 0.5 else (ib or ia)
            assert ref is not None
            va = ia.value if ia else 0.0
            vb = ib.value if ib else 0.0
            v = (1.0 - eased) * va + eased * vb
            if v == 0:
                continue
            # A missing percentage is unknown. It must not become a measured zero.
            delta = ref.delta
            if ia and ib and ia.delta is not None and ib.delta is not None:
                delta = (1.0 - eased) * ia.delta + eased * ib.delta
            merged_items.append(
                LeafItem(
                    id=item_id,
                    name=ref.name,
                    category=cat,
                    value=v,
                    delta=delta,
                    ticker=ref.ticker,
                    color=ref.color,
                    subtitle=ref.subtitle,
                )
            )
        if merged_items:
            merged_groups.append(CategoryGroup(name=cat, items=merged_items, color=group.color))

    return Snapshot(period=nearest.period, groups=merged_groups, note=nearest.note)


def sample_timeseries(ts: TimeSeries, progress: float) -> tuple[Snapshot, float]:
    """Return the interpolated snapshot at normalized progress in [0.0, 1.0]."""
    snaps = ts.snapshots
    if not snaps:
        raise ValueError("TimeSeries has no snapshots.")
    if not 0 <= progress <= 1:
        raise ValueError("Progress must be between 0 and 1.")
    pos = progress * (len(snaps) - 1)
    nearest = round(pos)
    if abs(pos - nearest) <= 2 * math.ulp(pos):
        return snaps[nearest], float(nearest)
    idx = math.floor(pos)
    local_t = pos - idx
    return (interpolate_snapshots(snaps[idx], snaps[idx + 1], local_t), pos)
