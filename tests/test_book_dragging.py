"""DRAGON DROP: the drop handler the browser calls.

A drop on the book runs the SAME paste-up the receipts describe.  These
tests drive that handler exactly as the browser drives it — the payload
the page's JS emits, handed to the handler it emits to.  (The rendered
book's own handles are asserted in tests/test_ui_send.py, where the
rendered-book harness lives; the paste-up's logic in tests/test_pasteup.py.)
"""
import os
import sys

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)

WL, CARN = "wonders-of-the-witchlight", "witchlight-carnival"


def test_a_paste_up_drag_is_never_mistaken_for_a_dropped_file():
    """The page owns every file drop and speaks up when one lands wrong.
    A panel dragged across the book is NOT a file — the two scripts must
    agree on the payload's name, or every drop cries 'drag an image in'."""
    from gui.issue import BOOK_DRAG_JS
    from gui.light_table import DRAG_JS
    payload = 'application/x-book-unit'
    assert payload in BOOK_DRAG_JS, "the paste-up drag carries its own payload"
    assert payload in DRAG_JS, \
        "the file-drop guard must know the paste-up's payload by name"


# ---- the minimal refresh ---------------------------------------------

class _PaneTornDown(Exception):
    """raised in place of the full rebuild, so the test can see it coming"""


def _fake_pane(painter_key, selection):
    from types import SimpleNamespace
    from gui.state import APPState
    fired = []

    def _torn_down():
        raise _PaneTornDown()

    fake = SimpleNamespace(selection=selection,
                           _live_repaint=(lambda: fired.append('repaint'), painter_key),
                           clear_details=_torn_down)
    fake._repaint_key = lambda: APPState._repaint_key(fake)
    return fake, fired


def _issue_selection():
    from gui.selection import SelectionItem, SelectedKind
    return [SelectionItem(name="WL", id=WL, kind=SelectedKind.SERIES),
            SelectionItem(name="C", id=CARN, kind=SelectedKind.ISSUE)]


def test_a_refresh_lets_the_open_view_repaint_itself():
    """THE MINIMAL REFRESH: the same thing is still selected and the view on
    screen knows how to redraw itself — so the pane is never torn down."""
    from gui.state import APPState
    sel = _issue_selection()
    key = tuple((s.kind.value, s.id) for s in sel)
    fake, fired = _fake_pane(key, sel)

    APPState.refresh_details(fake)
    assert fired == ['repaint'], "the book redrew itself"


def test_walking_somewhere_else_still_rebuilds_the_pane():
    """A stale painter must never repaint the wrong room: once the author
    walks into a panel, the pane is rebuilt the old way."""
    from gui.state import APPState
    sel = _issue_selection()
    stale_key = (('series', WL), ('issue', 'some-other-issue'))
    fake, fired = _fake_pane(stale_key, sel)

    with pytest.raises(_PaneTornDown):
        APPState.refresh_details(fake)
    assert fired == [], "the stale painter never fired"


# ---- the drop handler, driven exactly as the browser drives it --------

def _stub_state(storage):
    from types import SimpleNamespace
    from gui.selection import SelectionItem, SelectedKind
    return SimpleNamespace(
        storage=storage,
        selection=[SelectionItem(name="WL", id=WL, kind=SelectedKind.SERIES),
                   SelectionItem(name="C", id=CARN, kind=SelectedKind.ISSUE)])


def _scene_with_panels(storage, least=2, skip=None):
    from schema import Panel, SceneModel
    for sc in storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                       order_by="scene_number"):
        if skip is not None and sc.scene_id == skip:
            continue
        ps = storage.read_all_objects(Panel, {"series_id": WL, "issue_id": CARN,
                                              "scene_id": sc.scene_id},
                                      order_by="panel_number")
        if len(ps) >= least:
            return sc, ps
    pytest.skip(f"fixture needs a scene with {least} panels")


def test_dropping_a_tile_on_a_tile_reorders_the_scene(storage):
    from gui.issue import apply_book_move
    from schema import Panel
    sc, ps = _scene_with_panels(storage, least=3)
    state = _stub_state(storage)

    said = apply_book_move(state, {
        'kind': 'panel', 'id': ps[-1].panel_id, 'scene': sc.scene_id,
        'onto': 'panel', 'ontoId': ps[0].panel_id, 'ontoScene': sc.scene_id,
        'ontoAt': '', 'mode': 'before'})
    assert said, "the drop spoke a receipt"
    now = storage.read_all_objects(Panel, {"series_id": WL, "issue_id": CARN,
                                           "scene_id": sc.scene_id},
                                   order_by="panel_number")
    assert now[0].panel_id == ps[-1].panel_id
    assert [p.panel_number for p in now] == list(range(1, len(ps) + 1))


