"""Synthetic hierarchies and animation boundaries, independent of FFmpeg."""

import json
from dataclasses import replace

import pytest

import treepulse.export as writer
import treepulse.render as renderer
from treepulse.cli import main
from treepulse.io import load_timeseries, parse_csv, parse_json
from treepulse.layout import (
    Rect,
    compute_sunburst_layout,
    compute_treemap_layout,
    ease_in_out_cubic,
    interpolate_snapshots,
    sample_timeseries,
    squarify,
)
from treepulse.models import CategoryGroup, LeafItem, RenderConfig, Snapshot
from treepulse.studio import _parse_user_data, _timeseries_to_json

_HEADER = "period,category,name,value\n"
_ROWS = _HEADER + "A,C,K,3\nA,C,K,7\nB,C,K,20\n"


def test_contributions_agree_in_static_layouts_and_every_frame():
    ts = parse_csv(_ROWS)
    assert [snap.total for snap in ts.snapshots] == [10, 20]
    assert [len(snap.all_items()) for snap in ts.snapshots] == [1, 1]
    for i in range(21):
        progress = i / 20
        snapshot, _ = sample_timeseries(ts, progress)
        expected = 10 + 10 * ease_in_out_cubic(progress)
        assert snapshot.total == pytest.approx(expected)
        groups = compute_treemap_layout(snapshot, Rect(0, 0, 640, 360))
        assert groups[0].tiles[0].item.value == pytest.approx(expected)
        inner, outer = compute_sunburst_layout(snapshot)
        assert inner[0].value == pytest.approx(expected)
        assert outer[0].value == pytest.approx(expected)


def test_repeated_categories_and_leaf_ids_also_work_in_the_python_api():
    leaf = LeafItem(id="k", name="K", category="C", value=3, delta=-2)
    first = CategoryGroup("C", [leaf])
    second = CategoryGroup("C", [replace(leaf, value=7)])
    other = CategoryGroup("D", [replace(leaf, category="D", value=1)])
    snapshot = Snapshot("A", [first, other, second])
    assert [g.name for g in snapshot.groups] == ["C", "D"]
    assert [g.total for g in snapshot.groups] == [10, 1]
    assert snapshot.groups[0].items[0].delta == -2
    assert leaf.value == first.total == 3
    assert second.total == 7


@pytest.mark.parametrize("shape", ["flat", "groups", "children"])
def test_all_json_shapes_share_contribution_rules(shape):
    a = {"name": "A", "value": "1,000", "delta": "-2.5%"}
    b = {**a, "value": 2}
    if shape == "flat":
        data = {"items": [dict(category="Q", **a), dict(category="Q", **b)]}
    else:
        key = "items" if shape == "groups" else "children"
        data = {shape: [{"name": "Q", key: [a]}, {"name": "Q", key: [b]}]}
    snapshot = parse_json(json.dumps(data)).snapshots[0]
    assert snapshot.total == 1002
    assert len(snapshot.groups) == 1
    assert [item.delta for item in snapshot.all_items()] == [-2.5]


def test_distinct_ids_allow_the_same_name_and_survive_studio_round_trip():
    data = {
        "period": 0,
        "items": [
            {"id": 0, "name": "Twin", "value": 3},
            {"id": 1, "name": "Twin", "value": 7},
        ],
    }
    ts = _parse_user_data("\ufeff" + json.dumps(data))
    for series in (ts, parse_json(_timeseries_to_json(ts))):
        snapshot = series.snapshots[0]
        assert snapshot.period == "0"
        assert [item.id for item in snapshot.all_items()] == ["0", "1"]
        assert snapshot.total == 10


def test_csv_ticker_is_a_stable_identity_and_labels_update():
    ts = parse_csv(
        "period,category,name,value,ticker,delta,color,subtitle\n"
        'Start,C,Old,"1,000.25",Z,-2.5%,#123456,Test\n'
        "Start,C,B,5,B,,,\n"
        "End,C,New,1e3,Z,,#987654,Changed\n"
    )
    assert ts.snapshots[0].total == 1005.25
    mid = sample_timeseries(ts, 0.5)[0]
    assert mid.total == 1002.625
    item = mid.groups[0].items[0]
    assert (item.name, item.color, item.subtitle) == ("New", "#987654", "Changed")
    assert item.delta is None
    assert sample_timeseries(ts, 1)[0] == ts.snapshots[-1]


