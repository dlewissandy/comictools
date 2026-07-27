"""
THE PASTE-UP BOARD: the author picks a panel, a scene or a story up off
the page and lays it down somewhere else.

This is the old physical craft — a paste-up artist lifting a panel with a
scalpel and re-gluing it two pages over — and it is the whole of what the
book's drag-and-drop does.  Every move here is a REARRANGEMENT: nothing is
created, nothing is destroyed.  A panel dragged into another scene carries
its whole folder with it (art, roughs, brief) and its locators are rewritten
to say where it now lives; a scene dragged into another story's run joins
that story; the numbers close up behind everything that leaves.

The one thing a move DOES release is a PINNED page that has lost a panel:
a pinned page is an exact fill the author picked for a specific set of
panels, and it stops being true the moment one of them walks away.
"""
import os
import shutil

from loguru import logger

from schema import Insert, Page, Panel, SceneModel, Story
from storage.filepath import obj_to_path


def relaid(ids: list, src, dst, mode: str = 'before') -> list:
    """THE SCALPEL AND THE GLUE: lift `src` out of the strip and lay it
    back down before (or after) `dst`.  Returns the new order.

    `dst=None` lays it down at the end.  An unknown `dst`, or a drop onto
    itself, leaves the strip exactly as it was — a fumbled drop must never
    scramble the author's order.
    """
    if src not in ids:
        return list(ids)
    rest = [i for i in ids if i != src]
    if dst is None:
        return rest + [src]
    if dst == src or dst not in rest:
        return list(ids)
    at = rest.index(dst) + (1 if mode == 'after' else 0)
    return rest[:at] + [src] + rest[at:]


def swapped(ids: list, a, b) -> list:
    """TRADE PLACES: a and b exchange positions in the strip, and nothing
    else moves.  An unknown id leaves the strip as it was."""
    if a not in ids or b not in ids or a == b:
        return list(ids)
    out = list(ids)
    i, j = out.index(a), out.index(b)
    out[i], out[j] = out[j], out[i]
    return out


def _renumber(storage, items: list, number_attr: str) -> None:
    """The numbers close up: 1..n in the order given, writing only what
    actually changed."""
    for i, obj in enumerate(items, start=1):
        if getattr(obj, number_attr) != i:
            setattr(obj, number_attr, i)
            storage.update_object(obj)


def _panels_of(storage, series_id: str, issue_id: str, scene_id: str) -> list:
    return storage.read_all_objects(Panel, primary_key={
        "series_id": series_id, "issue_id": issue_id, "scene_id": scene_id},
        order_by="panel_number")


def _scenes_of(storage, series_id: str, issue_id: str) -> list:
    return storage.read_all_objects(SceneModel, primary_key={
        "series_id": series_id, "issue_id": issue_id}, order_by="scene_number")


def _rewrite(node, old: str, new: str):
    """Every locator in the tree that names the old home now names the new
    one — a generic walk, so nested and future image fields are covered."""
    if isinstance(node, str):
        return node.replace(old, new)
    if isinstance(node, list):
        return [_rewrite(v, old, new) for v in node]
    if isinstance(node, dict):
        return {k: _rewrite(v, old, new) for k, v in node.items()}
    return node


def dissolve_pins_for(storage, series_id: str, issue_id: str,
                      scene_id: str, panel_id: str) -> int:
    """A PINNED PAGE THAT LOST A PANEL IS NO LONGER AN EXACT FILL: release
    it so the page rejoins the flow.  Returns how many pins dissolved."""
    from helpers.stitcher import unpin_page
    n = 0
    for pm in storage.read_all_objects(Page, {"series_id": series_id,
                                              "issue_id": issue_id}):
        if not getattr(pm, 'pinned', False):
            continue
        if any(c.scene_id == scene_id and c.panel_id == panel_id for c in pm.cells):
            unpin_page(storage, pm)
            n += 1
    return n


def relocate_panel(storage, panel: Panel, to_scene: str) -> Panel:
    """CARRY THE WHOLE FOLDER: the panel's art, roughs and brief move with
    it into the new scene, and every locator it holds is rewritten to the
    new address.  Returns the panel as it now stands (already saved).

    Raises FileExistsError rather than merging into an occupied folder —
    the author's work is never written over.
    """
    import json
    src_dir = obj_to_path(panel, base_path=str(storage.base_path))
    moved = panel.model_copy(deep=True)
    moved.scene_id = to_scene
    dst_dir = obj_to_path(moved, base_path=str(storage.base_path))
    if os.path.abspath(src_dir) != os.path.abspath(dst_dir):
        if os.path.exists(dst_dir):
            raise FileExistsError(f"a panel folder already stands at {dst_dir}")
        os.makedirs(os.path.dirname(dst_dir), exist_ok=True)
        shutil.move(src_dir, dst_dir)
        logger.debug(f"paste-up: panel folder {src_dir} -> {dst_dir}")
    old_frag = os.path.join("scenes", panel.scene_id, "panels", panel.panel_id)
    new_frag = os.path.join("scenes", to_scene, "panels", panel.panel_id)
    data = _rewrite(json.loads(moved.model_dump_json()), old_frag, new_frag)
    moved = Panel.model_validate(data)
    storage.update_object(moved)
    return moved


