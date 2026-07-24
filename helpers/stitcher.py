"""
THE PAGE STITCHER: lay the whole issue onto pages, scene after scene in
reading order, with the same banding the studio's mosaic uses — rethought
for a printed comic page divided into a 6-wide x 10-tall unit grid.

A band is a horizontal slice of the page:
  * two panels side by side, the row's height chosen from their aspects —
    boxes keep the panel's TRUE aspect, so art never clips
  * a portrait panel leading a TALL BAND, two landscape panels stacked in
    the region beside it — the signature comics shape
  * a pair of portraits, three squares across, or a full-width splash

Panel SIZE is a per-aspect multiplier the author sets on the tile:
landscape and portrait come in 1x and 2x, squares in 1x, 2x and 3x —
a 2x panel commands its own band instead of pairing.

Bands stack until the page's 10 units are spent; leftover height breathes
as extra gutters and top/bottom margin (never by stretching panels — that
clipped art).  The stitcher owns geometry: editing a stitched page means
reordering its panels and re-stitching.
"""
import json
import os
from uuid import uuid4

from loguru import logger

from schema import Page, PanelCell, PanelRef

PAGE_UNITS_W, PAGE_UNITS_H = 6.0, 10.0
AR = {"landscape": 1.5, "portrait": 2 / 3, "square": 1.0}

# THE ADVISORY NOTE: when the exact-fill auto-flow can't tile a run and falls
# back to the band flow, the reason is stashed here (keyed by issue) so the
# reading view can show a non-blocking banner.  Transient by design — it is
# recomputed on every stitch, and a clean flow clears it.
_LAYOUT_NOTES: dict[tuple, str] = {}


def layout_note(series_id: str, issue_id: str) -> str | None:
    """The latest 'couldn't make an exact-fill layout' reason for this issue,
    or None when the whole book flowed exactly."""
    return _LAYOUT_NOTES.get((series_id, issue_id))


def laid_aspect(storage, panel):
    """The aspect the CURRENT page layout gave this panel — what the book prints
    — read from its page cell, so the light table and the render match the page
    even when the flow FLEXED an unlocked panel off its beat-shape.  Falls back
    to the panel's own aspect when it isn't placed (a cover, insert, or an
    unstitched panel)."""
    from schema import Page, FrameLayout
    sid = getattr(panel, "series_id", None)
    iid = getattr(panel, "issue_id", None)
    pid = getattr(panel, "panel_id", None)
    scid = getattr(panel, "scene_id", None)
    default = getattr(panel, "aspect", FrameLayout.SQUARE)
    if not (sid and iid and pid):
        return default
    for pg in storage.read_all_objects(Page, {"series_id": sid, "issue_id": iid}):
        for c in (pg.cells or []):
            if c.panel_id == pid and c.scene_id == scid:
                if c.w > c.h + 1e-6:
                    return FrameLayout.LANDSCAPE
                if c.h > c.w + 1e-6:
                    return FrameLayout.PORTRAIT
                return FrameLayout.SQUARE
    return default


def resolve_layout_feel(issue, scene) -> dict | None:
    """The FEEL a scene's panels flow to: the scene's own override, else the
    book's feel (as a plain {density, verticality, irregularity, variety} dict);
    None when neither is set (the plain flow)."""
    feel = getattr(scene, "layout_feel", None)
    if feel is None:
        feel = getattr(issue, "layout_feel", None)
    return feel.model_dump() if feel is not None else None
GAP_MAX = 0.5   # slack becomes gutters between bands, up to this much each


def _is_portrait(a: float) -> bool:
    return a < 0.9


def _is_square(a: float) -> bool:
    return abs(a - 1.0) < 0.1


