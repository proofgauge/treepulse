"""Export rendered frames to PNG, animated GIF, MP4, and transparent-alpha WebM."""

from __future__ import annotations

import shutil
from dataclasses import replace
from pathlib import Path

from treepulse._encoder import frame_pipe
from treepulse._output import gif_delays, staged_output

from .models import RenderConfig, TimeSeries
from .render import frame_counts, render_frame, render_frames


def _destination(ts: TimeSeries, output: str | Path) -> Path:
    result = Path(output)
    source = getattr(ts, "_input_path", None)
    if source is not None:
        # A missing directory before ".." can hide an existing hard link
        # until the staging directory is created.
        target = result.resolve()
        if target == source or (target.is_file() and source.is_file() and target.samefile(source)):
            raise ValueError("Output must be a different file from the input dataset.")
    return result


def _require_ffmpeg() -> str:
    path = shutil.which("ffmpeg")
    if not path:
        raise RuntimeError(
            "FFmpeg is required for MP4/WebM video export but was not found on PATH."
        )
    return path


def export_png(
    ts: TimeSeries,
    output: str | Path,
    config: RenderConfig | None = None,
    *,
    progress: float = 1.0,
) -> Path:
    """Render and save a single high-resolution PNG frame."""
    final = _destination(ts, output)
    with staged_output(final) as out:
        img = render_frame(ts, config, progress=progress, entrance=1.0)
        img.save(out, format="PNG", optimize=True)
        return final


def export_gif(
    ts: TimeSeries,
    output: str | Path,
    config: RenderConfig | None = None,
) -> Path:
    """Render and save a smooth, palette-optimized animated GIF."""
    cfg = config or RenderConfig()
    final = _destination(ts, output)
    if not 0 < cfg.fps <= 100:
        raise ValueError("GIF frame rate must be positive and at most 100 fps.")
    with staged_output(final) as out:
        frames = [frame.convert("RGB") for frame in render_frames(ts, cfg)]
        if not frames:
            raise ValueError("No frames generated for GIF export.")

        duration_ms = gif_delays(len(frames), cfg.fps)
        quantized = [f.quantize(colors=256, method=2, dither=1) for f in frames]
        quantized[0].save(
            out,
            format="GIF",
            save_all=True,
            append_images=quantized[1:],
            duration=duration_ms,
            loop=0,
            optimize=True,
        )
        return final


def export_mp4(
    ts: TimeSeries,
    output: str | Path,
    config: RenderConfig | None = None,
    *,
    crf: int = 18,
) -> Path:
    """Render and encode an H.264 MP4 video via FFmpeg."""
    cfg = config or RenderConfig()
    # H.264 yuv420p requires even dimensions
    w = cfg.width if cfg.width % 2 == 0 else cfg.width + 1
    h = cfg.height if cfg.height % 2 == 0 else cfg.height + 1
    eff_cfg = replace(cfg, width=w, height=h, transparent=False)

    final = _destination(ts, output)
    ffmpeg = _require_ffmpeg()
    with staged_output(final) as out:

        cmd = [
            ffmpeg,
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgba",
            "-s",
            f"{w}x{h}",
            "-r",
            str(max(1, eff_cfg.fps)),
            "-i",
            "-",
            "-c:v",
            "libx264",
            "-pix_fmt",
            "yuv420p",
            "-crf",
            str(crf),
            "-preset",
            "medium",
            "-movflags",
            "+faststart",
            str(out),
        ]
        with frame_pipe(
            cmd, (w, h), "RGBA", sum(frame_counts(ts, eff_cfg))
        ) as send:
            for frame in render_frames(ts, eff_cfg):
                send(frame)
        return final


def export_webm(
    ts: TimeSeries,
    output: str | Path,
    config: RenderConfig | None = None,
    *,
    transparent: bool | None = None,
    crf: int = 24,
) -> Path:
    """Render and encode a VP9 WebM video (with optional transparent alpha channel)."""
    cfg = config or RenderConfig()
    use_alpha = cfg.transparent if transparent is None else transparent
    w = cfg.width if cfg.width % 2 == 0 else cfg.width + 1
    h = cfg.height if cfg.height % 2 == 0 else cfg.height + 1
    eff_cfg = replace(cfg, width=w, height=h, transparent=use_alpha)

    final = _destination(ts, output)
    ffmpeg = _require_ffmpeg()
    with staged_output(final) as out:

        pix_fmt = "yuva420p" if use_alpha else "yuv420p"
        cmd = [
            ffmpeg,
            "-y",
            "-f",
            "rawvideo",
            "-pix_fmt",
            "rgba",
            "-s",
            f"{w}x{h}",
            "-r",
            str(max(1, eff_cfg.fps)),
            "-i",
            "-",
            "-c:v",
            "libvpx-vp9",
            "-pix_fmt",
            pix_fmt,
            "-b:v",
            "0",
            "-crf",
            str(crf),
            "-auto-alt-ref",
            "0",
            str(out),
        ]
        with frame_pipe(
            cmd, (w, h), "RGBA", sum(frame_counts(ts, eff_cfg))
        ) as send:
            for frame in render_frames(ts, eff_cfg):
                send(frame)
        return final


def export_animation(
    ts: TimeSeries,
    output: str | Path,
    config: RenderConfig | None = None,
    *,
    progress: float = 1.0,
) -> Path:
    """Dispatch export based on output file extension (.png, .gif, .mp4, .webm)."""
    out = Path(output)
    ext = out.suffix.lower()
    if ext == ".png":
        return export_png(ts, out, config, progress=progress)
    if ext == ".gif":
        return export_gif(ts, out, config)
    if ext == ".mp4":
        return export_mp4(ts, out, config)
    if ext == ".webm":
        return export_webm(ts, out, config)
    raise ValueError(f"Unsupported output extension '{ext}'. Use .png, .gif, .mp4, or .webm.")
