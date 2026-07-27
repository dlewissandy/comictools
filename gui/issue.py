"""
THE OPEN BOOK: the issue view IS the comic.

Open an issue and the book lies on the table in side-by-side spreads —
covers are pages, every STORY is a manuscript page (comics run features
and backups), scenes hold their place as manuscript pages until their
beats flow as live tiles across the page turns, FULL-PAGE INSERTS
(posters, ads, the mailbag) slot in wherever they're anchored, and the
book closes with the back cover and a COLOPHON.

Everything is done ON the book: PICK A THING UP AND PUT IT WHERE IT GOES
— panels, scenes and stories all drag (see BOOK_DRAG_JS and the paste-up
board in helpers/pasteup.py); ‹ › still steps them one at a time, ✕
tears them out; ✏️ edits any text in place (or hands it to the coauthor
to work on together); a tile's aspect and size (1x/2x/3x) turn right on
the tile and the whole book reflows continuously.  The DETAIL DIAL in
the masthead reads the book at STORIES, SCENES, or BEATS altitude; the
masthead stays put and the book remembers your spot — an edit repaints
the book INSIDE its own frame, so the pane is never torn down and the
reader keeps their place on the table.
"""
import os
from contextlib import nullcontext

from loguru import logger
from nicegui import ui

from schema import (ComicStyle, Issue, Cover, Insert, Panel, SceneModel, Page,
                    Story, FrameLayout)
from gui.elements import header, crud_button, CrudButtonKind
from gui.state import APPState
from gui.messaging import post_user_message
from gui.selection import SelectionItem, SelectedKind


# ONE GRAPHICAL METAPHOR, in the browser.  Every frame in the book —
# panel, scene, story, page — carries data-carry (what it is), data-id
# (which one), and which page turn lies each way.  It is dragged by its
# GRIP, and it answers a drag two ways: over its BODY the two swap, over
# the GUTTER at its edge a bar stands in the seam and the carried thing is
# inserted there.  A frame that is a valid PARENT takes the thing INTO it.
# One global handler serves every repaint — main.py ships it in the page
# head, because head HTML cannot be added after the page loads.
BOOK_DRAG_JS = """
<script>
if (!window._bookDragInit) {
  window._bookDragInit = true;

  let carried = null;

  const unit = (t) => (t && t.closest) ? t.closest('[data-carry]') : null;

  // WHAT MAY LAND ON WHAT.  Same kind on same kind always works — that is
  // the swap and the insert.  Otherwise a thing may land on a valid
  // PARENT: a panel into a scene, a scene into a story.  A full page binds
  // at a page turn, so it may land on anything the book prints.
  const PARENT = {panel: 'scene', scene: 'story'};
  const accepts = (from, onto) =>
      from === onto ? true
    : PARENT[from] === onto ? true
    : from === 'insert' ? ['scene', 'panel', 'page', 'cover'].includes(onto)
    : false;

  // THE TWO ANSWERS.  The outer quarter of a frame is the GUTTER on that
  // side — release there and the carried thing is INSERTED into the seam.
  // The middle half is the frame's BODY — release there and the two SWAP
  // (or, when it is a parent of a different kind, the thing moves INTO it).
  const EDGE = 0.25;
  const dropMode = (e, el, from) => {
    const r = el.getBoundingClientRect();
    // OUTSIDE the frame — the pointer is in the seam beside it.  Which way
    // it escaped says which side of it the drop lands on, whatever the
    // frame's own reading axis is.
    const dx = e.clientX < r.left ? e.clientX - r.left
             : (e.clientX > r.right ? e.clientX - r.right : 0);
    const dy = e.clientY < r.top ? e.clientY - r.top
             : (e.clientY > r.bottom ? e.clientY - r.bottom : 0);
    if (dx || dy) return (Math.abs(dx) >= Math.abs(dy) ? dx : dy) < 0 ? 'before' : 'after';
    // INSIDE — the outer quarter along the reading axis is this frame's
    // own gutter; the middle half is its body
    const frac = el.dataset.carryAxis === 'y' ? (e.clientY - r.top) / r.height
                                              : (e.clientX - r.left) / r.width;
    if (frac < EDGE) return 'before';
    if (frac > 1 - EDGE) return 'after';
    return from === el.dataset.carry ? 'swap' : 'into';
  };

  const MARKS = ['carry-before', 'carry-after', 'carry-swap', 'carry-into'];
  const clearMarks = () => document.querySelectorAll('.' + MARKS.join(', .'))
      .forEach(el => el.classList.remove(...MARKS));

  const usable = (el) =>
    el && el !== carried && !carried.contains(el) && !el.contains(carried)
    && accepts(carried.dataset.carry, el.dataset.carry);

  // how far the pointer is from a frame — 0 while inside it
  const gap = (r, x, y) => Math.hypot(
    x < r.left ? r.left - x : (x > r.right ? x - r.right : 0),
    y < r.top ? r.top - y : (y > r.bottom ? y - r.bottom : 0));

  // THE GUTTER BELONGS TO THE PAGE, NOT TO EITHER PANEL.  Aiming between
  // two frames puts the pointer on the white channel between them — on the
  // page itself — so the frame under the cursor is not one that can take
  // the drop.  Reach for the NEAREST frame that can: the seam you are
  // pointing at is its edge, and dropMode reads the pointer as outside it,
  // which is exactly 'before' or 'after'.  (Without this, a drop aimed at
  // a gap silently did nothing — the gap was the one place you could not
  // aim, and the only place that means 'between'.)
  const REACH = 44;
  const nearest = (e) => {
    let best = null, bestGap = REACH;
    document.querySelectorAll('[data-carry]').forEach((el) => {
      if (!usable(el)) return;
      const d = gap(el.getBoundingClientRect(), e.clientX, e.clientY);
      if (d < bestGap) { bestGap = d; best = el; }
    });
    return best;
  };

  // the drop target under the pointer, or null when nothing here takes it
  const landing = (e) => {
    if (!carried) return null;
    const under = unit(e.target);
    if (usable(under)) return under;
    return nearest(e);
  };

  document.addEventListener('dragstart', (e) => {
    // A FRAME IS DRAGGED BY ITS GRIP, and by nothing else — so the words
    // inside every frame stay selectable under the hand
    const grip = e.target.closest && e.target.closest('.grip');
    const src = grip ? unit(grip) : null;
    if (!src) { e.preventDefault(); return; }
    carried = src;
    src.classList.add('carried');
    document.body.classList.add('book-carrying');
    try {
      e.dataTransfer.effectAllowed = 'move';
      // a payload of our OWN type: the page's file-drop forwarder tests for
      // 'Files' and must never mistake a paste-up drag for a dropped image
      e.dataTransfer.setData('application/x-book-unit', src.dataset.carry || '');
    } catch (_err) {}
  });

  document.addEventListener('dragover', (e) => {
    if (!carried) return;
    const onto = landing(e);
    clearMarks();
    if (!onto) return;
    e.preventDefault();
    e.dataTransfer.dropEffect = 'move';
    onto.classList.add('carry-' + dropMode(e, onto, carried.dataset.carry));
  });

  document.addEventListener('drop', (e) => {
    if (!carried) return;
    const onto = landing(e);
    const src = carried;
    carried = null;
    src.classList.remove('carried');
    document.body.classList.remove('book-carrying');
    clearMarks();
    if (!onto) return;
    e.preventDefault();
    e.stopPropagation();
    const mode = dropMode(e, onto, src.dataset.carry);
    emitEvent('book_move', {
      kind: src.dataset.carry, id: src.dataset.id, scene: src.dataset.scene || '',
      onto: onto.dataset.carry, ontoId: onto.dataset.id || '',
      ontoScene: onto.dataset.scene || '', ontoAt: onto.dataset.at || '',
      // WHICH PAGE TURN this spot stands at — a full page binds at a turn,
      // so every sheet and tile says what turn lies to its left and right
      turn: (mode === 'after' ? onto.dataset.turnAfter : onto.dataset.turnBefore) || '',
      mode: mode});
  });

  document.addEventListener('dragend', () => {
    if (carried) carried.classList.remove('carried');
    carried = null;
    document.body.classList.remove('book-carrying');
    clearMarks();
  });

  // THE BOOK KEEPS YOUR PLACE: the reader's scroll is remembered as they
  // read, so a repaint can put the table back exactly where they left it.
  document.addEventListener('scroll', (e) => {
    const pane = e.target;
    if (!(pane && pane.classList && pane.classList.contains('q-scrollarea__container')
          && pane.closest && pane.closest('.bookroom'))) return;
    const h = pane.scrollHeight;
    // A REPAINT COLLAPSES THE BOOK for a frame or two, and the browser
    // snaps the scroll to the top.  That scroll is the DOM's, not the
    // reader's — a shorter book means this is not where they were reading.
    if (h + 4 >= (window._bookScrollH || 0)) window._bookScrollTop = pane.scrollTop;
    window._bookScrollH = h;
  }, true);
  window.bookKeepPlace = () => {
    // the pages arrive over several frames — chase the remembered spot
    // until the book stands tall enough to hold it, then stop
    const top = window._bookScrollTop || 0;
    if (!top) return;
    let tries = 0;
    const put = () => {
      const pane = document.querySelector('.bookroom .q-scrollarea__container');
      if (pane) {
        pane.scrollTop = top;
        if (Math.abs(pane.scrollTop - top) < 2 || ++tries > 40) return;
      } else if (++tries > 40) return;
      requestAnimationFrame(put);
    };
    requestAnimationFrame(put);
  };
}
</script>
"""


def apply_book_move(state, a: dict) -> str:
    """A DROP LANDS: turn one paste-up gesture into the book's new order.

    The payload names only what the DOM knows (what was carried, what it
    landed on); which issue is open comes from the selection at drop time,
    so this one handler serves every book the author opens.
    """
    from helpers import pasteup
    sel = state.selection
    iidx = next((i for i in range(len(sel) - 1, -1, -1)
                 if sel[i].kind == SelectedKind.ISSUE), None)
    if iidx is None or iidx == 0:
        return ""
    issue_id, series_id = sel[iidx].id, sel[iidx - 1].id
    storage = state.storage
    kind, onto, mode = a.get('kind'), a.get('onto'), a.get('mode', 'before')
    src_id, onto_id = a.get('id'), a.get('ontoId')
    if not src_id:
        return ""
    try:
        # ---- THE BODY: two of a kind trade places -----------------------
        if mode == 'swap':
            if kind == 'panel':
                return pasteup.swap_panels(storage, series_id, issue_id,
                                           a.get('scene'), src_id,
                                           a.get('ontoScene'), onto_id)
            if kind == 'scene':
                return pasteup.swap_scenes(storage, series_id, issue_id, src_id, onto_id)
            if kind == 'story':
                if not onto_id:
                    return ("⚠️ the issue's own script always opens the book — "
                            "it trades places with nothing")
                return pasteup.swap_stories(storage, series_id, issue_id, src_id, onto_id)
            if kind == 'insert':
                return pasteup.swap_inserts(storage, series_id, issue_id, src_id, onto_id)
            return ""

        # ---- A PARENT: the thing moves into it --------------------------
        if mode == 'into':
            if kind == 'panel' and onto == 'scene':
                return pasteup.paste_panel(storage, series_id, issue_id,
                                           a.get('scene'), src_id, onto_id, None)
            if kind == 'scene' and onto == 'story':
                at = a.get('ontoAt')
                return pasteup.file_scene_under_story(
                    storage, series_id, issue_id, src_id, onto_id or None,
                    before_scene_number=int(at) if at else None)
            # a full page has no parent — it binds at the turn it landed on
            if kind == 'insert':
                mode = 'after'
            else:
                return ""

        # ---- THE GUTTER: it is inserted into the seam --------------------
        if kind == 'insert':
            # A FULL PAGE BINDS AT A PAGE TURN: the spot it landed on says
            # which turn lies that way, and a page dropped beside another
            # page of the same turn takes its place in that run
            turn = a.get('turn')
            return pasteup.paste_insert(
                storage, series_id, issue_id, src_id,
                anchor=int(turn) if str(turn).lstrip('-').isdigit() else 0,
                beside=(onto_id if onto == 'insert' else None), mode=mode)
        if kind == 'panel' and onto == 'panel':
            return pasteup.paste_panel(storage, series_id, issue_id,
                                       a.get('scene'), src_id,
                                       a.get('ontoScene'), onto_id, mode)
        if kind == 'panel' and onto == 'scene':
            return pasteup.paste_panel(storage, series_id, issue_id,
                                       a.get('scene'), src_id, onto_id, None)
        if kind == 'scene' and onto in ('scene', 'panel'):
            dst = onto_id if onto == 'scene' else a.get('ontoScene')
            return pasteup.paste_scene(storage, series_id, issue_id, src_id, dst, mode)
        if kind == 'scene' and onto == 'story':
            at = a.get('ontoAt')
            return pasteup.file_scene_under_story(
                storage, series_id, issue_id, src_id, onto_id or None,
                before_scene_number=int(at) if at else None)
        if kind == 'story' and onto == 'story':
            if not onto_id:
                # the issue's own script always opens the book — nothing
                # runs ahead of it, so there is no move to make
                return ("⚠️ the issue's own script always opens the book — "
                        "drop the story beside another story instead")
            return pasteup.paste_story(storage, series_id, issue_id, src_id, onto_id, mode)
    except FileExistsError as ex:
        logger.error(f"book move refused: {ex}")
        return "⚠️ that move was refused — a folder already stands there; nothing was changed"
    except Exception as ex:
        logger.exception(f"book move failed: {ex}")
        return f"⚠️ that move didn't land — {ex}"
    return ""


