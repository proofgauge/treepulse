"""Studio and museum-grade visual themes for treepulse."""

from __future__ import annotations

from dataclasses import dataclass

RGBA = tuple[int, int, int, int]
RGB = tuple[int, int, int]


def hex_to_rgb(value: str) -> RGB:
    """Convert a #RRGGBB hex string to an RGB tuple."""
    h = value.lstrip("#")
    if len(h) == 3:
        h = "".join(ch * 2 for ch in h)
    return (int(h[0:2], 16), int(h[2:4], 16), int(h[4:6], 16))


def hex_to_rgba(value: str, alpha: int = 255) -> RGBA:
    r, g, b = hex_to_rgb(value)
    return (r, g, b, alpha)


def blend_rgb(c1: RGB, c2: RGB, t: float) -> RGB:
    t = max(0.0, min(1.0, t))
    return (
        int(round(c1[0] + (c2[0] - c1[0]) * t)),
        int(round(c1[1] + (c2[1] - c1[1]) * t)),
        int(round(c1[2] + (c2[2] - c1[2]) * t)),
    )


def relative_luminance(rgb: RGB) -> float:
    def _lin(ch: int) -> float:
        s = ch / 255.0
        return s / 12.92 if s <= 0.03928 else ((s + 0.055) / 1.055) ** 2.4

    return 0.2126 * _lin(rgb[0]) + 0.7152 * _lin(rgb[1]) + 0.0722 * _lin(rgb[2])


def contrast_text_color(bg: RGB, light: RGB = (248, 250, 252), dark: RGB = (20, 24, 31)) -> RGB:
    """Pick high-contrast foreground text color for a given tile background."""
    return dark if relative_luminance(bg) > 0.36 else light


def shade_for_rank(base: RGB, index: int, total: int, dark_mode: bool) -> RGB:
    """Create harmonious shade variations within a category."""
    if total <= 1:
        return base
    frac = index / max(1, total - 1)
    if dark_mode:
        target = blend_rgb(base, (12, 16, 28), 0.34)
        highlight = blend_rgb(base, (255, 255, 255), 0.14)
        return blend_rgb(highlight, target, frac)
    target = blend_rgb(base, (255, 252, 246), 0.26)
    deep = blend_rgb(base, (25, 20, 16), 0.14)
    return blend_rgb(deep, target, frac)


def delta_heatmap_color(delta: float, dark_mode: bool = True) -> RGB:
    """Map percentage delta (e.g. -5.0 to +5.0) to a crisp S&P heatmap color."""
    clamped = max(-5.0, min(5.0, delta))
    neutral = (45, 55, 72) if dark_mode else (148, 163, 184)
    if clamped >= 0:
        t = clamped / 5.0
        mid_pos = (21, 128, 61) if dark_mode else (74, 158, 108)
        hi_pos = (22, 163, 74) if dark_mode else (34, 139, 78)
        if t < 0.45:
            return blend_rgb(neutral, mid_pos, t / 0.45)
        return blend_rgb(mid_pos, hi_pos, (t - 0.45) / 0.55)
    t = abs(clamped) / 5.0
    mid_neg = (185, 28, 28) if dark_mode else (204, 82, 82)
    hi_neg = (153, 27, 27) if dark_mode else (168, 44, 44)
    if t < 0.45:
        return blend_rgb(neutral, mid_neg, t / 0.45)
    return blend_rgb(mid_neg, hi_neg, (t - 0.45) / 0.55)


@dataclass(frozen=True, slots=True)
class Theme:
    """Complete visual design tokens for a treepulse theme."""

    name: str
    display_name: str
    description: str
    dark_mode: bool
    bg_primary: str
    bg_secondary: str
    panel_bg: str
    panel_border: str
    header_bg: str
    header_text: str
    title_color: str
    subtitle_color: str
    muted_color: str
    accent_color: str
    timeline_track: str
    timeline_fill: str
    tile_border: str
    tile_radius: int
    group_radius: int
    title_font_style: str  # "sans" | "serif"
    body_font_style: str  # "sans" | "serif"
    default_heatmap: bool
    double_frame: bool
    neon_glow: bool
    paper_grain: bool
    palette: tuple[str, ...]
    positive_color: str
    negative_color: str


