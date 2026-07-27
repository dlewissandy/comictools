"""GROWING THE BOOK IN PLACE: a panel can open before/after any neighbor,
and a dropped image becomes a panel — plate laid, frame locked to the
image's own shape, description written from the picture."""
import os
from io import BytesIO
from types import SimpleNamespace

from PIL import Image

from schema import SceneModel, Panel, FrameLayout

WL, CARN = "wonders-of-the-witchlight", "witchlight-carnival"


def _first_scene_with_panels(storage):
    scenes = storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                      order_by="scene_number")
    for sc in scenes:
        ps = storage.read_all_objects(Panel, {"series_id": WL, "issue_id": CARN,
                                              "scene_id": sc.scene_id},
                                      order_by="panel_number")
        if len(ps) >= 2:
            return sc, ps
    raise AssertionError("fixture needs a scene with panels")


def test_insert_panel_before_and_after_renumbers_the_scene(storage):
    from gui.issue import insert_panel_beside
    sc, ps = _first_scene_with_panels(storage)
    anchor = ps[1]                       # a mid-scene neighbor
    n0 = len(ps)

    before = insert_panel_beside(storage, WL, CARN, sc.scene_id,
                                 anchor.panel_id, 0)
    after = insert_panel_beside(storage, WL, CARN, sc.scene_id,
                                anchor.panel_id, 1)
    assert before is not None and after is not None
    assert before.panel_id not in ('unassigned', anchor.panel_id), \
        "create_object minted a real id"

    fresh = storage.read_all_objects(Panel, {"series_id": WL, "issue_id": CARN,
                                             "scene_id": sc.scene_id},
                                     order_by="panel_number")
    assert len(fresh) == n0 + 2
    assert [p.panel_number for p in fresh] == list(range(1, n0 + 3)), \
        "numbering stays contiguous"
    order = [p.panel_id for p in fresh]
    ia = order.index(anchor.panel_id)
    assert order[ia - 1] == before.panel_id, "the new panel sits BEFORE its neighbor"
    assert order[ia + 1] == after.panel_id, "the new panel sits AFTER its neighbor"
    assert before.beat == '' and before.name == 'Unwritten panel', \
        "a bare panel whose script waits to be penciled in"
    assert before.aspect == anchor.aspect, "the neighbor lends its shape"


def test_missing_neighbor_adds_nothing(storage):
    from gui.issue import insert_panel_beside
    sc, ps = _first_scene_with_panels(storage)
    assert insert_panel_beside(storage, WL, CARN, sc.scene_id,
                               "no-such-panel", 1) is None
    fresh = storage.read_all_objects(Panel, {"series_id": WL, "issue_id": CARN,
                                             "scene_id": sc.scene_id})
    assert len(fresh) == len(ps)


def _bare_panel(storage):
    """A fresh placeholder to drop onto — added beside a real neighbor."""
    from gui.issue import insert_panel_beside
    sc, ps = _first_scene_with_panels(storage)
    return sc, insert_panel_beside(storage, WL, CARN, sc.scene_id,
                                   ps[0].panel_id, 1)


def _png_event(w, h, name):
    buf = BytesIO()
    Image.new("RGB", (w, h), (40, 60, 90)).save(buf, "PNG")
    buf.seek(0)
    return SimpleNamespace(content=buf, name=name, type="image/png")


def _sync_board(monkeypatch, name="Lantern Midway",
                description="A LANTERN-LIT MIDWAY at dusk.",
                beat="Edda steps onto the midway as the lanterns catch."):
    import helpers.render_queue as rq
    import helpers.generator as g
    monkeypatch.setattr(rq, "enqueue_renders",
                        lambda state, jobs, role=None: [a(j()) for _l, j, a in jobs])
    monkeypatch.setattr(g, "invoke_generate_api",
                        lambda prompt, **kw: SimpleNamespace(
                            name=name, beat=beat, description=description))