def insert_scene_beside(storage, series_id, issue_id, scene_id, offset=1):
    """A NEW SCENE lands beside its neighbor (offset 0 = before, 1 = after)
    and the book renumbers around it.  It joins the neighbor's story and
    wears the neighbor's style — a scene laid next to this one is part of
    the same feature until the author says otherwise.  Bare by default:
    an unwritten scene waiting for its words.  None when the neighbor is
    gone."""
    sibs = sorted(storage.read_all_objects(SceneModel, primary_key={
        "series_id": series_id, "issue_id": issue_id}), key=lambda s: s.scene_number)
    i = next((j for j, s in enumerate(sibs) if s.scene_id == scene_id), None)
    if i is None:
        return None
    neighbor = sibs[i]
    fresh = SceneModel(
        # create_object assigns the real unique id — this is a placeholder
        scene_id='unassigned', issue_id=issue_id, series_id=series_id,
        story_id=neighbor.story_id, name='Unwritten scene', story='',
        style_id=neighbor.style_id, scene_number=i + offset + 1)
    storage.create_object(fresh)
    sibs.insert(i + offset, fresh)
    for j, s in enumerate(sibs):
        if s.scene_number != j + 1:
            s.scene_number = j + 1
            storage.update_object(s)
    return fresh


def insert_story_beside(storage, series_id, issue_id, story_id, offset=1):
    """A NEW STORY lands beside its neighbor in the running order (offset
    0 = before, 1 = after) and the book renumbers around it.  Bare by
    default: comics run features and backups, and a fresh backup starts as
    a blank manuscript page.  None when the neighbor is gone."""
    sibs = sorted(storage.read_all_objects(Story, primary_key={
        "series_id": series_id, "issue_id": issue_id}), key=lambda s: s.story_number)
    i = next((j for j, s in enumerate(sibs) if s.story_id == story_id), None)
    if i is None:
        return None
    fresh = Story(story_id='unassigned', issue_id=issue_id, series_id=series_id,
                  story_number=i + offset + 1, name='Unwritten story', text='')
    storage.create_object(fresh)
    sibs.insert(i + offset, fresh)
    for j, s in enumerate(sibs):
        if s.story_number != j + 1:
            s.story_number = j + 1
            storage.update_object(s)
    return fresh


def insert_panel_beside(storage, series_id, issue_id, scene_id, panel_id,
                        offset, aspect=None, beat='', description='',
                        shape_locked=False):
    """A NEW PANEL lands beside its neighbor (offset 0 = before, 1 = after)
    and the siblings renumber — the book reflows.  Bare by default: an
    unwritten panel whose beat waits to be penciled in.  Returns the new
    Panel, or None when the neighbor is gone."""
    sibs = sorted(storage.read_all_objects(Panel, primary_key={
        "series_id": series_id, "issue_id": issue_id, "scene_id": scene_id}),
        key=lambda p: p.panel_number)
    i = next((j for j, p in enumerate(sibs) if p.panel_id == panel_id), None)
    if i is None:
        return None
    neighbor = sibs[i]
    new_panel = Panel(
        # create_object assigns the real unique id — this is a placeholder
        panel_id='unassigned', issue_id=issue_id, series_id=series_id,
        scene_id=scene_id, name='Unwritten panel',
        beat=beat, description=description,
        aspect=(aspect or neighbor.aspect), panel_number=i + offset + 1,
        character_references=[], narration=[], dialogue=[],
        image=None, reference_images=[])
    if shape_locked:
        new_panel.shape_locked = True
    storage.create_object(new_panel)
    sibs.insert(i + offset, new_panel)
    for j, p in enumerate(sibs):
        if p.panel_number != j + 1:
            p.panel_number = j + 1
            storage.update_object(p)
    return new_panel


def dress_panel_from_image(state, storage, series_id, issue_id, scene_id,
                           panel_id, e, note=lambda text: None):
    """A DROPPED IMAGE DRESSES A PLACEHOLDER PANEL: the picture lays on
    its light table as the background plate, the frame takes (and LOCKS)
    the image's own shape, and — only where the author hasn't written —
    the panel names itself from the file and its description is written
    from the picture on the drawing board.  Nothing the author wrote is
    ever clobbered, and the studio never freezes waiting for words."""
    import io
    from PIL import Image as _Image
    panel = storage.read_object(Panel, {"series_id": series_id,
                                        "issue_id": issue_id,
                                        "scene_id": scene_id,
                                        "panel_id": panel_id})
    if panel is None:
        note("⚠️ that panel is gone — reopen the book and drop again")
        return None
    data = e.content.read()
    try:
        with _Image.open(io.BytesIO(data)) as im:
            ratio = im.width / max(im.height, 1)
    except Exception:
        note("⚠️ that file doesn't read as an image — the panel stands as it was")
        return None
    locator = storage.upload_image(obj=panel, name=e.name,
                                   data=io.BytesIO(data), mime_type=e.type)
    fresh = storage.read_object(Panel, panel.primary_key) or panel
    fresh.aspect = (FrameLayout.LANDSCAPE if ratio > 1.15 else
                    FrameLayout.PORTRAIT if ratio < 0.87 else FrameLayout.SQUARE)
    fresh.shape_locked = True
    fresh.figure_images['background/plate'] = locator
    provisional = None
    if (fresh.name or '').strip().lower() in ('', 'unwritten panel'):
        # a provisional name from the file — the CONTENT names it for real
        # when the describer reads the picture (below)
        stem = os.path.splitext(os.path.basename(e.name or ''))[0]
        provisional = (stem.replace('-', ' ').replace('_', ' ').strip()
                       or 'Dropped panel')
        fresh.name = provisional
    storage.update_object(fresh)
    state.is_dirty = True
    note(f"🖼 panel {fresh.panel_number} took the dropped image — it lies on "
         f"the light table as the background, the frame locked to the "
         f"image's own shape")

    # THE WORDS FROM THE PICTURE — the panel's NAME, its BEAT and its
    # BRIEF, only where the author hasn't written, off the event loop:
    # they land when they land.  ALL THREE, because a dropped panel that
    # gets a brief but no beat reads as blank in the book: the beat is the
    # face a panel shows at the BEATS altitude, and a picture can say it
    # as well as it says the brief.
    if provisional or not (fresh.description or '').strip() \
            or not (fresh.beat or '').strip():
        pk = dict(fresh.primary_key)

        def job():
            from pydantic import BaseModel as _BM
            from helpers.generator import invoke_generate_api

            class PanelWords(_BM):
                name: str
                beat: str
                description: str
            return invoke_generate_api(
                "Look at this comic panel image and write three things "
                "about it.\n\n"
                "NAME — 2-4 words, unique to what THIS picture shows (its "
                "subject or moment, never a generic label).\n\n"
                "BEAT — the moment this panel shows, in 1-3 sentences, "
                "written to STAND ENTIRELY ON ITS OWN.  State plainly what "
                "is VISIBLE in the frame (subject, action, staging) in the "
                "present tense.  No interior or mental states ('realizes', "
                "'decides') — write what those LOOK like instead.  This is "
                "the line a reader skims to follow the story across a "
                "page, so lead with what HAPPENS, not with the framing.\n\n"
                "DESCRIPTION — the full visual brief: what the panel shows "
                "in enough detail that an artist could re-ink it "
                "faithfully (subject, action, staging, setting, lighting, "
                "palette; one short paragraph).\n\n"
                "Both use present tense and comics vocabulary — panel, "
                "frame, figure — never camera talk.",
                image=locator, text_format=PanelWords)

        def after(words, provisional=provisional):
            if words is None:
                return
            p2 = storage.read_object(Panel, pk)
            if p2 is None:
                return
            changed = False
            wname = (getattr(words, 'name', '') or '').strip()
            if wname and provisional and (p2.name or '').strip() == provisional:
                # the content names it — unless the author renamed meanwhile
                p2.name = wname
                changed = True
            wbeat = (getattr(words, 'beat', '') or '').strip()
            wrote = []
            if wbeat and not (p2.beat or '').strip():
                p2.beat = wbeat             # the author got there first? theirs wins
                changed = True
                wrote.append('beat')
            wdesc = (getattr(words, 'description', '') or '').strip()
            if wdesc and not (p2.description or '').strip():
                p2.description = wdesc      # …and the same for the brief
                changed = True
                wrote.append('brief')
            if changed:
                storage.update_object(p2)
                state.is_dirty = True
                note(f"✍️ the picture named its panel — “{p2.name}”"
                     + (f" — and wrote its {' and its '.join(wrote)}" if wrote else ""))
        from helpers.render_queue import enqueue_renders
        enqueue_renders(state, [("reading the dropped panel", job, after)],
                        role='the Editor')
    return fresh


def view_issue(state: APPState):
    """THE BOOK REPAINTS ITSELF.  Everything the author does on the book —
    a drag, a re-shape, a rewrite — changes the book, not the room it lies
    in.  So the book lives in its own refreshable frame: an edit redraws
    the pages and leaves the masthead, the detail dial and the reader's
    place on the table exactly where they were."""
    selection = state.selection
    storage = state.storage
    series_id = selection[-2].id if len(selection) > 1 else None
    issue_id = selection[-1].id
    issue = storage.read_object(cls=Issue, primary_key={"series_id": series_id,
                                                        "issue_id": issue_id}) if series_id else None
    if issue is None:
        state.clear_details()
        with state.details:
            ui.markdown(f"Issue with ID {issue_id} not found.")
        return

    with state.details:
        @ui.refreshable
        def book_frame():
            _paint_issue(state)
        book_frame()
    state.live_repaint(book_frame.refresh, state._repaint_key())


