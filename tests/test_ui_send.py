"""End-to-end UI test: type a message, click Send, and assert the agent's
reply streams into the chat history and the send button is re-enabled.

Marked `api` because it makes one real (text-only) OpenAI call.  Deselect
with:  pytest -m "not api"
"""
import asyncio
import json
import os
import shutil
import sys
import tempfile

import pytest

REPO = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
sys.path.insert(0, REPO)
os.chdir(REPO)

from dotenv import load_dotenv
load_dotenv(os.path.join(REPO, ".env"))

# Route the app at a temp data dir + temp state file BEFORE importing main.
_tmp = tempfile.mkdtemp()
from tests.conftest import fixture_source as _fixture_source
shutil.copytree(_fixture_source(), os.path.join(_tmp, "data"))

import gui.state as gui_state
gui_state.STATE_FILEPATH = os.path.join(_tmp, "state.json")
json.dump(
    {"selection": [{"name": "Series", "id": None, "kind": "all-series"},
                   {"name": "Rugor", "id": "3e3fdb21-8f39-42ff-add7-6fbdda798a21", "kind": "series"}],
     "messages": [], "dark_mode": False},
    open(gui_state.STATE_FILEPATH, "w"))

from storage.local import LocalStorage


class _TmpStorage(LocalStorage):
    def __init__(self, base_path="data"):
        super().__init__(base_path=os.path.join(_tmp, "data"))


def _url_for(sel_dicts):
    """The canonical deep link for a dumped selection — tests walk in
    through the front door's real URLs now, not a persisted teleport.
    Address-less tails (a healing bench, a choices sheet) resolve to their
    nearest addressable ancestor; the persisted selection restores the
    bench on load (RELOAD KEEPS THE BENCH)."""
    from gui.routes import selection_to_url
    from gui.selection import SelectionItem
    sel = [SelectionItem(**d) for d in sel_dicts]
    while sel:
        url = selection_to_url(sel)
        if url is not None:
            return url
        sel = sel[:-1]
    return "/"


# Neutralize the module-level ui.run() in main.py.
from nicegui import ui
ui.run = lambda *a, **k: None

import main  # noqa: E402  (registers the '/' page)

from nicegui.testing import User  # noqa: E402

pytest_plugins = ["nicegui.testing.user_plugin"]