def size_mult(size, a: float) -> int:
    """The author's size as a multiplier, clamped to what the aspect offers:
    squares come in 1x/2x/3x, portrait and landscape in 1x/2x.  Legacy names
    (regular/large/splash/small) still read."""
    m = {"1x": 1, "2x": 2, "3x": 3,
         "small": 1, "regular": 1, "large": 2,
         "splash": 3 if _is_square(a) else 2}.get(size or "1x", 1)
    return min(m, 3 if _is_square(a) else 2)


def pack_bands(items: list[tuple]) -> list[dict]:
    """Pack (key, aspect_ratio[, size]) items into bands, reading order
    preserved.  Every box keeps its panel's true aspect — leftover width
    inside a band becomes symmetric side breathing, never a stretch.
    Each band: {"h": units, "cells": [(key, x, y_in_band, w, h)]}."""
    items = [(it[0], it[1], size_mult(it[2] if len(it) > 2 else None, it[1]))
             for it in items]

    def pairable(it):
        return it is not None and it[2] == 1

    def centered(cells_w, h, parts):
        """Lay parts (widths at height h) across the band, centered."""
        x = (PAGE_UNITS_W - cells_w) / 2
        out = []
        for key, w in parts:
            out.append((key, round(x, 3), 0.0, w, h))
            x += w
        return {"h": h, "cells": out}

    bands, i, n = [], 0, len(items)
    while i < n:
        key, a, m = items[i]
        nxt = items[i + 1] if i + 1 < n else None
        nx2 = items[i + 2] if i + 2 < n else None

        if m >= 2:
            if _is_square(a) and m >= 3:
                # the big square moment, inset on its own band
                bands.append({"h": 5.0, "cells": [(key, 0.5, 0.0, 5.0, 5.0)]})
                i += 1
            elif _is_portrait(a):
                if pairable(nxt) and pairable(nx2):
                    # a 2x portrait commands the band, two beats stacked
                    # beside it — each at its TRUE aspect (width 2), the
                    # column's slack breathing between them
                    h1, h2 = 2.0 / nxt[1], 2.0 / nx2[1]
                    lead = max(0.0, (6.0 - h1 - h2) / 3)
                    bands.append({"h": 6.0, "cells": [(key, 0.0, 0.0, 4.0, 6.0),
                                                      (nxt[0], 4.0, round(lead, 3), 2.0, round(h1, 3)),
                                                      (nx2[0], 4.0, round(2 * lead + h1, 3), 2.0, round(h2, 3))]})
                    i += 3
                else:
                    bands.append({"h": 6.0, "cells": [(key, 1.0, 0.0, 4.0, 6.0)]})
                    i += 1
            elif _is_square(a):
                if nxt is not None and _is_square(nxt[1]) and nxt[2] == 2:
                    bands.append({"h": 3.0, "cells": [(key, 0.0, 0.0, 3.0, 3.0),
                                                      (nxt[0], 3.0, 0.0, 3.0, 3.0)]})
                    i += 2
                else:
                    bands.append(centered(3.0, 3.0, [(key, 3.0)]))
                    i += 1
            else:
                # a 2x landscape takes the page width — a splash band
                bands.append({"h": 4.0, "cells": [(key, 0.0, 0.0, 6.0, 4.0)]})
                i += 1
            continue

        if _is_portrait(a):
            if pairable(nxt) and _is_portrait(nxt[1]):
                # portraits pair up, half the page tall
                bands.append({"h": 4.5, "cells": [(key, 0.0, 0.0, 3.0, 4.5),
                                                  (nxt[0], 3.0, 0.0, 3.0, 4.5)]})
                i += 2
            elif pairable(nxt) and pairable(nx2) and not _is_portrait(nxt[1]) and not _is_portrait(nx2[1]):
                # THE TALL BAND: a portrait beside two stacked landscapes
                bands.append({"h": 4.0, "cells": [(key, 0.0, 0.0, 8 / 3, 4.0),
                                                  (nxt[0], 8 / 3, 0.0, 10 / 3, 2.0),
                                                  (nx2[0], 8 / 3, 2.0, 10 / 3, 2.0)]})
                i += 3
            elif pairable(nxt):
                # portrait shares a 3-high row with one wide neighbor,
                # both at true aspect, breathing centered
                w2 = 3.0 * nxt[1]
                band = centered(2.0 + min(w2, 4.0), 3.0,
                                [(key, 2.0), (nxt[0], min(w2, 4.0))])
                bands.append(band)
                i += 2
            else:
                # a lone portrait closes the book inset, breathing around it
                bands.append(centered(3.0, 4.5, [(key, 3.0)]))
                i += 1
        else:
            if pairable(nxt) and not _is_portrait(nxt[1]):
                if (pairable(nx2) and _is_square(a) and _is_square(nxt[1])
                        and _is_square(nx2[1])):
                    # three squares across, a steady beat-beat-beat tier
                    bands.append({"h": 2.0, "cells": [(key, 0.0, 0.0, 2.0, 2.0),
                                                      (nxt[0], 2.0, 0.0, 2.0, 2.0),
                                                      (nx2[0], 4.0, 0.0, 2.0, 2.0)]})
                    i += 3
                else:
                    # two across at true aspect: height chosen so the pair
                    # spans the width when it can, else centered breathing
                    s = a + nxt[1]
                    h = max(2.0, min(3.0, PAGE_UNITS_W / s))
                    w1, w2 = h * a, h * nxt[1]
                    bands.append(centered(w1 + w2, h, [(key, w1), (nxt[0], w2)]))
                    i += 2
            else:
                # a wide panel with no partner takes the page width — a splash
                if _is_square(a):
                    bands.append(centered(4.0, 4.0, [(key, 4.0)]))
                else:
                    bands.append({"h": 4.0, "cells": [(key, 0.0, 0.0, 6.0, 4.0)]})
                i += 1
    return bands


