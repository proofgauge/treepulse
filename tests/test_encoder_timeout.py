"""Bound encoder I/O while leaving rendering time to the caller."""

import subprocess
import sys
import time

import pytest
from PIL import Image

from treepulse._encoder import frame_pipe
from treepulse._output import staged_output

KEY = "TREEPULSE_ENCODER_TIMEOUT"


@pytest.mark.parametrize("value", ["", "-1", "0", "NaN", "inf", "86401", "one"])
def test_invalid_timeout_does_not_launch_child(value, monkeypatch):
    monkeypatch.setenv(KEY, value)
    with pytest.raises(ValueError, match=KEY), frame_pipe([], (4, 4), "RGB"):
        pytest.fail("entered pipe with invalid timeout")


@pytest.mark.parametrize("phase", ["frame 1", "finalization"])
def test_stalled_process_is_reaped_and_previous_output_survives(phase, tmp_path, monkeypatch):
    monkeypatch.setenv(KEY, "0.4")
    output = tmp_path / "clip.mp4"
    output.write_bytes(b"previous")
    children = []
    launch = subprocess.Popen

    def record(*args, **kwargs):
        child = launch(*args, **kwargs)
        children.append(child)
        return child

    monkeypatch.setattr(subprocess, "Popen", record)
    script = "import sys,time;"
    if phase == "finalization":
        script += "sys.stdin.buffer.read();"
    script += "time.sleep(10)"
    size = (1024, 1024) if phase == "frame 1" else (4, 4)
    start = time.monotonic()
    with pytest.raises(RuntimeError, match="timed out.*" + phase), staged_output(output) as path:
        path.write_bytes(b"incomplete")
        with frame_pipe([sys.executable, "-c", script], size, "RGB", 1) as send:
            send(Image.new("RGB", size))
    assert time.monotonic() - start < 8
    assert len(children) == 1 and children[0].returncode is not None
    assert output.read_bytes() == b"previous"
    assert list(tmp_path.iterdir()) == [output]


def test_slow_frame_generation_does_not_consume_io_deadline(monkeypatch):
    monkeypatch.setenv(KEY, "0.75")
    command = [sys.executable, "-c", "import sys; assert len(sys.stdin.buffer.read()) == 48"]
    with frame_pipe(command, (4, 4), "RGB", 1) as send:
        time.sleep(0.9)
        send(Image.new("RGB", (4, 4)))
