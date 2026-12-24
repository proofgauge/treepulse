"""Tests for JSON/CSV parsers and sample datasets."""

from __future__ import annotations

import json
from pathlib import Path

import pytest

from treepulse.io import (
    get_sample_dataset,
    list_sample_datasets,
    load_timeseries,
    parse_csv,
    parse_json,
)


def test_builtin_samples_load_and_have_snapshots() -> None:
    names = list_sample_datasets()
    assert len(names) >= 4
    for name in names:
        ts = get_sample_dataset(name)
        assert ts.title
        assert len(ts.snapshots) >= 2
        for snap in ts.snapshots:
            assert snap.total > 0
            assert len(snap.groups) >= 2


def test_unknown_sample_raises() -> None:
    with pytest.raises(ValueError, match="Unknown sample dataset"):
        get_sample_dataset("nonexistent_dataset")


def test_parse_json_d3_children_format() -> None:
    payload = {
        "title": "D3 Nested Tree",
        "period": "2026",
        "children": [
            {
                "name": "Alpha",
                "children": [
                    {"name": "A1", "value": 60},
                    {"name": "A2", "value": 40},
                ],
            },
            {
                "name": "Beta",
                "children": [{"name": "B1", "value": 50}],
            },
        ],
    }
    ts = parse_json(json.dumps(payload))
    assert ts.title == "D3 Nested Tree"
    assert len(ts.snapshots) == 1
    assert ts.snapshots[0].total == pytest.approx(150.0)
    assert len(ts.snapshots[0].groups) == 2


def test_parse_json_flat_items() -> None:
    payload = {
        "title": "Flat Budget",
        "items": [
            {"category": "R&D", "name": "Compute", "value": 120, "delta": 3.5},
            {"category": "R&D", "name": "Talent", "value": 80, "delta": 1.2},
            {"category": "Ops", "name": "Infra", "value": 50, "delta": -0.8},
        ],
    }
    ts = parse_json(json.dumps(payload))
    assert ts.snapshots[0].total == pytest.approx(250.0)
    assert len(ts.snapshots[0].groups) == 2


def test_parse_csv_multi_period() -> None:
    csv_text = """period,category,name,ticker,value,delta
2024,Tech,NVIDIA,NVDA,3.2,4.5
2024,Tech,Apple,AAPL,3.4,1.2
2024,Finance,JPMorgan,JPM,0.7,0.9
2025,Tech,NVIDIA,NVDA,4.1,3.2
2025,Tech,Apple,AAPL,3.7,0.8
2025,Finance,JPMorgan,JPM,0.8,1.5
"""
    ts = parse_csv(csv_text, title="Markets", prefix="$", unit="T")
    assert len(ts.snapshots) == 2
    assert ts.snapshots[0].period == "2024"
    assert ts.snapshots[1].period == "2025"
    assert ts.format_value(4.1) == "$4.10T"


def test_parse_csv_missing_value_column_raises() -> None:
    with pytest.raises(ValueError, match="value"):
        parse_csv("category,name\nTech,NVDA\n")


def test_load_timeseries_from_disk(tmp_path: Path) -> None:
    p = tmp_path / "budget.csv"
    p.write_text("category,name,value\nCore,AI,40\nCore,Cloud,60\n", encoding="utf-8")
    ts = load_timeseries(p)
    assert ts.title == "Budget"
    assert ts.snapshots[0].total == pytest.approx(100.0)
