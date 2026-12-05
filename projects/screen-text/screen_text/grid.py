"""Coarse colour grid and colour regions from an image. Pillow only.

A text model reads a 2-D character grid poorly, so the grid is the secondary output. The primary
output is a list of colour regions (connected cells of one named colour) with their position in
words and percentages: that is what a model can actually reason about.
"""

from __future__ import annotations

from dataclasses import dataclass

from PIL import Image

# Named palette: (letter, name, rgb). Letters are what the grid shows; the legend maps them back.
PALETTE = [
    ("k", "black", (0, 0, 0)),
    ("d", "dark grey", (64, 64, 64)),
    ("s", "grey", (128, 128, 128)),
    ("l", "light grey", (200, 200, 200)),
    ("w", "white", (255, 255, 255)),
    ("r", "red", (220, 40, 40)),
    ("m", "dark red", (120, 20, 20)),
    ("o", "orange", (245, 140, 30)),
    ("y", "yellow", (240, 220, 40)),
    ("n", "brown", (120, 80, 40)),
    ("g", "green", (40, 170, 60)),
    ("e", "dark green", (20, 80, 30)),
    ("c", "cyan", (40, 200, 220)),
    ("b", "blue", (40, 90, 220)),
    ("v", "navy", (20, 30, 90)),
    ("p", "purple", (140, 60, 200)),
    ("i", "pink", (240, 120, 180)),
]
NAME = {letter: name for letter, name, _ in PALETTE}


def nearest(rgb):
    r, g, b = rgb
    best, best_d = "k", 1e18
    for letter, _, (pr, pg, pb) in PALETTE:
        # Weighted distance, roughly perceptual (redmean approximation).
        rm = (r + pr) / 2
        d = (2 + rm / 256) * (r - pr) ** 2 + 4 * (g - pg) ** 2 + (2 + (255 - rm) / 256) * (b - pb) ** 2
        if d < best_d:
            best, best_d = letter, d
    return best


def zone(fx, fy):
    """Words for a position given as fractions of width and height."""
    v = "top" if fy < 1 / 3 else ("bottom" if fy > 2 / 3 else "middle")
    h = "left" if fx < 1 / 3 else ("right" if fx > 2 / 3 else "centre")
    if v == "middle" and h == "centre":
        return "centre"
    return f"{v}-{h}"


def pct(f):
    return f"{round(f * 100)}%"


@dataclass
class Region:
    letter: str
    cells: int
    x0: int
    y0: int
    x1: int
    y1: int
    cx: float  # centroid, in cells
    cy: float

    @property
    def name(self):
        return NAME[self.letter]


MAX_SIDE = 1600  # quantise at (nearly) full resolution: a 1-2 px plotted line must survive


def _quantised(img: Image.Image):
    """The image with every pixel mapped to a palette index (Pillow's C quantiser)."""
    pal = Image.new("P", (1, 1))
    flat = [v for _, _, rgb in PALETTE for v in rgb]
    pal.putpalette(flat + [0] * (768 - len(flat)))
    w, h = img.size
    if max(w, h) > MAX_SIDE:
        s = MAX_SIDE / max(w, h)
        img = img.resize((round(w * s), round(h * s)), Image.Resampling.BOX)
    return img.quantize(palette=pal, dither=Image.Dither.NONE)


def cell_grid(img: Image.Image, cols: int = 48, salient: float = 0.03):
    """A cols-wide grid of palette letters. Rows keep the aspect for ~2:1 characters.

    Each cell takes its most common colour, except that a colour other than the frame's
    background that covers at least `salient` of the cell wins: a plotted line or a small
    sprite would vanish under a plain average or majority vote.
    """
    img = img.convert("RGB")
    w, h = img.size
    rows = max(4, round(cols * h / w / 2))
    q = _quantised(img)
    qw, qh = q.size
    letters = [p[0] for p in PALETTE]
    n_pal = len(PALETTE)
    total = [0] * n_pal
    cells = []
    for cy in range(rows):
        row = []
        y0, y1 = cy * qh // rows, (cy + 1) * qh // rows
        for cx in range(cols):
            x0, x1 = cx * qw // cols, (cx + 1) * qw // cols
            hist = q.crop((x0, y0, x1, y1)).histogram()[:n_pal]
            counts = {i: n for i, n in enumerate(hist) if n}
            row.append((counts, (x1 - x0) * (y1 - y0)))
            for i, n in counts.items():
                total[i] += n
        cells.append(row)
    bg = max(range(n_pal), key=total.__getitem__)
    grid = []
    for row in cells:
        out = []
        for counts, area in row:
            need = salient * area
            top = max(counts, key=counts.get)
            if top == bg:
                others = [(n, i) for i, n in counts.items() if i != bg and n >= need]
                if others:
                    top = max(others)[1]
            out.append(letters[top])
        grid.append(out)
    return grid


def regions(grid, min_cells: int = 2):
    """Connected components (4-neighbour) of equal letters, largest first."""
    rows, cols = len(grid), len(grid[0])
    seen = [[False] * cols for _ in range(rows)]
    out = []
    for y in range(rows):
        for x in range(cols):
            if seen[y][x]:
                continue
            letter = grid[y][x]
            stack, cells = [(x, y)], []
            seen[y][x] = True
            while stack:
                cx, cy = stack.pop()
                cells.append((cx, cy))
                for nx, ny in ((cx + 1, cy), (cx - 1, cy), (cx, cy + 1), (cx, cy - 1)):
                    if 0 <= nx < cols and 0 <= ny < rows and not seen[ny][nx] and grid[ny][nx] == letter:
                        seen[ny][nx] = True
                        stack.append((nx, ny))
            if len(cells) >= min_cells:
                xs = [c[0] for c in cells]
                ys = [c[1] for c in cells]
                out.append(Region(letter, len(cells), min(xs), min(ys), max(xs), max(ys),
                                  sum(xs) / len(xs), sum(ys) / len(ys)))
    out.sort(key=lambda r: -r.cells)
    return out


def describe_region(r: Region, cols: int, rows: int) -> str:
    fx, fy = (r.cx + 0.5) / cols, (r.cy + 0.5) / rows
    return (f"{r.name} {r.cells} cells, {zone(fx, fy)}, "
            f"x {pct(r.x0 / cols)}-{pct((r.x1 + 1) / cols)}, y {pct(r.y0 / rows)}-{pct((r.y1 + 1) / rows)}")


def grid_text(img: Image.Image, cols: int = 48, max_regions: int = 12, show_grid: bool = True) -> str:
    grid = cell_grid(img, cols)
    rows = len(grid)
    regs = regions(grid)
    total = cols * rows
    lines = []
    if regs:
        bg = regs[0]
        lines.append(f"Background: {bg.name} ({pct(bg.cells / total)} of the frame).")
        rest = [r for r in regs[1:] if r.cells >= 2][:max_regions]
        if rest:
            lines.append("Colour regions (largest first; x is across, y is down):")
            lines += [f"- {describe_region(r, cols, rows)}" for r in rest]
    if show_grid:
        used = sorted({ch for row in grid for ch in row})
        lines.append(f"Grid {cols}x{rows}, one letter per cell. Legend: "
                     + ", ".join(f"{ch}={NAME[ch]}" for ch in used))
        lines += ["".join(row) for row in grid]
    return "\n".join(lines)