def paginate(bands: list[dict]) -> list[list[dict]]:
    """Stack bands onto pages, breaking when the 10 units are spent."""
    pages, cur, used = [], [], 0.0
    for b in bands:
        if cur and used + b["h"] > PAGE_UNITS_H + 1e-6:
            pages.append(cur)
            cur, used = [], 0.0
        cur.append(b)
        used += b["h"]
    if cur:
        pages.append(cur)
    return pages


def justify(page_bands: list[dict], is_last: bool) -> list[tuple]:
    """Absolute cells for one page.  Slack breathes as extra gutters between
    bands (capped) and symmetric top/bottom margin — panels NEVER stretch,
    so art keeps its true aspect and nothing clips.  The last page keeps its
    natural height — a short final page is honest."""
    used = sum(b["h"] for b in page_bands)
    slack = 0.0 if is_last else max(0.0, PAGE_UNITS_H - used)
    n = len(page_bands)
    gap = min(slack / (n - 1), GAP_MAX) if n > 1 else 0.0
    lead = (slack - gap * (n - 1)) / 2
    cells, y = [], lead
    for b in page_bands:
        for key, x, yy, w, h in b["cells"]:
            cells.append((key, x, y + yy, w, h))
        y += b["h"] + gap
    return cells


def alive_pins(storage, series_id: str, issue_id: str) -> list[Page]:
    """Stored PINNED pages whose every panel still exists — their cells are
    law.  A pin whose panel was struck has lost its exact fill and
    dissolves (the caller persists the unpin)."""
    from schema import Panel
    pins = []
    for pm in storage.read_all_objects(Page, {"series_id": series_id, "issue_id": issue_id},
                                       order_by="page_number"):
        if not getattr(pm, 'pinned', False) or not pm.cells:
            continue
        if all(storage.read_object(Panel, {"series_id": series_id, "issue_id": issue_id,
                                           "scene_id": c.scene_id, "panel_id": c.panel_id})
               is not None for c in pm.cells):
            pins.append(pm)
    return pins


