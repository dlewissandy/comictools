"""THE PASTE-UP: dragging a panel, a scene or a story to a new place must
re-order the book and NEVER lose the author's work — a panel that changes
scene carries its art with it, and every locator it holds points at where
it now lives."""
import os

import pytest

from helpers.pasteup import (file_scene_under_story, paste_panel, paste_scene,
                             paste_story, relaid)
from schema import Panel, SceneModel, Story

WL, CARN = "wonders-of-the-witchlight", "witchlight-carnival"


# ---- the scalpel and the glue ----------------------------------------

def test_relaid_lays_before_and_after():
    ids = ['a', 'b', 'c', 'd']
    assert relaid(ids, 'd', 'b', 'before') == ['a', 'd', 'b', 'c']
    assert relaid(ids, 'd', 'b', 'after') == ['a', 'b', 'd', 'c']
    assert relaid(ids, 'a', 'c', 'after') == ['b', 'c', 'a', 'd']
    assert relaid(ids, 'a', None) == ['b', 'c', 'd', 'a']


def test_relaid_never_scrambles_on_a_fumbled_drop():
    ids = ['a', 'b', 'c']
    assert relaid(ids, 'a', 'a', 'before') == ids, "a drop on itself changes nothing"
    assert relaid(ids, 'a', 'zz', 'before') == ids, "an unknown target changes nothing"
    assert relaid(ids, 'zz', 'a', 'before') == ids, "an unknown traveller changes nothing"


def test_relaid_moves_one_thing_only():
    ids = list('abcdef')
    out = relaid(ids, 'e', 'b', 'before')
    assert out == ['a', 'e', 'b', 'c', 'd', 'f']
    assert sorted(out) == sorted(ids), "nothing is created or lost"


# ---- panels -----------------------------------------------------------

def _scene_with_panels(storage, least=2, skip=None):
    scenes = storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                      order_by="scene_number")
    for sc in scenes:
        if skip is not None and sc.scene_id == skip:
            continue
        ps = storage.read_all_objects(Panel, {"series_id": WL, "issue_id": CARN,
                                              "scene_id": sc.scene_id},
                                      order_by="panel_number")
        if len(ps) >= least:
            return sc, ps
    pytest.skip(f"fixture needs a scene with {least} panels")


def _panels(storage, scene_id):
    return storage.read_all_objects(Panel, {"series_id": WL, "issue_id": CARN,
                                            "scene_id": scene_id},
                                    order_by="panel_number")


def test_panel_drags_to_the_front_of_its_own_scene(storage):
    sc, ps = _scene_with_panels(storage, least=3)
    last, first = ps[-1], ps[0]
    paste_panel(storage, WL, CARN, sc.scene_id, last.panel_id,
                sc.scene_id, first.panel_id, 'before')
    now = _panels(storage, sc.scene_id)
    assert [p.panel_id for p in now][0] == last.panel_id
    assert [p.panel_number for p in now] == list(range(1, len(ps) + 1)), \
        "the numbers close up behind it"
    assert len(now) == len(ps), "nothing was lost"


def test_panel_drags_into_another_scene_with_its_art(storage):
    src, sps = _scene_with_panels(storage, least=2)
    dst, dps = _scene_with_panels(storage, least=1, skip=src.scene_id)
    traveller = sps[0]
    art = dict(traveller.figure_images or {})

    said = paste_panel(storage, WL, CARN, src.scene_id, traveller.panel_id,
                       dst.scene_id, dps[0].panel_id, 'after')
    assert said and 'pasted' in said

    assert [p.panel_id for p in _panels(storage, src.scene_id)] == \
        [p.panel_id for p in sps[1:]], "it left the scene it came from"
    assert [p.panel_number for p in _panels(storage, src.scene_id)] == \
        list(range(1, len(sps))), "the old scene closed up"

    landed = _panels(storage, dst.scene_id)
    moved = next((p for p in landed if p.panel_id == traveller.panel_id), None)
    assert moved is not None, "it arrived"
    assert moved.scene_id == dst.scene_id
    assert moved.panel_number == 2, "it landed after the panel it was dropped on"
    assert [p.panel_number for p in landed] == list(range(1, len(dps) + 2))

    # THE ART CAME WITH IT: nothing the panel owns is left behind in the
    # old scene, and every plate it holds is really on disk.  (Plates it
    # BORROWS — a setting master, a character sheet — belong to somebody
    # else and must keep pointing where they always did.)
    own_old = f"scenes/{src.scene_id}/panels/{moved.panel_id}"
    own_new = f"scenes/{dst.scene_id}/panels/{moved.panel_id}"
    for key, loc in (moved.figure_images or {}).items():
        assert own_old not in loc, f"{key} was left behind in the old scene"
        assert os.path.exists(loc), f"{key} points at a file that isn't there"
        if art.get(key, '').find(own_old) >= 0:
            assert own_new in loc, f"{key} did not follow the panel to its new scene"
    assert set((moved.figure_images or {})) == set(art), "no plate went missing"
    assert moved.beat == traveller.beat and moved.name == traveller.name


