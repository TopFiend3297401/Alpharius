"""OCR with positions (rapidocr, CPU onnxruntime, models shipped inside the wheel).

Optional: needs the `ocr` extra. Lines are grouped into rows by vertical overlap and reported
top to bottom, left to right, each with its position in words and percentages.
"""

from __future__ import annotations

import os

from PIL import Image

from .grid import pct, zone

_ENGINE = None


class OcrUnavailable(RuntimeError):
    pass


def _engine():
    global _ENGINE
    if _ENGINE is None:
        os.environ.setdefault("HIP_VISIBLE_DEVICES", "")
        os.environ.setdefault("CUDA_VISIBLE_DEVICES", "")
        try:
            from rapidocr import RapidOCR
        except ImportError as e:  # pragma: no cover - depends on the extra
            raise OcrUnavailable("OCR is not installed: run `uv sync --extra ocr` in projects/screen-text.") from e
        _ENGINE = RapidOCR(params={"Global.log_level": "error"})
    return _ENGINE


def ocr_lines(img: Image.Image, min_score: float = 0.5):
    """[(text, score, x0, y0, x1, y1)] in pixels."""
    import numpy as np

    img = img.convert("RGB")
    out = _engine()(np.asarray(img))
    if out.txts is None:
        return []
    lines = []
    for box, txt, score in zip(out.boxes, out.txts, out.scores):
        if score < min_score or not txt.strip():
            continue
        xs = [p[0] for p in box]
        ys = [p[1] for p in box]
        lines.append((txt.strip(), float(score), min(xs), min(ys), max(xs), max(ys)))
    return lines


def ocr_text(img: Image.Image, max_lines: int = 80) -> str:
    w, h = img.size
    lines = ocr_lines(img)
    if not lines:
        return "OCR found no text."
    lines.sort(key=lambda t: ((t[3] + t[5]) / 2, t[2]))
    # Group into visual rows: a line joins the current row when its vertical centre lies inside it.
    rows, cur = [], []
    for ln in lines:
        cy = (ln[3] + ln[5]) / 2
        if cur and not (cur[0][3] <= cy <= cur[0][5]):
            rows.append(cur)
            cur = []
        cur.append(ln)
    if cur:
        rows.append(cur)
    out = [f"Text read from the image ({len(lines)} lines, top to bottom; x is across, y is down):"]
    n = 0
    for row in rows:
        row.sort(key=lambda t: t[2])
        for txt, score, x0, y0, x1, y1 in row:
            fx, fy = (x0 + x1) / 2 / w, (y0 + y1) / 2 / h
            flag = "" if score >= 0.8 else f" (unsure {score:.2f})"
            out.append(f'- "{txt}" {zone(fx, fy)}, x {pct(x0 / w)}-{pct(x1 / w)}, y {pct(y0 / h)}, '
                       f"height {round(y1 - y0)}px{flag}")
            n += 1
            if n >= max_lines:
                out.append(f"[stopped at {max_lines} lines]")
                return "\n".join(out)
    return "\n".join(out)