def paste_panel(storage, series_id: str, issue_id: str, src_scene: str,
                panel_id: str, dst_scene: str, dst_panel: str = None,
                mode: str = 'before') -> str:
    """Lay a panel down beside another one — in its own scene (a re-order)
    or in a different scene (it moves house).  `dst_panel=None` lays it at
    the end of the destination scene.  Returns the receipt line."""
    if dst_panel == panel_id:
        return ""
    if src_scene == dst_scene:
        sibs = _panels_of(storage, series_id, issue_id, src_scene)
        by_id = {p.panel_id: p for p in sibs}
        order = relaid([p.panel_id for p in sibs], panel_id, dst_panel, mode)
        _renumber(storage, [by_id[i] for i in order], "panel_number")
        moved = by_id.get(panel_id)
        return (f"↔️ panel **{moved.name}** is now panel "
                f"{moved.panel_number} of the scene" if moved else "")

    panel = storage.read_object(Panel, {"series_id": series_id, "issue_id": issue_id,
                                        "scene_id": src_scene, "panel_id": panel_id})
    if panel is None:
        return "⚠️ that panel is gone — reopen the book and drag again"
    dest = storage.read_object(SceneModel, {"series_id": series_id, "issue_id": issue_id,
                                            "scene_id": dst_scene})
    if dest is None:
        return "⚠️ that scene is gone — reopen the book and drag again"
    moved = relocate_panel(storage, panel, dst_scene)
    pins = dissolve_pins_for(storage, series_id, issue_id, src_scene, panel_id)

    # the scene it left closes up behind it
    _renumber(storage, _panels_of(storage, series_id, issue_id, src_scene), "panel_number")
    # and the scene it joined opens a place for it
    sibs = _panels_of(storage, series_id, issue_id, dst_scene)
    by_id = {p.panel_id: p for p in sibs}
    order = relaid([p.panel_id for p in sibs], panel_id, dst_panel, mode)
    _renumber(storage, [by_id[i] for i in order], "panel_number")
    fresh = by_id.get(panel_id, moved)
    return (f"✂️ pasted **{moved.name}** into scene {dest.scene_number} · "
            f"**{dest.name}** as panel {fresh.panel_number} — its art came with it"
            + (f" (a pinned page released — it had lost a panel)" if pins else ""))


def swap_panels(storage, series_id: str, issue_id: str, a_scene: str, a_panel: str,
                b_scene: str, b_panel: str) -> str:
    """TWO PANELS TRADE PLACES IN THE BOOK.  If that means trading scenes,
    so be it: each one goes exactly where the other stood, art and all."""
    if a_panel == b_panel:
        return ""
    if a_scene == b_scene:
        sibs = _panels_of(storage, series_id, issue_id, a_scene)
        by_id = {p.panel_id: p for p in sibs}
        if a_panel not in by_id or b_panel not in by_id:
            return "⚠️ that panel is gone — reopen the book and drag again"
        order = swapped([p.panel_id for p in sibs], a_panel, b_panel)
        _renumber(storage, [by_id[i] for i in order], "panel_number")
        return (f"⇄ **{by_id[a_panel].name}** and **{by_id[b_panel].name}** "
                f"traded places")

    a = storage.read_object(Panel, {"series_id": series_id, "issue_id": issue_id,
                                    "scene_id": a_scene, "panel_id": a_panel})
    b = storage.read_object(Panel, {"series_id": series_id, "issue_id": issue_id,
                                    "scene_id": b_scene, "panel_id": b_panel})
    if a is None or b is None:
        return "⚠️ that panel is gone — reopen the book and drag again"
    a_num, b_num = a.panel_number, b.panel_number
    pins = (dissolve_pins_for(storage, series_id, issue_id, a_scene, a_panel)
            + dissolve_pins_for(storage, series_id, issue_id, b_scene, b_panel))
    moved_a = relocate_panel(storage, a, b_scene)
    moved_b = relocate_panel(storage, b, a_scene)
    moved_a.panel_number, moved_b.panel_number = b_num, a_num
    storage.update_object(moved_a)
    storage.update_object(moved_b)
    for scene_id in (a_scene, b_scene):
        _renumber(storage, _panels_of(storage, series_id, issue_id, scene_id),
                  "panel_number")
    return (f"⇄ **{moved_a.name}** and **{moved_b.name}** traded places — "
            f"and traded scenes, art and all"
            + (" (a pinned page released — it had lost a panel)" if pins else ""))