def test_panel_dropped_on_a_scene_joins_the_end_of_it(storage):
    src, sps = _scene_with_panels(storage, least=2)
    dst, dps = _scene_with_panels(storage, least=1, skip=src.scene_id)
    paste_panel(storage, WL, CARN, src.scene_id, sps[0].panel_id, dst.scene_id, None)
    landed = _panels(storage, dst.scene_id)
    assert landed[-1].panel_id == sps[0].panel_id
    assert [p.panel_number for p in landed] == list(range(1, len(dps) + 2))


def test_a_panel_that_leaves_releases_the_pinned_page(storage):
    from helpers.stitcher import pin_page_layout
    from schema import Page
    src, sps = _scene_with_panels(storage, least=2)
    dst, _dps = _scene_with_panels(storage, least=1, skip=src.scene_id)
    pin_page_layout(storage, WL, CARN, sps[:2],
                    [(0, 0, 6, 4), (0, 4, 6, 4)])
    assert any(p.pinned for p in storage.read_all_objects(
        Page, {"series_id": WL, "issue_id": CARN})), "the page pinned"

    paste_panel(storage, WL, CARN, src.scene_id, sps[0].panel_id, dst.scene_id, None)
    still = [p for p in storage.read_all_objects(Page, {"series_id": WL, "issue_id": CARN})
             if p.pinned and any(c.panel_id == sps[0].panel_id for c in p.cells)]
    assert not still, "a pinned page that lost a panel is no longer an exact fill"


# ---- scenes and stories ----------------------------------------------

def test_scene_drags_to_a_new_place_in_the_book(storage):
    scenes = storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                      order_by="scene_number")
    if len(scenes) < 3:
        pytest.skip("fixture needs three scenes")
    said = paste_scene(storage, WL, CARN, scenes[-1].scene_id,
                       scenes[0].scene_id, 'before')
    assert said
    now = storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                   order_by="scene_number")
    assert now[0].scene_id == scenes[-1].scene_id
    assert [s.scene_number for s in now] == list(range(1, len(scenes) + 1))
    assert len(now) == len(scenes)


def test_a_scene_dropped_in_another_story_joins_it(storage):
    scenes = storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                      order_by="scene_number")
    if len(scenes) < 2:
        pytest.skip("fixture needs two scenes")
    backup = Story(story_id='unassigned', issue_id=CARN, series_id=WL,
                   story_number=99, name='The Backup', text='A second feature.')
    storage.create_object(backup)
    host, traveller = scenes[0], scenes[-1]
    host.story_id = backup.story_id
    storage.update_object(host)

    paste_scene(storage, WL, CARN, traveller.scene_id, host.scene_id, 'after')
    fresh = storage.read_object(SceneModel, {"series_id": WL, "issue_id": CARN,
                                             "scene_id": traveller.scene_id})
    assert fresh.story_id == backup.story_id, "it joined the story it landed in"
    assert fresh.scene_number == host.scene_number + 1


