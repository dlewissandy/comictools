"""THE LAYOUT SWATCH BOOK: every exact tiling of the printed page.

The book's page is a 6-wide x 10-tall unit grid, and its panels come in
seven shapes the stitcher speaks: square 1x (2x2), landscape 1x (3x2),
portrait 1x (2x3), square 2x (4x4), landscape 2x (6x4), portrait 2x
(4x6), and the square 3x (6x6) near-splash.  There are 1143 exact
tilings of the page with those pieces — 363 once mirrored and rotated
twins are identified.  (The author's catalog unique_6x10_tilings.pdf
predates the 6x6 and holds the original 1125/354.)

This module enumerates them once (deterministically), canonicalizes
modulo horizontal flip, vertical flip and 180° rotation, and serves them
sorted by piece count — the swatch book the layout picker leafs through.
"""
from __future__ import annotations

from functools import lru_cache

W, H = 6, 10

# ---- THE PAGE ITSELF, in inches — the one truth screen and print share ----
# A standard US comic trims at 6.625 x 10.25.  The panels live inside a
# 6 x 10 live area, so the paper breathes 5/16in at the sides and 1/8in
# at head and foot.  Between two panels runs a GUTTER of 3/16in — the
# white channel the eye reads across; at the trim edge there is none,
# because the margin is already the gutter there.  (At 150dpi that is
# 994 x 1538 px, 47 / 19 px margins, a 28px gutter — the numbers the
# binder prints with.)
TRIM_W, TRIM_H = 6.625, 10.25
MARGIN_X, MARGIN_Y = (TRIM_W - W) / 2, (TRIM_H - H) / 2
GUTTER = 0.1875


def cell_box(x: float, y: float, w: float, h: float, grid_h: float = 10.0):
    """One cell of the unit grid as its PRINTED box, in inches from the
    trim's top-left corner: (left, top, width, height).  The gutter is
    taken out of every INTERIOR edge and never off the trim edge — the
    same rule the binder composes with, so the sheet on screen is the
    sheet you read."""
    uy = H / grid_h
    left = MARGIN_X + x + (GUTTER / 2 if x > 0.05 else 0)
    right = MARGIN_X + (x + w) - (GUTTER / 2 if x + w < W - 0.05 else 0)
    top = MARGIN_Y + y * uy + (GUTTER / 2 if y > 0.05 else 0)
    bottom = MARGIN_Y + (y + h) * uy - (GUTTER / 2 if y + h < grid_h - 0.05 else 0)
    return left, top, right - left, bottom - top
# (w, h) in grid units -> the panel vocabulary that produces that piece
# (squares come in 1x/2x/3x — the 6x6 near-splash; wide/tall stop at 2x,
# a landscape 3x would be 9 units wide and off the paper)
PIECES = [(2, 2), (3, 2), (2, 3), (4, 4), (6, 4), (4, 6), (6, 6)]
PIECE_PANEL = {
    (2, 2): ("square", "1x"),
    (3, 2): ("landscape", "1x"),
    (2, 3): ("portrait", "1x"),
    (4, 4): ("square", "2x"),
    (6, 4): ("landscape", "2x"),
    (4, 6): ("portrait", "2x"),
    (6, 6): ("square", "3x"),
}


def _enumerate_raw() -> list[tuple[tuple[int, int, int, int], ...]]:
    """Every exact cover of the grid: tilings as tuples of (x, y, w, h)
    pieces, discovered top-left-first (reading order by construction)."""
    results = []
    grid = [[False] * W for _ in range(H)]

    def first_empty():
        for y in range(H):
            for x in range(W):
                if not grid[y][x]:
                    return x, y
        return None

    placed: list[tuple[int, int, int, int]] = []

    def fits(x, y, w, h):
        if x + w > W or y + h > H:
            return False
        return all(not grid[yy][xx] for yy in range(y, y + h) for xx in range(x, x + w))

    def mark(x, y, w, h, v):
        for yy in range(y, y + h):
            for xx in range(x, x + w):
                grid[yy][xx] = v

    def solve():
        spot = first_empty()
        if spot is None:
            results.append(tuple(placed))
            return
        x, y = spot
        for w, h in PIECES:
            if fits(x, y, w, h):
                mark(x, y, w, h, True)
                placed.append((x, y, w, h))
                solve()
                placed.pop()
                mark(x, y, w, h, False)

    solve()
    return results


def _canon(tiling) -> tuple:
    """The canonical representative under {identity, h-flip, v-flip, 180}."""
    def hflip(t):
        return tuple(sorted((W - x - w, y, w, h) for x, y, w, h in t))

    def vflip(t):
        return tuple(sorted((x, H - y - h, w, h) for x, y, w, h in t))

    def rot180(t):
        return tuple(sorted((W - x - w, H - y - h, w, h) for x, y, w, h in t))

    base = tuple(sorted(tiling))
    return min(base, hflip(base), vflip(base), rot180(base))


@lru_cache(maxsize=1)
def swatch_book() -> list[dict]:
    """The 363 unique tilings, each as {"pieces": [(x, y, w, h)...] in
    reading order, "count": n} — sorted by piece count then discovery."""
    seen = {}
    for t in _enumerate_raw():
        key = _canon(t)
        if key not in seen:
            seen[key] = t          # keep the reading-order original
    book = [{"pieces": sorted(t, key=lambda p: (p[1], p[0])), "count": len(t)}
            for t in seen.values()]
    book.sort(key=lambda e: (e["count"], e["pieces"]))
    return book


@lru_cache(maxsize=1)
def all_tilings() -> list[dict]:
    """EVERY exact tiling of the page — the full ~1143, including the mirror and
    rotation TWINS the swatch book folds away.  The canonical 363 are what a
    human picker leafs through; the flow uses ALL of them, because a mirror of a
    layout is a distinct, valid page that adds visual variety at zero cost (the
    same shapes, re-arranged).  Each is {"pieces": [...reading order], "count"}."""
    book = [{"pieces": sorted(t, key=lambda p: (p[1], p[0])), "count": len(t)}
            for t in _enumerate_raw()]
    book.sort(key=lambda e: (e["count"], e["pieces"]))
    return book


def swatches_for(count: int, spread: int = 0) -> list[dict]:
    """Tilings with exactly `count` pieces (± spread when nearby layouts
    should show too).  From the CANONICAL book — one twin per class."""
    return [e for e in swatch_book() if abs(e["count"] - count) <= spread]


def variants_for(count: int) -> list[dict]:
    """EVERY DISTINCT tiling with exactly `count` pieces — mirrors and 180°
    twins included, each a real choice (a splash on the left reads
    differently from its mirror on the right).  Ordered so a symmetry
    class's twins sit side by side in the book."""
    out = [e for e in all_tilings() if e["count"] == count]
    out.sort(key=lambda e: (_canon(tuple(tuple(p) for p in e["pieces"])),
                            e["pieces"]))
    return out