def test_dropped_image_dresses_the_placeholder(storage, monkeypatch):
    """The whole promise: the image lays as the light-table background
    plate, the frame takes the image's own shape and LOCKS, the panel
    names itself from the file, and the description is written from the
    picture (queued — the studio never freezes)."""
    import gui.issue as gi
    _sync_board(monkeypatch)
    sc, bare = _bare_panel(storage)
    ev = _png_event(1200, 700, "midway-at-dusk.png")     # wide
    notes = []
    out = gi.dress_panel_from_image(SimpleNamespace(is_dirty=False), storage,
                                    WL, CARN, sc.scene_id, bare.panel_id,
                                    ev, note=notes.append)
    assert out is not None
    fresh = storage.read_object(Panel, bare.primary_key)
    assert fresh.aspect == FrameLayout.LANDSCAPE, "the image's own shape"
    assert fresh.shape_locked, "…and the flow must honor it"
    assert fresh.name == "Lantern Midway", \
        "named from the PICTURE's content, not the file or the setting"
    plate = (fresh.figure_images or {}).get('background/plate')
    assert plate and os.path.exists(plate), "the picture lies on the table"
    assert fresh.image is None, "a plate is not a proof"
    assert fresh.description == "A LANTERN-LIT MIDWAY at dusk.", \
        "the brief was written from the picture"
    assert fresh.beat == "Edda steps onto the midway as the lanterns catch.", \
        "AND THE BEAT: a dropped panel with a brief but no beat reads as " \
        "blank in the book — the beat is the face a panel shows there"
    assert any("took the dropped image" in n for n in notes)
    assert any("named its panel" in n for n in notes)


def test_drop_never_clobbers_the_authors_words(storage, monkeypatch):
    """A drop dresses the ART; the author's name and description stand."""
    import gui.issue as gi
    _sync_board(monkeypatch, name="Machine Name", description="machine words",
                beat="machine beat")
    sc, bare = _bare_panel(storage)
    bare = storage.read_object(Panel, bare.primary_key)
    bare.name = "The Gatekeeper"
    bare.description = "Edda at the gate, lantern high."
    bare.beat = "Edda lifts the lantern."
    storage.update_object(bare)
    out = gi.dress_panel_from_image(SimpleNamespace(is_dirty=False), storage,
                                    WL, CARN, sc.scene_id, bare.panel_id,
                                    _png_event(700, 1200, "x.png"))
    fresh = storage.read_object(Panel, out.primary_key)
    assert fresh.name == "The Gatekeeper", "the author's name stands"
    assert fresh.description == "Edda at the gate, lantern high.", \
        "the author's brief is never clobbered"
    assert fresh.beat == "Edda lifts the lantern.", \
        "nor is the author's beat"
    assert fresh.aspect == FrameLayout.PORTRAIT and fresh.shape_locked, \
        "the ART side still dresses: shape taken from the image and locked"


def test_dropped_non_image_changes_nothing(storage):
    import gui.issue as gi
    sc, bare = _bare_panel(storage)
    ev = SimpleNamespace(content=BytesIO(b"not an image"), name="x.png",
                         type="image/png")
    notes = []
    out = gi.dress_panel_from_image(SimpleNamespace(is_dirty=False), storage,
                                    WL, CARN, sc.scene_id, bare.panel_id,
                                    ev, note=notes.append)
    assert out is None
    fresh = storage.read_object(Panel, bare.primary_key)
    assert not (fresh.figure_images or {}) and not fresh.shape_locked, \
        "the placeholder stands as it was"
    assert notes and "doesn't read as an image" in notes[0]


def test_bare_tiles_ride_the_one_drop_path(storage):
    """THE ONE DROP PATH: a bare tile hosts a REAL uploader (the same
    native machinery as every drop target) wired to dress_panel_from_image
    — no custom drop events anywhere in the app."""
    src = open("gui/issue.py").read()
    bare = src[src.index("if bare:"):src.index("if bare:") + 900]
    assert "ui.upload(" in bare and "dress_panel_from_image" in bare
    for f in ("gui/issue.py", "gui/create_asset.py", "gui/light_table.py", "main.py"):
        body = open(f).read()
        assert "panel_plate_drop" not in body, f"{f}: custom drop event survives"
        assert "emitAssetDrop" not in body, f"{f}: custom drop pipeline survives"

