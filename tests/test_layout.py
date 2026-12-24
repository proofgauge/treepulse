"""Tests for squarified treemap, sunburst geometry, and temporal interpolation."""

from __future__ import annotations

import pytest

from treepulse.io import get_sample_dataset
from treepulse.layout import (
    Rect,
    compute_sunburst_layout,
    compute_treemap_layout,
    ease_in_out_cubic,
    interpolate_snapshots,
    sample_timeseries,
    squarify,
)


def test_squarify_conserves_total_area() -> None:
    bounds = Rect(0, 0, 1000, 600)
    values = [50, 30, 20, 15, 10, 5]
    rects = squarify(values, bounds)
    assert len(rects) == len(values)
    total_area = sum(r.area for r in rects)
    assert total_area == pytest.approx(bounds.area, rel=1e-4)


def test_squarify_no_overlap_and_within_bounds() -> None:
    bounds = Rect(10, 20, 800, 500)
    rects = squarify([100, 80, 60, 40, 20, 10], bounds)
    for r in rects:
        assert r.x >= bounds.x - 1e-6
        assert r.y >= bounds.y - 1e-6
        assert r.x2 <= bounds.x2 + 1e-6
        assert r.y2 <= bounds.y2 + 1e-6
    for i in range(len(rects)):
        for j in range(i + 1, len(rects)):
            a, b = rects[i], rects[j]
            overlap_x = min(a.x2, b.x2) - max(a.x, b.x)
            overlap_y = min(a.y2, b.y2) - max(a.y, b.y)
            assert overlap_x <= 1e-4 or overlap_y <= 1e-4


def test_squarify_empty_and_zero_values() -> None:
    assert squarify([], Rect(0, 0, 100, 100)) == []
    zeros = squarify([0, 0], Rect(0, 0, 100, 100))
    assert all(r.area == 0 for r in zeros)


def test_treemap_layout_shares_sum_to_one() -> None:
    ts = get_sample_dataset("sp500_sectors")
    groups = compute_treemap_layout(ts.snapshots[-1], Rect(0, 0, 1200, 600))
    assert len(groups) == len(ts.snapshots[-1].groups)
    assert sum(g.share for g in groups) == pytest.approx(1.0, rel=1e-4)
    tile_share_sum = sum(t.share for g in groups for t in g.tiles)
    assert tile_share_sum == pytest.approx(1.0, rel=1e-4)


def test_sunburst_layout_covers_360_degrees() -> None:
    ts = get_sample_dataset("world_gdp")
    inner, outer = compute_sunburst_layout(ts.snapshots[-1])
    assert len(inner) == len(ts.snapshots[-1].groups)
    assert sum(w.end_angle - w.start_angle for w in inner) == pytest.approx(360.0, rel=1e-4)
    assert sum(w.end_angle - w.start_angle for w in outer) == pytest.approx(360.0, rel=1e-4)


def test_temporal_interpolation_midpoint() -> None:
    ts = get_sample_dataset("ai_infrastructure")
    s0, s1 = ts.snapshots[0], ts.snapshots[1]
    mid = interpolate_snapshots(s0, s1, 0.5)
    expected_total = (s0.total + s1.total) * 0.5
    assert mid.total == pytest.approx(expected_total, rel=1e-3)


def test_sample_timeseries_endpoints() -> None:
    ts = get_sample_dataset("sp500_sectors")
    first, pos0 = sample_timeseries(ts, 0.0)
    last, pos1 = sample_timeseries(ts, 1.0)
    assert pos0 == 0.0
    assert pos1 == pytest.approx(len(ts.snapshots) - 1)
    assert first.total == pytest.approx(ts.snapshots[0].total, rel=1e-4)
    assert last.total == pytest.approx(ts.snapshots[-1].total, rel=1e-4)


def test_easing_bounds() -> None:
    assert ease_in_out_cubic(0.0) == 0.0
    assert ease_in_out_cubic(0.5) == pytest.approx(0.5)
    assert ease_in_out_cubic(1.0) == 1.0
