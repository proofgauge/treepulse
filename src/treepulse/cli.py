"""Command-line interface for treepulse."""

from __future__ import annotations

import argparse
import sys
from pathlib import Path

from . import __version__
from .export import export_animation
from .io import get_sample_dataset, list_sample_datasets, load_timeseries
from .models import RenderConfig
from .studio import serve_studio
from .themes import list_themes


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="treepulse",
        description="Broadcast-grade animated treemap & sunburst proportion video renderer.",
    )
    parser.add_argument("--version", action="version", version=f"treepulse {__version__}")
    sub = parser.add_subparsers(dest="command")

    # render
    p_render = sub.add_parser("render", help="Render a JSON/CSV dataset or built-in sample.")
    p_render.add_argument("input", nargs="?", help="Path to .json or .csv hierarchy file.")
    p_render.add_argument(
        "--sample",
        choices=list_sample_datasets(),
        help="Use a built-in sample dataset instead of an input file.",
    )
    p_render.add_argument(
        "-o", "--output", required=True, help="Output file (.png, .gif, .mp4, .webm)."
    )
    p_render.add_argument(
        "--chart",
        choices=["treemap", "sunburst"],
        default="treemap",
        help="Visualization mode (default: treemap).",
    )
    p_render.add_argument(
        "--theme",
        choices=[t.name for t in list_themes()],
        default="market-heatmap",
        help="Visual theme (default: market-heatmap).",
    )
    p_render.add_argument("--width", type=int, default=1280, help="Frame width in pixels.")
    p_render.add_argument("--height", type=int, default=720, help="Frame height in pixels.")
    p_render.add_argument("--fps", type=int, default=24, help="Frames per second for video/GIF.")
    p_render.add_argument(
        "--duration-per-step",
        type=float,
        default=1.6,
        help="Transition seconds between consecutive snapshots.",
    )
    selection = p_render.add_mutually_exclusive_group()
    selection.add_argument(
        "--progress",
        type=float,
        default=None,
        help="Normalized time [0.0..1.0] for static PNG renders.",
    )
    selection.add_argument(
        "--snapshot", type=int, default=None, help="Exact zero-based snapshot index for PNG."
    )
    p_render.add_argument(
        "--supersample", type=int, default=2, help="Supersampling factor (1 or 2)."
    )
    p_render.add_argument(
        "--transparent", action="store_true", help="Enable transparent alpha background."
    )
    p_render.add_argument(
        "--no-timeline", action="store_true", help="Hide bottom timeline scrubber."
    )
    p_render.add_argument(
        "--no-legend", action="store_true", help="Hide sunburst right-side legend."
    )
    p_render.add_argument(
        "--no-pop-in", action="store_true", help="Disable entrance pop-in animation."
    )
    p_render.add_argument("--heatmap", action="store_true", help="Force delta-color heatmap mode.")

    # demo
    p_demo = sub.add_parser("demo", help="Render a quick showcase sample to PNG/GIF/MP4/WebM.")
    p_demo.add_argument(
        "--sample",
        choices=list_sample_datasets(),
        default="sp500_sectors",
        help="Built-in sample dataset.",
    )
    p_demo.add_argument("--chart", choices=["treemap", "sunburst"], default="treemap")
    p_demo.add_argument(
        "--theme", choices=[t.name for t in list_themes()], default="market-heatmap"
    )
    p_demo.add_argument("-o", "--output", default="treepulse-demo.gif", help="Output path.")
    p_demo.add_argument("--width", type=int, default=960)
    p_demo.add_argument("--height", type=int, default=540)
    p_demo.add_argument("--fps", type=int, default=20)

    # studio
    p_studio = sub.add_parser("studio", help="Launch the local dark-mode Treepulse Studio Web UI.")
    p_studio.add_argument("--host", default="127.0.0.1", help="Bind host (default: 127.0.0.1).")
    p_studio.add_argument("--port", type=int, default=8765, help="Bind port (default: 8765).")

    # themes & samples
    sub.add_parser("themes", help="List available studio themes.")
    sub.add_parser("samples", help="List built-in sample datasets.")

    return parser


def main(argv: list[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    if args.command == "themes":
        for t in list_themes():
            print(f"{t.name:18s}  {t.display_name} — {t.description}")
        return 0

    if args.command == "samples":
        for name in list_sample_datasets():
            ts = get_sample_dataset(name)
            print(f"{name:20s}  {ts.title} ({len(ts.snapshots)} snapshots)")
        return 0

    if args.command == "studio":
        serve_studio(host=args.host, port=args.port)
        return 0

    if args.command == "demo":
        ts = get_sample_dataset(args.sample)
        cfg = RenderConfig(
            chart=args.chart,
            theme=args.theme,
            width=args.width,
            height=args.height,
            fps=args.fps,
            duration_per_step=1.2,
            hold_start=0.4,
            hold_end=0.8,
        )
        out = export_animation(ts, args.output, cfg)
        print(f"Rendered {out}")
        return 0

    if args.command == "render":
        if bool(args.input) == bool(args.sample):
            parser.error("Provide exactly one input file or --sample <name>.")
        if Path(args.output).suffix.lower() != ".png" and (
            args.snapshot is not None or args.progress is not None
        ):
            parser.error("--progress and --snapshot are for PNG output only.")

        cfg = RenderConfig(
            chart=args.chart,
            theme=args.theme,
            width=args.width,
            height=args.height,
            fps=args.fps,
            duration_per_step=args.duration_per_step,
            supersample=args.supersample,
            transparent=args.transparent,
            show_timeline=not args.no_timeline,
            show_legend=not args.no_legend,
            pop_in=not args.no_pop_in,
            heatmap_mode=True if args.heatmap else None,
            snapshot_index=args.snapshot,
        )
        progress = args.progress if args.progress is not None else 1.0
        try:
            ts = get_sample_dataset(args.sample) if args.sample else load_timeseries(args.input)
            out = export_animation(ts, args.output, cfg, progress=progress)
        except (OSError, ValueError) as exc:
            parser.error(str(exc))
        print(f"Rendered {out}")
        return 0

    parser.print_help()
    return 0


if __name__ == "__main__":
    sys.exit(main())
