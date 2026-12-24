"""Tests for the treepulse CLI."""

from __future__ import annotations

from pathlib import Path

from treepulse.cli import main


def test_cli_themes_and_samples() -> None:
    assert main(["themes"]) == 0
    assert main(["samples"]) == 0


def test_cli_render_sample_png(tmp_path: Path) -> None:
    out = tmp_path / "out.png"
    rc = main(
        [
            "render",
            "--sample",
            "historical_empires",
            "--chart",
            "treemap",
            "--theme",
            "archival-atlas",
            "--width",
            "480",
            "--height",
            "270",
            "--supersample",
            "1",
            "-o",
            str(out),
        ]
    )
    assert rc == 0
    assert out.exists() and out.stat().st_size > 1000


def test_cli_render_csv_input(tmp_path: Path) -> None:
    csv_file = tmp_path / "shares.csv"
    csv_file.write_text(
        "period,category,name,value\n"
        "2025,Energy,Solar,45\n"
        "2025,Energy,Wind,35\n"
        "2025,Grid,Storage,20\n",
        encoding="utf-8",
    )
    out = tmp_path / "shares.png"
    rc = main(
        [
            "render",
            str(csv_file),
            "--chart",
            "sunburst",
            "--theme",
            "obsidian-neon",
            "--width",
            "480",
            "--height",
            "270",
            "--supersample",
            "1",
            "-o",
            str(out),
        ]
    )
    assert rc == 0
    assert out.exists()