def flow_with_pins(seg: list[tuple], pins: list[Page],
                   emitted: set | None = None) -> list[tuple]:
    """Split one reading-order run around the pinned pages living in it:
    [('flow', subrun) | ('pinned', Page)] in order.  A pinned page emits at
    its first panel's place in the flow; its other panels lift out.  Pass
    ONE `emitted` set across segments so a pin straddling a manuscript
    break still emits exactly once."""
    page_of = {(c.scene_id, c.panel_id): pm for pm in pins for c in pm.cells}
    out, run = [], []
    emitted = set() if emitted is None else emitted
    for item in seg:
        pm = page_of.get(item[0])
        if pm is None:
            run.append(item)
            continue
        if pm.page_id not in emitted:
            emitted.add(pm.page_id)
            if run:
                out.append(('flow', run))
                run = []
            out.append(('pinned', pm))
    if run:
        out.append(('flow', run))
    return out


def budget_seam(prev_scene, scene, stories: dict) -> bool:
    """True when the flow must BREAK between these two scenes — a page
    budget needs its own pages, so a budgeted scene (or a budgeted story's
    edge) always opens on a fresh page and closes at a page turn."""
    if prev_scene is None or scene is None:
        return False

    def sb(sc):
        return getattr(sc, 'page_budget', None)
    if sb(prev_scene) or sb(scene):
        return True
    if prev_scene.story_id != scene.story_id:
        def stb(sid):
            st = stories.get(sid) if sid else None
            return getattr(st, 'page_budget', None) if st else None
        if stb(prev_scene.story_id) or stb(scene.story_id):
            return True
    return False


def assign_run_budgets(storage, series_id: str, issue_id: str,
                       run_scenes: list[list]) -> tuple[list, str | None]:
    """The page budget each run must land in: `run_scenes` holds, per run,
    the SceneModels contributing panels (reading order).  A budgeted scene
    owns its run (the seams built it so); a budgeted story's remaining
    pages go to its one unbudgeted run — when its panels split into
    several runs the budget stands down with an honest note."""
    from schema import Story
    stories = {st.story_id: st for st in storage.read_all_objects(
        Story, {"series_id": series_id, "issue_id": issue_id})}
    out: list = [None] * len(run_scenes)
    note = None
    for i, scs in enumerate(run_scenes):
        if scs and len({sc.scene_id for sc in scs}) == 1 \
                and getattr(scs[0], 'page_budget', None):
            out[i] = int(scs[0].page_budget)
    for sid, st in stories.items():
        budget = getattr(st, 'page_budget', None)
        if not budget:
            continue
        member = [i for i, scs in enumerate(run_scenes)
                  if scs and all(sc.story_id == sid for sc in scs)]
        spent = sum(out[i] for i in member if out[i] is not None)
        free = [i for i in member if out[i] is None]
        if not member:
            continue
        if not free:
            if spent != int(budget):
                note = (f"story '{st.name}' is budgeted at {budget} pages but its "
                        f"scenes' own budgets total {spent} — the budgets disagree.")
            continue
        if len(free) > 1:
            note = (f"story '{st.name}' has a page budget, but its panels split "
                    f"into {len(free)} separate runs (a bare scene or an insert "
                    f"breaks them) — the budget waits until the story flows whole.")
            continue
        remaining = int(budget) - spent
        if remaining <= 0:
            note = (f"story '{st.name}' is budgeted at {budget} pages but its "
                    f"budgeted scenes already take {spent} — nothing is left for "
                    f"the rest.")
            continue
        out[free[0]] = remaining
    return out, note