def swap_scenes(storage, series_id: str, issue_id: str, a_id: str, b_id: str) -> str:
    """TWO SCENES TRADE PLACES IN THE BOOK — and with them, whichever story
    each was running in."""
    if a_id == b_id:
        return ""
    scenes = {s.scene_id: s for s in _scenes_of(storage, series_id, issue_id)}
    a, b = scenes.get(a_id), scenes.get(b_id)
    if a is None or b is None:
        return "⚠️ that scene is gone — reopen the book and drag again"
    a.scene_number, b.scene_number = b.scene_number, a.scene_number
    swapped_story = a.story_id != b.story_id
    a.story_id, b.story_id = b.story_id, a.story_id
    storage.update_object(a)
    storage.update_object(b)
    return (f"⇄ **{a.name}** and **{b.name}** traded places"
            + (" — and traded stories with them" if swapped_story else ""))


def swap_stories(storage, series_id: str, issue_id: str, a_id: str, b_id: str) -> str:
    """TWO STORIES TRADE PLACES in the running order."""
    if a_id == b_id or not a_id or not b_id:
        return ""
    stories = {s.story_id: s for s in storage.read_all_objects(
        Story, primary_key={"series_id": series_id, "issue_id": issue_id})}
    a, b = stories.get(a_id), stories.get(b_id)
    if a is None or b is None:
        return "⚠️ that story is gone — reopen the book and drag again"
    a.story_number, b.story_number = b.story_number, a.story_number
    storage.update_object(a)
    storage.update_object(b)
    return f"⇄ **{a.name}** and **{b.name}** traded places in the book"


def swap_inserts(storage, series_id: str, issue_id: str, a_id: str, b_id: str) -> str:
    """TWO FULL PAGES TRADE PAGE TURNS — each binds exactly where the
    other did."""
    if a_id == b_id:
        return ""
    pages = {i.insert_id: i for i in storage.read_all_objects(
        Insert, {"series_id": series_id, "issue_id": issue_id})}
    a, b = pages.get(a_id), pages.get(b_id)
    if a is None or b is None:
        return "⚠️ that page is gone — reopen the book and drag again"
    a.after_scene_number, b.after_scene_number = b.after_scene_number, a.after_scene_number
    a.slot, b.slot = getattr(b, 'slot', 0), getattr(a, 'slot', 0)
    a.location, b.location = b.location, a.location
    storage.update_object(a)
    storage.update_object(b)
    return f"⇄ **{a.name}** and **{b.name}** traded places in the book"


def paste_scene(storage, series_id: str, issue_id: str, scene_id: str,
                dst_scene_id: str, mode: str = 'before') -> str:
    """Lay a scene down beside another one.  A scene that lands in another
    story's run JOINS that story — where a scene sits in the book and which
    feature it belongs to are the same act for the author."""
    if dst_scene_id == scene_id:
        return ""
    scenes = _scenes_of(storage, series_id, issue_id)
    by_id = {s.scene_id: s for s in scenes}
    if scene_id not in by_id or dst_scene_id not in by_id:
        return "⚠️ that scene is gone — reopen the book and drag again"
    order = relaid([s.scene_id for s in scenes], scene_id, dst_scene_id, mode)
    _renumber(storage, [by_id[i] for i in order], "scene_number")

    moved, target = by_id[scene_id], by_id[dst_scene_id]
    joined = ""
    if moved.story_id != target.story_id:
        moved.story_id = target.story_id
        storage.update_object(moved)
        st = (storage.read_object(Story, {"series_id": series_id, "issue_id": issue_id,
                                          "story_id": target.story_id})
              if target.story_id else None)
        joined = (f" and joined **{st.name}**" if st is not None
                  else " and joined the issue's own script")
    return f"↔️ **{moved.name}** is now scene {moved.scene_number}{joined}"


