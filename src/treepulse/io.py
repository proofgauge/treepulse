"""Input parsers (JSON, CSV) and built-in curated sample datasets."""

from __future__ import annotations

import csv
import io
import json
import math
import re
from pathlib import Path
from typing import Any

from .models import CategoryGroup, LeafItem, Snapshot, TimeSeries

_NUMBER = re.compile(r"[+-]?(?:(?:\d{1,3}(?:,\d{3})+|\d+)(?:\.\d*)?|\.\d+)(?:[Ee][+-]?\d+)?")


def _number(raw: Any, field: str) -> float:
    text = str(raw).strip()
    if field == "delta":
        text = text.removesuffix("%")
    if not _NUMBER.fullmatch(text):
        raise ValueError(f"Missing or invalid {field} {raw!r}.")
    number = float(text.replace(",", ""))
    if not math.isfinite(number):
        raise ValueError(f"{field} must be finite.")
    if number == 0 and any(c in "123456789" for c in text.lower().partition("e")[0]):
        raise ValueError(f"{field} is too small to represent.")
    if field == "value" and number < 0:
        raise ValueError("value must be non-negative.")
    return number


def _text(raw: Any) -> str | None:
    if raw is None:
        return None
    if isinstance(raw, bool) or not isinstance(raw, str | int | float):
        raise ValueError("Expected a text label.")
    return str(raw).strip() or None


def _period(row: dict[str, Any], default: str) -> str:
    for key in ("period", "year", "date", "label"):
        if key in row:
            value = _text(row[key])
            if not value:
                raise ValueError("A supplied period cannot be blank.")
            return value
    return default


def _item(row: dict[str, Any], category: str) -> LeafItem:
    if "children" in row or "items" in row:
        raise ValueError("Use one category level and one item level.")
    item_id = _text(row.get("id"))
    ticker = _text(row.get("ticker"))
    name = _text(row.get("name")) or _text(row.get("label")) or ticker or item_id
    if not name:
        raise ValueError("Each item needs a name, ticker or ID.")
    delta = row.get("delta")
    return LeafItem(
        id=item_id or f"{category}::{ticker or name}",
        name=name,
        category=category,
        value=_number(row.get("value"), "value"),
        delta=_number(delta, "delta") if _text(delta) else None,
        ticker=ticker,
        color=_text(row.get("color")),
        subtitle=_text(row.get("subtitle")),
    )


def _objects(rows: Any, field: str) -> list[dict[str, Any]]:
    if not isinstance(rows, list) or not all(isinstance(row, dict) for row in rows):
        raise ValueError(f"Expected a list of objects for {field}.")
    return rows


def _group_flat_items(rows: list[dict[str, Any]]) -> list[CategoryGroup]:
    groups: dict[str, CategoryGroup] = {}
    for index, row in enumerate(rows, 1):
        try:
            name = _text(row.get("category")) or _text(row.get("group")) or "Other"
            color = _text(row.get("category_color"))
            if name not in groups:
                groups[name] = CategoryGroup(name)
            group = groups[name]
            if color is not None:
                if group.color is not None and color != group.color:
                    raise ValueError(f"Conflicting colors for category {name!r}.")
                group.color = color
            group.items.append(_item(row, name))
        except ValueError as exc:
            raise ValueError(f"Item {index} ({exc})") from exc
    return list(groups.values())


def _parse_snapshot_dict(raw: dict[str, Any], default_period: str = "Snapshot") -> Snapshot:
    period = _period(raw, default_period)
    note = _text(raw.get("note"))
    keys = [k for k in ("groups", "children", "items") if k in raw]
    if len(keys) != 1:
        raise ValueError("Snapshot requires exactly one of 'groups', 'children', or 'items'.")
    key = keys[0]
    records = _objects(raw[key], key)
    if key == "items":
        groups = _group_flat_items(records)
    else:
        groups = []
        for group in records:
            name = _text(group.get("name")) or _text(group.get("category")) or "Other"
            color = _text(group.get("color"))
            if "items" in group and "children" in group:
                raise ValueError(f"Use one list of items for category {name!r}.")
            if key == "children" and "children" not in group and "items" not in group:
                # A single D3 leaf at the root represents a one-item category.
                rows = [group]
            else:
                rows = _objects(group.get("items", group.get("children")), name)
            items = [_item(row, name) for row in rows]
            groups.append(CategoryGroup(name=name, items=items, color=color))
    if not any(g.items for g in groups):
        raise ValueError(f"Snapshot {period!r} must contain items.")
    return Snapshot(period=period, groups=groups, note=note)