def parts_with_budget(seg: list, pins: list, emitted: set,
                      pages: int | None) -> tuple[list, int | None, str | None]:
    """flow_with_pins plus budget bookkeeping: pinned pages inside a
    budgeted run count against its budget; a pin that SPLITS the run
    stands the budget down (with the reason)."""
    parts = flow_with_pins(seg, pins, emitted)
    if pages is None:
        return parts, None, None
    flows = sum(1 for k, _ in parts if k == 'flow')
    pinned = sum(1 for k, _ in parts if k == 'pinned')
    if flows == 0:
        return parts, None, None
    if flows > 1:
        return parts, None, ("a pinned page splits a budgeted run — release "
                             "the pin to let the page budget hold.")
    remaining = int(pages) - pinned
    if remaining <= 0:
        return parts, None, (f"pinned pages already fill the {pages}-page "
                             f"budget — release a pin or raise the budget.")
    return parts, remaining, None


def flow_run(part: list, pages: int | None = None) -> tuple[list[tuple[list, float]], str | None]:
    """Flow ONE un-pinned run of panels into pages — the ONE way both the print
    binder and the reading view lay them out, so screen and book never drift.

    `part` items are (key, aspect-ratio float, size, aspect NAME, locked).
    With `pages` set, the run must land in EXACTLY that many pages (the
    author's page budget).  Returns (pages, note): pages is [(cells, grid_h)]
    with cells [(key, x, y, w, h)] in 6x10 page units; note is the fallback
    reason (band flow) or None (exact-fill).

    EXACT-FILL first — the beat-shapes drive it, locked panels keep their shape,
    the rest flex to gapless pages, and the solver picks the breaks.  When a run
    can't tile (too few panels, a lock dead-end, an unfillable budget) it falls
    back to the band flow so the book still binds; the note says why."""
    from helpers.pagination import LayoutImpossible, paginate as exact_paginate
    try:
        flow = exact_paginate([{"aspect": it[3], "size": it[2], "locked": it[4],
                                "feel": (it[5] if len(it) > 5 else None)}
                               for it in part], pages=pages)
    except LayoutImpossible as ex:
        out = []
        band_pages = paginate(pack_bands(part))
        for pi, pb in enumerate(band_pages):
            cells = justify(pb, is_last=(pi == len(band_pages) - 1))
            grid_h = max(10.0, max((y + h for _k, _x, y, _w, h in cells), default=10.0))
            out.append((cells, grid_h))
        return out, str(ex)
    out = []
    for ep in flow:
        keys = [part[i][0] for i in ep["indices"]]
        cells = [(k, float(x), float(y), float(w), float(h))
                 for k, (x, y, w, h) in zip(keys, ep["pieces"])]
        out.append((cells, PAGE_UNITS_H))   # exact-fill fills the full 6x10 page
    return out, None


def _rows_from_cells(cells: list) -> list:
    """Group a page's cells into tier rows (same y), each in reading order."""
    rows_map: dict = {}
    for k, x, y, _w, _h in cells:
        rows_map.setdefault(round(float(y), 3), []).append((k, x))
    return [[PanelRef(scene_id=k[0], panel_id=k[1])
             for k, _x in sorted(v, key=lambda t: t[1])]
            for _y, v in sorted(rows_map.items())]


