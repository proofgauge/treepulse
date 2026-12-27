"""Keep the previous export readable until its replacement is ready."""

from collections.abc import Iterator
from contextlib import contextmanager
from pathlib import Path
from tempfile import TemporaryDirectory


@contextmanager
def staged_output(destination: Path) -> Iterator[Path]:
    """Preserve the extension for encoders and keep rename on one filesystem."""
    destination.parent.mkdir(exist_ok=True, parents=True)
    if destination.is_symlink() or (destination.exists() and not destination.is_file()):
        raise ValueError(f"Choose a regular output file: {destination}")
    with TemporaryDirectory(prefix=".treepulse-", dir=destination.parent) as directory:
        staged = Path(directory) / destination.name
        yield staged
        if not staged.is_file() or not staged.stat().st_size:
            raise RuntimeError(f"No data produced for {destination.name}")
        if destination.is_file():
            staged.chmod(destination.stat().st_mode & 0o777)
        staged.replace(destination)


def gif_delays(count: int, fps: float) -> list[int]:
    """Round cumulative times to GIF ticks. Pillow takes milliseconds."""
    if not 0 < fps <= 100:
        raise ValueError("GIF frame rate must be positive and at most 100 fps")
    ticks = [round(index * 100 / fps) for index in range(count + 1)]
    return [10 * (end - start) for start, end in zip(ticks[:-1], ticks[1:], strict=True)]
