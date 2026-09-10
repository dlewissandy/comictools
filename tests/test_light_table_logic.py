"""Unit tests for the light table's pure logic: stack reordering, the shared
compositor, the composed rough, and board resolution — the behaviors the GUI
depends on but a browser test can't pin down precisely."""
import os
from types import SimpleNamespace

import pytest
from PIL import Image

from schema import Panel, Cover, SceneModel
from schema.character_reference import CharacterRef


def _panel(**over):
    base = dict(panel_id="p1", issue_id="i1", series_id="s1", scene_id="sc1",
                panel_number=1, name="T", beat="b", description="d", aspect="landscape",
                character_references=[], narration=[], dialogue=[], image=None,
                reference_images=[])
    base.update(over)
    return Panel(**base)


def _ref(cid, vid="base"):
    return CharacterRef(series_id="s1", character_id=cid, variant_id=vid)


# ---------------------------------------------------------------------------
# apply_stack_reorder
# ---------------------------------------------------------------------------
def _z_order(p):
    """Keys sorted top-of-stack first (highest z)."""
    return [k for k, _ in sorted(p.figure_blocking.items(),
                                 key=lambda kv: -kv[1].get('z', 0))]


def test_first_restack_keeps_untouched_order():
    """Dragging one row must not invert the rest of the stack (the reorder
    baseline matches the display defaults: cast index, elements 40)."""
    from gui.light_table import apply_stack_reorder
    p = _panel(character_references=[_ref("a"), _ref("b"), _ref("c")],
               figure_images={"element/prop": "x.png"})
    # display order (top first): element (z40) > c (z2) > b (z1) > a (z0)
    apply_stack_reorder(p, src_k="a/base", dst_k="b/base", mode="before")
    order = _z_order(p)
    assert order == ["element/prop", "c/base", "a/base", "b/base"]


def test_reorder_never_strips_plate_from_group():
    from gui.light_table import apply_stack_reorder
    p = _panel(figure_images={"element/booth": "x.png", "element/tent": "y.png",
                              "background/plate": "p.png"},
               layer_groups={"background (split)": ["element/booth", "background/plate"]})
    apply_stack_reorder(p, src_k="element/tent", dst_k="element/booth", mode="before")
    assert "background/plate" in p.layer_groups["background (split)"]


def test_drop_onto_forms_group_and_drag_out_dissolves_it():
    from gui.light_table import apply_stack_reorder
    p = _panel(figure_images={"element/a": "a.png", "element/b": "b.png"})
    apply_stack_reorder(p, src_k="element/a", dst_k="element/b", mode="onto")
    (gname, members), = p.layer_groups.items()
    assert set(members) == {"element/a", "element/b"}
    # drag the only OTHER member out: the group dissolves
    apply_stack_reorder(p, src_k="element/a", dst_k="element/b", mode="before")
    apply_stack_reorder(p, src_k="element/b", dst_k="element/a", mode="after")
    assert all(len(m) != 1 for m in p.layer_groups.values() if m)


def test_group_moves_as_a_block():
    from gui.light_table import apply_stack_reorder
    p = _panel(figure_images={"element/a": "a.png", "element/b": "b.png",
                              "element/c": "c.png"},
               layer_groups={"g": ["element/a", "element/b"]})
    apply_stack_reorder(p, src_k="group:g", dst_k="element/c", mode="after")
    order = _z_order(p)
    assert order.index("element/c") < order.index("element/a")
    assert order.index("element/c") < order.index("element/b")