def stitch_pages(storage, series_id: str, issue_id: str) -> list[Page]:
    """Pack EVERY scene's panels, in reading order, onto pages.  The flow
    breaks exactly where the open book breaks it — at a bare scene holding
    its place as a manuscript page, and at a full-page insert's anchor — so
    what prints IS what the issue view shows.  Returns the new Page objects
    (not yet saved)."""
    from helpers.binder import _reading_order
    from schema import Insert, Issue, Story
    anchors = {i.after_scene_number
               for i in storage.read_all_objects(Insert, {"series_id": series_id,
                                                          "issue_id": issue_id})}
    issue = storage.read_object(Issue, {"series_id": series_id, "issue_id": issue_id})
    stories = {st.story_id: st for st in storage.read_all_objects(
        Story, {"series_id": series_id, "issue_id": issue_id})}
    by_scene = bool(getattr(issue, 'layout_by_scene', False))
    segments, seg_scenes, run, run_scenes = [], [], [], []
    prev_contrib = None                    # the last scene that added panels
    for scene, panels in _reading_order(storage, series_id, issue_id):
        # A BUDGET NEEDS ITS OWN PAGES: seam before a budgeted scene (or at
        # a budgeted story's edge) even in continuous flow
        if panels and run and budget_seam(prev_contrib, scene, stories):
            segments.append(run)
            seg_scenes.append(run_scenes)
            run, run_scenes = [], []
        if panels:
            # (key, aspect-ratio float [band flow], size, aspect NAME, locked,
            # feel [exact-fill flow]) — pack_bands reads [:3], the solver [3:]
            feel = resolve_layout_feel(issue, scene)
            run += [((p.scene_id, p.panel_id), AR.get(p.aspect.value, 1.5),
                     getattr(p, 'size', None) or '1x',
                     p.aspect.value, bool(getattr(p, 'shape_locked', False)), feel)
                    for p in panels]
            run_scenes.append(scene)
            prev_contrib = scene
        # LAYOUT BY SCENE: every scene is a page boundary.  Otherwise the run
        # only breaks at a bare scene or an insert anchor (continuous flow).
        if run and (by_scene or (not panels) or scene.scene_number in anchors):
            segments.append(run)
            seg_scenes.append(run_scenes)
            run, run_scenes = [], []
    if run:
        segments.append(run)
        seg_scenes.append(run_scenes)
    if not segments:
        return []

    _LAYOUT_NOTES.pop((series_id, issue_id), None)   # a fresh stitch, a fresh note

    budgets, budget_note = assign_run_budgets(storage, series_id, issue_id, seg_scenes)
    if budget_note:
        _LAYOUT_NOTES[(series_id, issue_id)] = budget_note

    pins = alive_pins(storage, series_id, issue_id)
    pages, n, emitted = [], 0, set()
    for seg, seg_budget in zip(segments, budgets):
        parts, seg_budget, pin_note = parts_with_budget(seg, pins, emitted, seg_budget)
        if pin_note:
            _LAYOUT_NOTES[(series_id, issue_id)] = pin_note
        for kind, part in parts:
            if kind == 'pinned':
                # THE PINNED PAGE: its cells pass through verbatim — only
                # the folio is the stitcher's to assign
                n += 1
                pages.append(Page(
                    page_id=f"page-{n}", issue_id=issue_id, series_id=series_id,
                    page_number=n, rows=part.rows, cells=part.cells, pinned=True))
                continue

            # THE ONE FLOW: exact-fill when it tiles, band flow as fallback —
            # the SAME helper the reading view calls, so screen and book agree
            run_pages, note = flow_run(part, pages=seg_budget)
            if note:
                _LAYOUT_NOTES[(series_id, issue_id)] = note
            for cells, _grid_h in run_pages:
                n += 1
                pages.append(Page(
                    page_id=f"page-{n}", issue_id=issue_id, series_id=series_id,
                    page_number=n, rows=_rows_from_cells(cells),
                    cells=[PanelCell(scene_id=k[0], panel_id=k[1], x=round(x, 3), y=round(y, 3),
                                     w=round(w, 3), h=round(h, 3))
                           for k, x, y, w, h in cells]))
    return pages


def apply_stitch(storage, series_id: str, issue_id: str) -> tuple[list[Page], list[Page]]:
    """Stitch and SAVE: snapshot the outgoing layout to a wastebasket JSON,
    replace it with the stitched pages.  Returns (new_pages, old_pages)."""
    new_pages = stitch_pages(storage, series_id, issue_id)
    old_pages = storage.read_all_objects(Page, {"series_id": series_id, "issue_id": issue_id},
                                         order_by="page_number")
    if not new_pages:
        return [], old_pages
    if old_pages:
        try:
            snap_dir = os.path.join(str(storage.base_path), "series", series_id, "issues", issue_id)
            os.makedirs(snap_dir, exist_ok=True)
            snap = os.path.join(snap_dir, f".trash--layout--{uuid4().hex[:6]}.json")
            with open(snap, "w") as fh:
                json.dump([p.model_dump() for p in old_pages], fh, indent=1)
            logger.info(f"page-layout snapshot: {snap}")
        except OSError as ex:
            logger.warning(f"layout snapshot skipped: {ex}")
    for old in old_pages:
        storage.delete_object(cls=Page, primary_key=old.primary_key, soft=False)
    for page in new_pages:
        storage.create_object(data=page, overwrite=True)
    return new_pages, old_pages