THEMES: dict[str, Theme] = {
    "market-heatmap": Theme(
        name="market-heatmap",
        display_name="Market Heatmap",
        description="Institutional S&P 500 sector heatmap with delta-driven green/red tiles.",
        dark_mode=True,
        bg_primary="#0B0F17",
        bg_secondary="#111827",
        panel_bg="#121A26",
        panel_border="#243044",
        header_bg="#1B2434",
        header_text="#E2E8F0",
        title_color="#F8FAFC",
        subtitle_color="#94A3B8",
        muted_color="#64748B",
        accent_color="#22C55E",
        timeline_track="#1E293B",
        timeline_fill="#22C55E",
        tile_border="#0B0F17",
        tile_radius=4,
        group_radius=6,
        title_font_style="sans",
        body_font_style="sans",
        default_heatmap=True,
        double_frame=False,
        neon_glow=False,
        paper_grain=False,
        palette=(
            "#2563EB",
            "#0D9488",
            "#7C3AED",
            "#D97706",
            "#DC2626",
            "#0284C7",
            "#059669",
            "#DB2777",
        ),
        positive_color="#4ADE80",
        negative_color="#F87171",
    ),
    "editorial-pastel": Theme(
        name="editorial-pastel",
        display_name="Editorial Pastel",
        description="Warm documentary & magazine aesthetic inspired by Vox and NYT graphics.",
        dark_mode=False,
        bg_primary="#FAF7F2",
        bg_secondary="#F2ECE1",
        panel_bg="#FFFFFF",
        panel_border="#DFD6C7",
        header_bg="#EDE5D8",
        header_text="#292524",
        title_color="#1C1917",
        subtitle_color="#57534E",
        muted_color="#78716C",
        accent_color="#C85A38",
        timeline_track="#E2D9CB",
        timeline_fill="#C85A38",
        tile_border="#FAF7F2",
        tile_radius=6,
        group_radius=8,
        title_font_style="serif",
        body_font_style="sans",
        default_heatmap=False,
        double_frame=False,
        neon_glow=False,
        paper_grain=False,
        palette=(
            "#D4765A",
            "#5B8C75",
            "#5B7FA6",
            "#D1A054",
            "#8E6B91",
            "#4A8D9A",
            "#929B56",
            "#C77780",
        ),
        positive_color="#15803D",
        negative_color="#B91C1C",
    ),
    "obsidian-neon": Theme(
        name="obsidian-neon",
        display_name="Obsidian Neon",
        description="Sleek dark broadcast studio with luminous cyber-accent borders.",
        dark_mode=True,
        bg_primary="#070913",
        bg_secondary="#0E1326",
        panel_bg="#0D1224",
        panel_border="#1F2B4D",
        header_bg="#141C36",
        header_text="#E0F2FE",
        title_color="#F8FAFC",
        subtitle_color="#94A3B8",
        muted_color="#64748B",
        accent_color="#06B6D4",
        timeline_track="#18223E",
        timeline_fill="#06B6D4",
        tile_border="#070913",
        tile_radius=6,
        group_radius=8,
        title_font_style="sans",
        body_font_style="sans",
        default_heatmap=False,
        double_frame=False,
        neon_glow=True,
        paper_grain=False,
        palette=(
            "#0891B2",
            "#BE185D",
            "#7C3AED",
            "#D97706",
            "#059669",
            "#2563EB",
            "#E11D48",
            "#0284C7",
        ),
        positive_color="#34D399",
        negative_color="#FB7185",
    ),
    "archival-atlas": Theme(
        name="archival-atlas",
        display_name="Archival Atlas",
        description="Museum cartographic parchment for historical empires and GDP shares.",
        dark_mode=False,
        bg_primary="#F3EAD8",
        bg_secondary="#E8DCC4",
        panel_bg="#EFE4CE",
        panel_border="#A89272",
        header_bg="#DFD0B4",
        header_text="#2B2118",
        title_color="#231911",
        subtitle_color="#594836",
        muted_color="#7A6752",
        accent_color="#9E3B33",
        timeline_track="#D8C8AA",
        timeline_fill="#9E3B33",
        tile_border="#F3EAD8",
        tile_radius=3,
        group_radius=4,
        title_font_style="serif",
        body_font_style="serif",
        default_heatmap=False,
        double_frame=True,
        neon_glow=False,
        paper_grain=True,
        palette=(
            "#9E3B33",
            "#2E536E",
            "#B38236",
            "#526E4D",
            "#6F3D55",
            "#8C5A3C",
            "#4A5C70",
            "#7A6A45",
        ),
        positive_color="#3A6B35",
        negative_color="#9E2A2B",
    ),
}


def get_theme(name: str) -> Theme:
    if name not in THEMES:
        available = ", ".join(sorted(THEMES))
        raise ValueError(f"Unknown theme '{name}'. Available themes: {available}")
    return THEMES[name]


def list_themes() -> list[Theme]:
    return list(THEMES.values())
