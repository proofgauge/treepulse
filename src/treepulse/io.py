"""Input parsers (JSON, CSV) and built-in curated sample datasets."""

from __future__ import annotations

import csv
import io
import json
from pathlib import Path
from typing import Any

from .models import CategoryGroup, LeafItem, Snapshot, TimeSeries


def _parse_float(value: Any, default: float | None = None) -> float | None:
    if value is None or value == "":
        return default
    try:
        return float(value)
    except (TypeError, ValueError):
        return default


def _group_flat_items(rows: list[dict[str, Any]]) -> list[CategoryGroup]:
    groups_map: dict[str, CategoryGroup] = {}
    for idx, row in enumerate(rows):
        cat_name = str(row.get("category") or row.get("group") or "Other").strip()
        name = str(row.get("name") or row.get("label") or f"Item {idx + 1}").strip()
        ticker = str(row["ticker"]).strip() if row.get("ticker") else None
        item_id = str(row.get("id") or f"{cat_name}::{ticker or name}")
        value = max(0.0, float(_parse_float(row.get("value"), 0.0) or 0.0))
        delta = _parse_float(row.get("delta"), None)
        color = str(row["color"]).strip() if row.get("color") else None
        subtitle = str(row["subtitle"]).strip() if row.get("subtitle") else None
        if cat_name not in groups_map:
            groups_map[cat_name] = CategoryGroup(
                name=cat_name,
                color=str(row["category_color"]).strip() if row.get("category_color") else None,
            )
        groups_map[cat_name].items.append(
            LeafItem(
                id=item_id,
                name=name,
                category=cat_name,
                value=value,
                delta=delta,
                ticker=ticker,
                color=color,
                subtitle=subtitle,
            )
        )
    return list(groups_map.values())


def _parse_snapshot_dict(raw: dict[str, Any], default_period: str = "Snapshot") -> Snapshot:
    period = str(raw.get("period") or raw.get("year") or raw.get("label") or default_period)
    note = str(raw["note"]) if raw.get("note") else None
    groups: list[CategoryGroup] = []

    if "groups" in raw and isinstance(raw["groups"], list):
        for g in raw["groups"]:
            cat_name = str(g.get("name") or g.get("category") or "Other").strip()
            cat_color = str(g["color"]).strip() if g.get("color") else None
            items: list[LeafItem] = []
            children = g.get("items") or g.get("children") or []
            for idx, ch in enumerate(children):
                name = str(ch.get("name") or ch.get("label") or f"Item {idx + 1}").strip()
                ticker = str(ch["ticker"]).strip() if ch.get("ticker") else None
                item_id = str(ch.get("id") or f"{cat_name}::{ticker or name}")
                val = max(0.0, float(_parse_float(ch.get("value"), 0.0) or 0.0))
                delta = _parse_float(ch.get("delta"), None)
                color = str(ch["color"]).strip() if ch.get("color") else None
                subtitle = str(ch["subtitle"]).strip() if ch.get("subtitle") else None
                items.append(
                    LeafItem(
                        id=item_id,
                        name=name,
                        category=cat_name,
                        value=val,
                        delta=delta,
                        ticker=ticker,
                        color=color,
                        subtitle=subtitle,
                    )
                )
            groups.append(CategoryGroup(name=cat_name, items=items, color=cat_color))
    elif "children" in raw and isinstance(raw["children"], list):
        # D3-style nested tree: {name, children: [{name, children: [{name, value}]}]}
        for g in raw["children"]:
            cat_name = str(g.get("name") or "Other").strip()
            cat_color = str(g["color"]).strip() if g.get("color") else None
            if "children" in g and isinstance(g["children"], list):
                items = []
                for idx, ch in enumerate(g["children"]):
                    name = str(ch.get("name") or f"Item {idx + 1}").strip()
                    ticker = str(ch["ticker"]).strip() if ch.get("ticker") else None
                    items.append(
                        LeafItem(
                            id=str(ch.get("id") or f"{cat_name}::{ticker or name}"),
                            name=name,
                            category=cat_name,
                            value=max(0.0, float(_parse_float(ch.get("value"), 0.0) or 0.0)),
                            delta=_parse_float(ch.get("delta"), None),
                            ticker=ticker,
                            color=str(ch["color"]).strip() if ch.get("color") else None,
                        )
                    )
                groups.append(CategoryGroup(name=cat_name, items=items, color=cat_color))
            else:
                val = max(0.0, float(_parse_float(g.get("value"), 0.0) or 0.0))
                groups.append(
                    CategoryGroup(
                        name=cat_name,
                        color=cat_color,
                        items=[
                            LeafItem(
                                id=f"{cat_name}::{cat_name}",
                                name=cat_name,
                                category=cat_name,
                                value=val,
                                delta=_parse_float(g.get("delta"), None),
                            )
                        ],
                    )
                )
    elif "items" in raw and isinstance(raw["items"], list):
        groups = _group_flat_items(raw["items"])
    else:
        raise ValueError("Snapshot object must contain 'groups', 'children', or 'items'.")

    return Snapshot(period=period, groups=groups, note=note)


def parse_json(text: str) -> TimeSeries:
    """Parse a JSON string into a TimeSeries."""
    data = json.loads(text)
    if not isinstance(data, dict):
        raise ValueError("Top-level JSON must be an object.")

    title = str(data.get("title") or data.get("name") or "Hierarchical Breakdown")
    subtitle = str(data.get("subtitle") or "")
    unit = str(data.get("unit") or "")
    prefix = str(data.get("prefix") or "")
    suffix = str(data.get("suffix") or "")
    source = str(data.get("source") or "")

    snapshots: list[Snapshot] = []
    if "snapshots" in data and isinstance(data["snapshots"], list):
        for i, snap_raw in enumerate(data["snapshots"]):
            snapshots.append(_parse_snapshot_dict(snap_raw, default_period=f"T{i + 1}"))
    else:
        snapshots.append(_parse_snapshot_dict(data, default_period=str(data.get("period") or "")))

    if not snapshots:
        raise ValueError("TimeSeries must contain at least one snapshot.")

    return TimeSeries(
        title=title,
        subtitle=subtitle,
        unit=unit,
        prefix=prefix,
        suffix=suffix,
        snapshots=snapshots,
        source=source,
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
    """Parse CSV text with columns: [period,] category, name, value [, delta, ticker, color]."""
    reader = csv.DictReader(io.StringIO(text.strip()))
    if not reader.fieldnames:
        raise ValueError("CSV input is empty or missing headers.")

    normalized_fields = {f.strip().lower(): f for f in reader.fieldnames}
    if "value" not in normalized_fields:
        raise ValueError("CSV must contain a 'value' column.")

    by_period: dict[str, list[dict[str, Any]]] = {}
    period_order: list[str] = []

    for row in reader:
        norm = {
            k.strip().lower(): (v.strip() if isinstance(v, str) else v) for k, v in row.items() if k
        }
        if not any(norm.values()):
            continue
        period = str(norm.get("period") or norm.get("year") or norm.get("date") or "Current")
        if period not in by_period:
            by_period[period] = []
            period_order.append(period)
        by_period[period].append(norm)

    if not period_order:
        raise ValueError("CSV contained no valid data rows.")

    snapshots = [Snapshot(period=p, groups=_group_flat_items(by_period[p])) for p in period_order]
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
    text = p.read_text(encoding="utf-8")
    if p.suffix.lower() == ".csv":
        return parse_csv(text, title=p.stem.replace("_", " ").replace("-", " ").title())
    return parse_json(text)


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