def remember_stitch(storage, series_id: str, issue_id: str) -> None:
    """THE LAYOUT IS REMEMBERED: persist the current stitched pagination
    when it differs from what's stored — quietly, no receipts.  Never
    touches a hand-designed layout (rows without cells)."""
    stored = storage.read_all_objects(Page, {"series_id": series_id, "issue_id": issue_id},
                                      order_by="page_number")
    if stored and not all(p.cells for p in stored):
        return
    fresh = stitch_pages(storage, series_id, issue_id)

    def sig(pages):
        return [(p.page_number, getattr(p, 'pinned', False),
                 [(c.panel_id, c.x, c.y, c.w, c.h) for c in p.cells])
                for p in pages]
    if sig(fresh) == sig(stored):
        return
    # write IN PLACE (overwrite same page ids) — layout pages are derived
    # data, and routing them through the wastebasket on every quiet sync
    # would bury the author's real deletes under page churn
    for page in fresh:
        storage.create_object(data=page, overwrite=True)
    fresh_ids = {p.page_id for p in fresh}
    for old in stored:
        if old.page_id not in fresh_ids:
            storage.delete_object(cls=Page, primary_key=old.primary_key, soft=False)
    # the reflow may have FLEXED shapes — the author's rule applies here
    # too: a proof drawn for another frame is unselected, quietly (the
    # ledger and the book tell it; renders that follow use the laid shape)
    LAST_UNPROOFED.clear()
    for page in fresh:
        unproof_mismatched(storage, page)
    logger.info(f"remembered the stitched layout for {issue_id} ({len(fresh)} pages)")


def pin_page_layout(storage, series_id: str, issue_id: str,
                    ordered_panels: list, pieces: list[tuple]) -> Page:
    """PIN A SWATCH: the picked exact-fill layout becomes a PINNED page —
    the panels take the pieces' aspect and size (so their art renders to
    shape) and the page's cells are the tiling itself, verbatim.  Returns
    the pinned page after the book has been re-remembered around it."""
    from helpers.tilings import PIECE_PANEL
    from schema import Panel, PanelRef, PanelCell, FrameLayout
    cells, rows, row, last_y = [], [], [], None
    for p, (x, y, w, h) in zip(ordered_panels, pieces):
        aspect, size = PIECE_PANEL[(w, h)]
        fresh = storage.read_object(Panel, p.primary_key)
        if fresh is not None:
            fresh.aspect = FrameLayout(aspect)
            fresh.size = size
            storage.update_object(fresh)
        cells.append(PanelCell(scene_id=p.scene_id, panel_id=p.panel_id,
                               x=float(x), y=float(y), w=float(w), h=float(h)))
        ref = PanelRef(scene_id=p.scene_id, panel_id=p.panel_id)
        if last_y is None or y == last_y:
            row.append(ref)
        else:
            rows.append(row)
            row = [ref]
        last_y = y
    if row:
        rows.append(row)
    # a panel wears ONE pin: any older pinned page claiming these panels
    # dissolves — two pages must never both hold the same panel
    keys = {(c.scene_id, c.panel_id) for c in cells}
    for old_pm in storage.read_all_objects(Page, {"series_id": series_id, "issue_id": issue_id}):
        if getattr(old_pm, 'pinned', False) and                 any((c.scene_id, c.panel_id) in keys for c in old_pm.cells):
            old_pm.pinned = False
            storage.create_object(data=old_pm, overwrite=True)
    page = Page(page_id=f"page-pin-{cells[0].panel_id[:8]}", issue_id=issue_id,
                series_id=series_id, page_number=0, rows=rows, cells=cells, pinned=True)
    storage.create_object(data=page, overwrite=True)
    remember_stitch(storage, series_id, issue_id)   # folios settle around the pin
    return page