def test_filing_a_scene_under_an_empty_story_lands_it_at_that_page(storage):
    scenes = storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                      order_by="scene_number")
    if len(scenes) < 3:
        pytest.skip("fixture needs three scenes")
    empty = Story(story_id='unassigned', issue_id=CARN, series_id=WL,
                  story_number=98, name='Waiting Feature', text='Not broken down.')
    storage.create_object(empty)
    traveller = scenes[-1]
    said = file_scene_under_story(storage, WL, CARN, traveller.scene_id,
                                  empty.story_id, before_scene_number=2)
    assert 'Waiting Feature' in said
    fresh = storage.read_object(SceneModel, {"series_id": WL, "issue_id": CARN,
                                             "scene_id": traveller.scene_id})
    assert fresh.story_id == empty.story_id
    assert fresh.scene_number == 2, "it stands where the story's page stood"
    now = storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                   order_by="scene_number")
    assert [s.scene_number for s in now] == list(range(1, len(scenes) + 1))


def test_story_drags_into_a_new_running_order(storage):
    made = []
    for i, name in enumerate(('Feature', 'Backup', 'Pin-up Tale'), start=1):
        st = Story(story_id='unassigned', issue_id=CARN, series_id=WL,
                   story_number=i, name=name, text=name)
        storage.create_object(st)
        made.append(st)
    paste_story(storage, WL, CARN, made[-1].story_id, made[0].story_id, 'before')
    now = sorted(storage.read_all_objects(Story, {"series_id": WL, "issue_id": CARN}),
                 key=lambda s: s.story_number)
    mine = [s.story_id for s in now if s.story_id in {m.story_id for m in made}]
    assert mine == [made[-1].story_id, made[0].story_id, made[1].story_id], \
        "the last one now runs ahead of the other two"
    assert [s.story_number for s in now] == list(range(1, len(now) + 1))


# ---- full pages: the same drag, at a page turn -----------------------

def _inserts(storage):
    from schema import Insert
    ins = [i for i in storage.read_all_objects(Insert, {"series_id": WL, "issue_id": CARN})
           if not getattr(i, 'location', None)]
    ins.sort(key=lambda i: (i.after_scene_number, getattr(i, 'slot', 0), i.insert_id))
    return ins


def _make_page(storage, name, after, slot=0):
    from schema import Insert
    ins = Insert(insert_id='unassigned', issue_id=CARN, series_id=WL, kind='page',
                 name=name, after_scene_number=after, slot=slot)
    storage.create_object(ins)
    return ins


def test_a_full_page_dragged_onto_a_scene_binds_at_that_turn(storage):
    from helpers.pasteup import paste_insert
    from schema import Insert, SceneModel
    scenes = storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                      order_by="scene_number")
    if len(scenes) < 3:
        pytest.skip("fixture needs three scenes")
    page = _make_page(storage, 'The Poster', after=0)
    target = scenes[2]

    said = paste_insert(storage, WL, CARN, page.insert_id,
                        anchor=target.scene_number, mode='after')
    assert said and str(target.scene_number) in said
    fresh = storage.read_object(Insert, page.primary_key)
    assert fresh.after_scene_number == target.scene_number, "it binds at that turn"


def test_a_full_page_dropped_before_another_takes_its_place_in_the_run(storage):
    """Several full pages can share one page turn — a two-page ad, a poster
    and the mailbag.  Dropping one before the other must really reorder
    them, not silently do nothing."""
    from helpers.pasteup import paste_insert
    from schema import Insert
    a = _make_page(storage, 'Page A', after=1, slot=0)
    b = _make_page(storage, 'Page B', after=1, slot=1)
    c = _make_page(storage, 'Page C', after=1, slot=2)

    paste_insert(storage, WL, CARN, c.insert_id, anchor=1,
                 beside=a.insert_id, mode='before')
    run = [i for i in _inserts(storage) if i.after_scene_number == 1]
    assert [i.name for i in run] == ['Page C', 'Page A', 'Page B'], \
        "the run really reordered"
    assert [i.slot for i in run] == [0, 1, 2], "the slots closed up"

    paste_insert(storage, WL, CARN, c.insert_id, anchor=1,
                 beside=b.insert_id, mode='after')
    run = [i for i in _inserts(storage) if i.after_scene_number == 1]
    assert [i.name for i in run] == ['Page A', 'Page B', 'Page C']