def test_layout_button_rides_the_cards_like_panels():
    """The layout button on scene and story cards is the SAME control the
    flow pages wear, in the SAME page-tools corner, opening the layout
    dialog; the masthead carries none; the story/scene toggle is retired;
    and the dialog's PAGES slider replaced the old size/density dial."""
    src = open("gui/issue.py").read()
    assert "Layout by scene" not in src, "the story/scene toggle is retired"
    assert "icon='tune'" not in src, "no layout button on the title bar"
    i = src.index("def layout_page_tools")
    helper = src[i:i + 800]
    assert "page-tools" in helper and "dashboard_customize" in helper, \
        "same button design, same corner as the flow pages"
    scene = src[src.index("def scene_sheet"):src.index("def open_layout_dialog(")]
    assert "layout_page_tools('scene'" in scene, "scene cards carry it"
    story = src[src.index("def story_sheet"):src.index("def save_insert_description")]
    assert "layout_page_tools('story'" in story, "story cards carry it"
    dlg = src[src.index("def open_layout_dialog_for"):src.index("def layout_page_tools")]
    assert "psl = ui.slider(min=0, max=12" in dlg, "the pages slider"
    assert "'density'" not in dlg, "…replaced the size dial outright"


def test_gui_verbs_send_directly_never_click_the_button():
    """post_user_message must call send() itself: mid-turn the Send button
    is DISABLED and a server-side click dies in the DOM — the wardrobe-drop
    'nothing happened' bug.  send() queues mid-turn messages, so the direct
    path is the one that always lands."""
    src = open("gui/messaging.py").read()
    assert "run_method('click')" not in src, "never click the (possibly disabled) button"
    import inspect
    import gui.messaging as gm
    body = inspect.getsource(gm.post_user_message)
    assert "send(state)" in body and "create_task" in body


def test_render_honors_the_laid_plate_over_the_setting(storage, mock_imaging, tmp_path):
    """THE TABLE'S PLATE RULES: a background the author laid on the light
    table IS the render's background reference — the scene's setting
    master never rides along to override it.  Lift the plate (eye off)
    and the setting master serves again."""
    from types import SimpleNamespace
    from schema import SceneModel, Setting
    from agentic.tools.imaging import render_panel_impl
    scenes = storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                      order_by="scene_number")
    sc = next(s for s in scenes if s.setting_id and storage.read_all_objects(
        Panel, {"series_id": WL, "issue_id": CARN, "scene_id": s.scene_id}))
    pnl = storage.read_all_objects(Panel, {"series_id": WL, "issue_id": CARN,
                                           "scene_id": sc.scene_id})[0]
    setting = storage.read_object(Setting, {"series_id": WL, "setting_id": sc.setting_id})
    # the setting HAS a master in this style, so exclusion is provable
    from helpers.masters import master_key
    mkey = master_key(sc.style_id, pnl.aspect)
    master = str(tmp_path / "master.png")
    Image.new("RGB", (600, 400), (10, 80, 10)).save(master)
    setting.images = {**(setting.images or {}), mkey: master}
    storage.update_object(setting)

    plate = str(tmp_path / "laid-plate.png")
    Image.new("RGB", (600, 400), (80, 10, 10)).save(plate)
    pnl.figure_images = {**(pnl.figure_images or {}), 'background/plate': plate}
    storage.update_object(pnl)

    st = SimpleNamespace(storage=storage, is_dirty=False, selection=[],
                         refresh_details=lambda: None)
    calls = mock_imaging
    render_panel_impl(st, WL, CARN, sc.scene_id, pnl.panel_id)
    _kind, _prompt, refs = calls[-1]
    assert plate in refs, "the laid plate rides as the background reference"
    assert master not in refs, "the setting master stands down"

    # eye OFF: the plate is lifted — the setting master serves again
    pnl = storage.read_object(Panel, pnl.primary_key)
    pnl.figure_blocking = {**(pnl.figure_blocking or {}), 'background': {'on': 0}}
    storage.update_object(pnl)
    render_panel_impl(st, WL, CARN, sc.scene_id, pnl.panel_id)
    _kind, _prompt, refs = calls[-1]
    fresh_setting = storage.read_object(Setting, {"series_id": WL,
                                                  "setting_id": sc.setting_id})
    setting_art = set((fresh_setting.images or {}).values()) | {master}
    assert plate not in refs, "the lifted plate stays lifted"
    assert setting_art & set(refs), "the setting's master serves again"