def _unique_keys(pairs: list[tuple[str, Any]]) -> dict[str, Any]:
    obj = dict(pairs)
    if len(obj) != len(pairs):
        raise ValueError("Duplicate JSON key.")
    return obj


def parse_json(text: str) -> TimeSeries:
    """Parse a JSON string into a TimeSeries."""
    # Preserve the numeric token until _number can distinguish underflow from zero.
    data = json.loads(
        text.removeprefix("\ufeff"), object_pairs_hook=_unique_keys, parse_float=str
    )
    if not isinstance(data, dict):
        raise ValueError("Top-level JSON must be an object.")

    if "snapshots" in data:
        if any(k in data for k in ("items", "children", "groups")):
            raise ValueError("Use snapshots or a single hierarchy.")
        snapshots = [
            _parse_snapshot_dict(raw, default_period=f"T{i + 1}")
            for i, raw in enumerate(_objects(data["snapshots"], "snapshots"))
        ]
    else:
        snapshots = [_parse_snapshot_dict(data, default_period="Current")]

    if not snapshots:
        raise ValueError("TimeSeries must contain at least one snapshot.")
    if len({s.period for s in snapshots}) != len(snapshots):
        raise ValueError("Duplicate JSON period. Put all items for one period in one snapshot.")

    return TimeSeries(
        title=str(data.get("title") or data.get("name") or "Hierarchical Breakdown"),
        subtitle=str(data.get("subtitle") or ""),
        unit=str(data.get("unit") or ""),
        prefix=str(data.get("prefix") or ""),
        suffix=str(data.get("suffix") or ""),
        snapshots=snapshots,
        source=str(data.get("source") or ""),
    )


def parse_csv(
    text: str,
    *,
    title: str = "Hierarchical Breakdown",
    subtitle: str = "",
    prefix: str = "",
    suffix: str = "",
    unit: str = "",
) -> TimeSeries:
    """Parse CSV with [period,] category, name, value and optional item metadata."""
    reader = csv.reader(io.StringIO(text.removeprefix("\ufeff").strip()), strict=True)
    by_period: dict[str, list[dict[str, Any]]] = {}
    try:
        columns = [field.strip().lower() for field in next(reader, [])]
        if not columns or not all(columns):
            raise ValueError("CSV input is empty or missing headers.")
        if len(set(columns)) != len(columns):
            raise ValueError("Duplicate CSV column.")
        if "value" not in columns:
            raise ValueError("CSV must contain a 'value' column.")
        time_columns = [k for k in ("period", "year", "date") if k in columns]
        if len(time_columns) > 1:
            raise ValueError("Use one period column.")
        for row in reader:
            if not row:
                continue
            if len(row) != len(columns):
                raise ValueError(f"CSV row {reader.line_num} does not match the header width.")
            record = dict(zip(columns, row, strict=True))
            period = _period(record, "Current") if time_columns else "Current"
            by_period.setdefault(period, []).append(record)
    except csv.Error as exc:
        raise ValueError(f"Invalid CSV near row {reader.line_num} ({exc}).") from exc
    if not by_period:
        raise ValueError("CSV contained no valid data rows.")

    snapshots = []
    for period, rows in by_period.items():
        try:
            snapshots.append(Snapshot(period=period, groups=_group_flat_items(rows)))
        except ValueError as exc:
            raise ValueError(f"Period {period!r} ({exc})") from exc
    return TimeSeries(
        title=title,
        subtitle=subtitle,
        prefix=prefix,
        suffix=suffix,
        unit=unit,
        snapshots=snapshots,
    )