def test_dropping_a_tile_on_a_scene_caption_moves_it_into_that_scene(storage):
    from gui.issue import apply_book_move
    from schema import Panel
    src, sps = _scene_with_panels(storage, least=2)
    dst, dps = _scene_with_panels(storage, least=1, skip=src.scene_id)
    state = _stub_state(storage)

    said = apply_book_move(state, {
        'kind': 'panel', 'id': sps[0].panel_id, 'scene': src.scene_id,
        'onto': 'scene', 'ontoId': dst.scene_id, 'ontoScene': '',
        'ontoAt': '', 'mode': 'into'})
    assert 'pasted' in said
    landed = storage.read_all_objects(Panel, {"series_id": WL, "issue_id": CARN,
                                              "scene_id": dst.scene_id},
                                      order_by="panel_number")
    assert landed[-1].panel_id == sps[0].panel_id
    assert len(landed) == len(dps) + 1


def test_dropping_a_scene_on_a_story_files_it_there(storage):
    from gui.issue import apply_book_move
    from schema import SceneModel, Story
    scenes = storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                      order_by="scene_number")
    if len(scenes) < 2:
        pytest.skip("fixture needs two scenes")
    backup = Story(story_id='unassigned', issue_id=CARN, series_id=WL,
                   story_number=96, name='The Backup', text='A second feature.')
    storage.create_object(backup)
    state = _stub_state(storage)

    said = apply_book_move(state, {
        'kind': 'scene', 'id': scenes[-1].scene_id, 'scene': '',
        'onto': 'story', 'ontoId': backup.story_id, 'ontoScene': '',
        'ontoAt': '2', 'mode': 'into'})
    assert 'The Backup' in said
    fresh = storage.read_object(SceneModel, {"series_id": WL, "issue_id": CARN,
                                             "scene_id": scenes[-1].scene_id})
    assert fresh.story_id == backup.story_id


def test_a_drop_with_a_stale_id_says_so_and_changes_nothing(storage):
    from gui.issue import apply_book_move
    from schema import SceneModel
    scenes = storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                      order_by="scene_number")
    before = [(s.scene_id, s.scene_number) for s in scenes]
    state = _stub_state(storage)

    said = apply_book_move(state, {
        'kind': 'scene', 'id': 'a-scene-that-was-torn-out', 'scene': '',
        'onto': 'scene', 'ontoId': scenes[0].scene_id, 'ontoScene': '',
        'ontoAt': '', 'mode': 'before'})
    assert said.startswith('⚠️')
    after = [(s.scene_id, s.scene_number) for s in storage.read_all_objects(
        SceneModel, {"series_id": WL, "issue_id": CARN}, order_by="scene_number")]
    assert after == before, "a fumbled drop never scrambles the book"


# ---- the + that lays the next one ------------------------------------

def _scenes(storage):
    from schema import SceneModel
    return storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                    order_by="scene_number")


def test_a_scene_lays_a_bare_scene_right_after_it(storage):
    """One click, one new scene, in the place the author was looking —
    nothing moves out from under them."""
    from gui.issue import insert_scene_beside
    before = _scenes(storage)
    if len(before) < 2:
        pytest.skip("fixture needs two scenes")
    anchor = before[0]
    fresh = insert_scene_beside(storage, WL, CARN, anchor.scene_id)

    assert fresh is not None and fresh.scene_id not in ('unassigned', anchor.scene_id), \
        "create_object minted a real id"
    now = _scenes(storage)
    assert len(now) == len(before) + 1, "exactly one scene was added"
    assert now[1].scene_id == fresh.scene_id, "it stands right after its neighbor"
    assert [s.scene_number for s in now] == list(range(1, len(before) + 2)), \
        "the book renumbered around it"
    assert fresh.story_id == anchor.story_id, "it joined its neighbor's story"
    assert fresh.style_id == anchor.style_id, "it wears its neighbor's style"
    assert not fresh.story.strip(), "it is bare — the author writes it"
    # every scene that was there before is still there, in the same order
    assert [s.scene_id for s in now if s.scene_id != fresh.scene_id] == \
        [s.scene_id for s in before], "adding moved nothing"


def test_a_story_lays_a_blank_manuscript_after_it(storage):
    from gui.issue import insert_story_beside
    from schema import Story
    made = []
    for i, name in enumerate(('Feature', 'Backup'), start=1):
        st = Story(story_id='unassigned', issue_id=CARN, series_id=WL,
                   story_number=i, name=name, text=name)
        storage.create_object(st)
        made.append(st)

    fresh = insert_story_beside(storage, WL, CARN, made[0].story_id)
    assert fresh is not None
    now = sorted(storage.read_all_objects(Story, {"series_id": WL, "issue_id": CARN}),
                 key=lambda s: s.story_number)
    ours = {made[0].story_id, made[1].story_id, fresh.story_id}
    assert [s.story_id for s in now if s.story_id in ours] == \
        [made[0].story_id, fresh.story_id, made[1].story_id], \
        "it runs between the two that were there"
    assert [s.story_number for s in now] == list(range(1, len(now) + 1))
    assert not fresh.text.strip(), "a fresh backup starts blank"