def test_dragging_a_located_page_off_its_cover_slot(storage):
    """A page pinned to an inside cover rejoins the page turns when it is
    dragged into the book — one gesture, no special button."""
    from helpers.pasteup import paste_insert
    from schema import Insert
    ins = Insert(insert_id='unassigned', issue_id=CARN, series_id=WL, kind='ad',
                 name='Sea-Monkeys', location='inside-back')
    storage.create_object(ins)

    said = paste_insert(storage, WL, CARN, ins.insert_id, anchor=2, mode='after')
    fresh = storage.read_object(Insert, ins.primary_key)
    assert fresh.location is None and fresh.after_scene_number == 2
    assert 'cover slot' in said, "the receipt says it left the slot"


def test_a_page_dropped_on_itself_changes_nothing(storage):
    from helpers.pasteup import paste_insert
    from schema import Insert
    page = _make_page(storage, 'Solo', after=1)
    assert paste_insert(storage, WL, CARN, page.insert_id, anchor=1,
                        beside=page.insert_id, mode='before') == ""
    fresh = storage.read_object(Insert, page.primary_key)
    assert fresh.after_scene_number == 1


def test_the_book_reads_full_pages_in_slot_order(storage):
    """Every reader of the book — the view, the binder, the ledger, the
    insert board — must sort by the slot, or the screen and the print
    disagree about which page comes first."""
    import re
    for path in ('gui/issue.py', 'gui/insert.py', 'helpers/binder.py', 'helpers/ledger.py'):
        src = open(path).read()
        assert re.search(r"after_scene_number, getattr\(i, 'slot', 0\)", src), \
            f"{path} sorts full pages without their slot"


def test_the_receipt_names_where_the_page_actually_landed(storage):
    """The receipt is the author's only proof of what happened — it must
    read the run AFTER the renumber, not the stale object it started from."""
    from helpers.pasteup import paste_insert
    a = _make_page(storage, 'Page A', after=1, slot=0)
    b = _make_page(storage, 'Page B', after=1, slot=1)
    said = paste_insert(storage, WL, CARN, b.insert_id, anchor=1,
                        beside=a.insert_id, mode='before')
    run = [i for i in _inserts(storage) if i.after_scene_number == 1]
    assert [i.name for i in run] == ['Page B', 'Page A']
    assert 'page 1 of 2' in said, said


# ---- the page itself --------------------------------------------------

def test_the_page_is_a_standard_comic_with_a_real_gutter():
    """6.625 x 10.25 trim, a 6 x 10 live area, and a 3/16in channel between
    panels — the gap the eye reads across, and the gap a drag aims at."""
    from helpers.tilings import TRIM_W, TRIM_H, MARGIN_X, MARGIN_Y, GUTTER, W, H
    assert (TRIM_W, TRIM_H) == (6.625, 10.25), "the standard comic trim"
    assert (W, H) == (6, 10), "the live area the panels tile"
    assert MARGIN_X == 0.3125 and MARGIN_Y == 0.125, "the paper breathes"
    assert GUTTER == 0.1875, "3/16in — the classic gutter"


def test_screen_and_press_lay_a_panel_in_the_same_place():
    """The sheet on screen IS the sheet you read: both take the gutter out
    of every interior edge and neither takes it off the trim."""
    from helpers.tilings import cell_box, GUTTER, MARGIN_X, MARGIN_Y, TRIM_H
    a = cell_box(0, 0, 3, 2)
    b = cell_box(3, 0, 3, 2)
    assert abs((b[0] - (a[0] + a[2])) - GUTTER) < 1e-9, \
        "one full gutter runs between two neighbours"
    assert abs(a[0] - MARGIN_X) < 1e-9, "no gutter at the trim edge"
    assert abs(a[1] - MARGIN_Y) < 1e-9
    foot = cell_box(0, 8, 6, 2)
    assert abs((foot[1] + foot[3]) - (TRIM_H - MARGIN_Y)) < 1e-9, \
        "the last band runs to the live area's foot, not past it"


def test_the_binder_prints_the_geometry_it_is_handed():
    from helpers import binder
    from helpers.tilings import TRIM_W, TRIM_H, GUTTER
    assert (binder.PAGE_W, binder.PAGE_H) == (round(TRIM_W * 150), round(TRIM_H * 150))
    assert binder.GUTTER == round(GUTTER * 150) == 28