@pytest.mark.parametrize(
    "column,first,second",
    [
        ("delta", "-1.5", "2"),
        ("delta", "2", ""),
        ("color", "#123456", "#987654"),
        ("subtitle", "One", "Two"),
        ("ticker", "G", "H"),
        ("category_color", "#123456", "#987654"),
    ],
)
def test_conflicting_duplicate_metadata_is_not_guessed(column, first, second):
    with pytest.raises(ValueError, match="Conflicting"):
        parse_csv(f"period,category,name,id,value,{column}\nA,C,K,U,3,{first}\nA,C,K,U,7,{second}")


def test_underflow_sized_items_remain_measurable_and_layout_is_finite():
    ts = parse_csv(_HEADER + "A,D,L,1e-9\nB,D,L,3e-9\n")
    mid = sample_timeseries(ts, 0.5)[0]
    assert mid.total == pytest.approx(2e-9, abs=1e-20)
    assert float(ts.format_value(mid.total)) == pytest.approx(mid.total, abs=1e-20)
    assert sample_timeseries(ts, 0)[0] == ts.snapshots[0]
    rects = squarify([1e-310, 2e-310], Rect(0, 0, 3, 1))
    assert [r.area for r in rects] == pytest.approx([1, 2])


def test_tiny_group_keeps_its_share_even_if_padding_consumes_its_pixels():
    ts = parse_csv(_HEADER + "A,D,L,1\nA,C,H,1e9\nB,C,H,1e9\n")
    for progress in [0, 0.9, 0.99, 0.999, 1]:
        snap = sample_timeseries(ts, progress)[0]
        layouts = compute_treemap_layout(snap, Rect(0, 0, 320, 180))
        tiles = [tile for group in layouts for tile in group.tiles]
        assert sum(t.share for t in tiles) == pytest.approx(1)
        assert sum(t.item.value for t in tiles) == snap.total
        assert all(t.rect.area >= 0 for t in tiles)


def test_big_to_small_endpoints_keep_exact_source_values_and_notes():
    ts = parse_csv(_HEADER + "A,C,L,1e25\nB,C,L,1\nC,C,L,0\n")
    a, b, c = ts.snapshots
    assert interpolate_snapshots(a, b, 1).total == 1
    assert sample_timeseries(ts, 0.5)[0] == b
    assert sample_timeseries(ts, 1)[0] == c
    assert len(c.all_items()) == 1


@pytest.mark.parametrize(
    "text",
    [
        "name,value,Value\nA,3,4",
        "name,value,\nA,3,4",
        "name,value\nA",
        "name,value\nA,",
        "name,value\nA,1,000",
        'name,value\nA,"1,25"',
        'name,value\nA,"1,000,00"',
        "name,value\nA,nan",
        "name,value\nA,-1",
        "name,value\nA,1e500",
        "name,value\nA,1e-500",
        "name,value\nA,abc",
        "name,value,delta\nA,1,invalid",
        "name,value\n,1",
        "name,value,period\nA,1,",
        "name,value,period,year\nA,1,Test,2000",
        "name,value\nA,1e308\nA,1e308",
    ],
)
def test_bad_csv_must_not_turn_into_a_zero_or_a_different_amount(text):
    with pytest.raises(ValueError):
        parse_csv(text)


@pytest.mark.parametrize(
    "text",
    [
        '{"items":[{"name":"A","value":false}]}',
        '{"items":[{"name":"A","value":null}]}',
        '{"items":[{"name":"A","value":1e-500}]}',
        '{"items":[{"name":"A","value":1,"value":2}]}',
        '{"items":[{"name":"A","value":"1,2"}]}',
        '{"children":[{"name":"A","value":NaN}]}',
        '{"groups":[{"name":"B","items":[{"name":"A","value":-1}]}]}',
        '{"groups":[{"name":"B","items":[{"name":"A","value":1,"delta":Infinity}]}]}',
        '{"items":[{"name":"A","value":1}],"children":[]}',
        '{"items":[{"name":"A","value":1},null]}',
        '{"items":[]}',
        '{"snapshots":[{"period":0,"items":[{"name":"A","value":1}]},'
        '{"period":"0","items":[{"name":"A","value":2}]}]}',
    ],
)
def test_bad_json_fails_explicitly(text):
    with pytest.raises(ValueError):
        parse_json(text)