def test_a_panel_lays_a_panel_after_it_without_moving_anything(storage):
    """The complaint the + answers: adding between two panels must not
    displace either of them."""
    from gui.issue import insert_panel_beside
    from schema import Panel
    sc, ps = _scene_with_panels(storage, least=3)
    anchor = ps[1]

    fresh = insert_panel_beside(storage, WL, CARN, sc.scene_id, anchor.panel_id, 1)
    assert fresh is not None
    now = storage.read_all_objects(Panel, {"series_id": WL, "issue_id": CARN,
                                           "scene_id": sc.scene_id},
                                   order_by="panel_number")
    assert [p.panel_id for p in now if p.panel_id != fresh.panel_id] == \
        [p.panel_id for p in ps], "the panels that were there kept their order"
    assert now[2].panel_id == fresh.panel_id, "the new one stands between them"
    assert [p.panel_number for p in now] == list(range(1, len(ps) + 2))


def test_the_frames_marks_ride_their_host_and_never_the_grid():
    """The book's two-up grid must contain NOTHING but page sheets — any
    sibling element shifts the verso/recto pairing.  Every mark a frame
    wears (the grip, both + circles) is built INSIDE the frame."""
    src = open("gui/issue.py").read()
    body = src.split("def frame(", 1)[1][:2000]
    assert "with host:" in body, "the frame's marks are built INSIDE it"
    css = open("main.py").read()
    for mark in (".add-side {", ".grip {"):
        block = css.split(mark, 1)[1][:400]
        assert "position: absolute" in block, f"{mark} steals no layout space"


def test_every_frame_offers_the_same_two_sided_add():
    """Panel, scene, story, page — one frame, a + on each side, each
    laying its OWN kind.  No menus, no kind quiz."""
    src = open("gui/issue.py").read()
    body = src.split("def frame(", 1)[1][:2000]
    assert "add-side--{where}" in body and "(-1, 'left'), (1, 'right')" in body, \
        "the + is a circle on BOTH sides"
    assert "frame(t, 'panel'" in src, "a tile lays a panel"
    assert "frame(sh, 'scene'" in src, "a scene page lays a scene"
    assert "frame(sh, 'story'" in src, "a story sheet lays a story"
    assert "frame(sheet, 'page'" in src, "a page container lays a full page"
    assert "frame(sh, 'insert'" in src, "a full page lays a full page"


def test_a_frame_is_dragged_only_by_its_grip():
    """The grip is the handle — so the words inside every frame stay
    selectable, and a drag can never start by accident on the text."""
    src = open("gui/issue.py").read()
    js = src.split("BOOK_DRAG_JS", 1)[1][:6000]
    assert "closest('.grip')" in js, "a drag starts at the grip"
    assert "if (!src) { e.preventDefault(); return; }" in js, \
        "a drag that did not start at a grip is refused outright"


def test_the_two_drop_faces():
    """Over the BODY the two swap; over the GUTTER at an edge the carried
    thing is inserted into the seam.  One frame, two answers."""
    src = open("gui/issue.py").read()
    js = src.split("BOOK_DRAG_JS", 1)[1][:6000]
    assert "const EDGE = 0.25" in js, "the outer quarter of a frame is its gutter"
    assert "'swap' : 'into'" in js, "the body swaps two of a kind, or re-parents"
    assert "return 'before'" in js and "return 'after'" in js, \
        "an edge inserts into the seam on that side"
    css = open("main.py").read()
    assert ".carry-swap {" in css, "the body highlights"
    assert ".carry-before::after" in css, "the gutter grows a bar"


def test_a_full_page_placeholder_takes_a_drop_like_a_panel_does():
    """The author's ruling: the full-page placeholder behaves EXACTLY like
    the panel placeholder — click it, or drop an image on it.  That means a
    real uploader lying over the sheet (never display:none, which hides the
    drop target from the page's one drop path and its green highlight)."""
    src = open("gui/issue.py").read()
    sheet = src.split("def insert_sheet", 1)[1][:2000]
    assert "ui.upload(" in sheet, "a full page hosts a real uploader"
    assert "display: none" not in sheet, \
        "a hidden uploader cannot light up under a drag"
    assert "absolute inset-0 opacity-0" in sheet, \
        "the uploader lies over the whole sheet, exactly as a bare tile's does"
    lt = open("gui/light_table.py").read()
    assert ".insert-drop-sheet" in lt.split("const dropFaceFor", 1)[1][:400], \
        "the sheet itself wears the on-target highlight"


