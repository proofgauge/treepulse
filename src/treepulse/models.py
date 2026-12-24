"""Core data models for treepulse."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Literal

ChartType = Literal["treemap", "sunburst"]


@dataclass(slots=True)
class LeafItem:
    """A single leaf entity within a category group."""

    id: str
    name: str
    category: str
    value: float
    delta: float | None = None
    ticker: str | None = None
    color: str | None = None
    subtitle: str | None = None

    @property
    def display_label(self) -> str:
        return self.ticker or self.name


@dataclass(slots=True)
class CategoryGroup:
    """A parent category grouping one or more leaf items."""

    name: str
    items: list[LeafItem] = field(default_factory=list)
    color: str | None = None

    @property
    def total(self) -> float:
        return sum(max(0.0, item.value) for item in self.items)


@dataclass(slots=True)
class Snapshot:
    """A single point-in-time hierarchy snapshot."""

    period: str
    groups: list[CategoryGroup] = field(default_factory=list)
    note: str | None = None

    @property
    def total(self) -> float:
        return sum(group.total for group in self.groups)

    def all_items(self) -> list[LeafItem]:
        return [item for group in self.groups for item in group.items]


@dataclass(slots=True)
class TimeSeries:
    """An ordered sequence of hierarchical snapshots."""

    title: str
    subtitle: str = ""
    unit: str = ""
    prefix: str = ""
    suffix: str = ""
    snapshots: list[Snapshot] = field(default_factory=list)
    source: str = ""

    def format_value(self, value: float) -> str:
        """Format a numeric value concisely with prefix/suffix/unit."""
        abs_v = abs(value)
        sign = "-" if value < 0 else ""
        if self.unit:
            if abs_v >= 100:
                num = f"{abs_v:,.0f}"
            elif abs_v >= 10:
                num = f"{abs_v:,.1f}"
            else:
                num = f"{abs_v:,.2f}"
            return f"{sign}{self.prefix}{num}{self.suffix}{self.unit}"

        if abs_v >= 1_000_000_000_000:
            num = f"{abs_v / 1_000_000_000_000:.2f}T"
        elif abs_v >= 1_000_000_000:
            num = f"{abs_v / 1_000_000_000:.1f}B"
        elif abs_v >= 1_000_000:
            num = f"{abs_v / 1_000_000:.1f}M"
        elif abs_v >= 10_000:
            num = f"{abs_v / 1_000:.1f}K"
        elif abs_v >= 100:
            num = f"{abs_v:,.0f}"
        elif abs_v >= 10:
            num = f"{abs_v:,.1f}"
        else:
            num = f"{abs_v:,.2f}"
        return f"{sign}{self.prefix}{num}{self.suffix}"


@dataclass(slots=True)
class RenderConfig:
    """Configuration for static and animated treemap/sunburst renders."""

    chart: ChartType = "treemap"
    theme: str = "market-heatmap"
    width: int = 1280
    height: int = 720
    fps: int = 24
    duration_per_step: float = 1.6
    hold_start: float = 0.5
    hold_end: float = 1.0
    supersample: int = 2
    transparent: bool = False
    show_delta: bool = True
    show_timeline: bool = True
    show_legend: bool = True
    pop_in: bool = True
    heatmap_mode: bool | None = None
    snapshot_index: int | None = None
