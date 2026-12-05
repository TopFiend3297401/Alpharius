"""Assemble the layers into one text report a model without vision can read."""

from __future__ import annotations

import time
from pathlib import Path

from PIL import Image

from . import diff, grid

LAYERS = ("dom", "ocr", "regions", "grid", "diff", "caption")
DEFAULT_PAGE = ("dom", "regions", "diff")
DEFAULT_IMAGE = ("ocr", "regions", "diff")


def _caption_if_configured():
    """Pixel content gets a caption by default only when a captioner is configured: in the eval it
    was the best single layer on pixel-only screens, but it costs seconds (GPU) to ~30 s (CPU)."""
    import os
    return ("caption",) if os.environ.get("SCREEN_TEXT_CAPTION_URL") else ()


def is_page(target: str) -> bool:
    return "://" in target or Path(target).suffix.lower() in (".html", ".htm")


def build(frames: list[Image.Image], layers, layout: dict | None = None, console=None, cols: int = 48):
    """Returns (report text, {layer: seconds})."""
    parts, timing = [], {}
    w, h = frames[0].size
    parts.append(f"Screen: {len(frames)} frame(s), {w}x{h} pixels. Positions are % across (x) and down (y).")
    last = frames[-1]
    for layer in layers:
        t = time.perf_counter()
        if layer == "dom":
            if layout is None:
                body = "No DOM: the target is an image, not a page."
            else:
                from .web import layout_text
                body = layout_text(layout)
                if console:
                    body += "\nConsole errors and warnings:\n" + "\n".join(f"- {c}" for c in console[:10])
            parts.append("## Page structure (from the DOM)\n" + body)
        elif layer == "ocr":
            from .ocr import ocr_text
            parts.append("## Text on screen (OCR, last frame)\n" + ocr_text(last))
        elif layer == "regions":
            parts.append("## Colour layout (last frame)\n" + grid.grid_text(last, cols, show_grid=False))
        elif layer == "grid":
            parts.append("## Colour grid (last frame)\n" + grid.grid_text(last, cols, max_regions=0, show_grid=True))
        elif layer == "caption":
            from .caption import caption_text
            parts.append("## Caption (last frame)\n" + caption_text(last))
        elif layer == "diff":
            if len(frames) > 1:
                parts.append("## Motion between frames\n" + diff.diff_text(frames, cols))
        else:
            raise ValueError(f"Unknown layer '{layer}'. Layers: {', '.join(LAYERS)}")
        timing[layer] = round(time.perf_counter() - t, 3)
    return "\n\n".join(parts), timing


def look(targets: list[str], layers=None, frames: int = 1, interval_ms: int = 500, cols: int = 48,
         width: int = 1280, height: int = 800, allow_remote: bool = False, actions=None,
         save_dir: str | None = None, max_chars: int = 12000):
    """targets: one page (path or URL), or one or more image files in time order."""
    t0 = time.perf_counter()
    layout = console = None
    if len(targets) == 1 and is_page(targets[0]):
        from .web import render
        imgs, layout, console = render(targets[0], frames, interval_ms, width, height,
                                       allow_remote=allow_remote, actions=actions)
        if not layers:
            layers = DEFAULT_PAGE
            # A canvas, image or video drawing a big part of the page is invisible to the DOM:
            # read its pixels too (the eval: OCR is what answers text questions on pixel content).
            vw, vh = layout["vw"], layout["vh"]
            if any(it["role"] in ("canvas", "img", "svg", "video", "iframe") and it["w"] * it["h"] >= 0.1 * vw * vh
                   for it in layout["items"]):
                layers = ("dom", "ocr", "regions", "diff") + _caption_if_configured()
    else:
        imgs = [Image.open(t).convert("RGB") for t in targets]
        layers = layers or (DEFAULT_IMAGE + _caption_if_configured())
    if save_dir:
        d = Path(save_dir)
        d.mkdir(parents=True, exist_ok=True)
        for i, im in enumerate(imgs, 1):
            im.save(d / f"frame-{i}.png")
    text, timing = build(imgs, layers, layout, console, cols)
    if len(text) > max_chars:
        text = text[:max_chars] + f"\n[report cut at {max_chars} characters; ask for fewer layers]"
    timing["total"] = round(time.perf_counter() - t0, 3)
    return text, timing