def _paint_issue(state: APPState):
    selection = state.selection
    storage = state.storage

    series_id = selection[-2].id if len(selection) > 1 else None
    issue_id = selection[-1].id
    issue = storage.read_object(cls=Issue, primary_key={"series_id": series_id, "issue_id": issue_id}) if series_id else None
    details = state.details
    if issue is None:
        ui.markdown(f"Issue with ID {issue_id} not found.")
        return

    if issue.style_id:
        style = storage.read_object(cls=ComicStyle, primary_key={"style_id": issue.style_id})
        if style is None:
            logger.warning(f"Issue {issue.id} has style set to {issue.style_id} but style not found.")

    # ---- view state: detail dial + remembered spot ----------------------
    if not hasattr(state, '_book_detail'):
        state._book_detail = {}
    if not hasattr(state, '_book_faces'):
        state._book_faces = {}
    if not hasattr(state, '_book_anchor'):
        state._book_anchor = {}
    detail = state._book_detail.get(issue_id, 'book')
    # an older session stored a single altitude — it maps onto the filters
    if detail in ('beats', 'roughs', 'proofs'):
        state._book_faces[issue_id] = {'beats'} | ({detail} - {'beats'})
        detail = 'book'
        state._book_detail[issue_id] = detail
    # THE FACE FILTERS: every panel shows its most polished selected face
    # (proof over rough over beat).  BEATS is the floor — the words are
    # always on, because a comic page is never blank: before art exists,
    # the script speaks.  ROUGHS and PROOFS layer over it as toggles.
    faces = state._book_faces.setdefault(issue_id, {'beats', 'roughs', 'proofs'})

    def set_detail(d):
        state._book_detail[issue_id] = d
        # a dial flip opens the book at its FRONT, not wherever the old
        # altitude happened to be scrolled — unless a door already chose a
        # destination (the 'N panels' chip anchors the scene's first panel)
        state._book_anchor.setdefault(issue_id, 'masthead-top')
        state.refresh_details()

    def set_faces(f):
        state._book_faces[issue_id] = {'beats'} | set(f)
        set_detail('book')

    def remember_spot(anchor):
        state._book_anchor[issue_id] = anchor

    # ---- one read of the whole book -----------------------------------
    # ONE READ, RE-READABLE: the pages repaint on their own (see `pages()`
    # below), and a repaint must see the book as it now stands — so the
    # read is a step the pages can take again, not a one-shot at the top.
    scenes_all = panels_by_scene = panel_of = stories_all = inserts_all = None
    scene_by_id = roster = covers_all = cover_at = ledger = export_dir = None

    def read_the_book():
        nonlocal scenes_all, panels_by_scene, panel_of, stories_all, inserts_all
        nonlocal scene_by_id, roster, covers_all, cover_at, ledger, export_dir
        scenes_all = storage.read_all_objects(SceneModel, primary_key={"series_id": series_id, "issue_id": issue_id},
                                              order_by="scene_number")
        panels_by_scene = {sc.scene_id: storage.read_all_objects(
            Panel, primary_key={"series_id": series_id, "issue_id": issue_id, "scene_id": sc.scene_id},
            order_by="panel_number") for sc in scenes_all}
        panel_of = {p.panel_id: p for ps in panels_by_scene.values() for p in ps}

        stories_all = storage.read_all_objects(Story, primary_key={"series_id": series_id, "issue_id": issue_id})
        stories_all.sort(key=lambda s: s.story_number)
        inserts_all = storage.read_all_objects(Insert, primary_key={"series_id": series_id, "issue_id": issue_id})
        inserts_all.sort(key=lambda i: (i.after_scene_number, getattr(i, 'slot', 0), i.insert_id))

        scene_by_id = {sc.scene_id: sc for sc in scenes_all}
        # THE CAST ROSTER, read once: a scene's cast/props strip (now living in
        # the book, not a page of its own) wears NAMES, not ids
        from schema import CharacterModel as _CharacterModel
        roster = {c.character_id: c for c in
                  storage.read_all_objects(_CharacterModel, primary_key={"series_id": series_id})}
        covers_all = storage.read_all_objects(Cover, primary_key={"series_id": series_id, "issue_id": issue_id})
        cover_at = {}
        for c in covers_all:
            cover_at.setdefault(c.location.value, c)

        # THE LAYOUT IS REMEMBERED: quietly persist the stitched pagination so
        # the print, the page chips, and the book never drift apart — BEFORE
        # reading the coverage truth the colophon prints
        try:
            from helpers.stitcher import remember_stitch
            remember_stitch(storage, series_id, issue_id)
        except Exception as ex:
            logger.warning(f"remember_stitch skipped: {ex}")
        # ONE PRODUCTION LEDGER: the single truth the masthead badge, the
        # colophon and the Editor all quote — computed once per paint
        from helpers.ledger import issue_ledger
        ledger = issue_ledger(storage, series_id, issue_id)
        # exports land under the HOUSE's own root — the root 'data' sees
        # nothing under mount-all, and the colophon's download chips must appear
        export_dir = os.path.join(str(storage.base_path), "series", series_id, "issues", issue_id, "exports")

    read_the_book()

    def open_panel(state, series_id, issue_id, scene_id, panel_id):
        """Walk from the book into a panel's light table."""
        sc = storage.read_object(SceneModel, {"series_id": series_id, "issue_id": issue_id,
                                              "scene_id": scene_id})
        p = storage.read_object(Panel, {"series_id": series_id, "issue_id": issue_id,
                                        "scene_id": scene_id, "panel_id": panel_id})
        base = state.selection
        # the issue anchors the chain — trim anything deeper before descending
        idx = next((i for i, s in enumerate(base) if s.kind.value == 'issue'), None)
        if idx is not None:
            base = base[:idx + 1]
        state.change_selection(new=[*base,
            SelectionItem(name=(sc.name if sc else scene_id), id=scene_id, kind=SelectedKind.SCENE),
            SelectionItem(name=(p.name if p else panel_id), id=panel_id, kind=SelectedKind.PANEL)])

    from gui.light_table import table_receipt

    def receipt(text):
        table_receipt(state, text, bench='the open book')
        state.refresh_details()

    # THE PASTE-UP HAND, wired once per client: the handler reads the open
    # issue from the selection at drop time, so it keeps serving whichever
    # book is on the table — a repaint must never stack a second listener.
    if not getattr(state, '_book_drag_wired', False):
        state._book_drag_wired = True

        def _on_book_move(e):
            said = apply_book_move(state, e.args or {})
            if said:
                receipt(said)
            else:
                state.refresh_details()
        ui.on('book_move', _on_book_move)

    def goto(kind, id_, name, anchor=None):
        if anchor:
            remember_spot(anchor)
        idx = next((i for i, s in enumerate(state.selection) if s.kind.value == 'issue'), None)
        base = state.selection[:idx + 1] if idx is not None else state.selection
        state.change_selection(new=[*base, SelectionItem(name=name, id=id_, kind=kind)])

    def open_scene_panel(scene_id, panel_id):
        remember_spot(f'panel-{panel_id}')
        open_panel(state, series_id, issue_id, scene_id, panel_id)

    # ---- shared text editor: THE CONVERSATION IS THE MODAL --------------
    def edit_text_dialog(title, initial, on_save, develop_msg):
        # The words land in the conversation box, prefilled: Enter saves
        # DIRECTLY (one-shot intercept, no agent turn), Shift+Enter breaks
        # a line, an erased prefix stands down — and typing something else
        # entirely simply talks to the Editor (the old 'work on it with
        # me' door, without the detour; develop_msg kept for callers).
        prefix = f"{title}: "
        state.user_input.value = prefix + (initial or '')
        if len(initial or '') > 400:
            # a manuscript needs room — the box opens tall for this edit
            state.user_input.classes('input-tall')

        def _save(text):
            if text is None:
                ui.notify(f'{title} unchanged — write the words after the prompt '
                          f'to rewrite it.', type='info')
                return
            on_save(text)
        state._input_intercept = (prefix, _save, None)
        try:
            state.user_input.run_method('focus')
        except Exception:
            pass
        ui.notify('Enter saves; Shift+Enter for a new line; clear the line to '
                  'change the subject instead.', type='info',
                  position='bottom', timeout=4000)

    # ---- mutations -------------------------------------------------------
    def add_panel_beside(scene_id, panel_id, offset):
        p = insert_panel_beside(storage, series_id, issue_id, scene_id,
                                panel_id, offset)
        if p is not None:
            receipt(f"🆕 a new panel opened {'before' if offset == 0 else 'after'} "
                    f"its neighbor — pencil its beat in")

    def save_beat_text(scene_id, panel_id, value):
        p = storage.read_object(Panel, {"series_id": series_id, "issue_id": issue_id,
                                        "scene_id": scene_id, "panel_id": panel_id})
        if p is None:
            return
        p.beat = value or ""
        storage.update_object(p)
        receipt("✏️ penciled the panel")

    def save_scene_text(scene_id, value):
        sc = storage.read_object(SceneModel, {"series_id": series_id, "issue_id": issue_id,
                                              "scene_id": scene_id})
        if sc is None:
            return
        sc.story = value or ""
        storage.update_object(sc)
        receipt("✏️ rewrote the scene")

    def save_story_text(story_id, value):
        if story_id is None:                     # the issue's own script
            fresh = storage.read_object(Issue, {"series_id": series_id, "issue_id": issue_id})
            fresh.story = value or None
            storage.update_object(fresh)
        else:
            st = storage.read_object(Story, {"series_id": series_id, "issue_id": issue_id,
                                             "story_id": story_id})
            if st is None:
                return
            st.text = value or ""
            storage.update_object(st)
        receipt("✏️ rewrote the story")

    # ---- the tile: a panel living on a page ------------------------------
    # ONE PAGE GEOMETRY, shared with the print: a 6.625 x 10.25in trim
    # around the 6 x 10 live area, gutters between panels (helpers/tilings)
    from helpers.tilings import TRIM_W, TRIM_H, MARGIN_X as MX, MARGIN_Y as MY

    def set_scene_budget(sc, pages):
        fresh = storage.read_object(SceneModel, sc.primary_key)
        if fresh is None:
            return
        fresh.page_budget = pages
        storage.update_object(fresh)
        receipt(f"📐 scene '{fresh.name}' " +
                (f"is budgeted at {pages} page{'s' if pages != 1 else ''} — "
                 f"it opens on a fresh page and fills exactly that many"
                 if pages else "flows freely again — no page budget"))

    def set_story_budget(st, pages):
        fresh = storage.read_object(Story, st.primary_key)
        if fresh is None:
            return
        fresh.page_budget = pages
        storage.update_object(fresh)
        receipt(f"📐 story '{fresh.name}' " +
                (f"is budgeted at {pages} panel page{'s' if pages != 1 else ''} — "
                 f"its scenes flow together to fill exactly that many"
                 if pages else "flows freely again — no page budget"))

    # ---- striking, without spending a turn -------------------------------
    # A DELETE IS NOT A CONVERSATION.  Tearing a panel or a scene out is a
    # move into the wastebasket — reversible, and the cascades (page refs
    # stripped, scenes renumbered, insert anchors carried) all live in the
    # tool BODY, which gui.strike invokes directly.  Routing it through the
    # Editor bought nothing but a billed round-trip to reach the same
    # function.  (The blast-radius deletes — an issue, a series, a house —
    # keep their conversational confirmation; that friction is earned.)
    def _strike_panel(scene_id, p):
        from gui.strike import strike
        from agentic.tools.deleter import delete_panel as _del_panel
        return strike(state, _del_panel,
                      {"series_id": series_id, "issue_id": issue_id,
                       "scene_id": scene_id, "panel_id": p.panel_id},
                      f"panel {p.panel_number}" + (f" ('{p.name}')" if p.name else ""))

    def _strike_scene(sc):
        from gui.strike import strike
        from agentic.tools.deleter import delete_scene as _del_scene
        return strike(state, _del_scene,
                      {"series_id": series_id, "issue_id": issue_id,
                       "scene_id": sc.scene_id},
                      f"the scene '{sc.name}'")

    def scene_menu(sc):
        """Everything a scene needs, hanging off its caption box."""
        with ui.menu():
            ui.menu_item('Open the scene — cast, setting, story',
                         on_click=lambda _, s=sc: goto(SelectedKind.SCENE, s.scene_id, s.name,
                                                       anchor=f'scene-{s.scene_id}'))
            # a PANELED scene shows as tiles, not a card — its caption is
            # the handle, so the layout dialog opens from here too
            ui.menu_item('Layout — pages and feel…',
                         on_click=lambda _, s=sc: open_layout_dialog_for('scene', s))
            ui.menu_item('Add a panel to this scene',
                         on_click=lambda _, s=sc: post_user_message(
                             state, f"Add another panel to scene '{s.name}'."))
            from gui.elements import reveal_in_files, reveal_label, reveal_object_target
            ui.menu_item(f"{reveal_label()} — the scene's files",
                         on_click=lambda _, s=sc: reveal_in_files(
                             reveal_object_target(storage, s)))
            ui.menu_item('Tear this scene out of the book',
                         on_click=lambda _, s=sc: _strike_scene(s))

    def tile(scene_id, panel_id, x, y, w, h, grid_h=10.0, cap_scene=None,
             faces=frozenset(('beats',))):
        p = panel_of.get(panel_id)
        # THE GUTTER IS REAL: the tile draws exactly where the binder prints
        # it — inset half a gutter at every interior edge, flush to the live
        # area at the trim.  The white channel between panels is the page's,
        # not a CSS accident, and it is what the eye reads across (and what
        # a drag aims at to land BETWEEN two panels).
        from helpers.tilings import cell_box
        bx, by, bw, bh = cell_box(x, y, w, h, grid_h)
        box = (f'left: {bx / TRIM_W * 100:.3f}%; top: {by / TRIM_H * 100:.3f}%; '
               f'width: {bw / TRIM_W * 100:.3f}%; height: {bh / TRIM_H * 100:.3f}%;')
        t = ui.element('div').classes('tile').style(box)
        t._props['data-banchor'] = f'panel-{panel_id}'
        # THE PANEL'S FRAME: grip, a + on each side, and the two drop faces.
        # A WIDE tile stacks with the tiles above and below it, a TALL one
        # sits beside its neighbours — that says which edge the bar takes.
        _sc_n = getattr(scene_by_id.get(scene_id), 'scene_number', 0)
        # A 1x PANEL (2x2, 3x2, 2x3 units) has room for the mark and its name,
        # not a sentence — the placeholder's instruction stands down there
        if w <= 3 and h <= 3:
            t.classes('tile--tiny')
        frame(t, 'panel', panel_id, what='panel', scene=scene_id,
              axis='y' if bw >= bh else 'x',
              turn=(max(0, _sc_n - 1), _sc_n),
              add=lambda side, s=scene_id, pid=panel_id:
                  add_panel_beside(s, pid, 0 if side < 0 else 1))
        # A PLACEHOLDER TAKES ART DIRECTLY: a bare panel (no plate, no
        # rough, no proof) is a drop target — drop an image on the tile and
        # the panel dresses itself from the picture (plate laid, frame
        # locked to the image's own shape, words only where none stand).
        # Click still opens its light table, as ever.
        bare = (p is not None and not (p.figure_images or {})
                and not (p.image and os.path.exists(p.image)))
        if bare:
            t.classes('panel-drop-zone')

            def _take_drop(ev, s=scene_id, pid=panel_id):
                dress_panel_from_image(state, storage, series_id, issue_id,
                                       s, pid, ev, note=receipt)
                state.refresh_details()
            with t:
                # THE ONE DROP PATH: a real uploader, like every drop target
                # — invisible, click-transparent (the tile still opens its
                # board); the page forwarder hands drops to its input
                ui.upload(on_upload=_take_drop, auto_upload=True, max_files=1) \
                    .props('accept="image/*"') \
                    .classes('absolute inset-0 opacity-0') \
                    .style('pointer-events: none; z-index: 1;')

        def _beat_text():
            # AN EMPTY PANEL IS A PLACEHOLDER — the same dotted frame the
            # full page wears, at panel size, saying how to fill it.  Once
            # it has words it is no longer empty: the words show instead.
            txt = (p.beat or '').strip()
            if not txt:
                t.classes('ghost-frame')
                placeholder('add_photo_alternate', 'empty panel',
                            'drop an image here, or click for the light table')
                return
            with ui.element('div').classes('tile-beat' + (' tile-beat--capped' if cap_scene else '')):
                ui.label(txt).classes('tile-beat__text')

        with t:
            if p is None:
                ui.label('missing panel').classes('tile-beat text-xs text-gray-400')
            else:
                # THE MOST POLISHED SELECTED FACE: proof over rough over beat
                # — the filters say which levels compete, the words are the
                # floor that never comes off
                shown = None
                if 'proofs' in faces and p.image and os.path.exists(p.image):
                    ui.image(source=p.image).props('fit=cover').classes('absolute inset-0 w-full h-full')
                    shown = 'proof'
                if shown is None and 'roughs' in faces:
                    from helpers.rough_face import rough_face
                    rough = rough_face(storage, p, scene_by_id.get(scene_id))
                    if rough:
                        ui.image(source=rough).props('fit=cover').classes('absolute inset-0 w-full h-full')
                        shown = 'rough'
                if shown is None:
                    _beat_text()
            if cap_scene is not None:
                # THE SCENE'S NAME, not the scene's frame: a scene is a frame
                # at the SCENES stop, where it has a page of its own.  Here it
                # is only a label saying whose run these tiles belong to (and
                # the door to the scene's menu).  A panel still crosses into
                # another scene by being dropped among ITS tiles.
                cap = ui.element('div').classes('tile-cap items-center')
                with cap:
                    ui.label(f'{cap_scene.scene_number} · {cap_scene.name}'.upper())
                    scene_menu(cap_scene)
                cap.on('click.stop', lambda _: None)
            if p is not None:
                # THE PENCIL is context-aware AND non-destructive: "Rough it"
                # shows ONLY while the panel has no rough — the instant one
                # exists the pencil becomes "Proof it" (in every view), so a
                # click can never clobber a rough.  An INKING FOCUS (proofs
                # on, roughs off) proofs even with no rough (a take from the
                # beat).  Rebuilding a rough from scratch is the guarded
                # "Re-rough" in the menu below.  Both fire the light table's
                # OWN action (build_table_flow / ink) via the book -> board
                # hop — one code path, no copy that can drift.
                _has_rough = bool(p.figure_images)
                if _has_rough or ('proofs' in faces and 'roughs' not in faces):
                    _icon, _tip = 'brush', 'Proof it — render a take on the light table'
                    _act = 'proof'
                else:
                    _icon, _tip = 'draw', 'Rough it — pose the acetates from the beat and brief'
                    _act = 'rough'

                def _go_board(act, sc=scene_id, pid=panel_id):
                    state._board_autorun = (act, pid)
                    open_scene_panel(sc, pid)

                def _pencil(act=_act):
                    _go_board(act)

                def _rerough(sc=scene_id, pid=panel_id, pnum=(p.panel_number if p else '?')):
                    # DESTRUCTIVE: rebuilding from the panel's words re-poses the
                    # cast and re-lays the acetates — confirm before it happens.
                    from gui.elements import studio_dialog
                    with studio_dialog('Re-rough this panel?', min_w=360, max_w=460) as dlg:
                        ui.label(f'Panel {pnum} already has a rough.  Rebuilding re-poses '
                                 'the cast and re-lays the acetates from the beat and the '
                                 'brief — anything you hand-arranged on this board is redrawn.') \
                            .classes('text-sm q-mt-sm')
                        with ui.row().classes('w-full justify-end q-mt-sm').style('gap: 8px;'):
                            ui.button('Keep the rough', icon='close').props('flat dense no-caps') \
                                .on('click', lambda _: dlg.close())
                            ui.button('Rebuild from the words', icon='draw') \
                                .props('unelevated dense no-caps color=negative') \
                                .on('click', lambda _: (dlg.close(), _go_board('rough')))
                    dlg.open()

                with ui.row().classes('tile-tools items-center flex-nowrap'):
                    ui.button(icon=_icon).props('flat round dense size=xs') \
                        .tooltip(_tip).on('click.stop', lambda _, f=_pencil: f())
                    # WHAT THE HAND CAN'T DO DIRECTLY folds into ONE menu so the
                    # tools fit even a 2-unit-wide tile: shape, edit the beat,
                    # tear it out.  (Moving and adding left this menu — the drag
                    # and the + do those.)
                    more_btn = ui.button(icon='more_vert').props('flat round dense size=xs')
                    more_btn.tooltip('More — shape, edit the beat, remove')
                    more_btn.on('click.stop', lambda *_: None)   # open the menu, not the panel
                    with more_btn:
                        with ui.menu().props('auto-close'):
                            # THE ONE SHAPE PICKER — the same control the
                            # panel's own page shows (gui/light_table.py)
                            from gui.light_table import shape_picker
                            shape_picker(state, storage, p, receipt=receipt)
                            ui.separator()
                            # MOVING AND ADDING LEFT THIS MENU: the panel is
                            # dragged where it belongs, and the + on its right
                            # edge lays the next one.  A menu item that repeats
                            # a direct gesture only makes the direct one look
                            # optional.
                            ui.menu_item('Edit the beat…',
                                         on_click=lambda *_, s=scene_id, p=p: edit_text_dialog(
                                             f'Beat of panel {p.panel_number}', p.beat,
                                             lambda v, s=s, pid=p.panel_id: save_beat_text(s, pid, v),
                                             f"Let's work on the beat for panel {p.panel_number} "
                                             f"of this scene together.")).props('dense')
                            ui.separator()
                            if _has_rough:
                                ui.menu_item('Re-rough — rebuild from the beat and brief…',
                                             on_click=lambda *_, f=_rerough: f()).props('dense')
                            ui.menu_item('Tear this panel out of the book',
                                         on_click=lambda *_, s=scene_id, p=p:
                                         _strike_panel(s, p)).props('dense')
        if p is not None:
            t.tooltip(f"panel {p.panel_number}: {p.name or ''} — open its light table"
                      + (", or drop art on it to ink the panel from an image"
                         if bare else ""))
            t.on('click', lambda _, s=scene_id, pid=panel_id: open_scene_panel(s, pid))
        return t

    def _cover_turn(sh, location):
        """THE COVERS ARE PAGES TOO: the front pair's frame lays (and
        takes) a full page at the front of the book, turn 0.  The back
        pair closes the book — nothing binds after it, so it wears no
        frame at all.  A cover never moves: it has no grip."""
        if location in ('front', 'inside-front'):
            frame(sh, 'cover', location, what='full page', handle=False,
                  turn=(0, 0),
                  add=lambda side: _make_insert('page', after_n=0))

    def cover_sheet(location):
        # AN INSIDE SLOT IS A FULL-PAGE SURFACE: a located insert (an ad,
        # the mailbag) prints here and beats cover art — its sheet renders
        # in place of the cover board
        if location in ('inside-front', 'inside-back'):
            _loc_ins = next((i for i in inserts_all
                             if getattr(i, 'location', None) == location), None)
            if _loc_ins is not None:
                _el = insert_sheet(_loc_ins)
                if _el is not None and location == 'inside-back':
                    _el.classes('book-col-1')
                return _el
        c = cover_at.get(location)
        # THE AUTHOR'S IMPOSITION: front+inside-front open the book as a
        # pair; inside-back+back close it — inside-back pins to column 1
        # so the final pair holds no matter the interior's parity (an odd
        # book leaves one quiet blank slot, like a real print run)
        classes = 'book-page' + (' book-col-1' if location == 'inside-back' else '')
        if c is not None:
            with ui.element('div').classes(classes + ('' if (c.image and os.path.exists(c.image))
                                                      else ' book-page--ghost')) as sh:
                if c.image and os.path.exists(c.image):
                    ui.image(source=c.image).props('fit=cover').classes('absolute inset-0 w-full h-full')
                else:
                    ui.label('bare board — open its light table').classes('page-ghost-hint')
                ui.label(location.replace('-', ' ').upper()).classes('page-cap')
            sh._props['data-banchor'] = f'cover-{location}'
            _cover_turn(sh, location)
            sh.tooltip(f"The {location.replace('-', ' ')} cover — open its light table")
            sh.on('click', lambda _: goto(SelectedKind.COVER, c.cover_id, f"{location} cover",
                                          anchor=f'cover-{location}'))
            return sh
        else:
            # EVERY SLOT GETS A DOOR — the inside covers too (they were
            # invisible: no way anywhere to create one)
            faint = '' if location in ('front', 'back') else ' book-page--ghost-faint'
            with ui.element('div').classes(classes + ' book-page--ghost' + faint) as sh:
                ui.label(f'+ {location.replace("-", " ")} cover').classes('page-ghost-cta')
            # the production dashboard's cover doors aim here even before
            # the cover exists — a ghost sheet still answers its anchor
            sh._props['data-banchor'] = f'cover-{location}'
            _cover_turn(sh, location)
            if location in ('front', 'back'):
                sh.tooltip('Every book needs one')
                sh.on('click', lambda _, loc=location: post_user_message(
                    state, f"I would like to create a {loc} cover for this issue."))
                return sh
            else:
                # AN INSIDE SLOT offers both of its real lives: cover art,
                # or a full-page insert (an ad, the mailbag) living there
                sh.tooltip('The indicia prints here unless you fill the slot'
                           if location == 'inside-front'
                           else 'The classic home for an ad or the mailbag')
                with sh:
                    with ui.menu().props('auto-close'):
                        ui.menu_item('Cover art here',
                                     on_click=lambda *_, loc=location: post_user_message(
                                         state, f"I would like to create a {loc} "
                                                f"cover for this issue.")).props('dense')
                        ui.separator()
                        for k, lbl in _INSERT_KINDS:
                            ui.menu_item(f'{lbl} here',
                                         on_click=lambda *_, k=k, loc=location:
                                         _make_insert(k, location=loc)).props('dense')
            return sh

    def footer_btn(icon, tip, handler):
        ui.button(icon=icon).props('flat round dense size=sm').tooltip(tip) \
            .on('click', handler)

    def story_sheet(story, last, at=None):
        """A story as a manuscript page.  story=None is the issue's own
        script (the legacy single story).  `at` is the scene number this
        page stands in front of — where a scene dropped on it lands when
        the story has no scenes of its own yet."""
        sid = story.story_id if story else None
        name = story.name if story else 'THE SCRIPT'
        # the sheet cap says THE SCRIPT; messages to the Editor must name
        # the thing unambiguously — there is no story OBJECT called that
        spoken = f"the story '{story.name}'" if story else "this issue's own story (the issue script)"
        text = (story.text if story else issue.story) or ''
        wc = len(text.split())
        long_read = wc > 200
        with ui.element('div').classes('book-page book-page--script') as sh:
            cap = ui.label(name.upper()).classes('page-cap')
            if story is not None:
                # the title is the handle — drag it to run this feature
                # earlier or later in the book
                cap._props['draggable'] = 'true'
                layout_page_tools('story', story)
            # THE BYLINE: each feature carries its own creative team.  The
            # issue's own script falls back to the issue-wide writer/artist.
            _w = (story.writer if story else None) or (issue.writer if not story else None)
            _a = (story.artist if story else None) or (issue.artist if not story else None)
            _l = (story.letterer if story else None)
            _parts = [('by', _w), ('art', _a), ('letters', _l)]
            byline = ui.row().classes('script-byline items-baseline flex-nowrap').style('gap: 6px;')
            with byline:
                if any(v for _r, v in _parts):
                    for role, val in _parts:
                        if val:
                            ui.label(f'{role} {val}')
                else:
                    ui.label('by — · art — · letters —').classes('unset')
            byline.tooltip('Set this story’s writer, artist and letterer')
            byline.on('click', lambda _, sp=spoken: post_user_message(
                state, f"I would like to set the writer, artist and letterer credits for {sp}."))
            with ui.element('div').classes('script-body' + (' script-clamp' if long_read else '')):
                if text:
                    ui.markdown(text).classes('script-text')
                else:
                    ui.label('This story has no words yet.').classes('page-ghost-hint q-mt-lg')
            if long_read:
                # the page never scrolls — the text fades like a real proof
                # and the door opens the whole manuscript
                ui.chip('continues — open to read', icon='auto_stories') \
                    .props('dense outline clickable size=sm').classes('script-continues') \
                    .on('click', lambda _, sid=sid, name=name, text=text, sp=spoken: edit_text_dialog(
                        name, text,
                        lambda v, sid=sid: save_story_text(sid, v),
                        f"Let's work on {sp} together — read it back "
                        f"to me and we'll edit it."))
            with ui.row().classes('script-foot items-center flex-nowrap').style('gap: 2px;'):
                footer_btn('edit', 'Rewrite the story',
                           lambda _, sid=sid, name=name, text=text, sp=spoken: edit_text_dialog(
                               name, text,
                               lambda v, sid=sid: save_story_text(sid, v),
                               f"Let's work on {sp} together — read it back "
                               f"to me and we'll edit it."))
                from gui.elements import reveal_in_files as _reveal, reveal_label as _rlabel, \
                    reveal_object_target as _rtarget
                footer_btn('folder_open', f'{_rlabel()} — the manuscript on disk',
                           lambda _, o=(story if story is not None else issue):
                           _reveal(_rtarget(storage, o)))
                if text and wc < 80:
                    ui.chip('develop it with me', icon='forum').props('dense outline clickable size=sm') \
                        .tooltip("It's thin — I'll interview you and we'll build it out") \
                        .on('click', lambda _, sp=spoken: post_user_message(
                            state, f"{sp.capitalize()} is too thin to break down — "
                                   f"interview me and help me develop it."))
                elif text and scenes_all:
                    # RE-BREAKING WITH SCENES ON THE BOOK is a merge, not a
                    # mint — the naive chip would double the book
                    ui.chip('re-break: update the scenes', icon='published_with_changes') \
                        .props('dense outline clickable size=sm') \
                        .tooltip(f"The book already has {len(scenes_all)} scenes — I'll read them "
                                 f"first and update in place (or replace, with your approval), "
                                 f"never mint duplicates") \
                        .on('click', lambda _, sp=spoken, sid=sid: post_user_message(
                            state, f"The script changed.  Read the existing scenes first, then "
                                   f"update {sp}'s breakdown IN PLACE to match — merge or "
                                   f"replace with my approval, never duplicate scenes."
                                   + (f"  Its scenes file under story_id '{sid}'." if sid else "")))
                elif text:
                    # file every new scene under THIS story so the dashboard's
                    # story→scene breakdown is right (the issue's own script
                    # needs no story_id — scenes default to it)
                    _file = f"  File every scene under story_id '{sid}'." if sid else ""
                    ui.chip('break into scenes', icon='view_agenda').props('dense outline clickable size=sm') \
                        .on('click', lambda _, sp=spoken, f=_file: post_user_message(
                            state, f"Break {sp} into scenes.{f}"))
                else:
                    ui.chip('write it with me', icon='forum').props('dense outline clickable size=sm') \
                        .on('click', lambda _: post_user_message(state, "Help me write the story for this issue."))
                ui.space()
                if story is not None:
                    footer_btn('close', 'Tear this story out…',
                               lambda _, s=story: post_user_message(
                                   state, f"I would like to delete the story '{s.name}'."))
                if last:
                    ui.chip('+ story', icon='add').props('dense outline clickable size=sm') \
                        .tooltip('Comics run backups — add another story') \
                        .on('click', lambda _: post_user_message(state, "Add another story to this issue."))
                    ui.chip('+ insert', icon='add_photo_alternate').props('dense outline clickable size=sm') \
                        .tooltip('A full-page insert: poster, ad, pin-up, the mailbag') \
                        .on('click', lambda _: post_user_message(
                            state, "Add a full-page insert to this issue — ask me what "
                                   "kind and where it goes."))
        sh._props['data-banchor'] = f'story-{sid or "script"}'
        # THE STORY'S FRAME — and a story is a PARENT: a scene dropped on
        # its body is filed under it.  The issue's own script takes scenes
        # too (an empty id means 'unfiled', its rightful home) but never
        # moves: it always opens the book, so it wears no grip.
        frame(sh, 'story', sid or '', what='story', parent=True,
              handle=story is not None,
              add=lambda side, s=story: add_story_beside(s, side))
        if at is not None:
            sh._props['data-at'] = str(at)
        return sh

    def save_insert_description(insert_id, value):
        fresh = storage.read_object(Insert, {"series_id": series_id, "issue_id": issue_id,
                                             "insert_id": insert_id})
        if fresh is None:
            return
        fresh.description = value or ""
        storage.update_object(fresh)
        receipt("✏️ described the insert")

    _INSERT_KINDS = [('poster', 'A poster'), ('ad', 'An ad'),
                     ('pin-up', 'A pin-up'), ('mailbag', 'The mailbag')]
    _KIND_NAMES = {'poster': 'Poster', 'ad': 'Ad page',
                   'pin-up': 'Pin-up', 'mailbag': 'The Mailbag',
                   'page': 'Full page'}

    def _make_insert(kind: str, after_n: int = 0, location: str | None = None,
                     beside: str | None = None, mode: str = 'after'):
        # STAY PUT: the page appears in place — compose it when you like
        from uuid import uuid4
        ins = Insert(insert_id=f"{kind}-{uuid4().hex[:6]}", issue_id=issue_id,
                     series_id=series_id, kind=kind,
                     name=_KIND_NAMES.get(kind, kind.title()),
                     after_scene_number=after_n, location=location)
        storage.create_object(data=ins)
        if beside and not location:
            # laid from ANOTHER full page's +: it stands directly beside
            # that one in the run bound at this turn, on the side clicked
            from helpers.pasteup import paste_insert
            paste_insert(storage, series_id, issue_id, ins.insert_id,
                         anchor=after_n, beside=beside, mode=mode)
        where = (f"on the {location.replace('-', ' ')}" if location
                 else f"after scene {after_n}" if after_n else "at the front of the book")
        what = 'full page' if kind == 'page' else f'{kind} page'
        receipt(f"📄 laid a bare {what} {where} — drop art on it, or click it to compose")
        state.refresh_details()

    def frame(host, kind, ident, *, add=None, what='', axis='x',
              scene='', turn=(0, 0), handle=True, parent=False):
        """ONE GRAPHICAL METAPHOR, hung on one frame.

        Every thing in the book is a frame — a panel, a scene, a story, a
        page — and every frame wears the same three marks:

          (+)  a circled + on each SIDE.  One click lays a new placeholder
               of this same kind on that side.
           ⣿   a GRIP at the top-left, on hover.  The frame is dragged by
               it, so the words inside stay selectable.
           ┆   two drop faces.  Over the frame's BODY the carried thing
               SWAPS with it; over the GUTTER at its edge, a bar stands in
               the seam and the carried thing is INSERTED there.

        `add(side)` is called with -1 (left, before) or +1 (right, after).
        `turn` is (before, after): which page turn lies each way, so a
        full page dropped here knows where it binds."""
        if host is None:
            return None
        host._props['data-carry'] = kind
        host._props['data-id'] = ident or ''
        host._props['data-carry-axis'] = axis
        if scene:
            host._props['data-scene'] = scene
        host._props['data-turn-before'] = str(turn[0])
        host._props['data-turn-after'] = str(turn[1])
        if parent:
            host._props['data-parent'] = '1'
        with host:
            if handle:
                grip = ui.element('div').classes('grip')
                with grip:
                    ui.label('⠿')
                grip._props['draggable'] = 'true'
                grip.tooltip(f'Drag to move this {what or kind}')
            for side, where in ((-1, 'left'), (1, 'right')):
                if add is None:
                    continue
                dot = ui.element('div').classes(f'add-side add-side--{where}')
                with dot:
                    ui.label('+')
                dot.tooltip(f'Add a {what or kind} to the '
                            f'{"left" if side < 0 else "right"}')
                dot.on('click.stop', lambda _, s=side, f=add: f(s))
        return host

    def placeholder(icon, what, how):
        """THE EMPTY FRAME SAYS HOW TO FILL IT — the full page's ghost,
        used at every size (a panel is the same frame, smaller)."""
        with ui.element('div').classes('ghost-fill'):
            ui.icon(icon).classes('ghost-fill__icon')
            ui.label(what).classes('ghost-fill__what')
            ui.label(how).classes('ghost-fill__how')

    def insert_door(after_n: int, host=None, beside=None):
        """A FULL PAGE BESIDE THIS SHEET (full pages belong to inserts,
        never the panel flow) — the page frame's own + circles.  `beside`
        is the full page whose + was clicked, so the new one lands next to
        it in the run bound at that turn."""
        def _lay(side, n=after_n, b=beside):
            _make_insert('page', after_n=n, beside=b,
                         mode='before' if side < 0 else 'after')
        return _lay

    def add_scene_beside(sc, side=1):
        fresh = insert_scene_beside(storage, series_id, issue_id, sc.scene_id,
                                    offset=0 if side < 0 else 1)
        if fresh is not None:
            remember_spot(f'scene-{fresh.scene_id}')
            receipt(f"🆕 an empty scene opened {'before' if side < 0 else 'after'} "
                    f"**{sc.name}** — write it, or break it into panels")

    def add_story_beside(st, side=1):
        if st is None:
            # after the issue's OWN script: the book's first named feature,
            # which opens the running order
            fresh = Story(story_id='unassigned', issue_id=issue_id, series_id=series_id,
                          story_number=1, name='Unwritten story', text='')
            storage.create_object(fresh)
            others = [s for s in sorted(storage.read_all_objects(Story, primary_key={
                "series_id": series_id, "issue_id": issue_id}), key=lambda s: s.story_number)
                if s.story_id != fresh.story_id]
            for j, s in enumerate(others, start=2):
                if s.story_number != j:
                    s.story_number = j
                    storage.update_object(s)
            where = "the issue's own script"
        else:
            fresh = insert_story_beside(storage, series_id, issue_id, st.story_id)
            where = f"**{st.name}**"
        if fresh is not None:
            remember_spot(f'story-{fresh.story_id}')
            receipt(f"🆕 a blank manuscript page opened after {where} — "
                    f"comics run backups; write this one")

    def insert_sheet(ins):
        rendered = ins.image and os.path.exists(ins.image)
        has_text = bool((ins.description or '').strip())
        classes = 'book-page'
        if not rendered:
            classes += ' book-page--script' if has_text else ' book-page--ghost book-page--insert'
        with ui.element('div').classes(classes + ' cursor-pointer insert-drop-sheet') as sh:
            def _drop_art(e, i=ins):
                fresh = storage.read_object(Insert, i.primary_key)
                if fresh is None:
                    return
                locator = storage.upload_image(obj=fresh, name=e.name,
                                               data=e.content, mime_type=e.type)
                fresh.image = locator
                storage.update_object(fresh)
                receipt(f"🖼 dropped art onto **{fresh.name}** — the page wears it")
                state.refresh_details()
            # THE ONE DROP PATH, exactly as a bare panel tile wears it: a
            # real uploader lying over the whole sheet, invisible and
            # click-transparent (the sheet still opens its light table),
            # so the page forwarder routes a dropped image here and the
            # sheet lights up green under the drag like every drop target.
            # (display:none hid it from that highlight — a full page took
            # art with no sign it ever would.)
            ui.upload(on_upload=_drop_art, auto_upload=True, max_files=1) \
                .props('accept="image/*"') \
                .classes('absolute inset-0 opacity-0') \
                .style('pointer-events: none; z-index: 1;')
            if rendered:
                # the page wears the art WHOLE, its own shape kept — the same
                # scale-to-fit the binder prints (helpers.binder._fit_page), so
                # the sheet here is the sheet you read
                ui.image(source=ins.image).props('fit=contain').classes('absolute inset-0 w-full h-full')
            elif has_text:
                # a written page (the mailbag's letters, an ad's copy) reads
                # as manuscript until it's inked
                with ui.element('div').classes('script-body'):
                    ui.markdown(ins.description).classes('script-text')
            else:
                # THE PLACEHOLDER THAT TAUGHT THE REST — a dotted frame that
                # says how to fill it, at full-page size
                placeholder({'poster': 'wallpaper', 'ad': 'storefront',
                             'pin-up': 'brush', 'mailbag': 'mail',
                             'title-page': 'title',
                             'page': 'note_add'}.get(ins.kind, 'wallpaper'),
                            f'empty {ins.kind}' if ins.kind != 'page' else 'empty full page',
                            'drop an image here, or click for the light table')
            cap = ui.label(f'{ins.kind} · {ins.name}'.upper()).classes('page-cap')
            foot = ui.row().classes('script-foot insert-foot items-center flex-nowrap').style('gap: 2px;')
            foot.on('click.stop', lambda _: None)   # the foot's own clicks stay in the foot
            with foot:
                if getattr(ins, 'location', None):
                    # a LOCATED page lives on a cover slot — scene arrows
                    # mean nothing here; one door back to the page turns
                    def _eject(i=ins):
                        fresh = storage.read_object(Insert, i.primary_key)
                        if fresh is None:
                            return
                        fresh.location = None
                        fresh.after_scene_number = 0
                        storage.update_object(fresh)
                        receipt(f"↔️ moved **{fresh.name}** off the cover slot — "
                                f"it rides the page turns now")
                        state.refresh_details()
                    footer_btn('logout', 'Move it off this cover slot — back to the page turns',
                               lambda _, i=ins: _eject(i))
                footer_btn('edit', 'Edit this page on the lightboard',
                           lambda _, i=ins: goto(SelectedKind.INSERT, i.insert_id,
                                                 i.name, anchor=f'insert-{i.insert_id}'))
                footer_btn('notes', 'Write the page — its words and what it shows',
                           lambda _, i=ins: edit_text_dialog(
                               f'{i.kind} — {i.name}', i.description,
                               lambda v, iid=i.insert_id: save_insert_description(iid, v),
                               f"Let's work on the '{i.name}' insert together."))
                if not rendered:
                    def _ink_page(i=ins):
                        # the page proofs through the QUEUE like every board
                        from agentic.tools.imaging import generate_insert_art_body
                        from helpers.render_queue import enqueue_renders
                        enqueue_renders(state, [(
                            f"inking the '{i.name}' page",
                            lambda _i=i: generate_insert_art_body(
                                state, series_id, issue_id, _i.insert_id),
                            lambda _r: state.refresh_details(),
                        )], role='the Production Artist')
                    footer_btn('brush', 'Ink it — render the page as full art (rides the queue)',
                               lambda _, i=ins: _ink_page(i))
                ui.space()
                def _strike_insert(i=ins):
                    from gui.strike import strike
                    from agentic.tools.deleter import delete_insert as _del_ins
                    return strike(state, _del_ins,
                                  {"series_id": series_id, "issue_id": issue_id,
                                   "insert_id": i.insert_id},
                                  f"the '{i.name}' {i.kind}")
                footer_btn('close', 'Tear this page out (it waits in the wastebasket)',
                           lambda _, i=ins: _strike_insert(i))
        # the page IS a board: click it to open its light table
        sh.tooltip(f"The {ins.kind} — open it on the light table"
                   + ("" if rendered else ", or drop art straight onto it"))
        sh.on('click', lambda _, i=ins: goto(SelectedKind.INSERT, i.insert_id, i.name,
                                             anchor=f'insert-{i.insert_id}'))
        sh._props['data-banchor'] = f'insert-{ins.insert_id}'
        # A FULL PAGE IS A FRAME LIKE ANY OTHER.  It binds at a page TURN
        # rather than a slot in a list, so both its edges name the same
        # turn and the run's order decides which side it lands on.
        frame(sh, 'insert', ins.insert_id, what='full page',
              turn=(ins.after_scene_number, ins.after_scene_number),
              add=(None if getattr(ins, 'location', None)
                   else insert_door(ins.after_scene_number, beside=ins.insert_id)))
        return sh

    def scene_production_strip(sc):
        """The scene's production line — setting, cast, props — editable right
        on its manuscript page.  (This used to be the scene's own page; the
        scene lives in the book now, so its production rides here.)"""
        from schema import Setting, CharacterVariant, PropAsset, CharacterModel, CharacterRef
        from gui.elements import removable_chips_inline
        panels = panels_by_scene.get(sc.scene_id, [])
        setting_obj = storage.read_object(cls=Setting, primary_key={
            "series_id": series_id, "setting_id": sc.setting_id}) if sc.setting_id else None

        def _series_base():
            idx = next((i for i, s in enumerate(state.selection)
                        if s.kind.value == 'series'), None)
            return state.selection[:idx + 1] if idx is not None else state.selection

        def _visit_character(key):
            cid = key.split('/', 1)[0]
            ch = roster.get(cid)
            state.change_selection(new=[*_series_base(),
                SelectionItem(name=(ch.name if ch else cid), id=cid, kind=SelectedKind.CHARACTER)])

        def _visit_setting(_key):
            state.change_selection(new=[*_series_base(),
                SelectionItem(name=setting_obj.name, id=setting_obj.setting_id,
                              kind=SelectedKind.SETTING)])

        def _save():
            storage.update_object(data=sc)

        def _remove_setting(_key):
            sc.setting_id = None; _save()

        def _remove_cast(key):
            sc.cast = [c for c in sc.cast if f"{c.character_id}/{c.variant_id}" != key]
            _save()

        def _todo(label, fix_message):
            chip = ui.chip(label, icon='radio_button_unchecked', color='orange').props('dense clickable')
            chip.tooltip("Click and I'll get started")
            chip.on('click', lambda _, m=fix_message: post_user_message(state, m))

        def pick_setting():
            from gui.elements import studio_dialog
            with studio_dialog('Set the scene', min_w=480, max_w=720) as dlg:
                with ui.row().classes('w-full q-mt-sm').style('gap: 8px;'):
                    for s in storage.read_all_objects(Setting, primary_key={"series_id": series_id}, order_by="name"):
                        img = next((i for i in (s.images or {}).values() if i and os.path.exists(i)), None)
                        with ui.card().classes('soft-card p-1 cursor-pointer').style('width: 150px;') as card:
                            if img:
                                ui.image(source=img).style('height: 80px;').props('fit=cover')
                            ui.label(s.name.title()).classes('text-xs text-center w-full')

                        def choose(s=s):
                            sc.setting_id = s.setting_id
                            storage.update_object(sc)
                            receipt(f"🏔 set the scene in **{s.name}**")
                            dlg.close(); state.refresh_details()
                        card.on('click', lambda _, s=s: choose(s))
                ui.button('A brand-new setting instead…', icon='add') \
                    .props('flat dense no-caps').classes('q-mt-sm') \
                    .on('click', lambda _: (dlg.close(), post_user_message(
                        state, f"I would like to create a new setting for scene '{sc.name}'.")))
            dlg.open()

        def _cast_label(c):
            nm = roster[c.character_id].name if c.character_id in roster else c.character_id
            if (c.variant_id or "base") == "base":
                return nm
            v = storage.read_object(CharacterVariant, {
                "series_id": series_id, "character_id": c.character_id, "variant_id": c.variant_id})
            return f"{nm} · {(v.name if v is not None and v.name else c.variant_id)}"

        def pick_cast():
            # CAST FROM THE ASSET SELECTOR: pick the character AND the wardrobe
            # (variant) they wear here — this is the cast the render uses, so no
            # variant is ever guessed.
            already = {(c.character_id, c.variant_id) for c in (sc.cast or [])}
            from gui.elements import studio_dialog
            with studio_dialog('Cast a character in this scene', min_w=480, max_w=760) as dlg:
                ui.label('Pick the character AND the wardrobe (variant) they wear here — '
                         'the render dresses them exactly as cast.') \
                    .classes('text-xs text-gray-500 q-mt-xs')
                any_left = False
                with ui.row().classes('w-full q-mt-sm').style('gap: 8px; flex-wrap: wrap;'):
                    for ch in storage.read_all_objects(CharacterModel,
                                                       primary_key={"series_id": series_id}, order_by="name"):
                        for v in storage.read_all_objects(CharacterVariant,
                                                          primary_key={"series_id": series_id,
                                                                       "character_id": ch.character_id}):
                            if (ch.character_id, v.id) in already:
                                continue
                            any_left = True
                            img = storage.find_variant_image(series_id=series_id,
                                                             character_id=ch.character_id, variant_id=v.id)
                            vname = getattr(v, 'name', None) or v.id
                            with ui.card().classes('soft-card p-1 cursor-pointer').style('width: 130px;') as card:
                                if img and os.path.exists(img):
                                    ui.image(source=img).style('height: 70px;').props('fit=contain')
                                ui.label(f"{ch.name.title()} · {vname}").classes('text-xs text-center w-full')

                            def choose(ch=ch, v=v, vname=vname):
                                fs = storage.read_object(type(sc), sc.primary_key) or sc
                                fs.cast = (fs.cast or []) + [CharacterRef(
                                    series_id=series_id, character_id=ch.character_id, variant_id=v.id)]
                                storage.update_object(fs)
                                receipt(f"🎭 cast **{ch.name}** ({vname}) in the scene")
                                dlg.close(); state.refresh_details()
                            card.on('click', lambda _, ch=ch, v=v, vname=vname: choose(ch, v, vname))
                if not any_left:
                    ui.label('Every wardrobe is already cast in this scene.') \
                        .classes('text-sm text-gray-500 q-mt-sm')
                ui.button('A brand-new character or look instead…', icon='add') \
                    .props('flat dense no-caps').classes('q-mt-sm') \
                    .on('click', lambda _: (dlg.close(), post_user_message(
                        state, f"I would like to cast a new character (or a new wardrobe) "
                               f"for scene '{sc.name}'.")))
            dlg.open()

        with ui.row().classes('scene-prod w-full items-center').style('gap: 6px; flex-wrap: wrap;'):
            ui.label('Production').classes('comic-label-sm')
            if not sc.setting_id:
                chip = ui.chip('setting', icon='location_on', color='orange').props('dense clickable')
                chip.tooltip('Pick where this scene is set — one click')
                chip.on('click', lambda _: pick_setting())
            # CAST: pick characters + wardrobe right here (amber until someone's
            # cast) — the render uses exactly this cast.
            _cast_chip = ui.chip('cast' if not sc.cast else '+ cast', icon='person_add',
                                 color='orange' if not sc.cast else None).props('dense clickable')
            _cast_chip.tooltip('Cast a character in this scene — pick their wardrobe')
            _cast_chip.on('click', lambda _: pick_cast())
            if not panels:
                _todo('panels', f"Break scene '{sc.name}' into panels.")
            if setting_obj:
                removable_chips_inline(state, [(setting_obj.setting_id, setting_obj.name)],
                                       _remove_setting, icon='location_on', visit=_visit_setting)
            removable_chips_inline(state,
                [(f"{c.character_id}/{c.variant_id}", _cast_label(c)) for c in (sc.cast or [])],
                _remove_cast, icon='theater_comedy', visit=_visit_character)

    def scene_sheet(sc, folio=None):
        """A scene holding its place as a manuscript page."""
        panels = panels_by_scene[sc.scene_id]
        text = sc.story or ''
        wc = len(text.split())
        bare = not text.strip() and not panels
        with ui.element('div').classes('book-page book-page--script'
                                       + (' ghost-frame' if bare else '')) as sh:
            cap = ui.label(f'{sc.scene_number} · {sc.name}'.upper()).classes('page-cap')
            with cap:
                scene_menu(sc)
            cap.on('click.stop', lambda _: None)
            layout_page_tools('scene', sc)
            long_read = wc > 200
            if bare:
                # AN EMPTY SCENE IS A PLACEHOLDER — the same dotted frame a
                # bare panel and a bare full page wear, saying how to fill it
                placeholder('menu_book', 'empty scene',
                            'click the pencil to write it, or ask the Editor '
                            'to break it into panels')
            with ui.element('div').classes('script-body' + (' script-clamp' if long_read else '')):
                if text:
                    ui.markdown(text).classes('script-text')
            if long_read:
                ui.chip('continues — open to read', icon='auto_stories') \
                    .props('dense outline clickable size=sm').classes('script-continues') \
                    .on('click', lambda _, s=sc: edit_text_dialog(
                        f'Scene {s.scene_number} — {s.name}', s.story,
                        lambda v, sid=s.scene_id: save_scene_text(sid, v),
                        f"Let's work on scene '{s.name}' together — read it back to "
                        f"me and we'll develop it."))
            # THE SCENE'S PRODUCTION LINE, right on its page — setting, cast,
            # props (no separate scene page anymore)
            scene_production_strip(sc)
            with ui.row().classes('script-foot items-center flex-nowrap').style('gap: 2px;'):
                footer_btn('edit', 'Rewrite the scene',
                           lambda _, s=sc: edit_text_dialog(
                               f'Scene {s.scene_number} — {s.name}', s.story,
                               lambda v, sid=s.scene_id: save_scene_text(sid, v),
                               f"Let's work on scene '{s.name}' together — read it back to "
                               f"me and we'll develop it."))
                if panels:
                    # at panels detail this scene lives as tiles — anchor on
                    # its first panel, which always exists there
                    ui.chip(f'{len(panels)} panels', icon='grid_on').props('dense outline clickable size=sm') \
                        .tooltip('See the panels on the page') \
                        .on('click', lambda _, ps=panels: (remember_spot(f'panel-{ps[0].panel_id}'),
                                                           set_detail('book')))
                elif text and wc < 25:
                    ui.chip('develop it with me', icon='forum').props('dense outline clickable size=sm') \
                        .tooltip("It's thin — I'll interview you and we'll build it out") \
                        .on('click', lambda _, s=sc: post_user_message(
                            state, f"Scene '{s.name}' is too thin to panelize — interview me "
                                   f"and help me develop it."))
                else:
                    ui.chip('break it into panels', icon='grid_on').props('dense outline clickable size=sm') \
                        .tooltip("I'll break this scene into panels — they flow onto these pages") \
                        .on('click', lambda _, s=sc: post_user_message(
                            state, f"Break scene '{s.name}' into panels."))
                # THE SCENE'S STYLE, on its card: the swatch every panel here
                # prints in — click to swap it
                from gui.light_table import style_swatch as _scene_style_swatch
                _scene_style_swatch(state, sc)
                ui.space()
                footer_btn('close', 'Tear this scene out (it waits in the wastebasket)',
                           lambda _, s=sc: _strike_scene(s))
            if folio is not None:
                ui.label(str(folio)).classes('page-folio')
        sh._props['data-banchor'] = f'scene-{sc.scene_id}'
        # THE SCENE'S FRAME — and a scene is a PARENT: a panel dropped on
        # its body moves into this scene
        frame(sh, 'scene', sc.scene_id, what='scene', parent=True,
              turn=(max(0, sc.scene_number - 1), sc.scene_number),
              add=lambda side, s=sc: add_scene_beside(s, side))
        return sh
    def open_layout_dialog(ordered_panel_ids):
        """THE LAYOUT SWATCH BOOK: every exact-fill layout for this page's
        panel count, as printer's swatches — pick one and the panels take
        its shapes in reading order (the book reflows around them)."""
        from helpers.tilings import variants_for, PIECE_PANEL, W as TW, H as TH
        panels = [panel_of[pid] for pid in ordered_panel_ids if pid in panel_of]
        n = len(panels)
        # EVERY DISTINCT variant is a real choice — mirrors and 180° twins
        # included (a splash on the left reads differently from its mirror),
        # ordered so a family's twins sit side by side
        swatches = variants_for(n)
        from gui.elements import studio_dialog
        with studio_dialog(f'THE SWATCH BOOK — {n}-PANEL PAGES', min_w=560, max_w=860) as dlg:
            if not swatches:
                ui.label(f"No exact-fill layout tiles a page with {n} panels — "
                         f"exact fills exist for 2 and 4 to 15.  Add or remove a panel, "
                         f"or let the book keep flowing.").classes('text-sm q-mt-sm')
            else:
                ui.label(f"{len(swatches)} layouts fill the page exactly — mirrored "
                         f"and rotated twins each shown as their own choice.  Pick "
                         f"one: these panels take its shapes in reading order and "
                         f"the book reflows.").classes('text-sm q-mt-sm')

            def apply(tiling):
                # THE PINNED PAGE: the picked swatch is written VERBATIM as
                # the page's cells and pinned — the stitcher reflows the
                # rest of the book around it, never through it
                from helpers.stitcher import pin_page_layout
                pin_page_layout(storage, series_id, issue_id, panels, tiling['pieces'])
                dlg.close()
                receipt(f"📌 pinned this page to a swatch layout — {n} panels hold "
                        f"exactly these shapes; the book flows around them")

            with ui.row().classes('q-mt-sm').style('gap: 10px; flex-wrap: wrap; '
                                                   'max-height: 60vh; overflow-y: auto;'):
                for sw in swatches:
                    card = ui.element('div').classes('layout-swatch')
                    with card:
                        for x, y, w, h in sw['pieces']:
                            ui.element('div').classes('layout-swatch__piece').style(
                                f'left: {x / TW * 100:.1f}%; top: {y / TH * 100:.1f}%; '
                                f'width: {w / TW * 100:.1f}%; height: {h / TH * 100:.1f}%;')
                    card.tooltip('Shape the page to this layout')
                    card.on('click', lambda _, sw=sw: apply(sw))
        dlg.open()

    def open_layout_dialog_for(kind, obj):
        """THE LAYOUT DIALOG, scoped to the card it opened from: the PAGES
        slider (0 = let it flow) sets this scene's/story's page budget —
        it replaced the old size dial, because pages ARE the size lever —
        and the feel knobs steer the whole book's auto-flow."""
        from schema import Issue as _Issue
        fresh = storage.read_object(_Issue, {"series_id": series_id, "issue_id": issue_id}) or issue
        lf = fresh.layout_feel
        from gui.elements import studio_dialog
        with studio_dialog(f"Layout — {obj.name}", min_w=440) as dlg:
            ui.label('Pages sets how many exact-fill pages this '
                     f'{kind} must fill (0 lets it flow); the feel knobs '
                     'steer the whole book.  Locked panels always keep '
                     'their shape.') \
                .classes('text-xs text-gray-500 q-mb-sm')

            # THE PAGES SLIDER — where the size dial used to be
            with ui.row().classes('w-full items-center flex-nowrap').style('gap: 8px;'):
                ui.label('let it flow').classes('text-xs text-gray-500') \
                    .style('width: 88px; text-align: right;')
                psl = ui.slider(min=0, max=12, step=1,
                                value=getattr(obj, 'page_budget', None) or 0) \
                    .props('label-always snap markers').classes('col')

                def _set_pages(e, kind=kind, obj=obj):
                    pages = int(e.args) or None
                    if kind == 'scene':
                        set_scene_budget(obj, pages)
                    else:
                        set_story_budget(obj, pages)
                psl.on('change', _set_pages)
                ui.label('pages').classes('text-xs text-gray-500').style('width: 88px;')

            def knob(name, left, right):
                with ui.row().classes('w-full items-center flex-nowrap').style('gap: 8px;'):
                    ui.label(left).classes('text-xs text-gray-500') \
                        .style('width: 88px; text-align: right;')
                    sl = ui.slider(min=-1, max=1, step=0.1, value=getattr(lf, name)) \
                        .props('label-always snap').classes('col')

                    def _set(e, name=name):
                        fi = storage.read_object(_Issue, {"series_id": series_id,
                                                          "issue_id": issue_id}) or fresh
                        setattr(fi.layout_feel, name, round(float(e.args), 2))
                        storage.update_object(fi)
                    sl.on('change', _set)
                    ui.label(right).classes('text-xs text-gray-500').style('width: 88px;')

            knob('verticality', 'wide', 'tall')
            knob('irregularity', 'grid', 'dynamic')
            knob('variety', 'calm', 'restless')
            with ui.row().classes('w-full justify-end q-mt-md').style('gap: 8px;'):
                ui.button('Close', icon='close').props('flat no-caps') \
                    .on('click', lambda _: dlg.close())
                ui.button('Reflow the book', icon='auto_awesome').props('unelevated no-caps') \
                    .on('click', lambda _: (dlg.close(), state.refresh_details()))
        dlg.open()

    def layout_page_tools(kind, obj):
        """The SAME little layout control the flow pages wear, in the SAME
        corner — on a scene or story card it opens the layout dialog."""
        with ui.row().classes('page-tools items-center'):
            ui.button(icon='dashboard_customize') \
                .props('flat round dense size=xs') \
                .tooltip(f'Layout — pages and feel for this {kind}') \
                .on('click.stop', lambda _, k=kind, o=obj: open_layout_dialog_for(k, o))

    # the book paints into its own refreshable frame (view_issue opened it),
    # NOT straight into the details pane — that frame is what a repaint
    # replaces, so the pane itself is never torn down
    with nullcontext():
        # ---- the masthead stays put over the table ------------------------
        # THE TITLE RULES THE MASTHEAD: the issue's name reads on its own
        # line, ABOVE the swatch and the dial — like a real masthead
        with ui.column().classes('book-masthead w-full').style('gap: 4px;') as _mast:
            _mast._props['data-banchor'] = 'masthead-top' 
            header(f"ISSUE {issue.issue_number}: {issue.name}", 0)
            with ui.row().classes('w-full flex-nowrap items-center').style('gap: 12px;'):
                from gui.light_table import style_swatch
                style_swatch(state, issue, shared_with='the whole issue')
                # THE DETAIL DIAL: two altitudes read the book as pages of
                # words (SCRIPTS, SCENES); the book itself wears FACE FILTERS
                # — every panel shows its most polished selected face (proof
                # over rough over beat).  BEATS is the floor and never comes
                # off (a comic page is never blank: before art exists the
                # script speaks); clicking it reads the bare beats.  The
                # production truth lives on the colophon now.
                with ui.row().classes('items-center flex-nowrap').style('gap: 4px;'):
                    for key, label, hint in (('stories', 'SCRIPTS', 'Read the written scripts'),
                                             ('scenes', 'SCENES', 'Read the scene manuscript pages')):
                        chip = ui.element('div').classes('dial-chip' + (' dial-chip--on' if detail == key else ''))
                        chip.mark(f'detail-{key}')
                        with chip:
                            ui.label(label)
                        chip.tooltip(hint)
                        chip.on('click', lambda _, k=key: set_detail(k))
                    for key, label, hint in (
                            ('beats', 'BEATS', 'The words are always on — click to read '
                                               'the bare beats (pencils and inks off)'),
                            ('roughs', 'ROUGHS', 'Lay the composed pencils over the words'),
                            ('proofs', 'PROOFS', 'Lay the inked panels over everything')):
                        lit = detail == 'book' and (key == 'beats' or key in faces)
                        chip = ui.element('div').classes('dial-chip' + (' dial-chip--on' if lit else ''))
                        chip.mark(f'detail-{key}')
                        with chip:
                            ui.label(label)
                        chip.tooltip(hint)
                        if key == 'beats':
                            chip.on('click', lambda _: set_faces(set()))
                        else:
                            # from SCRIPTS/SCENES a face chip ENTERS the book
                            # with that face on; inside the book it toggles
                            chip.on('click', lambda _, k=key: set_faces(
                                (faces | {k}) if detail != 'book'
                                else (faces ^ {k})))
                ui.space()
                ui.button('Read', icon='menu_book').props('rounded') \
                    .tooltip('Read the issue front to back') \
                    .on('click', lambda _: ui.run_javascript(
                        f"window.open('/series/{series_id}/issue/{issue_id}/read', '_blank');"))
                crud_button(kind=CrudButtonKind.DELETE, action=lambda _: post_user_message(state, "I would like to delete the current issue."))

        # ---- THE OPEN BOOK ------------------------------------------------
        # THE BOOK sizes itself to the bookroom (the details pane is a CSS
        # container), so a narrow pane stacks single pages instead of clipping
        with ui.element('div').classes('book w-full'):
            # THE ADVISORY BANNER: when a lock config can't tile, the flow falls
            # back to bands so the book still binds — say so, non-blocking, with
            # the reason and the fix.
            try:
                from helpers.stitcher import layout_note
                _lnote = layout_note(series_id, issue_id)
            except Exception:
                _lnote = None
            if _lnote:
                with ui.element('div').style(
                        'margin: 0 auto 12px; max-width: 640px; padding: 8px 14px; '
                        'border-radius: 8px; display: flex; gap: 8px; align-items: center; '
                        'font-size: 13px; background: rgba(230,160,30,.14); '
                        'border: 1px solid rgba(230,160,30,.5);'):
                    ui.icon('report_problem').style('color: #b8860b;')
                    ui.label(f"Couldn't make an exact-fill layout — {_lnote}  "
                             f"Showing a flowed layout meanwhile; release a lock or move a "
                             f"panel to fix it.")
            # PROOFS is a per-panel altitude now (not the bound reading room):
            # its tiles show the inked proof or a placeholder, and click opens
            # the light board — just like BEATS and ROUGHS.  The bound spreads
            # live behind the 'Read' button.
            cover_sheet('front')
            _if_sheet = cover_sheet('inside-front')

            # THE STORIES: the issue's own script, then the backups, in order.
            # Once a story has been expanded into scenes it steps back — the
            # scenes ARE the story now; the STORIES dial reads it any time.
            # the issue's own script sheet also opens the book when UNFILED
            # scenes shelter under it — the dashboard emits its row then, and
            # a door must never point at a sheet that isn't printed
            _real_story_ids = {st.story_id for st in stories_all}
            _unfiled = any(sc.story_id not in _real_story_ids for sc in scenes_all)
            stories = ([None] if issue.story or _unfiled or not stories_all else []) + stories_all
            if detail == 'stories' or not scenes_all:
                for i, st in enumerate(stories):
                    story_sheet(st, last=(i == len(stories) - 1))

            # A STORY WITH NO SCENES YET IS STILL A PAGE OF THE BOOK.  A
            # story steps back behind its scenes once it HAS scenes — but
            # one that has none would vanish entirely the moment any other
            # story is broken down, and a page you cannot see is a page you
            # cannot drag a scene onto.  It stands where it runs: just ahead
            # of the next story that has scenes (or at the back of the book).
            _first_scene_of = {}
            for sc in scenes_all:
                if sc.story_id is not None and sc.story_id not in _first_scene_of:
                    _first_scene_of[sc.story_id] = sc.scene_number
            _empty_at, _empty_story_at = {}, {}
            for i, st in enumerate(stories_all):
                if st.story_id in _first_scene_of:
                    continue
                nxt = next((_first_scene_of[s.story_id] for s in stories_all[i + 1:]
                            if s.story_id in _first_scene_of), None)
                _empty_at.setdefault(nxt, []).append(st)
                _empty_story_at[st.story_id] = nxt

            def empty_story_sheet(st):
                return story_sheet(st, last=False,
                                   at=_empty_story_at.get(st.story_id))

            # located inserts (inside-front / inside-back) print on their
            # cover slot, never at a page turn
            inserts_by_anchor = {}
            for ins in inserts_all:
                if getattr(ins, 'location', None):
                    continue
                inserts_by_anchor.setdefault(ins.after_scene_number, []).append(ins)
            _door_host = _if_sheet if hasattr(_if_sheet, 'classes') else None
            for ins in inserts_by_anchor.get(0, []):
                _door_host = insert_sheet(ins)
            insert_door(0, host=_door_host)

            if detail == 'scenes':
                # every scene as a manuscript page, in order, inserts slotted
                # in — each sheet carries its own + (another scene, another
                # full page), so adding never depends on where a seam falls
                for sc in scenes_all:
                    for st in _empty_at.get(sc.scene_number, []):
                        empty_story_sheet(st)
                    scene_sheet(sc)
                    for ins in inserts_by_anchor.get(sc.scene_number, []):
                        insert_sheet(ins)
                for st in _empty_at.get(None, []):
                    empty_story_sheet(st)
            elif detail == 'book':
                # THE BOOK FLOWS CONTINUOUSLY: beats pack across page turns the
                # way text reflows across lines — turning, resizing, or moving
                # a panel carries neighbors onto the next or previous page.
                # Bare scenes and inserts hold their place as full pages.  The
                # SAME layout serves both altitudes — BEATS fills each tile with
                # the beat's words, ROUGHS with the composed pencils.
                from helpers.stitcher import (flow_run, AR, resolve_layout_feel,
                                              budget_seam, assign_run_budgets)
                from schema import Story as _Story
                _by_scene = bool(getattr(issue, 'layout_by_scene', False))
                _stories_by_id = {st.story_id: st for st in stories_all}
                segments, run = [], []
                _run_scenes: list = []
                _flow_scene_lists: list = []
                _prev_contrib = None

                def flush():
                    nonlocal run, _run_scenes
                    if run:
                        segments.append(('flow', run))
                        _flow_scene_lists.append(_run_scenes)
                        run, _run_scenes = [], []
                for sc in scenes_all:
                    for st in _empty_at.get(sc.scene_number, []):
                        flush()
                        segments.append(('story', st))
                    panels = panels_by_scene[sc.scene_id]
                    if panels and run and budget_seam(_prev_contrib, sc, _stories_by_id):
                        # A BUDGET NEEDS ITS OWN PAGES: seam at its edges,
                        # even in continuous flow (same rule as the print)
                        flush()
                    if panels:
                        # (key, AR float, size, aspect NAME, locked, feel) —
                        # flow_run reads [3:]; the feel steers the exact-fill flow
                        feel = resolve_layout_feel(issue, sc)
                        run += [((sc.scene_id, p.panel_id), AR.get(p.aspect.value, 1.5),
                                 getattr(p, 'size', None) or '1x',
                                 p.aspect.value, bool(getattr(p, 'shape_locked', False)), feel)
                                for p in panels]
                        _run_scenes.append(sc)
                        _prev_contrib = sc
                        if _by_scene:
                            flush()   # each scene flows into its OWN pages
                    else:
                        flush()
                        segments.append(('manuscript', sc))
                    for ins in inserts_by_anchor.get(sc.scene_number, []):
                        flush()
                        segments.append(('insert', ins))
                flush()
                for st in _empty_at.get(None, []):
                    segments.append(('story', st))

                # ONE WAY TO SHOW A SCENE: a bare scene is its manuscript
                # card — the SAME card, with the same layout button, at
                # every altitude.  (Slip-packing was a second face; the
                # author ruled one.)
                first_tiles = {ps[0].panel_id: sc for sc in scenes_all
                               for ps in [panels_by_scene[sc.scene_id]] if ps}
                folio = 0
                from helpers.stitcher import alive_pins, parts_with_budget
                pins = alive_pins(storage, series_id, issue_id)
                pins_emitted = set()
                # THE PAGE BUDGETS, same law as the print: a budgeted scene
                # owns its run; a budgeted story's remainder goes to its one
                # free run (notes surface via the stitch's advisory banner)
                _budgets, _bnote = assign_run_budgets(storage, series_id,
                                                      issue_id, _flow_scene_lists)
                _flow_i = -1

                def release_pin(pm):
                    from helpers.stitcher import unpin_page
                    unpin_page(storage, pm)
                    receipt("📌 released the pin — the page rejoins the flow")

                def flow_sheet(cells, grid_h, pinned_pm=None):
                    nonlocal folio
                    folio += 1
                    with ui.element('div').classes('book-page') as sheet:
                        for key, x, y, w, h in cells:
                            tile(key[0], key[1], x, y, w, h, grid_h,
                                 cap_scene=first_tiles.get(key[1]), faces=faces)
                        ui.label(str(folio)).classes('page-folio')
                        ordered = [k[1] for k, x, y, _w, _h in sorted(
                            ((k, x, y, w2, h2) for k, x, y, w2, h2 in cells),
                            key=lambda c: (c[2], c[1]))]
                        with ui.row().classes('page-tools items-center'):
                            if pinned_pm is not None:
                                # THE PIN, visible and releasable right here
                                ui.button(icon='push_pin') \
                                    .props('flat round dense size=xs') \
                                    .tooltip('This page holds its swatch layout — '
                                             'click to release the pin and let it reflow') \
                                    .on('click.stop', lambda _, pm=pinned_pm: release_pin(pm))
                            ui.button(icon='dashboard_customize') \
                                .props('flat round dense size=xs') \
                                .tooltip('The swatch book — exact-fill layouts for this page') \
                                .on('click.stop', lambda _, o=ordered: open_layout_dialog(o))
                    sheet._props['data-banchor'] = f'flow-{folio}'
                    # THE PAGE'S OWN FRAME: its + circles lay a FULL PAGE on
                    # that side, anchored at the turn the author is looking
                    # at — the scenes printing here say which turn that is.
                    # A page of panels is not itself carried (its panels are),
                    # so it wears no grip; a carried full page lands on it.
                    _nums = [scene_by_id[k[0]].scene_number for k, *_r in cells
                             if k[0] in scene_by_id]
                    _lo, _hi = max(0, min(_nums, default=0) - 1), max(_nums, default=0)
                    frame(sheet, 'page', f'flow-{folio}', what='full page',
                          handle=False, turn=(_lo, _hi),
                          add=lambda side, lo=_lo, hi=_hi:
                              _make_insert('page', after_n=lo if side < 0 else hi))
                    return sheet

                for kind, seg in segments:
                    if kind == 'flow':
                        # PINNED PAGES hold their exact cells; the rest of
                        # the run flows around them — screen and print agree
                        _flow_i += 1
                        _budget = (_budgets[_flow_i]
                                   if _flow_i < len(_budgets) else None)
                        parts, _budget, _pin_note = parts_with_budget(
                            seg, pins, pins_emitted, _budget)
                        for pkind, part in parts:
                            if pkind == 'pinned':
                                flow_sheet([((c.scene_id, c.panel_id), c.x, c.y, c.w, c.h)
                                            for c in part.cells],
                                           max(10.0, max(c.y + c.h for c in part.cells)),
                                           pinned_pm=part)
                                continue
                            # THE ONE FLOW: exact-fill (band fallback) — the same
                            # helper the print binder uses, so screen and book agree
                            run_pages, _note = flow_run(part, pages=_budget)
                            for cells, grid_h in run_pages:
                                flow_sheet(cells, grid_h)
                    elif kind == 'manuscript':
                        # bare scenes hold their place but don't PRINT —
                        # no folio, so screen and book agree on page numbers
                        scene_sheet(seg)
                    elif kind == 'story':
                        # a story still waiting for its breakdown
                        empty_story_sheet(seg)
                    else:
                        insert_sheet(seg)

            # inserts whose anchor no longer matches a scene must never
            # vanish out of reach — they wait at the back of the book
            valid_anchors = {0} | {sc.scene_number for sc in scenes_all}
            for ins in inserts_all:
                if ins.after_scene_number not in valid_anchors:
                    insert_sheet(ins)

            cover_sheet('inside-back')
            cover_sheet('back')

            # THE COLOPHON: credits, downloads, the production small print
            with ui.element('div').classes('book-page book-page--script') as colophon_sheet:
                colophon_sheet._props['data-banchor'] = 'colophon'
                ui.label('COLOPHON').classes('page-cap')
                with ui.element('div').classes('script-body'):
                    # THE ISSUE INDICIA: the book-wide credits.  An anthology
                    # runs each story with its OWN writer/artist/letterer (those
                    # print in the dashboard below, per story) — the issue keeps
                    # the masthead credits every feature shares.
                    with ui.element('div').classes('colophon-credits q-mt-md'):
                        for role, val in (("creative minds", issue.creative_minds),
                                          ("publication date", issue.publication_date),
                                          ("price", issue.price or None)):
                            line = ui.row().classes('credit-line items-baseline flex-nowrap')
                            with line:
                                ui.label(role.upper()).classes('credit-role')
                                ui.label(str(val) if val else 'unset — pencil it in') \
                                    .classes('credit-name' + ('' if val else ' credit-name--unset'))
                            line.tooltip(f'Set the {role}')
                            line.on('click', lambda _, r=role: post_user_message(
                                state, f"I would like to edit the {r}."))
                    with ui.row().classes('q-mt-md items-center').style('gap: 6px; flex-wrap: wrap;'):
                        # ANY bound file counts, and a stale one SAYS so —
                        # never hand out yesterday's book unwarned
                        import glob as _glob
                        import json as _json
                        import time as _time
                        from helpers.binder import book_signature
                        _cur_sig = None
                        for ext, label in (('pdf', '⤓ PDF'), ('cbz', '⤓ CBZ')):
                            found = sorted(_glob.glob(os.path.join(export_dir, f'*.{ext}')),
                                           key=os.path.getmtime, reverse=True)
                            if not found:
                                continue
                            path = found[0]
                            stale, bound_at, unknown = False, None, False
                            try:
                                meta = _json.load(open(path + '.meta.json'))
                                bound_at = meta.get('bound_at')
                                if _cur_sig is None:
                                    _cur_sig = book_signature(storage, series_id, issue_id)
                                stale = meta.get('sig') != _cur_sig
                            except Exception:
                                unknown = True   # a bind without papers can't claim currency
                            when = (_time.strftime('%b %d, %H:%M', _time.localtime(bound_at)).replace(' 0', ' ')
                                    if bound_at else 'an earlier bind')
                            chip = ui.chip(label + (' · stale' if stale else (' · old bind' if unknown else '')),
                                           icon='download').props('dense outline clickable')
                            chip.tooltip(f"bound {when}" + (
                                " — BEFORE your latest changes; bind again for the current book"
                                if stale else (
                                " — bound before tonight's bookkeeping; bind again to be sure"
                                if unknown else " — this is the current book")))
                            chip.on('click', lambda _, u='/' + path.replace(os.sep, '/'):
                                    ui.run_javascript(f"window.open('{u}', '_blank');"))
                        ui.chip('bind it', icon='menu_book').props('dense outline clickable') \
                            .tooltip("I'll bind the book and hand you the download"
                                     if ledger.complete else
                                     f"I'll bind the book as it stands — {ledger.summary()}; "
                                     f"unprinted panels bind as roughs or named boards, "
                                     f"placeholder lettering stays off the page") \
                            .on('click', lambda _: post_user_message(state, "Export the issue as a PDF."))
                        ui.chip('+ insert', icon='add_photo_alternate').props('dense outline clickable') \
                            .on('click', lambda _: post_user_message(
                                state, "Add a full-page insert to this issue — ask me what "
                                       "kind and where it goes."))

                    # THE PRODUCTION DASHBOARD: the eight stages from script to
                    # bound book, then the story→scene breakdown.  Every stage
                    # and every row is a door into the open book.
                    from helpers.production import production_board
                    board = production_board(storage, series_id, issue_id)

                    def open_to(anchor=None, dial=None):
                        if dial:
                            state._book_detail[issue_id] = dial
                        if anchor:
                            remember_spot(anchor)
                        state.refresh_details()

                    ui.label('PRODUCTION').classes('prod-cap')
                    with ui.element('div').classes('prod-strip'):
                        for stg in board.stages:
                            done = stg.total > 0 and stg.done >= stg.total
                            cls = 'prod-stage'
                            if not stg.started:
                                cls += ' prod-stage--empty'
                            elif done:
                                cls += ' prod-stage--done'
                            can_door = stg.started and not done and (stg.anchor or stg.detail)
                            if can_door:
                                cls += ' prod-stage--door'
                            cell = ui.element('div').classes(cls)
                            with cell:
                                with ui.element('div').classes('prod-stage__lbl'):
                                    if done:
                                        ui.icon('check').style('font-size: 11px; color: #2e6e3c;')
                                    ui.label(stg.label)
                                with ui.element('div').classes('prod-stage__num'):
                                    ui.html(f"{stg.done}<small>/{stg.total}</small>")
                                pct = int(100 * stg.done / stg.total) if stg.total else 0
                                with ui.element('div').classes('prod-bar'):
                                    ui.element('div').classes(
                                        'prod-bar__fill' + (' prod-bar__fill--done' if done else '')) \
                                        .style(f'width: {pct}%;')
                            if can_door:
                                cell.tooltip('Open the book to the next one')
                                cell.on('click', lambda _, s=stg: open_to(s.anchor, s.detail))

                    # THE BREAKDOWN, story by story, scene by scene
                    def gauge(label, done, total):
                        if done >= total:
                            state_cls, body = 'prod-g--done', f'{done}/{total}'
                        elif done == 0:
                            state_cls, body = 'prod-g--part', f'0/{total}'
                        else:
                            state_cls, body = 'prod-g--part', f'{done}/{total}'
                        with ui.element('span').classes(f'prod-g {state_cls}'):
                            ui.label(label)
                            ui.label(body).classes('prod-g__v')

                    with ui.element('div').classes('prod-board'):
                        for story in board.stories:
                            hdr = ui.element('div').classes('prod-story cursor-pointer')
                            with hdr:
                                ui.label(story.name.title()).classes('prod-story__ttl')
                                bits = ['scripted' if story.scripted else 'no script yet']
                                if story.scripted:
                                    bits.append(f"{len(story.scenes)} scene"
                                                f"{'s' if len(story.scenes) != 1 else ''}"
                                                if story.scenes else 'no scenes yet')
                                ui.label(' · '.join(bits)).classes('prod-story__meta')
                                cred = ' · '.join(c for c in (story.writer, story.artist,
                                                              story.letterer) if c) \
                                    or 'writer · artist · letterer'
                                cl = ui.label(cred).classes('prod-story__credits')
                                cl.tooltip('Set this story’s writer, artist and letterer')
                                cl.on('click.stop', lambda _, n=story.name: post_user_message(
                                    state, f"I would like to set the writer, artist and letterer "
                                           f"credits for the story '{n}'."))
                            hdr.on('click', lambda _, a=story.anchor: open_to(a, 'stories'))
                            for sr in story.scenes:
                                row = ui.element('div').classes('prod-scene')
                                with row:
                                    with ui.element('div').classes('prod-scene__name'):
                                        ui.label(str(sr.scene_number)).classes('prod-scene__n')
                                        ui.label(sr.name).classes('prod-scene__t')
                                    with ui.element('div').classes('prod-gauges'):
                                        if not sr.has_beats:
                                            with ui.element('span').classes('prod-g prod-g--bare'):
                                                ui.label('no beats yet')
                                        else:
                                            gauge('laid', sr.laid, sr.panels)
                                            gauge('rough', sr.roughed, sr.panels)
                                            gauge('inked', sr.inked, sr.panels)
                                row.on('click', lambda _, a=sr.anchor: open_to(a, 'book'))

                    # LOOSE ENDS the stages don't track — an unbroken story,
                    # drifted script, placeholder lettering, un-rendered inserts
                    # — kept as small print so nothing reaches print unwarned.
                    loose = [ln for ln in ledger.lines
                             if ln.key in ('breakdown', 'drift', 'letters', 'inserts') and not ln.ok]
                    if loose:
                        ui.label('LOOSE ENDS').classes('prod-cap')
                        with ui.column().classes('w-full').style('gap: 0;'):
                            for ln in loose:
                                r = ui.row().classes('items-center ledger-line w-full cursor-pointer') \
                                    .style('gap: 6px; flex-wrap: nowrap; overflow: hidden;')
                                with r:
                                    ui.icon('radio_button_unchecked').style('font-size: 12px; opacity: .7;')
                                    ui.label(ln.text)
                                r.tooltip('Open the book to it')
                                r.on('click', lambda _, l=ln: open_to(l.anchor, l.detail))

        # THE BOOK REMEMBERS YOUR SPOT: walking into a panel and back lands
        # you on the page you left.  The spot is spent once used — editing
        # in place must never scroll-jack back to an old position.
        anchor = state._book_anchor.pop(issue_id, None)
        if anchor == 'masthead-top':
            # the masthead is position:sticky — its rect is already pinned
            # to the pane's top edge, so scrollIntoView can't find the way
            # home; walk the bookroom itself back to the front
            ui.timer(0.4, lambda: ui.run_javascript(
                "document.querySelectorAll('.bookroom .q-scrollarea__container')"
                ".forEach(p => p.scrollTop = 0);"), once=True)
        elif anchor:
            ui.timer(0.4, lambda a=anchor: ui.run_javascript(
                f"document.querySelector('[data-banchor=\"{a}\"]')"
                f"?.scrollIntoView({{block: 'center'}});"), once=True)
        else:
            # NO ERRAND, JUST A REPAINT: the author is editing in place, so
            # the table stays exactly where they were reading it
            ui.timer(0.05, lambda: ui.run_javascript("window.bookKeepPlace?.();"),
                     once=True)
