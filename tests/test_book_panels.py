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


def test_dropped_image_becomes_a_locked_panel_with_plate_and_words(storage, monkeypatch):
    """The whole promise: panel after the neighbor, image as the light-table
    background plate, aspect read off the image and LOCKED, description
    generated from the picture (queued — the studio never freezes)."""
    import gui.issue as gi
    import helpers.render_queue as rq
    import helpers.generator as g

    # the drawing board runs synchronously here; the describer is canned
    monkeypatch.setattr(rq, "enqueue_renders",
                        lambda state, jobs, role=None: [a(j()) for _l, j, a in jobs])
    monkeypatch.setattr(g, "invoke_generate_api",
                        lambda prompt, **kw: "A LANTERN-LIT MIDWAY at dusk.")

    sc, ps = _first_scene_with_panels(storage)
    anchor = ps[0]
    buf = BytesIO()
    Image.new("RGB", (1200, 700), (40, 60, 90)).save(buf, "PNG")   # wide
    buf.seek(0)
    ev = SimpleNamespace(content=buf, name="midway-at-dusk.png", type="image/png")
    notes = []
    state = SimpleNamespace(is_dirty=False)

    new = gi.panel_from_dropped_image(state, storage, WL, CARN, sc.scene_id,
                                      anchor.panel_id, ev, note=notes.append)
    assert new is not None
    fresh = storage.read_object(Panel, new.primary_key)
    assert fresh.panel_number == anchor.panel_number + 1, "lands right after"
    assert fresh.aspect == FrameLayout.LANDSCAPE, "the image's own shape"
    assert fresh.shape_locked, "…and the flow must honor it"
    assert fresh.name == "midway at dusk", "named from the file"
    plate = (fresh.figure_images or {}).get('background/plate')
    assert plate and os.path.exists(plate), "the picture lies on the table"
    assert fresh.image is None, "a plate is not a proof"
    assert fresh.description == "A LANTERN-LIT MIDWAY at dusk.", \
        "the words were written from the picture"
    assert any("dropped image became panel" in n for n in notes)


def test_dropped_non_image_adds_nothing(storage):
    import gui.issue as gi
    sc, ps = _first_scene_with_panels(storage)
    ev = SimpleNamespace(content=BytesIO(b"not an image"), name="x.png",
                         type="image/png")
    notes = []
    out = gi.panel_from_dropped_image(SimpleNamespace(is_dirty=False), storage,
                                      WL, CARN, sc.scene_id, ps[0].panel_id,
                                      ev, note=notes.append)
    assert out is None
    fresh = storage.read_all_objects(Panel, {"series_id": WL, "issue_id": CARN,
                                             "scene_id": sc.scene_id})
    assert len(fresh) == len(ps), "nothing was added"
    assert notes and "doesn't read as an image" in notes[0]


def test_image_intercept_routes_a_paste_or_drop_into_a_panel(storage, monkeypatch):
    """THE CONVERSATION IS THE MODAL, for pictures too: with the one-shot
    intercept armed (the tile's 'Add a panel from an image…'), the next
    image handed to the studio — pasted anywhere or dropped on the
    conversation box — becomes the panel, and the intercept disarms."""
    import base64
    import gui.issue as gi
    import helpers.render_queue as rq
    import helpers.generator as g
    from gui.light_table import handle_clipboard_image

    monkeypatch.setattr(rq, "enqueue_renders",
                        lambda state, jobs, role=None: [a(j()) for _l, j, a in jobs])
    monkeypatch.setattr(g, "invoke_generate_api",
                        lambda prompt, **kw: "Tall banners over the gate.")

    sc, ps = _first_scene_with_panels(storage)
    anchor = ps[0]
    state = SimpleNamespace(is_dirty=False, storage=storage)
    notes = []

    def _handler(ev):
        gi.panel_from_dropped_image(state, storage, WL, CARN, sc.scene_id,
                                    anchor.panel_id, ev, note=notes.append)
    state._image_intercept = ('a new panel after this one', _handler)

    buf = BytesIO()
    Image.new("RGB", (700, 1200), (20, 20, 60)).save(buf, "PNG")   # tall
    data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    handle_clipboard_image(state, {"data": data_url, "mime": "image/png",
                                   "name": "gate-banners.png"})

    assert state._image_intercept is None, "the intercept is ONE-shot"
    fresh = storage.read_all_objects(Panel, {"series_id": WL, "issue_id": CARN,
                                             "scene_id": sc.scene_id},
                                     order_by="panel_number")
    assert len(fresh) == len(ps) + 1
    new = next(p for p in fresh if p.name == "gate banners")
    assert new.panel_number == anchor.panel_number + 1
    assert new.aspect == FrameLayout.PORTRAIT and new.shape_locked
    assert new.description == "Tall banners over the gate."
    assert (new.figure_images or {}).get('background/plate')
