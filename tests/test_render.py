"""Tests for high-DPI treemap and sunburst frame rendering."""

from __future__ import annotations

import pytest

from treepulse.io import get_sample_dataset, parse_csv
from treepulse.models import RenderConfig
from treepulse.render import render_frame, render_frames
from treepulse.themes import list_themes


@pytest.mark.parametrize("theme_name", [t.name for t in list_themes()])
@pytest.mark.parametrize("chart", ["treemap", "sunburst"])
def test_render_all_themes_and_charts(theme_name: str, chart: str) -> None:
    ts = get_sample_dataset("sp500_sectors")
    cfg = RenderConfig(chart=chart, theme=theme_name, width=640, height=360, supersample=1)
    img = render_frame(ts, cfg, progress=1.0)
    assert img.size == (640, 360)
    assert img.mode == "RGBA"
    # Verify non-blank render
    extrema = img.getextrema()
    assert any(hi > lo for lo, hi in extrema[:3])


def test_transparent_mode_preserves_alpha_corners() -> None:
    ts = get_sample_dataset("world_gdp")
    cfg = RenderConfig(
        chart="sunburst",
        theme="obsidian-neon",
        width=640,
        height=360,
        supersample=1,
        transparent=True,
    )
    img = render_frame(ts, cfg, progress=1.0)
    assert img.getpixel((0, 0))[3] == 0


def test_render_cjk_labels_cleanly() -> None:
    csv_text = """period,category,name,value
2025,半導体,エヌビディア,420
2025,半導体,台湾積体電路,210
2025,クラウド,マイクロソフト,340
"""
    ts = parse_csv(csv_text, title="世界AI市場シェア", prefix="$", unit="B")
    cfg = RenderConfig(
        chart="treemap", theme="editorial-pastel", width=640, height=360, supersample=1
    )
    img = render_frame(ts, cfg)
    assert img.size == (640, 360)


def test_render_frames_generator_produces_expected_sequence() -> None:
    ts = get_sample_dataset("ai_infrastructure")
    cfg = RenderConfig(
        chart="treemap",
        theme="obsidian-neon",
        width=320,
        height=180,
        fps=6,
        duration_per_step=0.5,
        hold_start=0.2,
        hold_end=0.2,
        supersample=1,
    )
    frames = list(render_frames(ts, cfg))
    assert len(frames) >= 4
    assert all(f.size == (320, 180) for f in frames)
