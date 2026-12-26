"""Export rendered frames to PNG, animated GIF, MP4, and transparent-alpha WebM."""

from __future__ import annotations

import shutil
import subprocess
from dataclasses import replace
from pathlib import Path

from treepulse._output import gif_delays, staged_output

from .models import RenderConfig, TimeSeries
from .render import render_frame, render_frames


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
    final = Path(output)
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
    final = Path(output)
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
    ffmpeg = _require_ffmpeg()
    cfg = config or RenderConfig()
    # H.264 yuv420p requires even dimensions
    w = cfg.width if cfg.width % 2 == 0 else cfg.width + 1
    h = cfg.height if cfg.height % 2 == 0 else cfg.height + 1
    eff_cfg = replace(cfg, width=w, height=h, transparent=False)

    final = Path(output)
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
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        assert proc.stdin is not None
        try:
            for frame in render_frames(ts, eff_cfg):
                proc.stdin.write(frame.convert("RGBA").tobytes())
            proc.stdin.close()
        except BrokenPipeError:
            pass
        stderr_bytes = proc.stderr.read() if proc.stderr else b""
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(
                f"FFmpeg MP4 export failed (exit {rc}): {stderr_bytes.decode(errors='replace')}"
            )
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
    ffmpeg = _require_ffmpeg()
    cfg = config or RenderConfig()
    use_alpha = cfg.transparent if transparent is None else transparent
    w = cfg.width if cfg.width % 2 == 0 else cfg.width + 1
    h = cfg.height if cfg.height % 2 == 0 else cfg.height + 1
    eff_cfg = replace(cfg, width=w, height=h, transparent=use_alpha)

    final = Path(output)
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
        proc = subprocess.Popen(
            cmd,
            stdin=subprocess.PIPE,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.PIPE,
        )
        assert proc.stdin is not None
        try:
            for frame in render_frames(ts, eff_cfg):
                proc.stdin.write(frame.convert("RGBA").tobytes())
            proc.stdin.close()
        except BrokenPipeError:
            pass
        stderr_bytes = proc.stderr.read() if proc.stderr else b""
        rc = proc.wait()
        if rc != 0:
            raise RuntimeError(
                f"FFmpeg WebM export failed (exit {rc}): {stderr_bytes.decode(errors='replace')}"
            )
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