def load_timeseries(path: str | Path) -> TimeSeries:
    """Load a TimeSeries from a .json or .csv file."""
    p = Path(path)
    text = p.read_text(encoding="utf-8-sig")
    if p.suffix.lower() == ".csv":
        ts = parse_csv(text, title=p.stem.replace("_", " ").replace("-", " ").title())
    else:
        ts = parse_json(text)
    ts._input_path = p.resolve()
    return ts


def _build_sp500_sectors() -> TimeSeries:
    return parse_json(
        json.dumps(
            {
                "title": "S&P 500 Market Cap by Sector",
                "subtitle": "Top Constituents & Quarterly Price Momentum (USD Trillions)",
                "prefix": "$",
                "unit": "T",
                "source": "Illustrative Market Dataset",
                "snapshots": [
                    {
                        "period": "2024 Q1",
                        "note": "AI Capex Surge Begins",
                        "groups": [
                            {
                                "name": "Technology",
                                "items": [
                                    {
                                        "ticker": "MSFT",
                                        "name": "Microsoft",
                                        "value": 3.12,
                                        "delta": 2.4,
                                    },
                                    {
                                        "ticker": "AAPL",
                                        "name": "Apple",
                                        "value": 2.65,
                                        "delta": -1.2,
                                    },
                                    {
                                        "ticker": "NVDA",
                                        "name": "NVIDIA",
                                        "value": 2.25,
                                        "delta": 4.8,
                                    },
                                    {
                                        "ticker": "AVGO",
                                        "name": "Broadcom",
                                        "value": 0.62,
                                        "delta": 3.1,
                                    },
                                    {
                                        "ticker": "ORCL",
                                        "name": "Oracle",
                                        "value": 0.34,
                                        "delta": 1.6,
                                    },
                                ],
                            },
                            {
                                "name": "Consumer",
                                "items": [
                                    {
                                        "ticker": "AMZN",
                                        "name": "Amazon",
                                        "value": 1.88,
                                        "delta": 2.1,
                                    },
                                    {
                                        "ticker": "TSLA",
                                        "name": "Tesla",
                                        "value": 0.56,
                                        "delta": -3.6,
                                    },
                                    {
                                        "ticker": "WMT",
                                        "name": "Walmart",
                                        "value": 0.49,
                                        "delta": 1.4,
                                    },
                                    {
                                        "ticker": "COST",
                                        "name": "Costco",
                                        "value": 0.33,
                                        "delta": 0.9,
                                    },
                                ],
                            },
                            {
                                "name": "Financials",
                                "items": [
                                    {
                                        "ticker": "BRK",
                                        "name": "Berkshire",
                                        "value": 0.91,
                                        "delta": 1.5,
                                    },
                                    {
                                        "ticker": "JPM",
                                        "name": "JPMorgan",
                                        "value": 0.58,
                                        "delta": 2.0,
                                    },
                                    {"ticker": "V", "name": "Visa", "value": 0.55, "delta": 0.6},
                                    {
                                        "ticker": "MA",
                                        "name": "Mastercard",
                                        "value": 0.45,
                                        "delta": 0.8,
                                    },
                                ],
                            },
                            {
                                "name": "Healthcare",
                                "items": [
                                    {
                                        "ticker": "LLY",
                                        "name": "Eli Lilly",
                                        "value": 0.74,
                                        "delta": 3.4,
                                    },
                                    {
                                        "ticker": "UNH",
                                        "name": "UnitedHealth",
                                        "value": 0.46,
                                        "delta": -1.8,
                                    },
                                    {"ticker": "JNJ", "name": "J&J", "value": 0.38, "delta": -0.5},
                                    {
                                        "ticker": "ABBV",
                                        "name": "AbbVie",
                                        "value": 0.32,
                                        "delta": 1.1,
                                    },
                                ],
                            },
                            {
                                "name": "Energy & Ind.",
                                "items": [
                                    {
                                        "ticker": "XOM",
                                        "name": "ExxonMobil",
                                        "value": 0.46,
                                        "delta": 1.9,
                                    },
                                    {
                                        "ticker": "CVX",
                                        "name": "Chevron",
                                        "value": 0.29,
                                        "delta": -0.9,
                                    },
                                    {
                                        "ticker": "GE",
                                        "name": "GE Aerospace",
                                        "value": 0.19,
                                        "delta": 3.2,
                                    },
                                    {
                                        "ticker": "CAT",
                                        "name": "Caterpillar",
                                        "value": 0.18,
                                        "delta": 1.3,
                                    },
                                ],
                            },
                        ],
                    },
                    {
                        "period": "2024 Q4",
                        "note": "Semiconductors Lead Rally",
                        "groups": [
                            {
                                "name": "Technology",
                                "items": [
                                    {
                                        "ticker": "MSFT",
                                        "name": "Microsoft",
                                        "value": 3.18,
                                        "delta": 0.8,
                                    },
                                    {
                                        "ticker": "AAPL",
                                        "name": "Apple",
                                        "value": 3.58,
                                        "delta": 2.9,
                                    },
                                    {
                                        "ticker": "NVDA",
                                        "name": "NVIDIA",
                                        "value": 3.42,
                                        "delta": 4.5,
                                    },
                                    {
                                        "ticker": "AVGO",
                                        "name": "Broadcom",
                                        "value": 1.05,
                                        "delta": 4.1,
                                    },
                                    {
                                        "ticker": "ORCL",
                                        "name": "Oracle",
                                        "value": 0.47,
                                        "delta": 2.7,
                                    },
                                ],
                            },
                            {
                                "name": "Consumer",
                                "items": [
                                    {
                                        "ticker": "AMZN",
                                        "name": "Amazon",
                                        "value": 2.34,
                                        "delta": 3.2,
                                    },
                                    {
                                        "ticker": "TSLA",
                                        "name": "Tesla",
                                        "value": 1.28,
                                        "delta": 4.6,
                                    },
                                    {
                                        "ticker": "WMT",
                                        "name": "Walmart",
                                        "value": 0.74,
                                        "delta": 2.3,
                                    },
                                    {
                                        "ticker": "COST",
                                        "name": "Costco",
                                        "value": 0.42,
                                        "delta": 1.7,
                                    },
                                ],
                            },
                            {
                                "name": "Financials",
                                "items": [
                                    {
                                        "ticker": "BRK",
                                        "name": "Berkshire",
                                        "value": 0.99,
                                        "delta": 1.2,
                                    },
                                    {
                                        "ticker": "JPM",
                                        "name": "JPMorgan",
                                        "value": 0.68,
                                        "delta": 2.6,
                                    },
                                    {"ticker": "V", "name": "Visa", "value": 0.61, "delta": 1.3},
                                    {
                                        "ticker": "MA",
                                        "name": "Mastercard",
                                        "value": 0.49,
                                        "delta": 1.1,
                                    },
                                ],
                            },
                            {
                                "name": "Healthcare",
                                "items": [
                                    {
                                        "ticker": "LLY",
                                        "name": "Eli Lilly",
                                        "value": 0.73,
                                        "delta": -0.7,
                                    },
                                    {
                                        "ticker": "UNH",
                                        "name": "UnitedHealth",
                                        "value": 0.47,
                                        "delta": -2.4,
                                    },
                                    {"ticker": "JNJ", "name": "J&J", "value": 0.35, "delta": -1.4},
                                    {
                                        "ticker": "ABBV",
                                        "name": "AbbVie",
                                        "value": 0.31,
                                        "delta": -0.8,
                                    },
                                ],
                            },
                            {
                                "name": "Energy & Ind.",
                                "items": [
                                    {
                                        "ticker": "XOM",
                                        "name": "ExxonMobil",
                                        "value": 0.48,
                                        "delta": -1.1,
                                    },
                                    {
                                        "ticker": "CVX",
                                        "name": "Chevron",
                                        "value": 0.27,
                                        "delta": -1.6,
                                    },
                                    {
                                        "ticker": "GE",
                                        "name": "GE Aerospace",
                                        "value": 0.19,
                                        "delta": 1.8,
                                    },
                                    {
                                        "ticker": "CAT",
                                        "name": "Caterpillar",
                                        "value": 0.18,
                                        "delta": 0.5,
                                    },
                                ],
                            },
                        ],
                    },
                    {
                        "period": "2025 Q4",
                        "note": "Broad Tech & Financials Expansion",
                        "groups": [
                            {
                                "name": "Technology",
                                "items": [
                                    {
                                        "ticker": "MSFT",
                                        "name": "Microsoft",
                                        "value": 3.56,
                                        "delta": 1.9,
                                    },
                                    {
                                        "ticker": "AAPL",
                                        "name": "Apple",
                                        "value": 3.74,
                                        "delta": 1.2,
                                    },
                                    {
                                        "ticker": "NVDA",
                                        "name": "NVIDIA",
                                        "value": 4.15,
                                        "delta": 3.8,
                                    },
                                    {
                                        "ticker": "AVGO",
                                        "name": "Broadcom",
                                        "value": 1.28,
                                        "delta": 2.9,
                                    },
                                    {
                                        "ticker": "ORCL",
                                        "name": "Oracle",
                                        "value": 0.58,
                                        "delta": 2.1,
                                    },
                                ],
                            },
                            {
                                "name": "Consumer",
                                "items": [
                                    {
                                        "ticker": "AMZN",
                                        "name": "Amazon",
                                        "value": 2.62,
                                        "delta": 2.4,
                                    },
                                    {
                                        "ticker": "TSLA",
                                        "name": "Tesla",
                                        "value": 1.12,
                                        "delta": -2.2,
                                    },
                                    {
                                        "ticker": "WMT",
                                        "name": "Walmart",
                                        "value": 0.83,
                                        "delta": 1.8,
                                    },
                                    {
                                        "ticker": "COST",
                                        "name": "Costco",
                                        "value": 0.47,
                                        "delta": 1.1,
                                    },
                                ],
                            },
                            {
                                "name": "Financials",
                                "items": [
                                    {
                                        "ticker": "BRK",
                                        "name": "Berkshire",
                                        "value": 1.10,
                                        "delta": 1.7,
                                    },
                                    {
                                        "ticker": "JPM",
                                        "name": "JPMorgan",
                                        "value": 0.79,
                                        "delta": 2.8,
                                    },
                                    {"ticker": "V", "name": "Visa", "value": 0.68, "delta": 1.5},
                                    {
                                        "ticker": "MA",
                                        "name": "Mastercard",
                                        "value": 0.54,
                                        "delta": 1.4,
                                    },
                                ],
                            },
                            {
                                "name": "Healthcare",
                                "items": [
                                    {
                                        "ticker": "LLY",
                                        "name": "Eli Lilly",
                                        "value": 0.88,
                                        "delta": 2.6,
                                    },
                                    {
                                        "ticker": "UNH",
                                        "name": "UnitedHealth",
                                        "value": 0.42,
                                        "delta": -3.1,
                                    },
                                    {"ticker": "JNJ", "name": "J&J", "value": 0.39, "delta": 0.7},
                                    {
                                        "ticker": "ABBV",
                                        "name": "AbbVie",
                                        "value": 0.36,
                                        "delta": 1.2,
                                    },
                                ],
                            },
                            {
                                "name": "Energy & Ind.",
                                "items": [
                                    {
                                        "ticker": "XOM",
                                        "name": "ExxonMobil",
                                        "value": 0.51,
                                        "delta": 0.9,
                                    },
                                    {
                                        "ticker": "CVX",
                                        "name": "Chevron",
                                        "value": 0.28,
                                        "delta": -0.4,
                                    },
                                    {
                                        "ticker": "GE",
                                        "name": "GE Aerospace",
                                        "value": 0.26,
                                        "delta": 3.5,
                                    },
                                    {
                                        "ticker": "CAT",
                                        "name": "Caterpillar",
                                        "value": 0.21,
                                        "delta": 1.6,
                                    },
                                ],
                            },
                        ],
                    },
                ],
            }
        )
    )


