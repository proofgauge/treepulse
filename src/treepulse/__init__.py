"""treepulse — Broadcast-grade animated treemap & sunburst video renderer."""

from .export import export_animation, export_png
from .io import get_sample_dataset, list_sample_datasets, load_timeseries, parse_csv, parse_json
from .models import CategoryGroup, LeafItem, RenderConfig, Snapshot, TimeSeries
from .render import render_frame, render_frames
from .themes import THEMES, Theme, get_theme, list_themes

__version__ = "1.0.0"

__all__ = [
    "CategoryGroup",
    "LeafItem",
    "RenderConfig",
    "Snapshot",
    "THEMES",
    "Theme",
    "TimeSeries",
    "__version__",
    "export_animation",
    "export_png",
    "get_sample_dataset",
    "get_theme",
    "list_sample_datasets",
    "list_themes",
    "load_timeseries",
    "parse_csv",
    "parse_json",
    "render_frame",
    "render_frames",
]