def file_scene_under_story(storage, series_id: str, issue_id: str, scene_id: str,
                           story_id: str = None, before_scene_number: int = None) -> str:
    """File a scene under a story (None = the issue's own script).  It lands
    after that story's last scene; a story with no scenes yet takes it at
    the spot its manuscript page stands on."""
    scenes = _scenes_of(storage, series_id, issue_id)
    by_id = {s.scene_id: s for s in scenes}
    moved = by_id.get(scene_id)
    if moved is None:
        return "⚠️ that scene is gone — reopen the book and drag again"
    siblings = [s for s in scenes if s.story_id == story_id and s.scene_id != scene_id]
    if siblings:
        order = relaid([s.scene_id for s in scenes], scene_id,
                       siblings[-1].scene_id, 'after')
    elif before_scene_number is not None:
        anchor = next((s for s in scenes
                       if s.scene_number >= before_scene_number and s.scene_id != scene_id), None)
        order = relaid([s.scene_id for s in scenes], scene_id,
                       anchor.scene_id if anchor else None, 'before')
    else:
        order = relaid([s.scene_id for s in scenes], scene_id, None)
    _renumber(storage, [by_id[i] for i in order], "scene_number")
    if moved.story_id != story_id:
        moved.story_id = story_id
        storage.update_object(moved)
    st = (storage.read_object(Story, {"series_id": series_id, "issue_id": issue_id,
                                      "story_id": story_id}) if story_id else None)
    where = f"**{st.name}**" if st is not None else "the issue's own script"
    return f"📎 filed **{moved.name}** under {where} as scene {moved.scene_number}"


def paste_insert(storage, series_id: str, issue_id: str, insert_id: str,
                 anchor: int, beside: str = None, mode: str = 'before') -> str:
    """Lay a FULL PAGE down at a page turn.  A full page doesn't sit in a
    list the way panels and scenes do — it hangs off a turn (`after this
    scene number`), and several can share one turn (a two-page ad, a
    poster and the mailbag).  So a drop says two things: WHICH turn, and
    WHERE in the run bound at it.

    `beside` is another insert at the same turn to land before/after."""
    fresh = storage.read_object(Insert, {"series_id": series_id, "issue_id": issue_id,
                                         "insert_id": insert_id})
    if fresh is None:
        return "⚠️ that page is gone — reopen the book and drag again"
    if beside == insert_id:
        return ""
    anchor = max(0, int(anchor))
    was_located = bool(getattr(fresh, 'location', None))
    fresh.location = None            # a dragged page leaves its cover slot
    fresh.after_scene_number = anchor
    storage.update_object(fresh)

    # THE RUN AT ONE TURN closes up and renumbers, so a page dropped
    # between two others really lands between them
    run = [i for i in storage.read_all_objects(
        Insert, {"series_id": series_id, "issue_id": issue_id})
        if not getattr(i, 'location', None) and i.after_scene_number == anchor]
    run.sort(key=lambda i: (getattr(i, 'slot', 0), i.insert_id))
    order = relaid([i.insert_id for i in run], insert_id,
                   beside if beside and any(i.insert_id == beside for i in run) else None,
                   mode)
    by_id = {i.insert_id: i for i in run}
    for j, iid in enumerate(order):
        obj = by_id[iid]
        if getattr(obj, 'slot', 0) != j:
            obj.slot = j
            storage.update_object(obj)

    where = (f"after scene {anchor}" if anchor else "at the front of the book")
    # where it ACTUALLY landed — the run was renumbered above, and the
    # object `fresh` was read before that, so its own slot is stale
    landed = order.index(insert_id) + 1 if insert_id in order else 1
    return (f"↔️ **{fresh.name}** now binds {where}"
            + (" — off its cover slot" if was_located else "")
            + (f", page {landed} of {len(run)} at that turn" if len(run) > 1 else ""))


def paste_story(storage, series_id: str, issue_id: str, story_id: str,
                dst_story_id: str, mode: str = 'before') -> str:
    """Lay a story down beside another one in the running order."""
    if dst_story_id == story_id:
        return ""
    stories = sorted(storage.read_all_objects(
        Story, primary_key={"series_id": series_id, "issue_id": issue_id}),
        key=lambda s: s.story_number)
    by_id = {s.story_id: s for s in stories}
    if story_id not in by_id or dst_story_id not in by_id:
        return "⚠️ that story is gone — reopen the book and drag again"
    order = relaid([s.story_id for s in stories], story_id, dst_story_id, mode)
    _renumber(storage, [by_id[i] for i in order], "story_number")
    moved = by_id[story_id]
    return f"↔️ **{moved.name}** now runs {_ordinal(moved.story_number)} in the book"


def _ordinal(n: int) -> str:
    return {1: 'first', 2: 'second', 3: 'third', 4: 'fourth',
            5: 'fifth'}.get(n, f'{n}th')
