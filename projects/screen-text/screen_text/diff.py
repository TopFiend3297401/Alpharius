"""Frame-to-frame change: where the picture changed, and which colour regions moved. Pillow only."""

from __future__ import annotations

from PIL import Image, ImageChops

from .grid import cell_grid, pct, regions, zone


def changed_cells(a: Image.Image, b: Image.Image, cols: int = 48, threshold: int = 12):
    a, b = a.convert("RGB"), b.convert("RGB")
    if b.size != a.size:
        b = b.resize(a.size)
    w, h = a.size
    rows = max(4, round(cols * h / w / 2))
    d = ImageChops.difference(a, b).convert("L")
    # A cell counts as changed when a meaningful fraction of its pixels changed, not on average
    # brightness alone: a 3-pixel sprite moving in a big cell would vanish in the mean.
    mask = d.point(lambda v: 255 if v > threshold else 0)
    small = mask.resize((cols, rows), Image.Resampling.BOX)
    px = small.load()
    return [["x" if px[x, y] > 8 else "." for x in range(cols)] for y in range(rows)]


def _moves(ga, gb, cols, rows, min_cells=2):
    ra = regions(ga, min_cells)
    rb = regions(gb, min_cells)
    if not ra or not rb:
        return []
    ra, rb = ra[1:], rb[1:]  # the largest region is the background
    used, out = set(), []
    for r in ra:
        best, best_d = None, 1e9
        for j, s in enumerate(rb):
            if j in used or s.letter != r.letter:
                continue
            if not (0.5 <= s.cells / r.cells <= 2.0):
                continue
            dist = ((s.cx - r.cx) ** 2 + (s.cy - r.cy) ** 2) ** 0.5
            if dist < best_d:
                best, best_d = j, dist
        if best is None:
            continue
        used.add(best)
        s = rb[best]
        dx, dy = s.cx - r.cx, s.cy - r.cy
        if abs(dx) < 0.75 and abs(dy) < 0.75:
            continue
        parts = []
        if abs(dx) >= 0.75:
            parts.append(f"{'right' if dx > 0 else 'left'} {pct(abs(dx) / cols)}")
        if abs(dy) >= 0.75:
            parts.append(f"{'down' if dy > 0 else 'up'} {pct(abs(dy) / rows)}")
        out.append(f"{r.name} region ({r.cells} cells) moved {' and '.join(parts)}: "
                   f"from {zone((r.cx + .5) / cols, (r.cy + .5) / rows)} to {zone((s.cx + .5) / cols, (s.cy + .5) / rows)}")
    return out


def diff_text(frames: list[Image.Image], cols: int = 48, show_grid: bool = False) -> str:
    if len(frames) < 2:
        return "Only one frame: nothing to compare."
    lines = []
    for i in range(1, len(frames)):
        a, b = frames[i - 1], frames[i]
        grid = changed_cells(a, b, cols)
        rows = len(grid)
        n = sum(row.count("x") for row in grid)
        head = f"Frame {i} -> {i + 1}: "
        if n == 0:
            lines.append(head + "no visible change.")
            continue
        boxes = [r for r in regions(grid, 1) if r.letter == "x"]
        lines.append(head + f"{pct(n / (cols * rows))} of the frame changed, in {len(boxes)} area(s).")
        for r in boxes[:8]:
            lines.append(f"- changed area {r.cells} cells, {zone((r.cx + .5) / cols, (r.cy + .5) / rows)}, "
                         f"x {pct(r.x0 / cols)}-{pct((r.x1 + 1) / cols)}, y {pct(r.y0 / rows)}-{pct((r.y1 + 1) / rows)}")
        for m in _moves(cell_grid(a, cols), cell_grid(b, cols), cols, rows)[:8]:
            lines.append(f"- {m}")
        if show_grid:
            lines += ["".join(row) for row in grid]
    return "\n".join(lines)