def _build_world_gdp() -> TimeSeries:
    return parse_json(
        json.dumps(
            {
                "title": "Global GDP Share by Region & Economy",
                "subtitle": "Nominal GDP Distribution Across Major Economic Blocs (USD Trillions)",
                "prefix": "$",
                "unit": "T",
                "source": "IMF Historical Series (Illustrative)",
                "snapshots": [
                    {
                        "period": "1990",
                        "groups": [
                            {
                                "name": "North America",
                                "items": [
                                    {"name": "United States", "value": 5.96},
                                    {"name": "Canada", "value": 0.59},
                                    {"name": "Mexico", "value": 0.26},
                                ],
                            },
                            {
                                "name": "Europe",
                                "items": [
                                    {"name": "Germany", "value": 1.77},
                                    {"name": "France", "value": 1.27},
                                    {"name": "Italy", "value": 1.18},
                                    {"name": "United Kingdom", "value": 1.09},
                                    {"name": "Rest of Europe", "value": 2.45},
                                ],
                            },
                            {
                                "name": "Asia-Pacific",
                                "items": [
                                    {"name": "Japan", "value": 3.13},
                                    {"name": "China", "value": 0.39},
                                    {"name": "India", "value": 0.32},
                                    {"name": "South Korea", "value": 0.28},
                                    {"name": "ASEAN & ANZ", "value": 0.72},
                                ],
                            },
                            {
                                "name": "Rest of World",
                                "items": [
                                    {"name": "Latin America", "value": 0.92},
                                    {"name": "Middle East", "value": 0.58},
                                    {"name": "Africa", "value": 0.49},
                                ],
                            },
                        ],
                    },
                    {
                        "period": "2008",
                        "groups": [
                            {
                                "name": "North America",
                                "items": [
                                    {"name": "United States", "value": 14.77},
                                    {"name": "Canada", "value": 1.55},
                                    {"name": "Mexico", "value": 1.11},
                                ],
                            },
                            {
                                "name": "Europe",
                                "items": [
                                    {"name": "Germany", "value": 3.75},
                                    {"name": "France", "value": 2.93},
                                    {"name": "Italy", "value": 2.40},
                                    {"name": "United Kingdom", "value": 2.92},
                                    {"name": "Rest of Europe", "value": 7.10},
                                ],
                            },
                            {
                                "name": "Asia-Pacific",
                                "items": [
                                    {"name": "Japan", "value": 5.11},
                                    {"name": "China", "value": 4.59},
                                    {"name": "India", "value": 1.22},
                                    {"name": "South Korea", "value": 1.05},
                                    {"name": "ASEAN & ANZ", "value": 2.65},
                                ],
                            },
                            {
                                "name": "Rest of World",
                                "items": [
                                    {"name": "Latin America", "value": 3.38},
                                    {"name": "Middle East", "value": 2.35},
                                    {"name": "Africa", "value": 1.62},
                                ],
                            },
                        ],
                    },
                    {
                        "period": "2025",
                        "groups": [
                            {
                                "name": "North America",
                                "items": [
                                    {"name": "United States", "value": 29.8},
                                    {"name": "Canada", "value": 2.28},
                                    {"name": "Mexico", "value": 1.85},
                                ],
                            },
                            {
                                "name": "Asia-Pacific",
                                "items": [
                                    {"name": "China", "value": 19.2},
                                    {"name": "Japan", "value": 4.35},
                                    {"name": "India", "value": 4.25},
                                    {"name": "South Korea", "value": 1.88},
                                    {"name": "ASEAN & ANZ", "value": 5.85},
                                ],
                            },
                            {
                                "name": "Europe",
                                "items": [
                                    {"name": "Germany", "value": 4.72},
                                    {"name": "United Kingdom", "value": 3.68},
                                    {"name": "France", "value": 3.21},
                                    {"name": "Italy", "value": 2.41},
                                    {"name": "Rest of Europe", "value": 10.6},
                                ],
                            },
                            {
                                "name": "Rest of World",
                                "items": [
                                    {"name": "Latin America", "value": 4.95},
                                    {"name": "Middle East", "value": 4.15},
                                    {"name": "Africa", "value": 2.95},
                                ],
                            },
                        ],
                    },
                ],
            }
        )
    )


