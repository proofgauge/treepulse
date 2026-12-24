"""Tests for studio themes and color utilities."""

from __future__ import annotations

import pytest

from treepulse.themes import (
    contrast_text_color,
    delta_heatmap_color,
    get_theme,
    hex_to_rgb,
    list_themes,
)


def test_all_four_required_themes_exist() -> None:
    names = {t.name for t in list_themes()}
    assert {"market-heatmap", "editorial-pastel", "obsidian-neon", "archival-atlas"} <= names


def test_unknown_theme_raises() -> None:
    with pytest.raises(ValueError, match="Unknown theme"):
        get_theme("vaporwave-999")


def test_delta_heatmap_color_polarity() -> None:
    pos = delta_heatmap_color(4.0, dark_mode=True)
    neg = delta_heatmap_color(-4.0, dark_mode=True)
    assert pos[1] > pos[0]  # Green dominant for positive delta
    assert neg[0] > neg[1]  # Red dominant for negative delta


def test_contrast_text_color_switches_for_light_and_dark() -> None:
    assert contrast_text_color(hex_to_rgb("#FFFFFF")) == (20, 24, 31)
    assert contrast_text_color(hex_to_rgb("#0B0F17")) == (248, 250, 252)
