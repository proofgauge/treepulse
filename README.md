# treepulse

Broadcast-grade animated hierarchical **Treemap** and **Sunburst** proportion video renderer for YouTube data, finance, and historical documentary channels — 100% CPU-only, zero browser dependencies.

![treepulse Animated Demo](docs/demo.gif)

## Showcase — 4 Studio Themes × Treemap & Sunburst

![treepulse Proof Sheet](docs/proof-sheet.png)

## Features

- **Squarified Hierarchical Treemap**: Bruls-Huizing-van Wijk squarified layout with nested category group headers, proportional tiles, adaptive zero-overflow typography, and optional delta-driven green/red heatmapping.
- **Multi-Ring Hierarchical Sunburst**: Concentric radial wedges rendered at 2× supersampling with anti-aliased dividers, smart tangential/radial labels, center total medallion, and a broadcast-ready side breakdown panel.
- **Smooth Temporal Morphing**: Cubic ease-in-out interpolation across time-series snapshots (quarters, years, centuries) with animated period counters, staggered entrance pop-in, and a timeline scrubber bar.
- **4 Studio & Museum Themes**:
  - `market-heatmap` — Institutional S&P 500 sector heatmap with delta-driven green/red tiles
  - `editorial-pastel` — Warm Vox / NYT documentary palette with serif display typography
  - `obsidian-neon` — Sleek dark broadcast studio with luminous neon edge highlights
  - `archival-atlas` — Cartographic parchment with paper grain and museum double-rule framing
- **Broadcast Outputs**: High-DPI **PNG**, palette-optimized animated **GIF**, H.264 **MP4**, and transparent-alpha **WebM** (VP9 `yuva420p`) via FFmpeg.
- **Local Web Studio (`treepulse studio`)**: Dark-mode local HTTP server with JSON/CSV editor, built-in sample presets, treemap/sunburst toggle, theme picker, timeline scrubber, live preview, and one-click export.

## Installation

```bash
pip install treepulse
# or from source:
pip install -e .
```

FFmpeg is only required for `.mp4` and `.webm` video exports (`.png` and `.gif` work with Pillow + NumPy alone).

## Quick Start (CLI)

```bash
# List built-in themes and curated sample datasets
treepulse themes
treepulse samples

# Render an animated GIF from a built-in dataset
treepulse demo --sample sp500_sectors --chart treemap --theme market-heatmap -o sp500.gif

# Render a 1080p animated MP4 sunburst
treepulse render --sample world_gdp --chart sunburst --theme editorial-pastel \
  --width 1920 --height 1080 --fps 30 -o world_gdp.mp4

# Render a transparent-alpha WebM overlay for video editors (DaVinci / Premiere / CapCut)
treepulse render data.csv --chart treemap --theme obsidian-neon --transparent -o overlay.webm

# Launch the local Studio Web UI
treepulse studio --port 8765
```

## Input Formats

### JSON (Multi-Snapshot Time Series)

```json
{
  "title": "S&P 500 Market Cap by Sector",
  "subtitle": "USD Trillions",
  "prefix": "$",
  "unit": "T",
  "snapshots": [
    {
      "period": "2024 Q1",
      "groups": [
        {
          "name": "Technology",
          "items": [
            { "ticker": "MSFT", "name": "Microsoft", "value": 3.12, "delta": 2.4 },
            { "ticker": "NVDA", "name": "NVIDIA", "value": 2.25, "delta": 4.8 }
          ]
        }
      ]
    }
  ]
}
```

### CSV

```csv
period,category,name,ticker,value,delta
2024 Q1,Technology,Microsoft,MSFT,3.12,2.4
2024 Q1,Technology,NVIDIA,NVDA,2.25,4.8
2025 Q4,Technology,Microsoft,MSFT,3.56,1.9
2025 Q4,Technology,NVIDIA,NVDA,4.15,3.8
```

### How Treepulse counts items

Each period is one snapshot. Treepulse matches an item by category and `id`.
When `id` is missing, it builds the ID from the category and `ticker`, or
the category and name if there is no ticker. Use distinct IDs for separate
items that share a label. Keep IDs consistent when renaming an item.

Repeated contributions to one item in a snapshot **add together**. This
also applies to repeated groups with the same name and to JSON `items` or
D3 `children`. In this example the first total is 10, the halfway total is
15 and the last total is 20 in both chart styles.