def _build_historical_empires() -> TimeSeries:
    return parse_json(
        json.dumps(
            {
                "title": "Share of World Economic Output by Empire",
                "subtitle": "Maddison Historical GDP Estimates — Major Imperial Realms (1700–1913)",
                "suffix": "%",
                "source": "Maddison Historical Project (Illustrative)",
                "snapshots": [
                    {
                        "period": "1700",
                        "groups": [
                            {
                                "name": "East Asia",
                                "items": [
                                    {"name": "Qing Empire", "value": 22.3},
                                    {"name": "Tokugawa Japan", "value": 4.1},
                                    {"name": "Joseon & Others", "value": 2.4},
                                ],
                            },
                            {
                                "name": "South Asia",
                                "items": [
                                    {"name": "Mughal Empire", "value": 24.4},
                                    {"name": "Deccan & Maratha", "value": 2.8},
                                ],
                            },
                            {
                                "name": "Europe",
                                "items": [
                                    {"name": "Kingdom of France", "value": 5.3},
                                    {"name": "Habsburg & German", "value": 4.9},
                                    {"name": "British Isles", "value": 2.9},
                                    {"name": "Spanish Empire", "value": 3.4},
                                    {"name": "Russian Tsardom", "value": 4.4},
                                ],
                            },
                            {
                                "name": "Near East & Rest",
                                "items": [
                                    {"name": "Ottoman Empire", "value": 5.2},
                                    {"name": "Safavid Persia", "value": 2.1},
                                    {"name": "Africa & Americas", "value": 15.8},
                                ],
                            },
                        ],
                    },
                    {
                        "period": "1820",
                        "groups": [
                            {
                                "name": "East Asia",
                                "items": [
                                    {"name": "Qing Empire", "value": 32.9},
                                    {"name": "Tokugawa Japan", "value": 3.0},
                                    {"name": "Joseon & Others", "value": 2.1},
                                ],
                            },
                            {
                                "name": "South Asia",
                                "items": [
                                    {"name": "British India", "value": 16.0},
                                    {"name": "Princely States", "value": 2.2},
                                ],
                            },
                            {
                                "name": "Europe",
                                "items": [
                                    {"name": "British Empire", "value": 5.2},
                                    {"name": "France", "value": 5.1},
                                    {"name": "German States", "value": 3.9},
                                    {"name": "Russian Empire", "value": 5.4},
                                    {"name": "Habsburg & Italy", "value": 6.6},
                                ],
                            },
                            {
                                "name": "Americas & Rest",
                                "items": [
                                    {"name": "United States", "value": 1.8},
                                    {"name": "Ottoman Empire", "value": 3.6},
                                    {"name": "Latin Am. & Africa", "value": 12.2},
                                ],
                            },
                        ],
                    },
                    {
                        "period": "1913",
                        "groups": [
                            {
                                "name": "Western Powers",
                                "items": [
                                    {"name": "United States", "value": 18.9},
                                    {"name": "British Empire", "value": 16.8},
                                    {"name": "German Empire", "value": 8.7},
                                    {"name": "French Empire", "value": 6.1},
                                    {"name": "Austria-Hungary", "value": 4.5},
                                ],
                            },
                            {
                                "name": "Eurasian Empires",
                                "items": [
                                    {"name": "Russian Empire", "value": 8.5},
                                    {"name": "Ottoman Empire", "value": 2.1},
                                    {"name": "Italy & Iberia", "value": 5.2},
                                ],
                            },
                            {
                                "name": "Asia",
                                "items": [
                                    {"name": "Republic of China", "value": 8.8},
                                    {"name": "British India", "value": 7.5},
                                    {"name": "Empire of Japan", "value": 2.6},
                                ],
                            },
                            {
                                "name": "Rest of World",
                                "items": [
                                    {"name": "Latin America", "value": 6.1},
                                    {"name": "Africa & Oceania", "value": 4.2},
                                ],
                            },
                        ],
                    },
                ],
            }
        )
    )


