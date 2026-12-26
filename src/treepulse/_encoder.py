"""Stream exact image frames to a child encoder and reap it on every exit."""

from __future__ import annotations

import os
import subprocess
import tempfile
from collections.abc import Callable, Iterator
from contextlib import contextmanager, suppress
from typing import BinaryIO

from PIL import Image


def _diagnostic(log: BinaryIO) -> str:
    # Only include the tail in the error. FFmpeg can emit pages of repeat messages.
    size = log.seek(0, os.SEEK_END)
    log.seek(max(0, size - 2048))
    return log.read().decode("utf-8", "replace").strip()


@contextmanager
def frame_pipe(
    command: list[str],
    size: tuple[int, int],
    mode: str,
    expected: int | None = None,
    *,
    error: type[RuntimeError] = RuntimeError,
) -> Iterator[Callable[[Image.Image], None]]:
    """Keep the diagnostic stream independent from the blocking input pipe."""
    if min(size) <= 0 or (expected is not None and expected < 1):
        raise ValueError("Expected a non-empty video with positive dimensions")
    # An unread stderr pipe can fill while the producer is still writing stdin.
    with tempfile.TemporaryFile() as log:
        proc = subprocess.Popen(
            command, stdin=subprocess.PIPE, stdout=subprocess.DEVNULL, stderr=log
        )
        stream = proc.stdin
        assert stream is not None
        count = 0

        def send(frame: Image.Image) -> None:
            nonlocal count
            if frame.size != size:
                raise ValueError(f"Frame {count + 1} has size {frame.size}, expected {size}")
            if expected is not None and count >= expected:
                raise ValueError(f"Unexpected frame {count + 1}, expected {expected}")
            data = (frame if frame.mode == mode else frame.convert(mode)).tobytes()
            if stream.write(data) != len(data):
                raise BrokenPipeError("Incomplete frame write")
            count += 1

        try:
            yield send
            if not count or (expected is not None and count != expected):
                raise ValueError(f"Received {count} frames, expected {expected or 'at least one'}")
            stream.close()
            status = proc.wait()
            if status:
                raise error(f"FFmpeg failed (exit {status}): {_diagnostic(log)}")
        except BrokenPipeError as exc:
            raise error(f"FFmpeg stopped accepting frames: {_diagnostic(log)}") from exc
        finally:
            if proc.poll() is None:
                proc.kill()
            with suppress(OSError):
                stream.close()
            proc.wait()