```csv
period,category,name,id,value
Start,North,Delta,k,3
Start,North,Delta,k,7
Finish,North,Delta,k,20
```

Consolidate corrections before import. If repeated contributions disagree
about the name, ticker, color, subtitle or percentage change, import stops
with an error. Treepulse cannot infer the correct combined rate from those
rows. Omit `delta` for an unknown change. Both `-2.5` and `-2.5%`
produce a displayed change of `-2.5%`.

- Enter a finite non-negative `value` for each item. A missing or invalid
  amount is an error. Use `0` for a measured zero. An item absent from the
  adjacent snapshot fades to or from zero.
- Use a decimal point. Quote CSV amounts with thousands separators, such
  as `"1,000.25"`. Currency symbols belong in `prefix` or `suffix`.
  Duplicate headers, duplicate JSON keys and uneven CSV rows are errors.
- Values use double precision. Very small positive items still contribute
  to totals and shares even when their tile is smaller than one pixel.

### Choosing a frame

CSV periods follow their first appearance. JSON snapshots follow array
order and require unique period labels. For an untimed table, omit the
period column. Steps have equal duration, so arrange observations in
playback order before importing.

For PNG, use `--snapshot 0` for the first observation or `--progress 0.5`
for the halfway position. The progress range is 0 to 1. The options are
mutually exclusive. Both charts and the Studio scrubber use the same
easing between observations.

Movies include every snapshot at its nearest frame, with at least one
frame per observation. At a low frame rate this can lengthen a short
transition. Python `RenderConfig` holds are rounded to whole frames.
A zero hold adds no frames. Use a separate destination when exporting a
file loaded with `load_timeseries` or `treepulse render`. The input and
hard links to it are protected. Parsing raw text cannot identify a source
path.

Run `python -m pytest -q tests/test_series_integrity.py` for synthetic
checks of both layouts, interpolation, timing and input preservation.

## Python API

```python
from treepulse import RenderConfig, export_animation, get_sample_dataset

ts = get_sample_dataset("historical_empires")
cfg = RenderConfig(chart="sunburst", theme="archival-atlas", width=1280, height=720, fps=24)
export_animation(ts, "empires.mp4", cfg)
```

## License

MIT License — Copyright (c) 2026 proofgauge.

## Replacing an existing export

For treemap and sunburst renders, choose a regular file in a writable directory with enough room for a new copy. The exporter prepares the replacement beside the destination. It only replaces the previous file after a successful write and a nonempty result. Symlinks and directory destinations are rejected for these file outputs. A nonempty file can still contain invalid media.

For the Pillow animation path, delays now use rounded cumulative GIF clock ticks (10 ms). A one-second 30 fps animation gets 1000 ms of encoded delays instead of 900 ms. Use a positive rate up to 100 fps. Players can still apply their own minimum delays.

Covered entry points include `export_png`, `export_gif`, `export_mp4`, `export_webm`. Run `python -m pytest -q tests/test_output_commit.py` to exercise interrupted and successful writes.

## Interrupted exports

MP4 and WebM writers check frame dimensions and counts before publishing the output. A rendering exception or keyboard interrupt stops the encoder and leaves any existing export in place. Diagnostics go to a temporary file while frames are sent, so a full error pipe cannot block the render. Only the final 2 KiB are included in encoder errors. Allow space on the temporary volume for logs.

### Encoder time limit

The streaming FFmpeg writer allows 300 seconds for each frame write and
another 300 seconds for the final flush and encoder exit. Rendering time
between writes does not consume this allowance. If the encoder stops reading
or fails to exit in time, the writer stops it and preserves the previous
output. The error identifies the frame or finalization step.

Set `TREEPULSE_ENCODER_TIMEOUT` to a positive number of seconds up to 86400
before starting the process to change this limit. Slow storage and long
finalization steps may need a larger allowance. This setting applies to
the streaming writer only.

### Small screens

At widths up to 800 pixels, use the Settings and Preview links to switch between the editor and preview on one scrolling page. Resizing the page leaves the export dimensions unchanged.

To check the layout locally, start `treepulse studio` on the loopback address.
With Node.js, Playwright and Chromium installed, run the command below in a
second terminal. Set `STUDIO_URL` to the local URL printed by Studio.
The test checks the actual page at eight widths from 320 to 1280 pixels.
Playwright is only needed for this test.

```sh
node tests/check-studio.cjs "$STUDIO_URL"
```