@pytest.mark.parametrize("steps,fps,duration", [(1, 3, 1), (2, 3, 1), (3, 1, 0.01), (22, 3, 0.6)])
def test_zero_holds_and_every_observation_present_even_for_short_movies(
    steps, fps, duration, monkeypatch
):
    ts = parse_csv(_HEADER + "".join(f"{i},D,L,{i + 1}\n" for i in range(steps + 1)))
    cfg = RenderConfig(fps=fps, duration_per_step=duration, hold_start=0, hold_end=0)
    active = max(steps + 1, round(steps * fps * duration))
    assert renderer.frame_counts(ts, cfg) == (0, active, 0)

    def record(series, config, *, progress, entrance):
        return sample_timeseries(series, progress)[0].total, entrance

    monkeypatch.setattr(renderer, "render_frame", record)
    frames = list(renderer.render_frames(ts, cfg))
    assert len(frames) == active
    totals = [f[0] for f in frames]
    assert sorted(totals) == totals
    assert all(snapshot.total in totals for snapshot in ts.snapshots)
    assert frames[-1] == (steps + 1, 1)


def test_requested_hold_lengths_do_not_hide_or_replace_observations(monkeypatch):
    ts = parse_csv(_ROWS)
    cfg = RenderConfig(fps=4, duration_per_step=1, hold_start=0.25, hold_end=0.5)
    monkeypatch.setattr(renderer, "render_frame", lambda *_a, **kwargs: kwargs["progress"])
    assert list(renderer.render_frames(ts, cfg)) == [0, 0, 1 / 3, 2 / 3, 1, 1, 1]


@pytest.mark.parametrize("value", [-1, float("nan"), float("inf"), 1.1])
def test_invalid_progress_rejected(value):
    with pytest.raises(ValueError, match="Progress"):
        sample_timeseries(parse_csv(_ROWS), value)


@pytest.mark.parametrize(
    "options",
    [
        {"snapshot_index": 0},
        {"duration_per_step": 0},
        {"fps": 0},
        {"hold_start": -1},
        {"hold_end": float("nan")},
    ],
)
def test_animation_time_or_still_selector_rejected(options):
    with pytest.raises(ValueError):
        renderer.frame_counts(parse_csv(_ROWS), RenderConfig(**options))


@pytest.mark.parametrize("suffix", ["png", "gif", "mp4", "webm"])
def test_protect_input_and_its_hard_links_before_render(tmp_path, monkeypatch, suffix):
    source = tmp_path / "input.csv"
    source.write_text("\ufeff" + _ROWS, encoding="utf-8")
    original = source.read_bytes()
    link = tmp_path / f"export.{suffix}"
    link.hardlink_to(source)
    ts = load_timeseries(source)
    monkeypatch.setattr(writer, "_require_ffmpeg", lambda: pytest.fail("Encoder lookup"))
    monkeypatch.setattr(writer, "render_frame", lambda *_a, **_kw: pytest.fail("Rendering"))
    monkeypatch.setattr(writer, "render_frames", lambda *_a, **_kw: pytest.fail("Rendering"))
    with pytest.raises(ValueError, match="input dataset"):
        writer.export_animation(ts, link)
    hidden = link.parent / "new" / ".." / link.name
    with pytest.raises(ValueError, match="input"):
        writer.export_animation(ts, hidden)
    assert not (link.parent / "new").exists()
    with pytest.raises(ValueError, match="input dataset"):
        writer.export_png(ts, source)
    assert link.samefile(source)
    assert source.read_bytes() == original
    assert str(source) not in _timeseries_to_json(ts)


@pytest.mark.parametrize("args", [["--snapshot", "-1"], ["--snapshot", "2"], ["--progress", "3"]])
def test_bad_static_selection_cannot_replace_a_prior_result(tmp_path, capsys, args):
    source = tmp_path / "input.csv"
    source.write_text(_ROWS, encoding="utf-8")
    output = tmp_path / "image.png"
    output.write_bytes(b"prior result")
    with pytest.raises(SystemExit) as exc:
        main(
            [
                "render",
                str(source),
                "-o",
                str(output),
                "--width",
                "320",
                "--height",
                "180",
                "--supersample",
                "1",
                *args,
            ]
        )
    assert exc.value.code == 2
    assert "error" in capsys.readouterr().err
    assert output.read_bytes() == b"prior result"


def test_cli_refuses_output_that_is_the_input_itself(tmp_path, capsys):
    source = tmp_path / "input.png"
    original = b'{"items":[{"name":"A","value":2}]}'
    source.write_bytes(original)
    with pytest.raises(SystemExit) as exc:
        main(
            [
                "render",
                str(source),
                "-o",
                str(source),
                "--width",
                "320",
                "--height",
                "180",
                "--supersample",
                "1",
            ]
        )
    assert exc.value.code == 2
    assert "input dataset" in capsys.readouterr().err
    assert source.read_bytes() == original