def test_the_add_circles_are_whole_centred_and_hover_only():
    """The author's three rules for the +: a FULL circle (a frame clips to
    its own border, so a circle straddling that border would be sliced in
    half), vertically centred on the side it belongs to, and shown only on
    the frame under the pointer."""
    css = open("main.py").read()
    block = css.split(".add-side {", 1)[1].split("body.book-carrying", 1)[0]
    assert "border-radius: 50%" in block, "a circle"
    assert "top: 50%" in block and "translateY(-50%)" in block, \
        "centred on the side, not offset off it"
    assert "left: 4px" in block and "right: 4px" in block, \
        "just INSIDE the edge — a frame clips to its border, so a straddling "\
        "circle would be cut in half"
    assert "opacity: 0;" in block, "invisible at rest"
    assert ".tile:hover > .add-side" in block and ".book-page:hover" in block, \
        "shown only on the frame under the pointer"
    assert ":not(:has(.tile:hover))" in block, \
        "a page stands down while the pointer is on one of its tiles"


def test_a_drop_aimed_at_the_gutter_finds_the_frame_beside_it():
    """THE BUG THE REAL GUTTER CREATED: the white channel between two
    panels belongs to the PAGE, so a drop aimed between them landed on a
    frame that could not take it and did nothing — and the gap is the one
    place that means 'between'.  A drop in a seam now reaches for the
    nearest frame that accepts it, and reads the pointer as outside it."""
    src = open("gui/issue.py").read()
    js = src.split("BOOK_DRAG_JS", 1)[1][:8000]
    assert "const nearest = (e)" in js, "a seam reaches for the nearest frame"
    assert "const REACH" in js, "and only within reach of one"
    assert "return nearest(e);" in js, "the fallback is wired into the landing"
    # outside the frame, the escape direction decides the side — whatever
    # the frame's own reading axis is
    assert "Math.abs(dx) >= Math.abs(dy) ? dx : dy" in js, \
        "which way the pointer escaped says which side it lands on"


# ---- striking, without spending a turn --------------------------------

def test_tearing_a_panel_out_never_asks_the_editor():
    """A delete is not a conversation.  The book's panel and scene strikes
    call the delete TOOL BODY directly — the cascades live there — instead
    of billing a round-trip to the Editor to reach the same function."""
    src = open("gui/issue.py").read()
    for what, helper in (('panel', '_strike_panel'), ('scene', '_strike_scene')):
        body = src.split(f"def {helper}(", 1)[1][:600]
        assert "from gui.strike import strike" in body, f"{what} strikes directly"
        assert "post_user_message" not in body, f"{what} spends no turn"
    # and no delete button in the book falls back to the conversation
    for label in ("Tear this panel out of the book",
                  "Tear this scene out of the book"):
        at = src.index(label)
        assert "post_user_message" not in src[at:at + 260], \
            f"'{label}' still routes through the Editor"


def test_the_panel_strike_really_files_it_in_the_wastebasket(storage):
    """The direct path must do everything the conversational one did: the
    panel leaves the scene, its page refs go with it, and it waits in the
    wastebasket."""
    import asyncio
    import json
    from types import SimpleNamespace
    from agentic.tools.deleter import delete_panel
    from schema import Panel
    from storage.trash import list_entries

    sc, ps = _scene_with_panels(storage, least=2)
    doomed = ps[-1]
    before = len(list_entries(str(storage.base_path)))

    # deleting the thing ON SCREEN pops the view, so the tool reads the
    # selection — the book stands on the issue, never on a panel
    state = SimpleNamespace(storage=storage, is_dirty=False, selection=[])
    result = asyncio.run(delete_panel.on_invoke_tool(
        SimpleNamespace(context=state),
        json.dumps({"series_id": WL, "issue_id": CARN,
                    "scene_id": sc.scene_id, "panel_id": doomed.panel_id})))
    assert str(result).startswith("Deleted"), result

    left = storage.read_all_objects(Panel, {"series_id": WL, "issue_id": CARN,
                                            "scene_id": sc.scene_id})
    assert doomed.panel_id not in [p.panel_id for p in left], "it left the scene"
    assert len(left) == len(ps) - 1
    assert len(list_entries(str(storage.base_path))) == before + 1, \
        "it waits in the wastebasket — the way back"
    assert [p.panel_number for p in sorted(left, key=lambda p: p.panel_number)] == \
        list(range(1, len(left) + 1)), \
        "the numbers close up behind it, exactly as a struck scene's do"
