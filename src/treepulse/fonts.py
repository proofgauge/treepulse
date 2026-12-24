"""Font discovery, caching, and text fitting helpers."""

from __future__ import annotations

from functools import lru_cache
from pathlib import Path

from PIL import ImageFont

FontType = ImageFont.FreeTypeFont | ImageFont.ImageFont

_FONT_CANDIDATES: dict[tuple[str, str], list[str]] = {
    ("sans", "bold"): [
        "/usr/share/fonts/truetype/sand-box/custom/Open Sauce Sans/OpenSauceSans-Bold.ttf",
        "/usr/share/fonts/truetype/sand-box/google/Fira Sans/FiraSans-Bold.ttf",
        "/usr/share/fonts/truetype/sand-box/custom/Source Sans Pro/SourceSansPro-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
        "/usr/share/fonts/truetype/liberation/LiberationSans-Bold.ttf",
    ],
    ("sans", "semibold"): [
        "/usr/share/fonts/truetype/sand-box/custom/Open Sauce Sans/OpenSauceSans-SemiBold.ttf",
        "/usr/share/fonts/truetype/sand-box/google/Fira Sans/FiraSans-SemiBold.ttf",
        "/usr/share/fonts/truetype/sand-box/custom/Source Sans Pro/SourceSansPro-Semibold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ],
    ("sans", "regular"): [
        "/usr/share/fonts/truetype/sand-box/custom/Open Sauce Sans/OpenSauceSans-Regular.ttf",
        "/usr/share/fonts/truetype/sand-box/google/Fira Sans/FiraSans-Regular.ttf",
        "/usr/share/fonts/truetype/sand-box/custom/Source Sans Pro/SourceSansPro-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ],
    ("serif", "bold"): [
        "/usr/share/fonts/truetype/sand-box/google/IBM Plex Serif/IBMPlexSerif-Bold.ttf",
        "/usr/share/fonts/truetype/sand-box/google/Averia Serif Libre/AveriaSerifLibre-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ],
    ("serif", "semibold"): [
        "/usr/share/fonts/truetype/sand-box/google/IBM Plex Serif/IBMPlexSerif-SemiBold.ttf",
        "/usr/share/fonts/truetype/sand-box/google/IBM Plex Serif/IBMPlexSerif-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif-Bold.ttf",
    ],
    ("serif", "regular"): [
        "/usr/share/fonts/truetype/sand-box/google/IBM Plex Serif/IBMPlexSerif-Regular.ttf",
        "/usr/share/fonts/truetype/sand-box/google/Inria Serif/InriaSerif-Regular.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSerif.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ],
    ("mono", "bold"): [
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono-Bold.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ],
    ("mono", "regular"): [
        "/usr/share/fonts/truetype/dejavu/DejaVuSansMono.ttf",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ],
    ("cjk", "bold"): [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Bold.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf",
    ],
    ("cjk", "regular"): [
        "/usr/share/fonts/opentype/noto/NotoSansCJK-Regular.ttc",
        "/usr/share/fonts/truetype/dejavu/DejaVuSans.ttf",
    ],
}


def has_cjk(text: str) -> bool:
    for ch in text:
        code = ord(ch)
        if 0x3000 <= code <= 0x9FFF or 0xF900 <= code <= 0xFAFF or 0xAC00 <= code <= 0xD7AF:
            return True
    return False


@lru_cache(maxsize=64)
def _resolve_font_path(style: str, weight: str) -> str | None:
    key = (style, weight)
    for path in _FONT_CANDIDATES.get(key, []):
        if Path(path).exists():
            return path
    for fallback_key in ((style, "regular"), ("sans", weight), ("sans", "regular")):
        for path in _FONT_CANDIDATES.get(fallback_key, []):
            if Path(path).exists():
                return path
    return None


@lru_cache(maxsize=256)
def load_font(style: str = "sans", weight: str = "regular", size: int = 16) -> FontType:
    """Load a cached TrueType font with graceful fallback."""
    size = max(8, int(round(size)))
    path = _resolve_font_path(style, weight)
    if path:
        try:
            return ImageFont.truetype(path, size=size)
        except OSError:
            pass
    return ImageFont.load_default()


def load_font_for_text(text: str, style: str, weight: str, size: int) -> FontType:
    if has_cjk(text):
        cjk_weight = "bold" if weight in ("bold", "semibold") else "regular"
        return load_font("cjk", cjk_weight, size)
    return load_font(style, weight, size)


def measure_text(text: str, font: FontType) -> tuple[int, int]:
    """Return (width, height) of rendered text."""
    if not text:
        return (0, 0)
    bbox = font.getbbox(text)
    return (int(bbox[2] - bbox[0]), int(bbox[3] - bbox[1]))


def fit_text(text: str, font: FontType, max_width: float) -> str:
    """Truncate text with an ellipsis if it exceeds max_width."""
    if max_width <= 4 or not text:
        return ""
    w, _ = measure_text(text, font)
    if w <= max_width:
        return text
    ellipsis = "…"
    ew, _ = measure_text(ellipsis, font)
    if ew > max_width:
        return ""
    lo, hi = 0, len(text)
    best = ""
    while lo <= hi:
        mid = (lo + hi) // 2
        candidate = text[:mid].rstrip() + ellipsis
        cw, _ = measure_text(candidate, font)
        if cw <= max_width:
            best = candidate
            lo = mid + 1
        else:
            hi = mid - 1
    return best
