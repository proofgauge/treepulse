"""Tests for PNG, GIF, MP4, and transparent-alpha WebM exports."""

from __future__ import annotations

import shutil
import subprocess
from pathlib import Path

import pytest
from PIL import Image

from treepulse.export import export_animation
from treepulse.io import get_sample_dataset
from treepulse.models import RenderConfig


def test_export_png(tmp_path: Path) -> None:
    ts = get_sample_dataset("world_gdp")
    out = tmp_path / "frame.png"
    cfg = RenderConfig(
        chart="treemap", theme="editorial-pastel", width=480, height=270, supersample=1
    )
    export_animation(ts, out, cfg)
    assert out.exists() and out.stat().st_size > 1000
    with Image.open(out) as im:
        assert im.size == (480, 270)


def test_export_gif_animated(tmp_path: Path) -> None:
    ts = get_sample_dataset("ai_infrastructure")
    out = tmp_path / "anim.gif"
    cfg = RenderConfig(
        chart="sunburst",
        theme="obsidian-neon",
        width=360,
        height=202,
        fps=6,
        duration_per_step=0.5,
        hold_start=0.1,
        hold_end=0.2,
        supersample=1,
    )
    export_animation(ts, out, cfg)
    assert out.exists() and out.stat().st_size > 1000
    with Image.open(out) as im:
        assert getattr(im, "is_animated", False)
        assert getattr(im, "n_frames", 1) >= 4


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_export_mp4(tmp_path: Path) -> None:
    ts = get_sample_dataset("ai_infrastructure")
    out = tmp_path / "video.mp4"
    cfg = RenderConfig(
        chart="treemap",
        theme="market-heatmap",
        width=320,
        height=180,
        fps=6,
        duration_per_step=0.4,
        hold_start=0.1,
        hold_end=0.1,
        supersample=1,
    )
    export_animation(ts, out, cfg)
    assert out.exists() and out.stat().st_size > 1000


@pytest.mark.skipif(shutil.which("ffmpeg") is None, reason="ffmpeg not installed")
def test_export_transparent_webm(tmp_path: Path) -> None:
    ts = get_sample_dataset("ai_infrastructure")
    out = tmp_path / "alpha.webm"
    cfg = RenderConfig(
        chart="sunburst",
        theme="obsidian-neon",
        width=320,
        height=180,
        fps=6,
        duration_per_step=0.4,
        hold_start=0.1,
        hold_end=0.1,
        supersample=1,
        transparent=True,
    )
    export_animation(ts, out, cfg)
    assert out.exists() and out.stat().st_size > 1000
    if shutil.which("ffprobe"):
        probe = subprocess.run(
            [
                "ffprobe",
                "-v",
                "error",
                "-select_streams",
                "v:0",
                "-show_entries",
                "stream=codec_name,pix_fmt",
                "-of",
                "default=nw=1",
                str(out),
            ],
            capture_output=True,
            text=True,
            check=True,
        )
        assert "vp9" in probe.stdout


def test_unsupported_extension_raises(tmp_path: Path) -> None:
    ts = get_sample_dataset("world_gdp")
    with pytest.raises(ValueError, match="Unsupported output extension"):
        export_animation(ts, tmp_path / "out.avi")