def _build_ai_infrastructure() -> TimeSeries:
    return parse_json(
        json.dumps(
            {
                "title": "Global AI & Cloud Infrastructure Stack",
                "subtitle": "Annual Enterprise Spend Breakdown (USD Billions)",
                "prefix": "$",
                "unit": "B",
                "source": "Industry Composite Model",
                "snapshots": [
                    {
                        "period": "2023",
                        "groups": [
                            {
                                "name": "Compute & Silicon",
                                "items": [
                                    {"name": "AI Accelerators", "value": 48},
                                    {"name": "Server CPUs", "value": 34},
                                    {"name": "HBM Memory", "value": 18},
                                    {"name": "Networking", "value": 22},
                                ],
                            },
                            {
                                "name": "Cloud Platforms",
                                "items": [
                                    {"name": "Hyperscale IaaS", "value": 76},
                                    {"name": "Managed ML Ops", "value": 19},
                                    {"name": "Vector & Data", "value": 24},
                                ],
                            },
                            {
                                "name": "Models & Apps",
                                "items": [
                                    {"name": "Foundation APIs", "value": 14},
                                    {"name": "Copilots & SaaS", "value": 28},
                                    {"name": "Vertical AI", "value": 16},
                                ],
                            },
                            {
                                "name": "Power & Edge",
                                "items": [
                                    {"name": "Data Center Power", "value": 29},
                                    {"name": "Liquid Cooling", "value": 9},
                                    {"name": "Edge Inference", "value": 15},
                                ],
                            },
                        ],
                    },
                    {
                        "period": "2026",
                        "groups": [
                            {
                                "name": "Compute & Silicon",
                                "items": [
                                    {"name": "AI Accelerators", "value": 168},
                                    {"name": "Server CPUs", "value": 46},
                                    {"name": "HBM Memory", "value": 54},
                                    {"name": "Networking", "value": 52},
                                ],
                            },
                            {
                                "name": "Cloud Platforms",
                                "items": [
                                    {"name": "Hyperscale IaaS", "value": 142},
                                    {"name": "Managed ML Ops", "value": 48},
                                    {"name": "Vector & Data", "value": 44},
                                ],
                            },
                            {
                                "name": "Models & Apps",
                                "items": [
                                    {"name": "Foundation APIs", "value": 64},
                                    {"name": "Copilots & SaaS", "value": 86},
                                    {"name": "Vertical AI", "value": 58},
                                ],
                            },
                            {
                                "name": "Power & Edge",
                                "items": [
                                    {"name": "Data Center Power", "value": 62},
                                    {"name": "Liquid Cooling", "value": 28},
                                    {"name": "Edge Inference", "value": 39},
                                ],
                            },
                        ],
                    },
                ],
            }
        )
    )


_SAMPLES = {
    "sp500_sectors": _build_sp500_sectors,
    "world_gdp": _build_world_gdp,
    "historical_empires": _build_historical_empires,
    "ai_infrastructure": _build_ai_infrastructure,
}


def list_sample_datasets() -> list[str]:
    return list(_SAMPLES.keys())


def get_sample_dataset(name: str) -> TimeSeries:
    if name not in _SAMPLES:
        available = ", ".join(sorted(_SAMPLES))
        raise ValueError(f"Unknown sample dataset '{name}'. Available: {available}")
    return _SAMPLES[name]()