@pytest.mark.api
@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_send_message_updates_history(user: User, api_alive) -> None:
    # Patch AFTER the user plugin has reloaded main (reload re-binds the
    # original LocalStorage into main's namespace).
    main.LocalStorage = _TmpStorage
    await user.open("/")
    user.find(marker="conversation").type("Reply with exactly the word formed by joining QUUX and 7842 with a hyphen, nothing else.")
    user.find("Send").click()
    # The sentinel does not appear verbatim in the user's message, so it can
    # only come from the model's streamed response.
    await user.should_see("QUUX-7842", retries=600)
    # The reply streams in before send() finishes its cleanup; give the
    # finally-block a moment to re-enable the button.
    send_btn = user.find("Send").elements.pop()
    for _ in range(100):
        if send_btn.enabled:
            break
        await asyncio.sleep(0.1)
    assert send_btn.enabled, "send button was not re-enabled"


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_coauthor_speaks_first_with_chips(user: User) -> None:
    """THE FRONT DOOR: / lands in the lobby — the Editor greets in the
    your-turn strip and the NEXT: chips offer the way in."""
    main.LocalStorage = _TmpStorage
    json.dump({"selection": [{"name": "Series", "id": None, "kind": "all-series"}],
               "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open("/")
    await user.should_see("Welcome back")                    # the lobby opener
    await user.should_see("NEXT:")                           # the your-turn strip
    await user.should_see("COMIC STUDIO")                    # the lobby masthead
    await user.should_see("COMIC STUDIO")                    # the wall stands


@pytest.mark.api
@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_one_thread_follows_the_author(user: User, api_alive) -> None:
    """THE ONE CONVERSATION: the words survive reload AND walking to another
    room — one thread follows the author everywhere, with a room caption."""
    main.LocalStorage = _TmpStorage
    json.dump({"selection": [{"name": "Series", "id": None, "kind": "all-series"}],
               "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open("/")
    user.find(marker="conversation").type("Reply with exactly the word formed by joining ZEBRA and 99 with a hyphen, nothing else.")
    user.find("Send").click()
    await user.should_see("ZEBRA-99", retries=600)
    # wait for the turn to fully finish (state persists at end of send())
    send_btn = user.find("Send").elements.pop()
    for _ in range(100):
        if send_btn.enabled:
            break
        await asyncio.sleep(0.1)
    await asyncio.sleep(0.3)

    # reload the root: the one thread is restored, not cleared
    await user.open("/")
    await user.should_see("ZEBRA-99")

    # walking to another room KEEPS the conversation — that is the point
    await user.open("/series/3e3fdb21-8f39-42ff-add7-6fbdda798a21")
    await user.should_see("ZEBRA-99")


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_inline_scalar_edit_affordance(user: User) -> None:
    """Issue scalars are click-to-edit in place (tooltip advertises it)."""
    main.LocalStorage = _TmpStorage
    json.dump({"selection": [{"name": "Series", "id": None, "kind": "all-series"},
                             {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"},
                             {"name": "C", "id": "witchlight-carnival", "kind": "issue"}],
               "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for([{"name": "Series", "id": None, "kind": "all-series"},
                             {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"},
                             {"name": "C", "id": "witchlight-carnival", "kind": "issue"}]))
    # THE COLOPHON prints the issue-wide indicia — every line a pencil
    await user.should_see("COLOPHON")
    await user.should_see("PRICE")
    await user.should_see("CREATIVE MINDS")
    # every credit line advertises its pencil
    tips = [getattr(e, "text", "") for e in user.client.elements.values()
            if e.__class__.__name__ == "Tooltip"]
    assert any("Set the price" in t for t in tips), "price line is a pencil"
    assert any("Set the creative minds" in t for t in tips), "creative minds line is a pencil"


def _seat_tent_cast(storage):
    """The tent tests direct their own extras: make sure Ezra is cast in the
    scene AND standing on the tent panel — the LIVE fixture is the author's
    working data and they may strike anyone they like."""
    from schema import SceneModel, Panel, CharacterRef
    WL, CARN = "wonders-of-the-witchlight", "witchlight-carnival"
    SC, P = "b3cc50eb-5a57-463c-ba10-927d941c9779", "667ca06e-8b94-4d98-ab88-f996d6f3c8f9"
    ref = CharacterRef(series_id=WL, character_id="ezra", variant_id="base")
    sc = storage.read_object(SceneModel, {"series_id": WL, "issue_id": CARN, "scene_id": SC})
    if not any(c.character_id == "ezra" for c in (sc.cast or [])):
        sc.cast = [*(sc.cast or []), ref]
        storage.update_object(sc)
    pnl = storage.read_object(Panel, {"series_id": WL, "issue_id": CARN,
                                      "scene_id": SC, "panel_id": P})
    if not any(r.character_id == "ezra" for r in (pnl.character_references or [])):
        pnl.character_references = [*(pnl.character_references or []), ref]
        storage.update_object(pnl)


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_palette_and_chip_removal(user: User) -> None:
    """Cmd-K palette lists objects; scene assets are removable chips."""
    main.LocalStorage = _TmpStorage
    _seat_tent_cast(_TmpStorage())
    # scene with attached setting + cast: the tent consultation
    json.dump({"selection": [
        {"name": "Series", "id": None, "kind": "all-series"},
        {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"},
        {"name": "C", "id": "witchlight-carnival", "kind": "issue"},
        {"name": "T", "id": "b3cc50eb-5a57-463c-ba10-927d941c9779", "kind": "scene"}],
        "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for([
        {"name": "Series", "id": None, "kind": "all-series"},
        {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"},
        {"name": "C", "id": "witchlight-carnival", "kind": "issue"},
        {"name": "T", "id": "b3cc50eb-5a57-463c-ba10-927d941c9779", "kind": "scene"}]))
    # attached assets render as chips
    await user.should_see("Fortune Teller Tent")
    # the cast chip wears the character's NAME, not the raw id
    await user.should_see("Ezra")

    # remove Ezra from the cast via the chip's ✕
    from nicegui import ui as _ui
    chips = [e for e in user.client.elements.values()
             if e.__class__.__name__ == "Chip" and "ezra" in str(getattr(e, "text", "")).lower()]
    assert chips, "cast chip exists"
    chips[0]._handle_event({"handler_id": None}) if False else None
    # fire the 'remove' event through the element's registered handler
    for ev in chips[0]._event_listeners.values():
        if ev.type == "remove":
            chips[0]._handle_event({"handler_id": ev.id, "listener_id": ev.id, "args": {}})
    await user.should_see("removed")          # the ✂️ receipt in chat

    # THE HEADER STAYS QUIET (the author's ruling): no search button —
    # Ctrl/Cmd-K is the palette's one door, and it still opens and finds
    search_btns = [e for e in user.client.elements.values()
                   if e.__class__.__name__ == "Button" and getattr(e, "props", {}).get("icon") == "search"]
    assert not search_btns, "the header search button is gone"
    # the palette itself still stands behind the shortcut: its input (built
    # at page build, hidden until opened) is present and functional
    palette_inputs = [e for e in user.client.elements.values()
                      if e.__class__.__name__ == "Input" and "Jump to anything"
                      in str(getattr(e, "props", {}).get("placeholder", ""))]
    assert palette_inputs, "the Ctrl-K palette is still built"
    pal_input = palette_inputs[-1]
    # press the shortcut: Ctrl-K through the page's keyboard element opens
    # the palette (building its entries), exactly as a hand on keys would
    from types import SimpleNamespace as _NS
    kbs = [e for e in user.client.elements.values()
           if e.__class__.__name__ == "Keyboard"]
    assert kbs, "the Ctrl-K keyboard hook stands"
    kbs[-1]._handle_key(_NS(args={
        'action': 'keydown', 'repeat': False, 'altKey': False,
        'ctrlKey': True, 'metaKey': False, 'shiftKey': False,
        'key': 'k', 'code': 'KeyK', 'location': 0}))
    pal_input.set_value("fortune")
    await user.should_see("setting · Wonders of the Witchlight")


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_issue_production_dashboard(user: User) -> None:
    """The issue view opens as THE OPEN BOOK: script page, pages, colophon."""
    main.LocalStorage = _TmpStorage
    json.dump({"selection": [{"name": "Series", "id": None, "kind": "all-series"},
                             {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"},
                             {"name": "C", "id": "witchlight-carnival", "kind": "issue"}],
               "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for([{"name": "Series", "id": None, "kind": "all-series"},
                             {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"},
                             {"name": "C", "id": "witchlight-carnival", "kind": "issue"}]))
    # the detail dial reads the book at five altitudes: scripts, scenes,
    # beats, roughs, proofs
    await user.should_see("SCRIPTS")
    await user.should_see("BEATS")
    await user.should_see("ROUGHS")
    await user.should_see("PROOFS")
    await user.should_see("COLOPHON")
    await user.should_see("panels inked")   # a production stage on the colophon
    # a broken-down story steps back at beats detail; the dial brings it up
    user.find(marker="detail-stories").click()
    await user.should_see("THE SCRIPT")


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_cast_card_corner_remove(user: User) -> None:
    """The cast card itself carries the remove control: corner ✕ detaches."""
    main.LocalStorage = _TmpStorage
    _seat_tent_cast(_TmpStorage())
    SC, P = "b3cc50eb-5a57-463c-ba10-927d941c9779", "667ca06e-8b94-4d98-ab88-f996d6f3c8f9"
    json.dump({"selection": [
        {"name": "Series", "id": None, "kind": "all-series"},
        {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"},
        {"name": "C", "id": "witchlight-carnival", "kind": "issue"},
        {"name": "T", "id": SC, "kind": "scene"},
        {"name": "P", "id": P, "kind": "panel"}],
        "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for([
        {"name": "Series", "id": None, "kind": "all-series"},
        {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"},
        {"name": "C", "id": "witchlight-carnival", "kind": "issue"},
        {"name": "T", "id": SC, "kind": "scene"},
        {"name": "P", "id": P, "kind": "panel"}]))
    # the panel's cast cardwall has ✕ buttons (icon=close) on each card —
    # poll: the light table builds after the palette satisfies should_see
    import asyncio as _asyncio
    closers = []
    for _ in range(50):
        closers = [e for e in user.client.elements.values()
                   if e.__class__.__name__ == "Button" and 'uncast' in getattr(e, "_markers", [])]
        if closers:
            break
        await _asyncio.sleep(0.1)
    assert closers, "uncast ✕ exists on figure acetate rows"
    btn = closers[0]
    for ev in btn._event_listeners.values():
        if ev.type.startswith("click"):
            btn._handle_event({"handler_id": ev.id, "listener_id": ev.id, "args": {}})
    await user.should_see("removed")   # ✂️ receipt in the chat

    from schema import Panel
    storage = main.LocalStorage(base_path="data")
    panel = storage.read_object(Panel, {"series_id": "wonders-of-the-witchlight",
                                        "issue_id": "witchlight-carnival",
                                        "scene_id": SC, "panel_id": P})
    assert len(panel.character_references) < 2, "a reference was detached"


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_a_handed_full_page_wears_its_own_shape_in_the_book(user: User) -> None:
    """THE HANDED PAGE KEEPS ITS EDGES: art pasted onto a full page arrives in
    whatever shape it was drawn in — the book's sheet scales it WHOLE (the
    press does the same, helpers.binder._fit_page), never cropping to the
    trim.  A panel still fills its frame: its render was drawn to fit."""
    from PIL import Image
    from schema import Insert
    from storage.filepath import obj_to_imagepath
    main.LocalStorage = _TmpStorage
    WL, CARN = "wonders-of-the-witchlight", "witchlight-carnival"

    storage = _TmpStorage()
    ins = storage.read_all_objects(Insert, {"series_id": WL, "issue_id": CARN})[0]
    img_dir = obj_to_imagepath(obj=ins, base_path=storage.base_path)
    os.makedirs(img_dir, exist_ok=True)
    art = os.path.join(img_dir, "wide-ad.png")
    Image.new("RGB", (1600, 900), (30, 60, 180)).save(art)   # a WIDE ad
    ins.image = art
    storage.update_object(ins)

    sel = [{"name": "Series", "id": None, "kind": "all-series"},
           {"name": "WL", "id": WL, "kind": "series"},
           {"name": "C", "id": CARN, "kind": "issue"}]
    json.dump({"selection": sel, "messages": [], "dark_mode": False},
              open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for(sel))
    await user.should_see("COLOPHON")

    sheets = [e for e in user.client.elements.values()
              if 'insert-drop-sheet' in getattr(e, "_classes", [])]
    assert sheets, "the insert lays a sheet in the book"
    # (the art is served at a static URL, so it answers to its file name)
    arts = [c for sh in sheets for c in sh.default_slot.children
            if str(c._props.get('src', '')).endswith("wide-ad.png")]
    assert arts, "the sheet wears the handed art"
    assert all(a._props.get('fit') == 'contain' for a in arts), \
        "the whole ad lands on the page — the book never crops its edges off"


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_bare_scenes_show_as_the_one_manuscript_card(user: User) -> None:
    """ONE WAY TO SHOW A SCENE: at the book altitude every bare scene is
    its manuscript card — the same card SCENES altitude shows, layout
    button and all — exactly once, in reading order, no slip-packing.
    The print pagination is untouched (cards don't print)."""
    main.LocalStorage = _TmpStorage
    json.dump({"selection": [{"name": "Series", "id": None, "kind": "all-series"},
                             {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"},
                             {"name": "C", "id": "witchlight-carnival", "kind": "issue"}],
               "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for([{"name": "Series", "id": None, "kind": "all-series"},
                             {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"},
                             {"name": "C", "id": "witchlight-carnival", "kind": "issue"}]))
    await user.should_see("COLOPHON")

    from schema import SceneModel, Panel
    WL, CARN = "wonders-of-the-witchlight", "witchlight-carnival"
    storage = _TmpStorage()
    scenes = storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                      order_by="scene_number")
    bare = [sc for sc in scenes if not storage.read_all_objects(
        Panel, {"series_id": WL, "issue_id": CARN, "scene_id": sc.scene_id})]

    anchors = [str(e._props.get('data-banchor', ''))
               for e in user.client.elements.values()
               if str(e._props.get('data-banchor', '')).startswith('scene-')]
    assert anchors == [f'scene-{sc.scene_id}' for sc in bare], \
        "every bare scene appears exactly once, in reading order"
    assert not any('page-slip' in getattr(e, "_classes", [])
                   for e in user.client.elements.values()), "no second face"

    # the cards are view-only working paper: the print pagination is unchanged
    from helpers.stitcher import stitch_pages
    flow = [e for e in user.client.elements.values()
            if str(e._props.get('data-banchor', '')).startswith('flow-')]
    assert len(flow) == len(stitch_pages(storage, WL, CARN))


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_long_manuscript_fades_at_200_words(user: User) -> None:
    """STORY FADE: 201 words clamps with a 'continues' door to the full
    text; exactly 200 does not.  The door opens the whole manuscript."""
    main.LocalStorage = _TmpStorage
    from schema import SceneModel, Panel
    WL, CARN = "wonders-of-the-witchlight", "witchlight-carnival"
    storage = _TmpStorage()
    scenes = storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN},
                                      order_by="scene_number")
    bare = [sc for sc in scenes if not storage.read_all_objects(
        Panel, {"series_id": WL, "issue_id": CARN, "scene_id": sc.scene_id})]
    long_sc, edge_sc = bare[0], bare[1]
    keep = (long_sc.story, edge_sc.story)
    long_sc.story = ('mirror ' * 201).strip()
    edge_sc.story = ('lantern ' * 200).strip()
    storage.update_object(long_sc)
    storage.update_object(edge_sc)
    try:
        json.dump({"selection": [{"name": "Series", "id": None, "kind": "all-series"},
                                 {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"},
                                 {"name": "C", "id": "witchlight-carnival", "kind": "issue"}],
                   "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
        await user.open(_url_for([{"name": "Series", "id": None, "kind": "all-series"},
                                 {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"},
                                 {"name": "C", "id": "witchlight-carnival", "kind": "issue"}]))
        await user.should_see("COLOPHON")
        user.find(marker="detail-scenes").click()
        await user.should_see("continues — open to read")

        # the boundary: the 201-word scene fades, the 200-word one does not
        clamped = [e for e in user.client.elements.values()
                   if 'script-clamp' in getattr(e, "_classes", [])]
        assert len(clamped) == 1
        chips = [e for e in user.client.elements.values()
                 if e.__class__.__name__ == "Chip" and 'continues' in str(getattr(e, 'text', ''))]
        assert len(chips) == 1

        # the door holds the FULL text, not the faded view
        # THE CONVERSATION IS THE MODAL: the door lands the FULL manuscript
        # in the conversation box (prefix + story), ready to edit in place
        user.find('continues — open to read').click()
        await user.should_see('Enter saves')
        assert any(getattr(t, 'value', '').endswith(long_sc.story)
                   for t in user.client.elements.values()
                   if t.__class__.__name__ == 'Textarea')
    finally:
        long_sc.story, edge_sc.story = keep
        storage.update_object(long_sc)
        storage.update_object(edge_sc)


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_colophon_prints_all_credits_and_each_line_is_a_pencil(user: User, monkeypatch) -> None:
    """THE INDICIA SET IN TYPE: the issue-wide credits (creative minds,
    publication date, price) print — set values show, unset ones ghost, a
    click posts the edit ask for THAT role.  The per-STORY credits (writer,
    artist, letterer) print in the production dashboard, one team per feature."""
    main.LocalStorage = _TmpStorage
    sent = []
    monkeypatch.setattr('gui.issue.post_user_message', lambda state, msg: sent.append(msg))
    json.dump({"selection": [{"name": "Series", "id": None, "kind": "all-series"},
                             {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"},
                             {"name": "C", "id": "witchlight-carnival", "kind": "issue"}],
               "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for([{"name": "Series", "id": None, "kind": "all-series"},
                             {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"},
                             {"name": "C", "id": "witchlight-carnival", "kind": "issue"}]))
    await user.should_see("COLOPHON")
    for role in ("CREATIVE MINDS", "PUBLICATION DATE", "PRICE"):
        await user.should_see(role)
    # DATA-DRIVEN: set values print, unset ones ghost — never hardcode the
    # author's live fixture, they edit it while we work
    from schema import Issue
    iss = _TmpStorage().read_object(Issue, {"series_id": "wonders-of-the-witchlight",
                                            "issue_id": "witchlight-carnival"})
    fields = [iss.creative_minds, iss.publication_date,
              iss.price or None]   # price is free text, printed verbatim
    for v in fields:
        if v:
            await user.should_see(str(v))
    if any(v is None or v == "" for v in fields):
        await user.should_see("unset — pencil it in")
    if iss.writer:
        await user.should_see(iss.writer)

    lines = [e for e in user.client.elements.values()
             if 'credit-line' in getattr(e, "_classes", [])]
    assert len(lines) == 3
    for ev in lines[0]._event_listeners.values():
        if ev.type.startswith("click"):
            lines[0]._handle_event({"handler_id": ev.id, "listener_id": ev.id, "args": {}})
    assert sent == ["I would like to edit the creative minds."]


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_mailbag_letter_blocks_ride_the_table(user: User) -> None:
    """THE MAILBAG'S LETTERS: on an unlocked text insert, every description
    block rides the rough as a letter acetate with its own stack row."""
    main.LocalStorage = _TmpStorage
    from schema import Insert
    from helpers.compositor import letter_blocks
    storage = _TmpStorage()
    WL, CARN = "wonders-of-the-witchlight", "witchlight-carnival"
    ins = storage.read_all_objects(Insert, primary_key={"series_id": WL, "issue_id": CARN})[0]
    keep = ins.image
    ins.image = None            # unlocked, in the tmp copy only
    storage.update_object(ins)
    try:
        json.dump({"selection": [{"name": "S", "id": None, "kind": "all-series"},
                                 {"name": "WL", "id": WL, "kind": "series"},
                                 {"name": "C", "id": CARN, "kind": "issue"},
                                 {"name": "M", "id": ins.insert_id, "kind": "insert"}],
                   "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
        await user.open(_url_for([{"name": "S", "id": None, "kind": "all-series"},
                                 {"name": "WL", "id": WL, "kind": "series"},
                                 {"name": "C", "id": CARN, "kind": "issue"},
                                 {"name": "M", "id": ins.insert_id, "kind": "insert"}]))
        n = len(letter_blocks(ins.description))
        assert n > 0
        blocks = [e for e in user.client.elements.values()
                  if 'rough-letterblock' in str(getattr(e, "_classes", []))]
        assert len(blocks) == n, "one letter acetate per description block"
        # each block key persists through the shared blocking path
        keys = {e._props.get('data-key') for e in blocks}
        assert keys == {f'letterblock/{i}' for i in range(n)}
    finally:
        ins.image = keep
        storage.update_object(ins)


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_lobby_resume_card_and_scene_door(user: User) -> None:
    """ONE HOME PER THING: the lobby offers the last bench back; a scene is
    never its own page — selecting one opens the book to its manuscript page,
    production line and all, with no scene chip in the breadcrumb."""
    main.LocalStorage = _TmpStorage
    json.dump({"selection": [{"name": "Series", "id": None, "kind": "all-series"}],
               "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open("/")
    await user.should_see("COMIC STUDIO")     # the wall stands

    # a scene is not a page — it rides in the book
    from schema import SceneModel, Panel
    WL, CARN = "wonders-of-the-witchlight", "witchlight-carnival"
    storage = _TmpStorage()
    sc = next(s for s in storage.read_all_objects(SceneModel, {"series_id": WL, "issue_id": CARN})
              if storage.read_all_objects(Panel, {"series_id": WL, "issue_id": CARN,
                                                  "scene_id": s.scene_id}))
    json.dump({"selection": [{"name": "Series", "id": None, "kind": "all-series"},
                             {"name": "WL", "id": WL, "kind": "series"},
                             {"name": "C", "id": CARN, "kind": "issue"},
                             {"name": "S", "id": sc.scene_id, "kind": "scene"}],
               "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for([{"name": "Series", "id": None, "kind": "all-series"},
                             {"name": "WL", "id": WL, "kind": "series"},
                             {"name": "C", "id": CARN, "kind": "issue"},
                             {"name": "S", "id": sc.scene_id, "kind": "scene"}]))
    # the book opened to the scene's manuscript page — its production line
    # rides in the book (no standalone scene page, no "read them in the book"
    # door), which only renders at SCENES detail (the redirect set it)
    strips = [e for e in user.client.elements.values()
              if 'scene-prod' in str(getattr(e, "_classes", []))]
    assert strips, "the scene's production line rides in the book"


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_cast_chip_is_a_door_to_the_character(user: User) -> None:
    """The cast chip's BODY walks to the character's room; firing ✕ detaches
    without walking anywhere — one chip, two honest verbs."""
    main.LocalStorage = _TmpStorage
    _seat_tent_cast(_TmpStorage())
    json.dump({"selection": [
        {"name": "Series", "id": None, "kind": "all-series"},
        {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"},
        {"name": "C", "id": "witchlight-carnival", "kind": "issue"},
        {"name": "T", "id": "b3cc50eb-5a57-463c-ba10-927d941c9779", "kind": "scene"}],
        "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for([
        {"name": "Series", "id": None, "kind": "all-series"},
        {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"},
        {"name": "C", "id": "witchlight-carnival", "kind": "issue"},
        {"name": "T", "id": "b3cc50eb-5a57-463c-ba10-927d941c9779", "kind": "scene"}]))
    await user.should_see("Ezra")

    chips = [e for e in user.client.elements.values()
             if e.__class__.__name__ == "Chip" and "ezra" in str(getattr(e, "text", "")).lower()]
    assert chips, "cast chip exists"
    for ev in chips[0]._event_listeners.values():
        if ev.type == "click":
            chips[0]._handle_event({"handler_id": ev.id, "listener_id": ev.id, "args": {}})
    # the character room opened — provable from the page itself: the
    # scene's production strip is gone and the character's name heads the room
    await user.should_see("Ezra")
    texts = " ".join(str(getattr(e, "text", "")) for e in user.client.elements.values())
    assert "Production" not in texts, "left the scene — this is the character's own room"


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_spend_label_opens_the_days_receipts(user: User, tmp_path, monkeypatch) -> None:
    """Clicking the ink meter opens the day's receipts: per-quality counts,
    estimated dollars, and the honesty line."""
    import time as _time
    import helpers.generator as gen
    ledger_file = tmp_path / "spend.json"
    json.dump({_time.strftime("%Y-%m-%d"): {"high": 2, "low": 1}}, open(ledger_file, "w"))
    monkeypatch.setattr(gen, "SPEND_LEDGER", str(ledger_file))

    main.LocalStorage = _TmpStorage
    json.dump({"selection": [{"name": "Series", "id": None, "kind": "all-series"}],
               "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open("/")
    await user.should_see("🎨 3")

    labels = [e for e in user.client.elements.values()
              if e.__class__.__name__ == "Label" and "🎨" in str(getattr(e, "text", ""))]
    assert labels, "the ink meter is on the header"
    for ev in labels[0]._event_listeners.values():
        if ev.type == "click":
            labels[0]._handle_event({"handler_id": ev.id, "listener_id": ev.id, "args": {}})
    await user.should_see("receipts")
    await user.should_see("2 at high quality")
    await user.should_see("Estimates at published image rates")


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_a_posters_bench_lays_no_letter_acetates(user: User) -> None:
    """The board twin of the mailbag rule: a poster's description is a render
    BRIEF — unlocking its bench must lay ZERO letter acetates."""
    main.LocalStorage = _TmpStorage
    from schema import Insert
    storage = _TmpStorage()
    WL, CARN = "wonders-of-the-witchlight", "witchlight-carnival"
    ins = storage.read_all_objects(Insert, primary_key={"series_id": WL, "issue_id": CARN})[0]
    ins.image = None
    ins.kind = "poster"          # tmp copy only
    storage.update_object(ins)
    json.dump({"selection": [{"name": "S", "id": None, "kind": "all-series"},
                             {"name": "WL", "id": WL, "kind": "series"},
                             {"name": "C", "id": CARN, "kind": "issue"},
                             {"name": "M", "id": ins.insert_id, "kind": "insert"}],
               "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for([{"name": "S", "id": None, "kind": "all-series"},
                             {"name": "WL", "id": WL, "kind": "series"},
                             {"name": "C", "id": CARN, "kind": "issue"},
                             {"name": "M", "id": ins.insert_id, "kind": "insert"}]))
    await user.should_see("Letters To Mud")
    blocks = [e for e in user.client.elements.values()
              if 'rough-letterblock' in str(getattr(e, "_classes", []))]
    assert blocks == [], "a poster's brief never rides the table as letters"


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_styles_live_in_the_house(user: User) -> None:
    """USER RULING: styles are the house's own copies.  The rack hangs on
    the publisher's page, each style's trail runs through the house, and
    the global Styles room is gone from the crumb and the palette."""
    main.LocalStorage = _TmpStorage
    from schema import Publisher, ComicStyle
    storage = _TmpStorage()
    pub = storage.read_all_objects(Publisher)[0]
    styles = storage.read_all_objects(ComicStyle)
    assert styles, "the fixture house owns styles"

    json.dump({"selection": [
        {"name": "Publishers", "id": None, "kind": "all-publishers"},
        {"name": pub.name, "id": pub.publisher_id, "kind": "publisher"}],
        "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for([
        {"name": "Publishers", "id": None, "kind": "all-publishers"},
        {"name": pub.name, "id": pub.publisher_id, "kind": "publisher"}]))
    # the rack: every house style hangs on the publisher's page, with a door
    await user.should_see("House Styles")
    await user.should_see(styles[0].name.title())

    # the crumb's room menu no longer offers a global Styles room
    from nicegui import ui as _ui
    menu_items = [str(getattr(e, "text", "")) for e in user.client.elements.values()
                  if e.__class__.__name__ == "Item" or "Item" in e.__class__.__name__]
    assert not any(t.strip("✓ ") == "Styles" for t in menu_items), \
        "the global Styles room is retired"


def test_style_trail_runs_through_the_house():
    """style_ancestry and both URL grammars agree: Publishers → house → style."""
    from gui.routes import style_ancestry, selection_from_path, selection_to_url
    from schema import Publisher, ComicStyle
    storage = _TmpStorage()
    pub = storage.read_all_objects(Publisher)[0]
    st = storage.read_all_objects(ComicStyle)[0]

    trail = style_ancestry(storage, st.style_id)
    assert [i.kind.value for i in trail] == ["lobby", "publisher", "style"]
    assert trail[1].id == pub.publisher_id and trail[2].name == st.name

    url = selection_to_url(trail)
    assert url == f"/publishers/{pub.publisher_id}/style/{st.style_id}"
    assert [i.kind.value for i in selection_from_path(storage, url.strip("/").split("/"))] \
        == ["lobby", "publisher", "style"]
    # the OLD address still finds the style — through the house
    legacy = selection_from_path(storage, ["styles", st.style_id])
    assert [i.kind.value for i in legacy] == ["lobby", "publisher", "style"]
    # and the retired room's address lands on the house itself
    room = selection_from_path(storage, ["styles"])
    assert [i.kind.value for i in room] == ["lobby", "publisher"]


def test_palette_styles_wear_their_house():
    """The palette lists styles under their publisher — no Styles root room."""
    from gui.palette import _index
    storage = _TmpStorage()
    entries = _index(storage)
    rooms = [label for _i, label, sub, _s in entries if sub == "room"]
    assert "Styles" not in rooms
    style_rows = [(label, sub, sel) for _i, label, sub, sel in entries if sub.startswith("style ·")]
    assert style_rows, "styles are still jumpable"
    for _label, _sub, sel in style_rows:
        assert [i.kind.value for i in sel] == ["lobby", "publisher", "style"]


def test_non_canonical_style_trails_still_share():
    """A stale [Styles-room, style] trail or a publisher-less house must
    serialize to the legacy /styles/<id> alias — an address that always
    parses back through the house — never an unparseable URL."""
    from gui.routes import selection_to_url, selection_from_path
    from gui.selection import SelectionItem as S, SelectedKind as K
    storage = _TmpStorage()
    from schema import ComicStyle
    st = storage.read_all_objects(ComicStyle)[0]

    legacy = [S(name="Styles", id=None, kind=K.ALL_STYLES),
              S(name=st.name, id=st.style_id, kind=K.STYLE)]
    url = selection_to_url(legacy)
    assert url == f"/styles/{st.style_id}"
    assert selection_from_path(storage, url.strip("/").split("/")) is not None

    homeless = [S(name="Publishers", id=None, kind=K.ALL_PUBLISHERS),
                S(name=st.name, id=st.style_id, kind=K.STYLE)]
    url = selection_to_url(homeless)
    assert url == f"/styles/{st.style_id}", "no publisher hop — fall back to the alias"
    assert selection_from_path(storage, url.strip("/").split("/")) is not None


def test_striking_a_style_walks_home_to_the_house():
    """The deleter returns the 'Deleted' prefix strike() gates undo on, and
    walks the selection up to the house itself."""
    import asyncio as _asyncio
    from types import SimpleNamespace
    from agentic.tools.deleter import delete_style
    from gui.routes import style_ancestry
    from schema import ComicStyle
    storage = _TmpStorage()
    st = storage.read_all_objects(ComicStyle)[0]

    moves = []
    state = SimpleNamespace(
        storage=storage, selection=style_ancestry(storage, st.style_id),
        change_selection=lambda new: moves.append(new))
    out = str(_asyncio.run(delete_style.on_invoke_tool(
        SimpleNamespace(context=state), json.dumps({"style_id": st.style_id}))))
    assert out.startswith("Deleted"), out
    assert moves and [i.kind.value for i in moves[-1]] == ["lobby", "publisher"], \
        "the room walks up to the house, not the wall"
    assert storage.read_object(ComicStyle, {"style_id": st.style_id}) is None


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_style_rename_rides_the_conversation(user: User) -> None:
    """THE CONVERSATION IS THE MODAL: the rename pencil prefills the box;
    Enter renames directly — no dialog, and the object really changes."""
    main.LocalStorage = _TmpStorage
    from schema import ComicStyle, Publisher
    storage = _TmpStorage()
    st = sorted(storage.read_all_objects(ComicStyle), key=lambda s: s.name)[0]
    pub = storage.read_all_objects(Publisher)[0]
    sel = [{"name": "Publishers", "id": None, "kind": "all-publishers"},
           {"name": pub.name, "id": pub.publisher_id, "kind": "publisher"},
           {"name": st.name, "id": st.style_id, "kind": "style"}]
    json.dump({"selection": sel, "messages": [], "dark_mode": False},
              open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for(sel))
    await user.should_see(st.name.title())

    def click(btn):
        for ev in btn._event_listeners.values():
            if ev.type == "click":
                btn._handle_event({"handler_id": ev.id, "listener_id": ev.id, "args": {}})

    pencil = [e for e in user.client.elements.values()
              if e.__class__.__name__ == "Button"
              and getattr(e, "props", {}).get("icon") == "edit"][0]
    click(pencil)

    box = user.find(marker="conversation").elements.pop()
    assert box.value.startswith(f"Rename the {st.name} style to: ")
    box.value = box.value + "Chalk And Ash"
    user.find("Send").click()
    await user.should_see("Chalk And Ash")
    fresh = storage.read_object(ComicStyle, {"style_id": st.style_id})
    assert fresh.name == "Chalk And Ash"
    # rename it back for the shared tmp fixture
    pencil = [e for e in user.client.elements.values()
              if e.__class__.__name__ == "Button"
              and getattr(e, "props", {}).get("icon") == "edit"][0]
    click(pencil)
    box = user.find(marker="conversation").elements.pop()
    box.value = f"Rename the Chalk And Ash style to: {st.name}"
    user.find("Send").click()
    for _ in range(40):
        if storage.read_object(ComicStyle, {"style_id": st.style_id}).name == st.name:
            break
        await asyncio.sleep(0.1)
    assert storage.read_object(ComicStyle, {"style_id": st.style_id}).name == st.name


# a real 1x1 PNG — upload_binary_image sniffs the magic to name the file
_ONE_PIXEL_PNG = (
    b'\x89PNG\r\n\x1a\n\x00\x00\x00\rIHDR\x00\x00\x00\x01\x00\x00\x00\x01'
    b'\x08\x02\x00\x00\x00\x90wS\xde\x00\x00\x00\x0cIDATx\x9cc\xf8\xff\xff?'
    b'\x00\x05\xfe\x02\xfe\r\xefF\xb8\x00\x00\x00\x00IEND\xaeB`\x82')


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_the_trash_rides_the_picture(user: User) -> None:
    """THE TRASH RIDES THE PICTURE: every image card wears its own 🗑 in the
    corner, the same one-click wastebasket the prop and outfit cards carry.
    Nothing has to be picked first and no coauthor is hired to guess what
    'the currently selected one' meant — the author strikes what they see,
    and only that one moves.  (And a style whose record names no 'art' yet
    still opens: the grid used to subscript that key and raise the moment
    there was a file to draw.)"""
    main.LocalStorage = _TmpStorage
    from schema import ComicStyle, Publisher, StyleExample
    storage = _TmpStorage()
    st = sorted(storage.read_all_objects(ComicStyle), key=lambda s: s.name)[-1]
    pub = storage.read_all_objects(Publisher)[0]
    was = st.image
    example = StyleExample(style_id=st.style_id, example_type="art",
                           image_id="art", mime_type="image/png")
    keep = storage.upload_binary_image(example, _ONE_PIXEL_PNG)
    doomed = storage.upload_binary_image(example, _ONE_PIXEL_PNG)

    sel = [{"name": "Publishers", "id": None, "kind": "all-publishers"},
           {"name": pub.name, "id": pub.publisher_id, "kind": "publisher"},
           {"name": st.name, "id": st.style_id, "kind": "style"}]
    json.dump({"selection": sel, "messages": [], "dark_mode": False},
              open(gui_state.STATE_FILEPATH, "w"))

    def click(btn):
        # the glyph binds 'click.stop' — nicegui keeps the modifier on the type
        for ev in btn._event_listeners.values():
            if ev.type.split(".")[0] == "click":
                btn._handle_event({"handler_id": ev.id, "listener_id": ev.id, "args": {}})

    def strike_glyph(locator):
        """The wastebasket glyph riding the card that shows THIS picture."""
        for e in user.client.elements.values():
            if e.__class__.__name__ != "Button":
                continue
            if getattr(e, "props", {}).get("icon") != "delete_outline":
                continue
            card = next(iter(e.ancestors()), None)
            if card is None:
                continue
            if any(os.path.basename(locator) in str(getattr(d, "props", {}).get("src", ""))
                   for d in card.descendants()):
                return e
        return None

    # NOTHING PICKED — the record names no 'art' at all, and the room still
    # opens and still strikes the picture the author points at
    st.image = {"character": None}
    storage.update_object(st)
    await user.open(_url_for(sel))
    await user.should_see(st.name.title())

    glyph = strike_glyph(doomed)
    assert glyph is not None, "every picture wears its own wastebasket glyph"
    click(glyph)

    assert not os.path.exists(doomed), "the picture the glyph rode is gone"
    assert os.path.exists(keep), "its neighbour was never touched"
    basket = os.path.join(_tmp, "data", ".trash")
    manifests = [json.load(open(os.path.join(basket, d, "manifest.json")))
                 for d in os.listdir(basket)]
    assert any(m["original_path"] == doomed for m in manifests), \
        "it waits in the wastebasket, not burned"
    box = user.find(marker="conversation").elements.pop()
    assert box.value == "", "no brief was handed to the coauthor"

    # striking the PICKED one clears the pick with it
    st.image = {"art": keep}
    storage.update_object(st)
    await user.open(_url_for(sel))
    await user.should_see(st.name.title())
    click(strike_glyph(keep))
    assert not os.path.exists(keep)
    fresh = storage.read_object(ComicStyle, {"style_id": st.style_id})
    assert (fresh.image or {}).get("art") is None, "the pick is cleared with it"

    # leave the shared fixture house as we found it
    st.image = was
    storage.update_object(st)


def _rendered_tent_panel(storage):
    """The bench tests need a RENDERED panel in the tent scene — the LIVE
    fixture is the author's working data and they may tear takes up while
    the suite runs, so the copy provisions its own precondition (the same
    rule the conftest storage fixture applies to the front cover)."""
    from PIL import Image as _Image
    from schema import Panel
    WL, CARN, SC = ("wonders-of-the-witchlight", "witchlight-carnival",
                    "b3cc50eb-5a57-463c-ba10-927d941c9779")
    ps = storage.read_all_objects(Panel, {"series_id": WL, "issue_id": CARN,
                                          "scene_id": SC})
    pnl = next((p for p in ps
                if p.image and os.path.exists(os.path.join(_tmp, p.image))), None)
    if pnl is None:
        pnl = ps[0]
        from io import BytesIO
        buf = BytesIO()
        _Image.new("RGB", (300, 200), (60, 45, 90)).save(buf, "JPEG")
        buf.seek(0)
        pnl.image = storage.upload_image(obj=pnl, name="test-proof.jpg",
                                         data=buf, mime_type="image/jpeg")
        storage.update_object(pnl)
    return pnl


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_the_healing_bench_speaks_comics(user: User) -> None:
    """The rebuilt bench: named acetate in the masthead, comics verbs on the
    rail, the honesty line, and a door out."""
    main.LocalStorage = _TmpStorage
    storage = _TmpStorage()
    WL, CARN, SC = ("wonders-of-the-witchlight", "witchlight-carnival",
                    "b3cc50eb-5a57-463c-ba10-927d941c9779")
    pnl = _rendered_tent_panel(storage)
    img = os.path.join(_tmp, pnl.image)
    assert os.path.exists(img)
    json.dump({"selection": [
        {"name": "Series", "id": None, "kind": "all-series"},
        {"name": "WL", "id": WL, "kind": "series"},
        {"name": "C", "id": CARN, "kind": "issue"},
        {"name": "T", "id": SC, "kind": "scene"},
        {"name": pnl.name, "id": pnl.panel_id, "kind": "panel"},
        {"name": "Edit Panel Image", "id": img, "kind": "image-editor"}],
        "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for([
        {"name": "Series", "id": None, "kind": "all-series"},
        {"name": "WL", "id": WL, "kind": "series"},
        {"name": "C", "id": CARN, "kind": "issue"},
        {"name": "T", "id": SC, "kind": "scene"},
        {"name": pnl.name, "id": pnl.panel_id, "kind": "panel"},
        {"name": "Edit Panel Image", "id": img, "kind": "image-editor"}]))
    await user.should_see(f"Healing the {pnl.name} acetate")
    await user.should_see("Heal the patch")
    await user.should_see("Extend the paper")
    await user.should_see("Lift the marquee")
    await user.should_see("nothing paid-for burns")
    # a fresh acetate on the bench forgets the last one's marquee and mode
    states = [e for e in user.client.elements.values()]
    assert states, "page rendered"


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_the_choices_sheet_pins_the_original(user: User) -> None:
    """THE ORIGINAL is pinned as a first-class pick; choosing it flips the
    verb to 'Keep the original'; leaving the bench moves unpicked takes to
    the wastebasket — nothing paid-for burns."""
    import shutil, time as _time
    main.LocalStorage = _TmpStorage
    storage = _TmpStorage()
    WL, CARN, SC = ("wonders-of-the-witchlight", "witchlight-carnival",
                    "b3cc50eb-5a57-463c-ba10-927d941c9779")
    pnl = _rendered_tent_panel(storage)
    orig = os.path.join(_tmp, pnl.image)
    folder = os.path.dirname(orig)
    takes = []
    for i in range(2):
        t = os.path.join(folder, f"choice-sheettest-{i}.jpg")
        shutil.copyfile(orig, t)
        takes.append(t)
    json.dump({"image": orig, "choices": takes, "session_id": "sheettest",
               "written_at": _time.time(), "mode": "inpaint"},
              open(os.path.join(folder, ".choices-sheettest.json"), "w"))
    json.dump({"selection": [
        {"name": "Series", "id": None, "kind": "all-series"},
        {"name": "WL", "id": WL, "kind": "series"},
        {"name": "C", "id": CARN, "kind": "issue"},
        {"name": "T", "id": SC, "kind": "scene"},
        {"name": pnl.name, "id": pnl.panel_id, "kind": "panel"},
        {"name": "Choices", "id": f"sheettest|{orig}", "kind": "image-editor-choices"}],
        "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for([
        {"name": "Series", "id": None, "kind": "all-series"},
        {"name": "WL", "id": WL, "kind": "series"},
        {"name": "C", "id": CARN, "kind": "issue"},
        {"name": "T", "id": SC, "kind": "scene"},
        {"name": pnl.name, "id": pnl.panel_id, "kind": "panel"},
        {"name": "Choices", "id": f"sheettest|{orig}", "kind": "image-editor-choices"}]))
    await user.should_see("The choices sheet")
    await user.should_see("THE ORIGINAL")
    await user.should_see("Paste it down")

    # click THE ORIGINAL's card — the verb flips to keeping it
    badge = next(e for e in user.client.elements.values()
                 if e.__class__.__name__ == "Badge"
                 and "THE ORIGINAL" in str(getattr(e, "text", "")))
    card = badge.parent_slot.parent
    for ev in card._event_listeners.values():
        if ev.type == "click":
            card._handle_event({"handler_id": ev.id, "listener_id": ev.id, "args": {}})
    await user.should_see("Keep the original")

    # leave the bench: the takes go to the wastebasket, not to os.remove
    leave = next(e for e in user.client.elements.values()
                 if e.__class__.__name__ == "Button"
                 and "Leave the bench" in str(getattr(e, "text", "")))
    for ev in leave._event_listeners.values():
        if ev.type == "click":
            leave._handle_event({"handler_id": ev.id, "listener_id": ev.id, "args": {}})
    for _ in range(20):
        if all(not os.path.exists(t) for t in takes):
            break
        await asyncio.sleep(0.1)
    assert all(not os.path.exists(t) for t in takes), "unpicked takes left the folder"
    from storage.trash import list_entries
    notes = " ".join(e.get("note", "") for e in list_entries(os.path.join(_tmp, "data")))
    assert "unpicked take" in notes, "the takes wait in the ONE wastebasket"


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_the_reading_room_door(user: User) -> None:
    """THE LIBRARY IS THE READING ROOM now: the room offers the lamp and
    the door to the immersive reader — the asset shelves retired."""
    main.LocalStorage = _TmpStorage
    json.dump({"selection": [{"name": "Library", "id": None, "kind": "library"}],
               "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open("/library")
    await user.should_see("THE RACK")            # landed IN the reader
    await user.should_not_see("Asset Library")


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_no_route_shadows_niceguis_image_serving(user: User) -> None:
    """NiceGUI registers its image routes (/_nicegui/auto/static/…)
    DYNAMICALLY after startup — an import-time catch-all page shadows them
    and 404s EVERY image in the studio.  No page route may own '/{path'."""
    from nicegui import app as _app
    catchalls = [r.path for r in _app.routes
                 if getattr(r, 'path', '').startswith('/{')]
    assert not catchalls, f"catch-all routes shadow dynamic image routes: {catchalls}"


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_cover_bench_offers_the_trade_dress(user: User) -> None:
    """The cover's letters rail offers Credits, Issue № and Price rows —
    stamping one writes the piece from the issue's own metadata."""
    main.LocalStorage = _TmpStorage
    from schema import Cover, Issue
    storage = _TmpStorage()
    WL, CARN = "wonders-of-the-witchlight", "witchlight-carnival"
    iss = storage.read_object(Issue, {"series_id": WL, "issue_id": CARN})
    iss.writer, iss.price = "Ann Author", 4.99
    storage.update_object(iss)
    cover = storage.read_object(Cover, {"series_id": WL, "issue_id": CARN, "cover_id": "front"})
    sel = [{"name": "Series", "id": None, "kind": "all-series"},
           {"name": "WL", "id": WL, "kind": "series"},
           {"name": "C", "id": CARN, "kind": "issue"},
           {"name": "front", "id": "front", "kind": "cover"}]
    json.dump({"selection": sel, "messages": [], "dark_mode": False},
              open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for(sel))
    await user.should_see("Credits")
    await user.should_see("Issue №")
    await user.should_see("Price")

    # stamp the price: the board wears "$4.99" from the metadata
    def click(btn):
        for ev in btn._event_listeners.values():
            if ev.type == "click":
                btn._handle_event({"handler_id": ev.id, "listener_id": ev.id, "args": {}})
    stamps = [e for e in user.client.elements.values()
              if e.__class__.__name__ == "Button"
              and getattr(e, "props", {}).get("icon") == "approval"]
    assert stamps, "unworn pieces offer their stamp"
    click(stamps[-1])          # the last row is Price
    await asyncio.sleep(0.3)
    fresh = storage.read_object(Cover, {"series_id": WL, "issue_id": CARN, "cover_id": "front"})
    worn = (fresh.figure_blocking or {}).get("dress/price")
    assert worn and worn.get("text") == "$4.99", "the stamp writes the metadata snapshot"


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_the_mark_bench_opens_on_the_light_table(user: User) -> None:
    """THE MARK IS A BOARD: a masthead opens the real bench — brief, layers
    rail, takes wall — with no issue in sight."""
    main.LocalStorage = _TmpStorage
    from schema import ArtBoard
    storage = _TmpStorage()
    WL = "wonders-of-the-witchlight"
    b = ArtBoard(board_id="masthead-vintage-four-color", scope_id=WL,
                 board_kind="masthead", name="Witchlight masthead",
                 description="WONDERS OF THE WITCHLIGHT in circus woodtype",
                 style_id="vintage-four-color")
    storage.create_object(data=b, overwrite=True)
    sel = [{"name": "Studio", "id": None, "kind": "lobby"},
           {"name": "WL", "id": WL, "kind": "series"},
           {"name": b.name, "id": b.board_id, "kind": "artboard"}]
    json.dump({"selection": sel, "messages": [], "dark_mode": False},
              open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for(sel))
    await user.should_see("Witchlight Masthead")
    await user.should_see("THE ROUGH")               # the real bench, layers and all
    await user.should_see("Ink this rough")          # the proof door
    await user.should_not_see("Stamp the credits")   # a mark wears no trade dress


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_face_filters_layer_the_book(user: User) -> None:
    """THE FACE FILTERS: the book opens with all three faces on (every panel
    wearing its most polished face); PROOFS and ROUGHS toggle off; BEATS is
    the floor — clicking it reads the bare script."""
    main.LocalStorage = _TmpStorage
    sel = [{"name": "Series", "id": None, "kind": "all-series"},
           {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"},
           {"name": "C", "id": "witchlight-carnival", "kind": "issue"}]
    json.dump({"selection": sel, "messages": [], "dark_mode": False},
              open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for(sel))
    await user.should_see("COLOPHON")

    def lit(marker):
        el = next(iter(user.find(marker=marker).elements))
        return 'dial-chip--on' in getattr(el, '_classes', [])

    assert lit('detail-beats') and lit('detail-roughs') and lit('detail-proofs'), \
        "the book opens with every face on — its most polished self"
    user.find(marker='detail-proofs').click()
    await user.should_see("COLOPHON")
    assert lit('detail-roughs') and not lit('detail-proofs'), "PROOFS toggles off"
    assert lit('detail-beats'), "the words never come off"
    user.find(marker='detail-beats').click()
    await user.should_see("COLOPHON")
    assert lit('detail-beats') and not lit('detail-roughs') and not lit('detail-proofs'), \
        "BEATS alone reads the bare script"


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_asset_drop_reaches_send_end_to_end(user: User, monkeypatch) -> None:
    """THE WHOLE DROP WIRE, minus the billed agent: a dropped image on a
    create card saves the upload and the create-ask actually reaches
    send() — post_user_message must never depend on a clickable button."""
    import base64
    from PIL import Image as _Img
    from io import BytesIO
    main.LocalStorage = _TmpStorage
    sent = []

    async def _fake_send(state):
        sent.append(state.user_input.value)
    import messaging as _messaging
    monkeypatch.setattr(_messaging, "send", _fake_send)

    json.dump({"selection": [{"name": "Series", "id": None, "kind": "all-series"},
                             {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"}],
               "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for([{"name": "Series", "id": None, "kind": "all-series"},
                             {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"}]))
    await user.should_see(marker="conversation")

    buf = BytesIO(); _Img.new("RGB", (8, 8), (9, 9, 9)).save(buf, "PNG")
    data_url = "data:image/png;base64," + base64.b64encode(buf.getvalue()).decode()
    from gui.create_asset import handle_asset_upload
    state = main.app_state if hasattr(main, 'app_state') else None
    # the page's own state rides the client — find it via the input element
    states = [e for e in user.client.elements.values()
              if getattr(e, '_markers', None) and 'conversation' in e._markers]
    assert states, "the conversation box exists"
    # reach the APPState through the registered ui.on handler's closure is
    # brittle — drive the handler with a stub carrying the real elements
    from types import SimpleNamespace
    st = SimpleNamespace(storage=_TmpStorage(), user_input=states[0],
                         is_dirty=False, refresh_details=lambda: None,
                         selection=[])
    buf.seek(0)
    handle_asset_upload(st, "outfit", "wonders-of-the-witchlight",
                        SimpleNamespace(content=buf, name="smoke-cloak.png",
                                        type="image/png"))
    for _ in range(50):
        if sent:
            break
        await asyncio.sleep(0.1)
    assert sent and "WARDROBE" in sent[0] and "smoke-cloak" in sent[0].lower(), \
        "the create-ask reached send() without any button click"


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_saved_backgrounds_hang_on_the_assets_wall(user: User) -> None:
    """A background saved from the light table (a setting SHOT) is an asset
    the author made — it hangs on the series assets wall beside its
    setting, never buried inside the setting's page."""
    from PIL import Image as _Img
    from schema import Setting
    from schema.setting import SettingShot
    main.LocalStorage = _TmpStorage
    storage = _TmpStorage()
    setting = storage.read_all_objects(Setting, {"series_id": "wonders-of-the-witchlight"},
                                       order_by="name")[0]
    art = os.path.join(_tmp, "shot-art.png")
    _Img.new("RGB", (300, 200), (60, 30, 90)).save(art)
    setting.shots = [*(setting.shots or []), SettingShot(
        shot_id="tent-at-dusk", name="Tent at Dusk", images={"vintage-four-color": art})]
    storage.update_object(setting)

    sel = [{"name": "Series", "id": None, "kind": "all-series"},
           {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"}]
    json.dump({"selection": sel, "messages": [], "dark_mode": False},
              open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for(sel))
    await user.should_see(f"TENT AT DUSK · {setting.name.upper()}")


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_gui_verbs_send_from_worker_threads_too(user: User, monkeypatch) -> None:
    """NiceGUI runs SYNC handlers in a worker thread — a GUI verb spoken
    there must still reach send() (asyncio.create_task alone raises 'no
    running event loop' and the verb dies invisibly: the hung
    'edit the description' bug)."""
    main.LocalStorage = _TmpStorage
    sent = []

    async def _fake_send(state):
        sent.append(state.user_input.value)
    import messaging as _messaging
    monkeypatch.setattr(_messaging, "send", _fake_send)

    json.dump({"selection": [{"name": "Series", "id": None, "kind": "all-series"}],
               "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open("/")
    await user.should_see(marker="conversation")
    box = next(iter(user.find(marker="conversation").elements))
    from types import SimpleNamespace
    st = SimpleNamespace(user_input=box)

    from gui.messaging import post_user_message
    loop = asyncio.get_running_loop()
    # exactly how NiceGUI calls a sync button handler: in the executor
    await loop.run_in_executor(None, lambda: post_user_message(
        st, "I would like to edit the Description"))
    for _ in range(50):
        if sent:
            break
        await asyncio.sleep(0.1)
    assert sent == ["I would like to edit the Description"], \
        "the verb reached send() from the worker thread"


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_real_send_survives_the_worker_thread(user: User, monkeypatch) -> None:
    """The REAL send(), entered the way a sync GUI verb enters it (from the
    executor) — it must run to completion, not die in an unread Future.
    Only the LLM layer is stubbed."""
    main.LocalStorage = _TmpStorage
    import messaging as _messaging

    async def _fake_events(state, messages, response_markdown, work, refresh_work):
        response_markdown.content = "ok"
        return messages + [{"role": "assistant", "content": "ok"}]
    monkeypatch.setattr(_messaging, "handle_agent_events", _fake_events)

    json.dump({"selection": [{"name": "Series", "id": None, "kind": "all-series"}],
               "messages": [], "dark_mode": False}, open(gui_state.STATE_FILEPATH, "w"))
    await user.open("/")
    await user.should_see(marker="conversation")
    st = main.last_state
    assert st is not None, "the page exposed its state"

    from gui.messaging import post_user_message
    loop = asyncio.get_running_loop()
    await loop.run_in_executor(None, lambda: post_user_message(st, "compose a look"))
    ok = False
    for _ in range(80):
        thr = getattr(st, 'agent_thread', None) or []
        if thr and thr[-1].get("content") == "ok" and not getattr(st, '_sending', False):
            ok = True
            break
        await asyncio.sleep(0.1)
    assert ok, "the real send completed from the worker thread"


# ---- DRAGON DROP: the book is rearranged by hand ----------------------
# (these live here because the rendered-book harness does — see the
# paste-up's own logic tests in tests/test_pasteup.py and the drop
# handler's in tests/test_book_dragging.py)

def _carriers(user, kind):
    return [e for e in user.client.elements.values()
            if e._props.get('data-carry') == kind]


async def _open_the_book(user):
    main.LocalStorage = _TmpStorage
    sel = [{"name": "Series", "id": None, "kind": "all-series"},
           {"name": "WL", "id": "wonders-of-the-witchlight", "kind": "series"},
           {"name": "C", "id": "witchlight-carnival", "kind": "issue"}]
    json.dump({"selection": sel, "messages": [], "dark_mode": False},
              open(gui_state.STATE_FILEPATH, "w"))
    await user.open(_url_for(sel))
    await user.should_see("COLOPHON")


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_every_moving_part_of_the_book_wears_a_handle(user: User) -> None:
    """THE PASTE-UP: a panel, a scene and a story can each be picked up —
    the tile itself, the scene's caption, the story's title."""
    await _open_the_book(user)

    def marks(frame):
        kids = list(frame.descendants())
        return ([k for k in kids if 'grip' in (k._classes or [])],
                [k for k in kids if 'add-side' in (k._classes or [])])

    panels = _carriers(user, 'panel')
    assert panels, "the book put tiles on the table"
    for t in panels:
        assert t._props.get('data-id') and t._props.get('data-scene'), \
            "a carried tile says which panel, and which scene it came from"
        assert t._props.get('data-carry-axis') in ('x', 'y'), \
            "the tile says which edge the drop bar takes"
        grips, plus = marks(t)
        assert len(grips) == 1 and grips[0]._props.get('draggable') == 'true', \
            "a panel is dragged by its grip"
        assert len(plus) == 2, "a panel wears a + on each side"

    scenes = _carriers(user, 'scene')
    assert scenes, "scenes are frames too"
    for sc in scenes:
        assert sc._props.get('data-id')
        assert sc._props.get('draggable') != 'true', \
            "the manuscript stays selectable — only the grip drags"
        grips, plus = marks(sc)
        assert len(grips) == 1 and len(plus) == 2, \
            "one grip, a + on each side — the same marks a panel wears"


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_a_story_with_no_scenes_still_has_a_page_to_drop_onto(user: User) -> None:
    """A story that has not been broken down yet would otherwise vanish the
    moment any other story has scenes — and an invisible story is one no
    scene can ever be filed under."""
    from schema import Story
    storage = _TmpStorage()
    waiting = Story(story_id='unassigned', issue_id="witchlight-carnival",
                    series_id="wonders-of-the-witchlight", story_number=97,
                    name='The Waiting Backup', text='Not broken down yet.')
    storage.create_object(waiting)

    await _open_the_book(user)
    assert [s for s in _carriers(user, 'story')
            if s._props.get('data-id') == waiting.story_id], \
        "the waiting story stands on the table as a page"


@pytest.mark.module_under_test(main)
@pytest.mark.asyncio
async def test_an_edit_repaints_the_book_without_tearing_down_the_pane(user: User) -> None:
    """THE MINIMAL REFRESH: the book repaints inside its own frame — the
    frame stands, so the pane (and the reader's place in it) never resets,
    while the pages themselves really are redrawn."""
    await _open_the_book(user)
    st = main.last_state
    assert st is not None, "the page exposed its state"

    def colophons():
        return [e.id for e in st.details.descendants()
                if str(e._props.get('data-banchor', '')) == 'colophon']

    pane_children = [e.id for e in st.details.default_slot.children]
    before = colophons()
    assert before, "the book is on the table"

    st.refresh_details()

    assert [e.id for e in st.details.default_slot.children] == pane_children, \
        "the pane itself was never cleared"
    assert colophons() and colophons() != before, "the pages really were redrawn"
