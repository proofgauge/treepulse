"""Stream exact image frames to a child encoder and reap it on every exit."""

from __future__ import annotations

import os
import subprocess
import tempfile
from collections.abc import Callable, Iterator
from concurrent import futures
from contextlib import contextmanager, suppress
from typing import BinaryIO

from PIL import Image


def _diagnostic(log: BinaryIO) -> str:
    # Only include the tail in the error. FFmpeg can emit pages of repeat messages.
    size = log.seek(0, os.SEEK_END)
    log.seek(max(0, size - 2048))
    return log.read().decode("utf-8", "replace").strip()


def _timeout() -> float:
    key = "TREEPULSE_ENCODER_TIMEOUT"
    try:
        value = float(os.environ.get(key, "300"))
    except ValueError as exc:
        raise ValueError(f"{key} must be a number of seconds") from exc
    if not 0 < value <= 86400:
        raise ValueError(f"{key} must be greater than zero and at most 86400 seconds")
    return value


def _complete(future, seconds: float, phase: str, error: type[RuntimeError]) -> int:
    try:
        return future.result(timeout=seconds)
    except futures.TimeoutError as exc:
        raise error(f"FFmpeg timed out after {seconds:g} seconds during {phase}") from exc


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
    # One worker performs blocking writes. The caller waits for each one,
    # keeping at most one frame in flight and never timing image generation.
    timeout = _timeout()
    with tempfile.TemporaryFile() as log, futures.ThreadPoolExecutor(max_workers=1) as writer:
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
            pending = writer.submit(stream.write, data)
            if _complete(pending, timeout, f"frame {count + 1}", error) != len(data):
                raise BrokenPipeError("Incomplete frame write")
            count += 1

        def finish() -> int:
            stream.close()
            return proc.wait()

        try:
            yield send
            if not count or (expected is not None and count != expected):
                raise ValueError(f"Received {count} frames, expected {expected or 'at least one'}")
            status = _complete(writer.submit(finish), timeout, "finalization", error)
            if status:
                raise error(f"FFmpeg failed (exit {status}): {_diagnostic(log)}")
        except BrokenPipeError as exc:
            raise error(f"FFmpeg stopped accepting frames: {_diagnostic(log)}") from exc
        finally:
            if proc.poll() is None:
                proc.kill()
            # Terminate before joining. Otherwise a blocked write or flush
            # can prevent the worker and the application from exiting.
            writer.shutdown(wait=True)
            with suppress(OSError):
                stream.close()
            proc.wait()