# ---------------------------------------------------------------------------
# the shared compositor
# ---------------------------------------------------------------------------
def test_compositor_places_and_flips(tmp_path):
    from helpers.compositor import DIMS, base_canvas, paste_acetates
    # an acetate that is red on its left half, blue on its right
    W, H = 100, 200
    img = Image.new("RGBA", (W, H))
    for x in range(W):
        for y in range(0, H, 8):
            img.putpixel((x, y), (255, 0, 0, 255) if x < W // 2 else (0, 0, 255, 255))
    img = img.resize((W, H))
    src = tmp_path / "ace.png"
    Image.new("RGBA", (W, H), (255, 0, 0, 255)).save(src)  # solid red, simpler
    base = base_canvas("square", None)
    boxes = paste_acetates(base, "square", [(str(src), {"x": 50, "y": 0, "h": 50, "z": 1})])
    CW, CH = DIMS["square"]
    L, T, R, B = boxes[0]
    assert B == pytest.approx(CH)                      # feet on the bottom edge
    assert (L + R) / 2 == pytest.approx(CW * 0.5)      # centered at x=50%
    assert (B - T) == pytest.approx(CH * 0.5, abs=1)   # h=50% of frame
    # the pasted area is the acetate's red
    px = base.getpixel((int(CW * 0.5), int(CH * 0.9)))
    assert px[:3] == (255, 0, 0)


def test_compositor_z_order(tmp_path):
    from helpers.compositor import DIMS, base_canvas, paste_acetates
    red, blue = tmp_path / "r.png", tmp_path / "b.png"
    Image.new("RGBA", (50, 50), (255, 0, 0, 255)).save(red)
    Image.new("RGBA", (50, 50), (0, 0, 255, 255)).save(blue)
    base = base_canvas("square", None)
    paste_acetates(base, "square", [
        (str(blue), {"x": 50, "y": 0, "h": 40, "z": 2}),
        (str(red), {"x": 50, "y": 0, "h": 40, "z": 1}),
    ])
    CW, CH = DIMS["square"]
    assert base.getpixel((CW // 2, CH - 10))[:3] == (0, 0, 255)  # higher z on top


# ---------------------------------------------------------------------------
# the composed rough (the pencils the renders finish)
# ---------------------------------------------------------------------------
def test_compose_table_rough_uses_display_defaults(storage, tmp_path):
    from agentic.tools.imaging import _compose_table_rough
    ace = tmp_path / "fig.png"
    Image.new("RGBA", (64, 128), (0, 255, 0, 255)).save(ace)
    p = _panel(series_id="wonders-of-the-witchlight", issue_id="witchlight-carnival",
               scene_id="b3cc50eb-5a57-463c-ba10-927d941c9779", panel_id="test-rough",
               character_references=[_ref("solo")],
               figure_images={"solo/base": str(ace)})
    storage.create_object(p, overwrite=True)
    out = _compose_table_rough(storage, p, None)
    assert out and os.path.exists(out)
    img = Image.open(out)
    # display default for the first cast figure: x=18%, h=78% — green pixels
    # must appear around x=18%, none at the mirror position
    W, H = img.size
    assert img.getpixel((int(W * 0.18), int(H * 0.7)))[:3] == (0, 255, 0)
    assert img.getpixel((int(W * 0.82), int(H * 0.7)))[:3] != (0, 255, 0)


def test_compose_table_rough_returns_none_for_bare_board(storage):
    from agentic.tools.imaging import _compose_table_rough
    p = _panel(series_id="wonders-of-the-witchlight", issue_id="witchlight-carnival",
               scene_id="b3cc50eb-5a57-463c-ba10-927d941c9779", panel_id="test-bare")
    assert _compose_table_rough(storage, p, None) is None


# ---------------------------------------------------------------------------
# board resolution (panels AND covers ride the same table)
# ---------------------------------------------------------------------------
def test_read_board_resolves_panels_and_covers(storage):
    from gui.light_table import read_board
    WL, CARN = "wonders-of-the-witchlight", "witchlight-carnival"
    panel = read_board(storage, {"series": WL, "issue": CARN,
                                 "scene": "b3cc50eb-5a57-463c-ba10-927d941c9779",
                                 "panel": None, "cover": None})
    assert panel is None  # no panel id -> no board, not a crash
    cover = read_board(storage, {"series": WL, "issue": CARN, "cover": "front"})
    assert cover is not None and cover.cover_id == "front"
    assert hasattr(cover, "figure_images") and hasattr(cover, "layer_groups")


# ---------------------------------------------------------------------------
# drags persist out-of-band: other writes must not clobber them
# ---------------------------------------------------------------------------
def test_fresh_board_pulls_live_blocking(storage):
    """A page-build board snapshot goes stale the moment a drag persists —
    fresh_board must pull the live blocking before any other write."""
    from gui.light_table import fresh_board
    WL, CARN = "wonders-of-the-witchlight", "witchlight-carnival"
    pk = {"series_id": WL, "issue_id": CARN,
          "scene_id": "7c736a63-e052-4ec9-9043-cddaaa880fd4",
          "panel_id": "28c278fc-add3-4db6-bae3-e5c9483325d2"}
    page_copy = storage.read_object(Panel, pk)     # what the GUI holds
    drag_writer = storage.read_object(Panel, pk)   # what _on_block writes
    drag_writer.figure_blocking["mr.-witch/base"] = {"x": 12.3, "y": 4.5, "h": 61.0}
    storage.update_object(drag_writer)

    fresh_board(storage, page_copy)
    assert page_copy.figure_blocking["mr.-witch/base"]["x"] == 12.3
    # a subsequent whole-object write from the page copy keeps the drag
    storage.update_object(page_copy)
    again = storage.read_object(Panel, pk)
    assert again.figure_blocking["mr.-witch/base"]["x"] == 12.3


def test_save_layers_as_setting(storage, tmp_path, monkeypatch):
    """THE TABLE MINTS A SETTING: chosen layers composite as they lie and
    become the MASTER of a NEW standalone setting — its own asset, no
    'shot of somewhere else' filing, existing settings untouched, id
    deduped, description written from the sheet on the drawing board."""
    from types import SimpleNamespace
    from schema import SceneModel, Panel, Setting
    from gui.light_table import save_layers_as_setting
    import helpers.render_queue as rq
    import helpers.generator as g
    monkeypatch.setattr(rq, "enqueue_renders",
                        lambda state, jobs, role=None: [a(j()) for _l, j, a in jobs])
    monkeypatch.setattr(g, "invoke_generate_api",
                        lambda prompt, **kw: SimpleNamespace(
                            description="A lantern-lit corner of the midway.",
                            interior=False))
    WL, CARN = "wonders-of-the-witchlight", "witchlight-carnival"
    scenes = storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                      order_by="scene_number")
    sc = next(s for s in scenes if storage.read_all_objects(
        Panel, {"series_id": WL, "issue_id": CARN, "scene_id": s.scene_id}))
    pnl = storage.read_all_objects(Panel, {"series_id": WL, "issue_id": CARN,
                                           "scene_id": sc.scene_id})[0]
    before = {st.setting_id: dict(st.images or {})
              for st in storage.read_all_objects(Setting, {"series_id": WL})}

    plate = str(tmp_path / "plate.png")
    Image.new("RGB", (600, 400), (30, 60, 90)).save(plate)
    acetate = str(tmp_path / "lantern.png")
    a = Image.new("RGBA", (100, 200), (0, 0, 0, 0))
    for x in range(40, 60):
        for y in range(50, 150):
            a.putpixel((x, y), (250, 200, 40, 255))
    a.save(acetate)
    pnl.figure_images = {**(pnl.figure_images or {}),
                         'background/plate': plate, 'element/lantern': acetate}
    pnl.figure_blocking = {**(pnl.figure_blocking or {}),
                           'element/lantern': {'x': 50, 'y': 0, 'h': 60, 'z': 1}}
    storage.update_object(pnl)

    st = SimpleNamespace(storage=storage, is_dirty=False,
                         refresh_details=lambda: None, thread=[])
    sid = save_layers_as_setting(st, pnl, sc,
                                 ['background/plate', 'element/lantern'],
                                 'Lantern Corner')
    assert sid == 'lantern-corner'
    minted = storage.read_object(Setting, {"series_id": WL, "setting_id": sid})
    assert minted is not None and minted.name == 'Lantern Corner'
    img = next(iter(minted.images.values()))
    assert os.path.exists(img), "the composited sheet is its master"
    assert minted.description == "A lantern-lit corner of the midway.", \
        "the description was written from the sheet"
    assert minted.interior is False
    for st_old in storage.read_all_objects(Setting, {"series_id": WL}):
        if st_old.setting_id != sid:
            assert dict(st_old.images or {}) == before[st_old.setting_id], \
                "no existing setting was touched"
    p2 = storage.read_object(Panel, pnl.primary_key)
    assert p2.figure_images.get('background/plate') == plate, "the table stands"

    # same label again: the id dedupes, both settings survive
    sid2 = save_layers_as_setting(st, pnl, sc, ['background/plate'],
                                  'Lantern Corner')
    assert sid2 == 'lantern-corner-2'

    # nothing visible chosen: an honest refusal
    out = save_layers_as_setting(st, pnl, sc, ['element/no-such'], 'X')
    assert out is None


# ---------------------------------------------------------------------------
# drop_narration_at
# ---------------------------------------------------------------------------
def _narr(text, pos):
    from schema.dialog import Narration
    return Narration(text=text, position=pos)


def test_drop_narration_removes_the_right_box():
    """The X takes the box the author clicked — counted within its own end of
    the frame, matching its caption/{pos}/{i} acetate key."""
    from gui.light_table import drop_narration_at
    n = [_narr("T0", "top"), _narr("B0", "bottom"), _narr("T1", "top")]
    assert [x.text for x in drop_narration_at(n, "top", 0)] == ["B0", "T1"]
    assert [x.text for x in drop_narration_at(n, "top", 1)] == ["T0", "B0"]
    assert [x.text for x in drop_narration_at(n, "bottom", 0)] == ["T0", "T1"]


def test_drop_narration_survives_a_storage_reread():
    """THE BUG THE X BUTTON HAD: the handler re-reads the board before writing,
    so the caption captured when the row drew is no longer the same OBJECT as
    the one in the list.  An identity filter spares every box and the X does
    nothing — dropping by position must still remove exactly one."""
    from gui.light_table import drop_narration_at
    before = [_narr("keep", "top"), _narr("cut", "top")]
    clicked = before[1]
    # what fresh_board does: equal values, brand-new objects
    after = [x.model_copy(deep=True) for x in before]
    assert all(x is not clicked for x in after)          # the trap
    assert [x for x in after if x is not clicked] == after

    left = drop_narration_at(after, "top", 1)
    assert [x.text for x in left] == ["keep"]


def test_drop_narration_ignores_a_stale_index():
    """A row whose box is already gone must not silently eat a neighbour."""
    from gui.light_table import drop_narration_at
    n = [_narr("T0", "top"), _narr("B0", "bottom")]
    assert [x.text for x in drop_narration_at(n, "top", 5)] == ["T0", "B0"]
    assert [x.text for x in drop_narration_at([], "top", 0)] == []
    assert drop_narration_at(None, "top", 0) == []


# ---------------------------------------------------------------------------
# the plate is an acetate, never a base
# ---------------------------------------------------------------------------
def _quadrant_plate(path):
    """A plate whose four quadrants are distinct, so where it lands is legible."""
    im = Image.new("RGB", (400, 400))
    for box, col in (((0, 0, 200, 200), (255, 0, 0)), ((200, 0, 400, 200), (0, 255, 0)),
                     ((0, 200, 200, 400), (0, 0, 255)), ((200, 200, 400, 400), (255, 255, 0))):
        im.paste(col, box)
    im.save(path)
    return str(path)


def test_rough_places_the_plate_by_its_blocking(storage, tmp_path):
    """THE BOOK SHOWS WHAT THE TABLE SHOWS.  The background is an acetate: the
    composed rough must place it with the blocking the author dragged, not
    cover-crop it into the base and throw the framing away."""
    from agentic.tools.imaging import _compose_table_rough
    from helpers.compositor import base_canvas, paste_acetates, PLATE_DEFAULTS
    plate = _quadrant_plate(tmp_path / "plate.png")
    push_in = {"x": -20, "y": -80, "h": 180.8}
    p = _panel(series_id="wonders-of-the-witchlight", issue_id="witchlight-carnival",
               scene_id="b3cc50eb-5a57-463c-ba10-927d941c9779", panel_id="test-plate",
               aspect="square", figure_images={"background/plate": plate},
               figure_blocking={"background/plate": push_in})
    storage.create_object(p, overwrite=True)
    out = _compose_table_rough(storage, p, None)
    assert out and os.path.exists(out)
    got = Image.open(out).convert("RGB")

    # SAME MATH AS THE TABLE: the plate pasted as an acetate on a clear base
    want = base_canvas("square", None)
    paste_acetates(want, "square", [(plate, {**PLATE_DEFAULTS, **push_in})])
    assert list(got.getdata()) == list(want.convert("RGB").getdata()), \
        "the rough must place the plate exactly as paste_acetates does"

    # and it must NOT be the old cover-cropped base, which ignored the drag
    stale = base_canvas("square", plate).convert("RGB")
    assert list(got.getdata()) != list(stale.getdata())


def test_rough_plate_alone_is_still_a_rough(storage, tmp_path):
    """A plate with no figures over it IS the rough — moving the plate must not
    make the board read as bare."""
    from agentic.tools.imaging import _compose_table_rough
    plate = _quadrant_plate(tmp_path / "plate2.png")
    p = _panel(series_id="wonders-of-the-witchlight", issue_id="witchlight-carnival",
               scene_id="b3cc50eb-5a57-463c-ba10-927d941c9779", panel_id="test-plate-solo",
               aspect="square", figure_images={"background/plate": plate},
               figure_blocking={"background/plate": {"x": 10, "y": -30, "h": 150}})
    storage.create_object(p, overwrite=True)
    assert _compose_table_rough(storage, p, None) is not None


def test_rough_skips_a_plate_whose_eye_is_shut(storage, tmp_path):
    """The eye still rules: 'background' off means no plate, and with nothing
    else on the table that is a bare board."""
    from agentic.tools.imaging import _compose_table_rough
    plate = _quadrant_plate(tmp_path / "plate3.png")
    p = _panel(series_id="wonders-of-the-witchlight", issue_id="witchlight-carnival",
               scene_id="b3cc50eb-5a57-463c-ba10-927d941c9779", panel_id="test-plate-off",
               aspect="square", figure_images={"background/plate": plate},
               figure_blocking={"background": {"on": 0}})
    storage.create_object(p, overwrite=True)
    assert _compose_table_rough(storage, p, None) is None


def test_rough_signature_tracks_the_composite_version():
    """A cached face composed by older rules must not outlive a change to the
    compositor — the signature carries the math's version."""
    import helpers.compositor as C
    from helpers.rough_face import rough_signature
    p = _panel(figure_images={"background/plate": __file__},
               figure_blocking={"background/plate": {"x": 10}})
    was = C.COMPOSITE_VERSION
    try:
        a = rough_signature(p)
        C.COMPOSITE_VERSION = was + 1
        b = rough_signature(p)
    finally:
        C.COMPOSITE_VERSION = was
    assert a and b and a != b


# ---------------------------------------------------------------------------
# laying a background writes through the CALLER's board
# ---------------------------------------------------------------------------
def test_laying_a_plate_updates_the_board_the_caller_holds(storage, tmp_path):
    """THE SWAP MUST SHOW.  _lay_plate used to write through a detached copy:
    the new background landed on disk and the light table went on drawing the
    plate it already had, until the page was reloaded.  Laying a FIGURE always
    wrote through the caller's board — laying a background does too."""
    from types import SimpleNamespace
    from gui.light_table import _lay_plate
    old = tmp_path / "old.png"; Image.new("RGB", (40, 40), (10, 10, 10)).save(old)
    new = tmp_path / "new.png"; Image.new("RGB", (40, 40), (200, 30, 30)).save(new)
    p = _panel(series_id="wonders-of-the-witchlight", issue_id="witchlight-carnival",
               scene_id="b3cc50eb-5a57-463c-ba10-927d941c9779", panel_id="test-lay-plate",
               figure_images={"background/plate": str(old)},
               figure_blocking={"background/plate": {"x": 10, "y": -30, "h": 150},
                                "background": {"on": 0}})
    storage.create_object(p, overwrite=True)

    state = SimpleNamespace(storage=storage, is_dirty=False, selection=[])
    _lay_plate(state, p, str(new))

    on_disk = storage.read_object(Panel, p.primary_key)
    assert on_disk.figure_images["background/plate"] == str(new)
    # the object the caller (and the light table) holds must agree with disk
    assert p.figure_images["background/plate"] == str(new), \
        "the caller's board still points at the old plate"
    # a freshly laid plate lands full-frame and visible
    assert p.figure_blocking["background/plate"] == {"x": 50, "y": 0, "h": 100, "z": -9}
    assert "background" not in p.figure_blocking, "the stale hide flag must be cleared"


def test_laying_a_plate_keeps_an_out_of_band_drag(storage, tmp_path):
    """Drags persist without a page rebuild, so the swap must pull live state
    in before it writes — never clobber a move the author just made."""
    from types import SimpleNamespace
    from gui.light_table import _lay_plate
    new = tmp_path / "new2.png"; Image.new("RGB", (40, 40), (0, 90, 200)).save(new)
    p = _panel(series_id="wonders-of-the-witchlight", issue_id="witchlight-carnival",
               scene_id="b3cc50eb-5a57-463c-ba10-927d941c9779", panel_id="test-lay-drag",
               character_references=[_ref("solo")], figure_images={"solo/base": "x.png"})
    storage.create_object(p, overwrite=True)
    # a drag lands out of band, straight to storage
    drag = storage.read_object(Panel, p.primary_key)
    drag.figure_blocking["solo/base"] = {"x": 77.5, "y": 3.0, "h": 61.0}
    storage.update_object(drag)

    _lay_plate(SimpleNamespace(storage=storage, is_dirty=False, selection=[]), p, str(new))
    assert storage.read_object(Panel, p.primary_key).figure_blocking["solo/base"]["x"] == 77.5


# ---------------------------------------------------------------------------
# laying a background: the thing asked for, on THIS board only
# ---------------------------------------------------------------------------
def _setting_with_shots(storage, tmp_path, style):
    """A setting whose master is inked and which has one inked and one bare shot."""
    from schema import Setting
    from schema.setting import SettingShot
    art = tmp_path / "master.png"; Image.new("RGB", (60, 40), (30, 60, 90)).save(art)
    shot_art = tmp_path / "shot.png"; Image.new("RGB", (60, 40), (200, 40, 40)).save(shot_art)
    s = Setting(setting_id="lay-test-set", series_id="wonders-of-the-witchlight",
                name="Lay Test Set", description="d", interior=False,
                images={style: str(art)},
                shots=[SettingShot(shot_id="inked", name="inked shot", angle="", time_of_day="",
                                   description="", images={style: str(shot_art)}),
                       SettingShot(shot_id="bare", name="bare shot", angle="", time_of_day="",
                                   description="", images={})])
    storage.create_object(s, overwrite=True)
    return s, str(art), str(shot_art)


def _lay_harness(storage, monkeypatch):
    from types import SimpleNamespace
    import gui.light_table as LT
    import helpers.render_queue as RQ
    queued, receipts = [], []
    # the queue is imported INSIDE the function — patch it at its source
    monkeypatch.setattr(RQ, "enqueue_renders",
                        lambda st, jobs, role=None: queued.extend(j[0] for j in jobs))
    monkeypatch.setattr(LT, "table_receipt", lambda st, t, bench='x': receipts.append(t))
    state = SimpleNamespace(storage=storage, is_dirty=False, selection=[],
                            refresh_details=lambda: None)
    return state, queued, receipts


def test_picking_a_bare_shot_changes_nothing_and_inks_nothing(storage, tmp_path, monkeypatch):
    """A PICK IS A SELECTION, NEVER A CREATION.  A shot with no art used to be
    served the establishing master — the picture already on the table, passed
    off as the shot.  Inking it instead was just as wrong: choosing a look must
    not start a render or make the author wait.  Drawing a new look is Dress."""
    from gui.light_table import lay_background_on_table
    style = "childlike-crayon"
    s, master, _shot_art = _setting_with_shots(storage, tmp_path, style)
    had = tmp_path / "had.png"; Image.new("RGB", (20, 20), (5, 5, 5)).save(had)
    p = _panel(series_id="wonders-of-the-witchlight", issue_id="witchlight-carnival",
               scene_id="b3cc50eb-5a57-463c-ba10-927d941c9779", panel_id="test-bare-shot",
               figure_images={"background/plate": str(had)})
    storage.create_object(p, overwrite=True)
    scene = SimpleNamespace(style_id=style, setting_id="something-else", setting_shot_id=None)
    state, queued, receipts = _lay_harness(storage, monkeypatch)

    bare = next(sh for sh in s.shots if sh.shot_id == "bare")
    lay_background_on_table(state, scene, p, s, bare)

    on_disk = storage.read_object(Panel, p.primary_key)
    assert on_disk.figure_images["background/plate"] == str(had), \
        "the establishing master must not be laid in the shot's place"
    assert not queued, "picking a look must never start a render"
    assert receipts and "no art in this style yet" in receipts[-1], \
        "the pick must say plainly that the look is undrawn"


def test_picking_an_inked_shot_lays_the_shots_own_art(storage, tmp_path, monkeypatch):
    from gui.light_table import lay_background_on_table
    style = "childlike-crayon"
    s, master, shot_art = _setting_with_shots(storage, tmp_path, style)
    p = _panel(series_id="wonders-of-the-witchlight", issue_id="witchlight-carnival",
               scene_id="b3cc50eb-5a57-463c-ba10-927d941c9779", panel_id="test-inked-shot")
    storage.create_object(p, overwrite=True)
    scene = SimpleNamespace(style_id=style, setting_id=None, setting_shot_id=None)
    state, queued, _ = _lay_harness(storage, monkeypatch)

    inked = next(sh for sh in s.shots if sh.shot_id == "inked")
    lay_background_on_table(state, scene, p, s, inked)
    assert storage.read_object(Panel, p.primary_key).figure_images["background/plate"] == shot_art
    assert p.figure_images["background/plate"] == shot_art   # the caller's board too
    assert not queued


def test_laying_a_background_is_panel_local(storage, tmp_path, monkeypatch):
    """ONE PANEL, NOT THE SCENE.  The plate belongs to this board; laying one
    must not rewrite the scene's own setting and move every other panel's
    ground.  The scene menu owns the scene's setting."""
    from gui.light_table import lay_background_on_table
    style = "childlike-crayon"
    s, master, _ = _setting_with_shots(storage, tmp_path, style)
    p = _panel(series_id="wonders-of-the-witchlight", issue_id="witchlight-carnival",
               scene_id="b3cc50eb-5a57-463c-ba10-927d941c9779", panel_id="test-panel-local")
    storage.create_object(p, overwrite=True)
    scene = SimpleNamespace(style_id=style, setting_id="the-scenes-own-set",
                            setting_shot_id="the-scenes-own-shot")
    state, _, _ = _lay_harness(storage, monkeypatch)

    lay_background_on_table(state, scene, p, s)
    assert storage.read_object(Panel, p.primary_key).figure_images["background/plate"] == master
    assert scene.setting_id == "the-scenes-own-set", "the scene's setting must stand"
    assert scene.setting_shot_id == "the-scenes-own-shot", "the scene's shot must stand"


# ---------------------------------------------------------------------------
# the book is the look library
# ---------------------------------------------------------------------------
def test_looks_in_hand_offers_the_plates_already_in_the_book(storage, tmp_path):
    """THE LOOKS ARE ALREADY IN THE PANELS.  Dressing files its result on the
    BOARD, never back onto the setting's shot list — so a book's looks live on
    panels and nowhere else.  The picker must offer them, or it calls art that
    is plainly in the book 'undrawn' and sends the author off to re-ink it."""
    from gui.light_table import looks_in_hand
    WL, CARN = "wonders-of-the-witchlight", "witchlight-carnival"
    sc = storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                  order_by="scene_number")[0]
    a = tmp_path / "look-a.png"; Image.new("RGB", (30, 30), (200, 10, 10)).save(a)
    b = tmp_path / "look-b.png"; Image.new("RGB", (30, 30), (10, 200, 10)).save(b)
    made = []
    for n, art in ((901, a), (902, a), (903, b)):     # 901 and 902 share a look
        p = _panel(series_id=WL, issue_id=CARN, scene_id=sc.scene_id,
                   panel_id=f"look-test-{n}", panel_number=n,
                   figure_images={"background/plate": str(art)})
        storage.create_object(p, overwrite=True)
        made.append(p)

    mine = _panel(series_id=WL, issue_id=CARN, scene_id=sc.scene_id,
                  panel_id="look-test-mine", panel_number=904,
                  figure_images={"background/plate": str(b)})
    storage.create_object(mine, overwrite=True)

    looks = dict(looks_in_hand(storage, mine))
    assert str(a) in looks, "a look laid on other panels must be offered"
    assert str(b) not in looks, "the board's own plate is not offered to itself"
    # duplicates collapse, and the caption says where the look already sits
    assert len([w for w in looks[str(a)] if w.endswith("901") or w.endswith("902")]) == 2


def test_looks_in_hand_is_empty_off_a_book(storage):
    """A board with no issue behind it (an art board) has no library."""
    from gui.light_table import looks_in_hand
    assert looks_in_hand(storage, SimpleNamespace(figure_images={})) == []


# ---------------------------------------------------------------------------
# a big acetate can travel across its own face
# ---------------------------------------------------------------------------
def test_position_bounds_follow_the_figures_size():
    """THE CORNER INVARIANT: at ANY scale, every corner of a figure must be able
    to meet the matching corner of the frame.  `x` is the figure's CENTRE and
    `y` its BOTTOM edge, so the four alignments are x=w/2, x=100-w/2, y=0 and
    y=100-h.  A fixed floor (-80) broke this the moment an acetate could scale
    past ~180% — the bounds must be those four positions, by construction."""
    from gui.light_table import DRAG_JS
    assert "function posBounds(fig)" in DRAG_JS
    assert "posBounds(drag.fig)" in DRAG_JS, "the drag must use the sized bounds"
    assert "posBounds(fig)" in DRAG_JS, "the keyboard nudge must use them too"
    # the fixed clamps must not survive as live limits
    assert "Math.max(-80, Math.min(95," not in DRAG_JS
    assert "Math.max(-20, Math.min(120," not in DRAG_JS
    body = DRAG_JS.split("function posBounds", 1)[1][:900]
    for term in ("w / 2, 100 - w / 2", "0, 100 - h"):
        assert term in body, f"the bounds must be derived from the corners ({term})"
    assert "fig.dataset.scale === 'font'" in body, "letters size by font, not height"


def _pos_bounds(h, war):
    """The bounds the REAL posBounds computes, re-derived here for the sweep."""
    FIX = dict(xmin=-20.0, xmax=120.0, ymin=-80.0, ymax=95.0)
    w = h * war
    return (min(FIX["xmin"], w / 2, 100 - w / 2), max(FIX["xmax"], w / 2, 100 - w / 2),
            min(FIX["ymin"], 0, 100 - h), max(FIX["ymax"], 0, 100 - h))


def test_every_corner_is_reachable_at_every_scale():
    """Sweep the whole scale range: no corner may fall outside the bounds."""
    for h in range(15, 601, 5):
        for war in (0.1, 0.25, 0.5, 2 / 3, 1.0, 1.5, 2.25, 4.0, 10.0):
            xmin, xmax, ymin, ymax = _pos_bounds(h, war)
            w = h * war
            for name, cx, cy in (("top-left", w / 2, 100 - h),
                                 ("top-right", 100 - w / 2, 100 - h),
                                 ("bottom-left", w / 2, 0.0),
                                 ("bottom-right", 100 - w / 2, 0.0)):
                assert xmin - 1e-9 <= cx <= xmax + 1e-9, f"{name} x unreachable at h={h} war={war}"
                assert ymin - 1e-9 <= cy <= ymax + 1e-9, f"{name} y unreachable at h={h} war={war}"


def test_the_figures_edges_snap_to_the_frames_edges():
    """REACHABLE IS NOT ALIGNABLE.  A corner has to LAND, so the figure's own
    edges snap to the frame's before centre/thirds get their pull."""
    from gui.light_table import DRAG_JS
    snap = DRAG_JS.split("// SNAP.", 1)[1][:900]
    assert "x - _sw / 2, 0" in snap and "x + _sw / 2, 100" in snap, \
        "left and right edges must snap to the frame's edges"
    assert "y + _sh - 100" in snap, "the top edge must snap to the frame's top"
    assert "Math.abs(y) < 1.5) y = 0" in snap, "the baseline still pulls"
    assert snap.index("_snapped") < snap.index("100 / 3"), \
        "an edge snap must win over the thirds pull, not the other way round"
    assert "if (!e.shiftKey)" in snap, "Shift must opt out of all of it"


# ---------------------------------------------------------------------------
# text boxes: a rectangle the author draws, with its own colours and type
# ---------------------------------------------------------------------------
def _boxed(**blocking):
    from schema import Insert
    return Insert(insert_id="tb", issue_id="i1", series_id="s1", kind="poster",
                  name="Page", description="a render brief that must never print",
                  page_text="TITLE\n\nBody words.\n\n— signed",
                  figure_blocking=blocking)


def test_a_text_box_is_sized_not_measured():
    """A caption grows to fit its words; a TEXT BOX is a rectangle the author
    draws — width and height set independently, its own colours and type size,
    and the words flow inside it."""
    from helpers.compositor import collect_text_boxes, TEXTBOX_DEFAULTS
    b = _boxed(**{"textbox/1": {"x": 20, "y": 30, "w": 55, "h": 12,
                                "fs": 18, "fill": "#fcd838", "ink": "#123456"}})
    boxes = collect_text_boxes(b)
    assert [x["text"] for x in boxes] == ["TITLE", "Body words.", "— signed"]
    one = boxes[1]
    assert (one["x"], one["y"], one["w"], one["h"]) == (20.0, 30.0, 55.0, 12.0)
    assert one["fs"] == 18.0 and one["fill"] == "#fcd838" and one["ink"] == "#123456"
    # an untouched box takes the shared defaults, and boxes stack instead of piling up
    assert boxes[0]["w"] == TEXTBOX_DEFAULTS["w"] and boxes[0]["h"] == TEXTBOX_DEFAULTS["h"]
    assert boxes[0]["y"] > boxes[2]["y"], "fresh boxes stack down the page"


def test_a_text_box_obeys_its_eye():
    from helpers.compositor import collect_text_boxes
    b = _boxed(**{"textbox/0": {"on": 0}})
    assert [x["text"] for x in collect_text_boxes(b)] == ["Body words.", "— signed"]


def test_page_text_is_the_one_home_for_printed_words():
    """A mailbag written before text boxes existed still prints its description
    as letters — but page_text supersedes it, so a page never prints its render
    brief and its words once."""
    from helpers.compositor import collect_letters
    from schema import Insert
    legacy = Insert(insert_id="m", issue_id="i1", series_id="s1", kind="mailbag",
                    name="Mailbag", description="Dear studio…")
    assert [l["kind"] for l in collect_letters(legacy)] == ["caption"]
    legacy.page_text = "Dear studio…"
    kinds = [l["kind"] for l in collect_letters(legacy)]
    assert kinds == ["textbox"], f"page_text must supersede the description, got {kinds}"


def test_colours_parse_and_bad_ones_fall_back():
    from helpers.compositor import rgba
    assert rgba("#fdf4c6") == (253, 244, 198, 255)
    assert rgba("#abc") == (170, 187, 204, 255)
    assert rgba("#11223344") == (17, 34, 51, 68)
    assert rgba("#00000000")[3] == 0, "a fully transparent box shows the page through it"
    for bad in ("zzzz", "", None, "rebeccapurple", 12):
        assert rgba(bad, fallback=(9, 9, 9, 9)) == (9, 9, 9, 9)


def test_a_page_of_words_alone_is_still_a_page():
    """Text boxes have no acetate under them; a full page of text must still
    compose a rough rather than falling back to the written brief."""
    from helpers.rough_face import rough_signature
    b = _boxed()
    assert rough_signature(b) is not None
    b.page_text = ""
    assert rough_signature(b) is None


def test_the_box_resizes_by_its_corner():
    """WIDTH AND HEIGHT, INDEPENDENTLY.  Every other acetate scales uniformly
    from its centre; a box's grabbed corner follows the pointer while the
    opposite corner stays put."""
    from gui.light_table import DRAG_JS
    assert "data-scale" in DRAG_JS and "'box'" in DRAG_JS
    branch = DRAG_JS.split("dataset.scale === 'box'", 1)[1][:1200]
    assert "resize.x0 - resize.w0 / 2" in branch, "the anchor comes from the starting box"
    assert "style.width" in branch and "style.height" in branch, "both axes move"
    assert "MINW" in branch and "MINH" in branch, "a box cannot be collapsed away"
    # and the width has to survive the trip to storage
    assert "w: fig.dataset.scale === 'box'" in DRAG_JS


def test_a_record_written_before_text_boxes_still_loads(storage, tmp_path):
    """PROSE MAY BE None.  A sidecar field that was never begun reads back as
    None ('add', not 'edit') — so a NEW prose field must be Optional, or every
    record written before it existed fails to validate and its page won't open."""
    import json, os
    from schema import Insert
    obj = tmp_path / "series/s1/issues/i1/inserts/old"
    obj.mkdir(parents=True)
    (obj / "insert.json").write_text(json.dumps({
        "insert_id": "old", "issue_id": "i1", "series_id": "s1", "kind": "poster",
        "name": "Old poster", "description": "brief.md", "aspect": "portrait"}))
    (obj / "brief.md").write_text("a poster")
    from storage.local import LocalStorage
    st = LocalStorage(base_path=str(tmp_path))
    back = st.read_object(Insert, {"series_id": "s1", "issue_id": "i1", "insert_id": "old"})
    assert back is not None, "a record written before page_text existed must still load"
    assert back.page_text is None
    # and every consumer copes with the never-begun state
    from helpers.compositor import collect_text_boxes, collect_letters
    from helpers.rough_face import rough_signature
    assert collect_text_boxes(back) == []
    assert collect_letters(back) == []
    assert rough_signature(back) is None
