"""Core data models for treepulse."""

from __future__ import annotations

import math
from dataclasses import dataclass, field, replace
from pathlib import Path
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
        return math.fsum(item.value for item in self.items)


@dataclass(slots=True)
class Snapshot:
    """A single point-in-time hierarchy snapshot."""

    period: str
    groups: list[CategoryGroup] = field(default_factory=list)
    note: str | None = None

    def __post_init__(self) -> None:
        # Canonicalize once so static layouts and animation use the same identities.
        # Keep first-seen order without modifying the caller's group or item lists.
        categories: dict[str, CategoryGroup] = {}
        entries: dict[tuple[str, str], tuple[LeafItem, list[float]]] = {}
        for group in self.groups:
            if group.name not in categories:
                categories[group.name] = CategoryGroup(group.name, color=group.color)
            category = categories[group.name]
            if group.color is not None:
                if category.color is not None and category.color != group.color:
                    raise ValueError(f"Conflicting colors for category {group.name!r}.")
                category.color = group.color
            for item in group.items:
                if item.category != group.name:
                    raise ValueError(f"Item {item.id!r} has a different parent category.")
                if not math.isfinite(item.value) or item.value < 0:
                    raise ValueError(f"Expected a finite non-negative value for {item.id!r}.")
                if item.delta is not None and not math.isfinite(item.delta):
                    raise ValueError(f"Expected a finite delta for {item.id!r}.")
                key = (group.name, item.id)
                if key not in entries:
                    entries[key] = (item, [item.value])
                    continue
                original, contributions = entries[key]
                if replace(item, value=original.value) != original:
                    raise ValueError(
                        f"Conflicting metadata for item {item.id!r} in {self.period!r}. "
                        "Give distinct items different IDs or combine the values first."
                    )
                contributions.append(item.value)

        try:
            for (name, _), (item, contributions) in entries.items():
                if len(contributions) > 1:
                    item = replace(item, value=math.fsum(contributions))
                categories[name].items.append(item)
            self.groups = list(categories.values())
            if not math.isfinite(self.total):
                raise ValueError(f"Non-finite total in {self.period!r}.")
        except OverflowError as exc:
            raise ValueError(f"Total overflow in {self.period!r}.") from exc

    @property
    def total(self) -> float:
        return math.fsum(group.total for group in self.groups)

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
    _input_path: Path | None = field(default=None, init=False, repr=False, compare=False)

    def format_value(self, value: float) -> str:
        """Format a numeric value concisely with prefix/suffix/unit."""
        abs_v = abs(value)
        sign = "-" if value < 0 else ""
        if 0 < abs_v < 0.01:
            return f"{sign}{self.prefix}{abs_v:.2g}{self.suffix}{self.unit}"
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