def unpin_page(storage, pm: Page) -> None:
    """RELEASE THE PIN: the page rejoins the flow and the book re-stitches."""
    pm.pinned = False
    storage.create_object(data=pm, overwrite=True)
    remember_stitch(storage, pm.series_id, pm.issue_id)


# panels whose proof the last repack/stitch unselected (names, for receipts)
LAST_UNPROOFED: list[str] = []

def unproof_mismatched(storage, pm: Page) -> list[str]:
    """THE AUTHOR'S RULING: a reshaped panel loses its selected proof — the
    print must never quietly wear art drawn for another frame.  Scans one
    page's cells, unselects any featured take whose drawn shape no longer
    matches its laid cell, appends the names to LAST_UNPROOFED (receipts),
    and returns them.  The takes stay on the wall."""
    from schema import Panel
    out: list[str] = []
    for c in (pm.cells or []):
        panel = storage.read_object(Panel, {"series_id": pm.series_id, "issue_id": pm.issue_id,
                                            "scene_id": c.scene_id, "panel_id": c.panel_id})
        if panel is None or not panel.image or not os.path.exists(panel.image):
            continue
        laid = ('landscape' if c.w > c.h + 1e-6 else
                'portrait' if c.h > c.w + 1e-6 else 'square')
        try:
            from PIL import Image as _Img
            with _Img.open(panel.image) as im:
                w, h = im.size
        except Exception:
            continue
        r = w / h if h else 1.0
        drawn = 'landscape' if r > 1.15 else 'portrait' if r < 0.87 else 'square'
        if drawn != laid:
            panel.image = None
            storage.update_object(panel)
            nm = getattr(panel, 'name', None) or panel.panel_id
            out.append(nm)
            LAST_UNPROOFED.append(nm)
            logger.info(f"unproofed '{nm}': take drawn {drawn}, page lays {laid}")
    return out





def repack_page(storage, pm: Page) -> Page:
    """Re-stitch ONE page after an edit: its rows' flat sequence runs back
    through the band packer (no page break — a crowded page composes scaled).
    Rows become the new band grouping; cells the new geometry.

    A PINNED page dissolves its pin here: repacking re-derives the very
    geometry the pin froze, so the swatch no longer holds."""
    if getattr(pm, 'pinned', False):
        pm.pinned = False
    from schema import Panel
    items = []
    for row in pm.rows:
        for ref in row:
            panel = storage.read_object(Panel, {"series_id": pm.series_id, "issue_id": pm.issue_id,
                                                "scene_id": ref.scene_id, "panel_id": ref.panel_id})
            aspect = AR.get(panel.aspect.value, 1.5) if panel else 1.5
            items.append(((ref.scene_id, ref.panel_id), aspect,
                          (getattr(panel, 'size', None) or '1x') if panel else '1x'))
    bands = pack_bands(items)
    cells_abs = justify(bands, is_last=(sum(b["h"] for b in bands) < PAGE_UNITS_H))
    pm.rows = [[PanelRef(scene_id=k[0], panel_id=k[1]) for k, *_ in b["cells"]] for b in bands]
    pm.cells = [PanelCell(scene_id=k[0], panel_id=k[1], x=round(x, 3), y=round(y, 3),
                          w=round(w, 3), h=round(h, 3)) for k, x, y, w, h in cells_abs]

    LAST_UNPROOFED.clear()
    unproof_mismatched(storage, pm)
    return pm