def test_mood_is_subordinated_to_the_rough(storage, mock_imaging, tmp_path):
    """A scene mood written for another backdrop ('carnival glow; teal
    lanterns') must never paint scenery over the author's laid plate — a
    roughed panel's prompt carries NO mood line at all, because image
    models paint the nouns a mood names no matter how sternly the sentence
    forbids it.  (The Brassic's-Demise-grew-carnival-lanterns bug, twice.)"""
    from types import SimpleNamespace
    from schema import SceneModel
    from agentic.tools.imaging import render_panel_impl
    scenes = storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                      order_by="scene_number")
    sc = next(s for s in scenes if storage.read_all_objects(
        Panel, {"series_id": WL, "issue_id": CARN, "scene_id": s.scene_id}))
    sc.mood = "Twilight hush broken by carnival glow; teal witchlight lanterns."
    storage.update_object(sc)
    pnl = storage.read_all_objects(Panel, {"series_id": WL, "issue_id": CARN,
                                           "scene_id": sc.scene_id})[0]
    plate = str(tmp_path / "swamp-plate.png")
    Image.new("RGB", (600, 400), (40, 60, 30)).save(plate)
    pnl.figure_images = {**(pnl.figure_images or {}), 'background/plate': plate}
    storage.update_object(pnl)

    st = SimpleNamespace(storage=storage, is_dirty=False, selection=[],
                         refresh_details=lambda: None)
    render_panel_impl(st, WL, CARN, sc.scene_id, pnl.panel_id)
    _kind, prompt, _refs = mock_imaging[-1]
    assert "carnival glow" not in prompt and "lantern" not in prompt.lower(), \
        "the mood's nouns never reach a roughed render"
    assert "Mood:" not in prompt, "the rough IS the mood"


def test_look_pencils_save_directly_never_hire_the_editor():
    """'What sets this look apart' and its siblings carry set_value — the
    pencil prefills the conversation box and Enter saves DIRECTLY (the
    90-second silent agent round-trip is retired for field rewrites)."""
    src = open("gui/variant.py").read()
    assert "set_value=_set_field('description')" in src
    assert "set_value=_set_field('attire')" in src
    el = open("gui/elements.py").read()
    i = el.index("_setter0 = attr.get(\"set_value\")")
    block = el[i:i + 1600]
    assert "_input_intercept" in block, "with a setter, the conversation is the modal"
    assert "post_user_message" not in block, "…and no agent is hired for it"


def test_a_panel_with_a_brief_but_no_beat_still_gets_one(storage, monkeypatch):
    """THE CONFUSION THIS FIXES: dropped panels ended up with a brief and
    NO beat, so they read as blank in the book — the beat is the face a
    panel shows at the BEATS altitude.  A drop onto a panel that already
    has a brief must still ask the picture for its beat."""
    import gui.issue as gi
    _sync_board(monkeypatch, name="Machine Name",
                description="machine brief", beat="Ezra freezes at the flap.")
    sc, bare = _bare_panel(storage)
    bare = storage.read_object(Panel, bare.primary_key)
    bare.name = "The Gatekeeper"
    bare.description = "Edda at the gate, lantern high."   # a brief, no beat
    bare.beat = ""
    storage.update_object(bare)

    out = gi.dress_panel_from_image(SimpleNamespace(is_dirty=False), storage,
                                    WL, CARN, sc.scene_id, bare.panel_id,
                                    _png_event(900, 900, "gate.png"))
    fresh = storage.read_object(Panel, out.primary_key)
    assert fresh.beat == "Ezra freezes at the flap.", \
        "the picture wrote the missing beat"
    assert fresh.description == "Edda at the gate, lantern high.", \
        "…and left the brief the author already had"


def test_the_panels_words_are_named_the_beat_and_the_brief():
    """One name per field, everywhere: a panel's short form is THE BEAT —
    it was called 'the script', which is what a STORY has, and that is
    where the confusion came from — and its long form is THE BRIEF.
    ('script' still means a story's or a scene's words, and still says so
    there; only the panel's label changed.)"""
    book = open("gui/issue.py").read()
    page = open("gui/panel.py").read()
    table = open("gui/light_table.py").read()

    assert 'markdown_field_editor(state, "beat", panel.beat)' in page, \
        "the panel page labels the field by its own name"
    assert "Edit the beat…" in book, "so does the tile menu"
    assert "the beat for panel" in book, "and so does the ask to the coauthor"

    # the old panel-level names are gone from every room
    for wrong, where in (
            ("Edit the script…", book),
            ("the script for panel", book),
            ('"script", panel.beat', page),
            ("pencil its script in", book),
            ("acetates from the script", book),
            ("rebuild from the script", book.lower()),
            ("from the script:", table),
            ("Write the script or visual description", table)):
        assert wrong not in where, f"the panel's words are still called a script: {wrong!r}"
