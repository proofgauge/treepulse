"""Generate docs/proof-sheet.png and docs/demo.gif for treepulse."""

from __future__ import annotations

import shutil
from pathlib import Path

from PIL import Image, ImageDraw

from treepulse.export import export_gif
from treepulse.fonts import load_font
from treepulse.io import get_sample_dataset
from treepulse.models import RenderConfig
from treepulse.render import render_frame

ROOT = Path(__file__).resolve().parent.parent
DOCS = ROOT / "docs"
DOCS.mkdir(exist_ok=True)


def build_proof_sheet() -> Path:
    rows = [
        ("market-heatmap", "sp500_sectors", "Market Heatmap · S&P 500 Sectors"),
        ("editorial-pastel", "world_gdp", "Editorial Pastel · Global GDP Share"),
        ("obsidian-neon", "ai_infrastructure", "Obsidian Neon · AI & Cloud Stack"),
        ("archival-atlas", "historical_empires", "Archival Atlas · World Empires (1913)"),
    ]

    pw, ph = 960, 540
    pad = 28
    header_h = 92
    label_h = 30
    cols = 2
    total_w = cols * pw + (cols + 1) * pad
    total_h = header_h + len(rows) * (ph + label_h + pad) + pad

    sheet = Image.new("RGBA", (total_w, total_h), (9, 13, 21, 255))
    draw = ImageDraw.Draw(sheet)

    title_font = load_font("sans", "bold", 30)
    sub_font = load_font("sans", "regular", 15)
    lbl_font = load_font("sans", "semibold", 14)

    draw.text(
        (pad, 20),
        "treepulse v1.0.0 — Broadcast Treemap & Sunburst Proof Sheet",
        font=title_font,
        fill=(248, 250, 252, 255),
    )
    subtitle = (
        "4 Studio & Museum Themes × Squarified Hierarchical Treemap (Left) "
        "& Multi-Ring Sunburst (Right) · 2× Supersampled CPU Renderer"
    )
    draw.text((pad, 58), subtitle, font=sub_font, fill=(148, 163, 184, 255))

    y = header_h
    for theme_name, sample_name, caption in rows:
        ts = get_sample_dataset(sample_name)
        for col, chart_type in enumerate(("treemap", "sunburst")):
            x = pad + col * (pw + pad)
            cfg = RenderConfig(
                chart=chart_type,
                theme=theme_name,
                width=pw,
                height=ph,
                supersample=2,
            )
            frame = render_frame(ts, cfg, progress=1.0, entrance=1.0)
            tag = f"{caption}  —  {chart_type.upper()}"
            draw.text((x + 2, y), tag, font=lbl_font, fill=(203, 213, 225, 255))
            draw.rectangle(
                [x - 1, y + label_h - 1, x + pw, y + label_h + ph],
                outline=(51, 65, 85, 220),
                width=1,
            )
            sheet.alpha_composite(frame, dest=(x, y + label_h))
        y += ph + label_h + pad

    out = DOCS / "proof-sheet.png"
    sheet.convert("RGB").save(out, format="PNG", optimize=True)
    shutil.copy2(out, "/tmp/treepulse-proof-sheet.png")
    return out


def build_demo_gif() -> Path:
    ts = get_sample_dataset("sp500_sectors")
    cfg = RenderConfig(
        chart="treemap",
        theme="market-heatmap",
        width=840,
        height=472,
        fps=18,
        duration_per_step=1.1,
        hold_start=0.35,
        hold_end=0.85,
        supersample=2,
    )
    out = DOCS / "demo.gif"
    export_gif(ts, out, cfg)
    return out


if __name__ == "__main__":
    ps = build_proof_sheet()
    print(f"Saved proof sheet: {ps} ({ps.stat().st_size:,} bytes)")
    dg = build_demo_gif()
    print(f"Saved demo gif: {dg} ({dg.stat().st_size:,} bytes)")
