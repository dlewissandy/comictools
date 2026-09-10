
import os
import json
from loguru import logger
from loguru._defaults import LOGURU_FORMAT
from nicegui import ui, app
from gui.state import APPState, STATE_FILEPATH, set_dark_mode
from dotenv import load_dotenv
from gui.selection import SelectionItem, SelectedKind
from messaging import send
from storage.local import LocalStorage
# MOUNT EVERY HOUSE FIRST: data/ becomes the rack of publisher mounts
# (data/<slug> -> repo) before anything constructs a storage or reads a
# path — the old single-house symlink migrates itself here
from storage import registry as _registry
_registry.mount_all()
from helpers.render_queue import orphaned_slips as _orphaned_slips
# listed at import, BURNED only after the report lands in a window —
# a crash between import and first paint never eats the labels
_ORPHAN_SLIPS = _orphaned_slips(burn=False)
load_dotenv()

# ---------------------------------------------------------
# CONSTANTS
# ---------------------------------------------------------
OPENAI_API_KEY = os.getenv('OPENAI_API_KEY')
# These ensure that the dark and light modes are set consistently for each UI region
# THE FRAME WEARS THE INK: chrome is drawn with the same paper-and-ink
# tokens as the comic — no gray plastic around the book
HEADFOOT_STYLING_CLASSES = "studio-chrome"
MIDDLE_STYLING_CLASSES = "text-gray-900 dark:text-gray-300"
# Default selection to initialize the breadcrumbs
DEFAULT_SELECTION = [{"kind":"lobby", "name":"Studio", "id":None}]

# ---------------------------------------------------------
# LOGGER INITIALIZATION
# ---------------------------------------------------------
def ellipsis(record):
    msg = record["message"]
    if len(msg) > 100:
        record["message"] = msg[:97] + "..."

def init_logger():
    from sys import stderr

    logger.remove()  # Remove the default logger
    logger.add(stderr, level="WARNING", backtrace=True, diagnose=True)
    # the LIVE studio's log only — a pytest run importing main must never
    # write into app.log (test noise once masqueraded as the author's session
    # during a live diagnosis)
    import sys as _sys
    if 'pytest' not in _sys.modules:
        logger.add("app.log", rotation="10 MB", level="DEBUG", backtrace=True, diagnose=True)
    # the stamp lands IN the log the author reads (the import-time line
    # fired before this sink existed and vanished)
    logger.info(f"Comic Studio build {BUILD_STAMP}")


def _build_stamp() -> str:
    """The running build, for the header stamp: short git hash + commit
    time.  A studio without git still gets a launch-time stamp."""
    import subprocess
    try:
        out = subprocess.run(
            ["git", "log", "-1", "--format=%h · %ad", "--date=format:%H:%M"],
            capture_output=True, text=True, timeout=3,
            cwd=os.path.dirname(os.path.abspath(__file__)))
        stamp = (out.stdout or "").strip()
        if stamp:
            return stamp
    except Exception:
        pass
    from datetime import datetime
    return datetime.now().strftime("started %H:%M")


BUILD_STAMP = _build_stamp()
logger.info(f"Comic Studio build {BUILD_STAMP}")
    

# ---------------------------------------------------------
# UI LAYOUT INITIALIZATION
# ---------------------------------------------------------
def init_layout(logger):
    """
    Initializes the UI layout with the main components.
    This includes the header, middle, and footer regions.   The ui elements are layed out
    as depicted below:

    +----------------------------------------------------------+
    | Breadcrumbs                             Dark Mode Switch |  Header Region
    +----------------------------------------------------------+
    |  details                   |    history                  |  Middle Region
    | (Current Selection)        | (Conversation History)      |
    +----------------------------------------------------------+
    | User Input Field and Send Button                         |  Footer Region
    +----------------------------------------------------------+
    """
    # THE COMIC SKIN — the app lays out like a comic book page: paper ground,
    # inked panels for assets and artwork, narrator caption boxes for headings,
    # speech balloons for the conversation.  Two token classes carry it all.
    ui.add_head_html('<link href="https://fonts.googleapis.com/css2?family=Bangers&display=swap" rel="stylesheet">')
    from gui.light_table import DRAG_JS
    from gui.issue import BOOK_DRAG_JS
    ui.add_head_html(DRAG_JS)
    ui.add_head_html(BOOK_DRAG_JS)
    ui.add_css("""
        :root { --ink:#181410; --paper:#f2ead8; --panel:#fffdf4;
                --caption:#f9df7b; --caption-ink:#181410; }
        .body--dark { --ink:#e9dfc7; --paper:#15130f; --panel:#211d16;
                      --caption:#7d651e; --caption-ink:#f6eed9; }

        .q-page, .nicegui-content { background: var(--paper); }
        .q-header { border-bottom: 3px solid var(--ink); }
        .q-footer { border-top: 3px solid var(--ink); }
        .studio-chrome { background: var(--paper) !important; color: var(--ink) !important; }
        .studio-chrome .q-btn, .studio-chrome .q-toggle__label { color: var(--ink); }

        /* display lettering */
        .comic-title { font-family: 'Bangers', 'Arial Black', Impact, sans-serif;
                       font-size: 2.6rem; letter-spacing: 1.5px; line-height: 1.05;
                       color: var(--ink);
                       text-shadow: 2px 2px 0 rgba(0,0,0,.15); }
        .comic-title-sm { font-size: 2rem; }

        /* narrator caption boxes */
        .caption-box { display: inline-block; background: var(--caption); color: var(--caption-ink);
                       border: 2px solid var(--ink); box-shadow: 2px 2px 0 var(--ink);
                       padding: 1px 10px; font-weight: 800; text-transform: uppercase;
                       font-size: .85rem; letter-spacing: .8px; transform: rotate(-.4deg); }
        .caption-box-sm { font-size: .72rem; padding: 0 8px; }
        .caption-flex { display: inline-flex; align-items: center; gap: 4px; }
        .panel-caption { position: absolute; top: -12px; left: -8px; z-index: 6; }
        /* a card wearing an overlap caption must not CLIP it */
        .mosaic-card:has(> .panel-caption), .mosaic-card:has(.panel-caption) {
            overflow: visible; }
        .caption-btn { color: var(--caption-ink) !important; min-height: 0 !important;
                       padding: 0 !important; margin: -2px -4px -2px 2px !important; }
        /* header/section action glyphs: small, flat, inked — never a chunky
           blue slab; the same hand as the narrator-box + and pencil */
        .crud-glyph { color: var(--ink) !important; opacity: .62;
                      transition: opacity .12s; }
        .crud-glyph:hover { opacity: 1; }

        .comic-label { font-weight: 800; text-transform: uppercase;
                       font-size: .8rem; letter-spacing: .5px; color: var(--ink); }
        .comic-label-sm { font-size: .68rem; opacity: .75; }

        /* panels: assets and rendered artwork live in inked comic panels */
        .soft-card { background: var(--panel) !important;
                     border: 2.5px solid var(--ink) !important;
                     border-radius: 2px !important;
                     box-shadow: 3px 3px 0 rgba(0,0,0,.4) !important; }

        /* page rows: sections separated by a firm ink rule, no boxes */
        .section-flat { background: transparent !important; border: none !important;
                        border-bottom: 2px solid var(--ink) !important;
                        border-radius: 0 !important; box-shadow: none !important;
                        margin-bottom: 10px; }

        /* the page grid: panels stitched with gutters, nothing floating */
        /* the page is the size container: cq units inside children resolve
           against ITS width (container units on the container itself fall
           back to the viewport — that was the scaling bug). */
        .comic-page { display: grid; grid-template-columns: repeat(12, 1fr);
                      gap: 12px; width: 100%; align-items: stretch;
                      grid-auto-flow: dense; container-type: inline-size; }
        .mosaic-host { container-type: inline-size; width: 100%; }
        .flow-caption { display: flex; flex-direction: column; align-items: flex-start;
                        justify-content: center; gap: 6px; min-height: 90px; }

        /* THE MOSAIC: a stack of BLOCKS.  Each block is a band of cards whose
           top and bottom edges rule straight across; each band is its own
           grid, scaled uniformly so it fills the full page width — the unit
           is arbitrary, so every band picks its own. */
        .comic-mosaic { display: flex; flex-direction: column; width: 100%; }
        .comic-block { display: grid; width: 100%; gap: 0;
                       /* columns/rows are set inline per band: subunits of
                          1/6 unit keep 8/3-wide covers exactly on-grid */ }
        /* gutters come from cell padding, so a frame's aspect stays EXACT */
        .comic-block > * { min-width: 0; min-height: 0; padding: 6px;
                           position: relative; }
        .rspan-2 { grid-row: span 2; } .rspan-3 { grid-row: span 3; }
        .rspan-4 { grid-row: span 4; } .rspan-5 { grid-row: span 5; }
        .rspan-6 { grid-row: span 6; } .rspan-7 { grid-row: span 7; }
        .rspan-8 { grid-row: span 8; } .rspan-9 { grid-row: span 9; }
        .rspan-10 { grid-row: span 10; } .rspan-12 { grid-row: span 12; }
        /* the panel FRAME fills its region; the art sits inside untouched —
           object-fit: contain never crops or distorts */
        .mosaic-card { width: 100%; height: 100%; display: flex;
                       flex-direction: column; margin: 0 !important;
                       min-width: 0; min-height: 0; overflow: hidden;
                       position: relative; }
        .comic-mosaic > * { min-width: 0; min-height: 0; }
        .mosaic-card .q-img { flex: 1 1 0; min-height: 0; }
        /* !important: QImg writes object-fit inline, and cropping art is a
           firing offense in this studio */
        .mosaic-card .q-img__image { object-fit: contain !important; }
        /* EXCEPT scene panels: frame and art share the same shape, so the
           art fills its frame and the page reads as the rendered scene */
        .mosaic-card.panel-fill .q-img__image { object-fit: cover !important; }
        /* the caption lives in the margin: it fades in when you hover the
           panel, so frames stay a consistent ruled size */
        .panel-hover-caption { position: absolute; left: 8px; bottom: 8px;
                               z-index: 5; opacity: 0; pointer-events: none;
                               transition: opacity .15s ease-in; }
        .q-card:hover > .panel-hover-caption { opacity: 1; }
        /* scene panels: the bottom edge belongs to the reading-order chips
           and the top-right to delete, so the name rides top-left, ABOVE
           the overlay controls */
        .panel-fill .panel-hover-caption { bottom: auto; top: 8px;
                                           z-index: 12; }

        /* THE LIGHT TABLE: acetate layers and the penciller's rough */
        .rough-canvas { position: relative; width: 100%;
                        border: 2.5px solid var(--ink); border-radius: 2px;
                        background: var(--paper); overflow: hidden;
                        box-shadow: 3px 3px 0 rgba(0,0,0,.35); }
        .rough-figure { position: absolute; bottom: 2%; height: 52%;
                        max-width: 46%; transform: translateX(-50%);
                        filter: drop-shadow(2px 2px 0 rgba(0,0,0,.25)); }
        /* a POSED acetate is a real cut-out: it stands taller and grounded */
        .rough-figure.rough-figure-posed {
                        filter: drop-shadow(3px 3px 2px rgba(0,0,0,.3)); }
        /* an UNPOSED figure is a pencil ghost: their reference sheet stands
           in as a silhouette — clearly not ink yet, but blockable.  The
           filter rides the IMAGE only, so the dashed edge and the selection
           box stay crisp */
        .rough-figure:not(.rough-figure-posed) {
                        outline: 2px dashed rgba(59,130,246,.55);
                        outline-offset: -2px; }
        .rough-figure:not(.rough-figure-posed) .q-img__image {
                        filter: grayscale(1) contrast(.7) opacity(.55); }
        /* BLOCKING: grab a figure and place it; scroll on it to scale */
        .rough-drag { cursor: grab; touch-action: none; user-select: none;
                      max-width: none; }
        .rough-drag:active { cursor: grabbing; }
        /* THE PIN: a pinned acetate stays put — clicks fall through to the
           acetates beneath it */
        .rough-locked { pointer-events: none !important; cursor: default; }
        /* DROP-READY: the upload box under a dragged file lights up */
        .drop-ready { outline: 3px dashed #2e7d32 !important; outline-offset: -3px;
                      background: rgba(46,125,50,.08) !important; }
        /* THE LINE IS DEAD: the connection dropped — edits can't save, so
           the table says so instead of letting work silently evaporate */
        .rough-line-dead::before {
            content: '⚠ CONNECTION LOST — moves are NOT saving.  Reloading…';
            position: absolute; top: 8px; left: 50%; transform: translateX(-50%);
            z-index: 90; background: #b71c1c; color: #fff; font-weight: 700;
            font-size: .72rem; padding: 4px 12px; border-radius: 3px;
            box-shadow: 0 2px 8px rgba(0,0,0,.4); white-space: nowrap; }
        .rough-line-dead { outline: 3px solid #b71c1c; }
        /* SELECTION: dashed border + corner grab handles on the acetate */
        .rough-sel-box { position: absolute; inset: 0;
                         border: 1.5px dashed #3b82f6;
                         pointer-events: none; z-index: 4; }
        .rh { position: absolute; width: 11px; height: 11px;
              background: #fff; border: 1.5px solid #3b82f6;
              border-radius: 2px; pointer-events: auto; }
        /* a selected take LOCKS the table; only Unlock stays live */
        .table-locked > * { pointer-events: none; opacity: .55; }
        .table-locked > .table-unlock { pointer-events: auto; opacity: 1; }
        /* a locked element itself (e.g. the style swatch) also goes quiet */
        .style-swatch.table-locked { pointer-events: none; opacity: .55; }
        .stack-row { cursor: grab; }
        /* ONE SELECTION: the acetate on the rough and its stack row light
           up together — pick either, the other answers */
        .stack-row--sel { outline: 2px solid #3b82f6; outline-offset: -2px;
                          background: rgba(59,130,246,.10) !important;
                          border-radius: 4px; }
        /* tools unfold on the selected (or hovered) row — at rest a row is
           just its eye, its pin, its face and its name.  visibility (not
           display) keeps the row's geometry still: nothing jumps on hover */
        .stack-row .row-tool { visibility: hidden; }
        .stack-row:hover .row-tool, .stack-row--sel .row-tool { visibility: visible; }
        /* UNPOSED SILHOUETTE: the cast member's stand-in on the rough */
        .rough-silhouette { position: absolute; border: 2px dashed rgba(59,130,246,.75);
                            border-radius: 6px; background: rgba(59,130,246,.08);
                            display: flex; flex-direction: column; align-items: center;
                            justify-content: center; gap: 2px; cursor: pointer;
                            transition: background .12s; }
        .rough-silhouette:hover { background: rgba(59,130,246,.18); }
        .rough-silhouette__icon { font-size: 2.2rem; opacity: .55; }
        .rough-silhouette__name { font-size: .6rem; font-weight: 700; opacity: .75;
                                  text-align: center; padding: 0 4px; }
        /* THE HAND-SKILLS PLACARD: taught once, at the moment of first use */
        .rough-placard { position: absolute; bottom: 8px; left: 50%;
                         transform: translateX(-50%); z-index: 80;
                         background: #f3e5ab; color: #1c1a17; border: 1.5px solid #1c1a17;
                         font-size: .62rem; font-weight: 600; padding: 3px 10px;
                         max-width: 92%; width: max-content; text-align: center;
                         box-shadow: 2px 2px 0 rgba(0,0,0,.3);
                         animation: placard-in .25s ease-out; pointer-events: none; }
        @keyframes placard-in { from { opacity: 0; transform: translate(-50%, 6px); }
                                to { opacity: 1; transform: translate(-50%, 0); } }
        /* THE INK BAR RIDES ALONG: the main action never scrolls away */
        .ink-bar { position: sticky; bottom: 4px; z-index: 20;
                   background: var(--paper); padding: 6px 4px;
                   border-top: 1.5px solid var(--ink); width: 100%; }
        /* a locked bench has no pinned action — a faded bar floating over
           the rows would double-expose them */
        .table-locked .ink-bar { position: static; }
        /* THE BENCH REFLOWS: in a narrow room the three columns stack
           instead of crushing each other */
        @container (max-width: 1200px) {
            .light-columns { flex-wrap: wrap !important; }
            .light-columns > div { flex: 1 1 340px !important;
                                   width: auto !important; min-width: 300px !important; }
        }
        /* drop ONTO a row to nest under it; drop at an edge to reorder */
        .stack-row.stack-drop-onto { outline: 2px solid #3b82f6; outline-offset: -2px;
                                     background: rgba(59,130,246,.12) !important; }
        .stack-row.stack-drop-above { box-shadow: 0 -3px 0 0 #3b82f6; }
        .stack-row.stack-drop-below { box-shadow: 0 3px 0 0 #3b82f6; }
        .rh-nw { top: -6px; left: -6px; cursor: nwse-resize; }
        .rh-ne { top: -6px; right: -6px; cursor: nesw-resize; }
        .rh-sw { bottom: -6px; left: -6px; cursor: nesw-resize; }
        .rh-se { bottom: -6px; right: -6px; cursor: nwse-resize; }
        /* LETTERS PRINT WHAT YOU BLOCK: family, wrap width, line height and
           padding mirror helpers/compositor.paste_letters — the rough IS
           the proof */
        .rough-balloon { position: absolute; transform: translateX(-50%);
                         background: #fff; color: #1a1512;
                         border: 2px solid #1a1512; border-radius: 1.2em;
                         padding: .55em .7em; font-size: .68rem;
                         font-family: 'Comic Sans MS', 'Chalkboard SE', 'Comic Neue', sans-serif;
                         width: max-content; max-width: 38%;
                         white-space: normal; text-align: center;
                         line-height: 1.3; overflow: visible; }
        /* the TAIL: drawn on the SVG overlay, its tip draggable */
        .rough-tails { position: absolute; inset: 0; width: 100%; height: 100%;
                       pointer-events: none; z-index: 69; overflow: visible; }
        .rough-tail-shape { fill: #fff; stroke: #1a1512; stroke-width: 2; }
        .rh-tip { fill: #fff; stroke: #3b82f6; stroke-width: 2;
                  pointer-events: auto; cursor: move; }
        /* EMPHASIS styles — the balloon wears its voice */
        .rough-balloon--whisper { border-style: dashed; font-style: italic;
                                  color: #555; }
        .rough-balloon--shout { border-width: 3.5px; font-weight: 900;
                                text-transform: uppercase;
                                border-radius: 4px; transform: translateX(-50%) rotate(-1deg); }
        .rough-balloon--thought { border-radius: 50%; padding: .9em 1.2em; }
        /* display lettering knocks out of the art exactly as it prints:
           comic-yellow fill with a heavy ink stroke */
        .rough-balloon--sound-effect { background: transparent; border: none;
                                 letter-spacing: 1px;
                                 color: #fcd838; font-weight: 900;
                                 -webkit-text-stroke: 1.5px #1c1a17;
                                 paint-order: stroke fill; }

        /* in-place letter editing (double-click) */
        .rough-editing { outline: 2px solid #3b82f6; white-space: normal;
                         min-width: 80px; cursor: text; z-index: 99 !important; }
        .rh-flip { position: absolute; bottom: -24px; left: 50%;
                   transform: translateX(-50%); background: #fff;
                   border: 1.5px solid #3b82f6; border-radius: 3px;
                   font-size: 10px; padding: 0 5px; cursor: pointer;
                   pointer-events: auto; white-space: nowrap; }
        .rough-narration { position: absolute; left: 4px;
                           background: var(--caption); color: var(--caption-ink);
                           border: 2px solid var(--ink); border-radius: 2px;
                           padding: .55em .7em; font-size: .68rem; max-width: 60%;
                           font-family: 'Comic Sans MS', 'Chalkboard SE', 'Comic Neue', sans-serif;
                           width: max-content; line-height: 1.3;
                           white-space: normal; }
        /* A TEXT BOX IS A RECTANGLE THE AUTHOR DRAWS.  Unlike a caption, which
           grows to fit its words, a box has a width and a height set
           independently and the words flow INSIDE it — so it never sizes to
           content and never spills past its own edge. */
        .rough-textbox { position: absolute; box-sizing: border-box;
                         border-radius: 2px; padding: .6em .7em;
                         font-family: 'Comic Sans MS', 'Chalkboard SE', 'Comic Neue', sans-serif;
                         line-height: 1.3; white-space: pre-wrap; overflow: hidden;
                         max-width: none; width: auto; }
        /* RECEIPTS ARE PAPER SLIPS: stamped with the bench they came from */
        /* THE STUDIO WALL: ribbons and ghost doors */
        .board-ribbon { position: absolute; top: 6px; left: -4px; z-index: 5;
                        background: #fcd838; color: var(--ink, #1a1512);
                        font-size: 8px; font-weight: 800; letter-spacing: .05em;
                        padding: 1px 6px; border: 1.5px solid var(--ink, #1a1512);
                        transform: rotate(-6deg); }
        .ghost-tile { border-style: dashed !important; background: transparent !important; }
        .board-ribbon--pub { background: #b23a2e; color: #faf6ec; }
        /* THE TRADE DRESS on the glass: bands and badges stand OFF the art */
        .rough-dress { background: var(--paper, #faf6ec); border: 2px solid var(--ink, #1a1512);
                       box-shadow: 3px 3px 0 var(--ink, #1a1512); font-weight: 700;
                       letter-spacing: .04em; text-transform: uppercase; border-radius: 2px; }
        .rough-dress--badge { background: #fcd838; border-width: 3px; }
        .markdown-content { width: 100%; overflow-wrap: break-word;
                            word-break: break-word; }
        .markdown-content pre { white-space: pre-wrap; overflow-x: auto; }
        .receipt-slip { position: relative; border: 1.5px dashed var(--ink);
                        border-radius: 2px; background: rgba(243,229,171,.25);
                        padding: 6px 10px 4px; transform: rotate(-.3deg); }
        .receipt-slip__stamp { position: absolute; top: 3px; right: 8px;
                               font-size: .54rem; letter-spacing: .1em;
                               text-transform: uppercase; opacity: .55; }
        /* THE RESUME CARD: the lobby's front door back to the last bench */
        .resume-card { display: flex; align-items: center; gap: 14px;
                       border: 2px solid var(--ink); border-radius: 4px;
                       background: var(--paper); padding: 10px 14px;
                       margin: 10px 0 4px; box-shadow: 3px 3px 0 rgba(0,0,0,.25);
                       transition: transform .12s, box-shadow .12s; }
        .resume-card:hover { transform: translate(-1px, -1px);
                             box-shadow: 4px 4px 0 rgba(0,0,0,.3); }
        .resume-card__art { width: 64px; aspect-ratio: 16/27; border-radius: 2px;
                            border: 1.5px solid var(--ink); flex: 0 0 auto; }
        /* the mailbag's letter blocks: text plates, wider than captions */
        .rough-letterblock { max-width: 55%; text-align: left;
                             white-space: pre-line; }
        /* a locked, empty table ghosts its featured print on the glass */
        .rough-ghost-print { opacity: .4; filter: saturate(.65); }
        .rough-ghost-print__note { position: absolute; bottom: 6px; left: 50%;
                                   transform: translateX(-50%); z-index: 6;
                                   font-size: .62rem; font-style: italic;
                                   color: #8a8378; background: rgba(255,255,255,.75);
                                   padding: 0 8px; border-radius: 8px;
                                   white-space: nowrap; }
        .rough-prop { background: rgba(255,255,255,.8); color: #1a1512;
                      border: 1.5px solid var(--ink); border-radius: 8px;
                      padding: 0 6px; font-size: .62rem; }
        .light-layer { border: 1.5px solid var(--ink); border-radius: 2px;
                       background: var(--panel); padding: 2px 6px;
                       box-shadow: 2px 2px 0 rgba(0,0,0,.2); }
        .light-thumb { width: 40px; height: 28px; border: 1.5px solid var(--ink);
                       border-radius: 2px; object-fit: cover; flex-shrink: 0; }
        /* reference acetates pin to the rough like photos taped to the table */
        .rough-pin { position: absolute; width: 16%; background: #fff;
                     padding: 2px; border: 2px solid var(--ink);
                     box-shadow: 2px 3px 4px rgba(0,0,0,.35); }
        /* THE STYLE SWATCH: a printer's color chip taped to the board */
        .style-swatch { display: flex; align-items: center; gap: 6px;
                        padding: 2px 8px 2px 3px; background: var(--panel);
                        border: 2px solid var(--ink); border-radius: 2px;
                        box-shadow: 2px 2px 0 rgba(0,0,0,.3);
                        transform: rotate(-1.5deg);
                        transition: transform .15s ease, box-shadow .15s ease; }
        .style-swatch:hover { transform: rotate(0deg) scale(1.05);
                              box-shadow: 3px 3px 0 rgba(0,0,0,.35); }
        .style-swatch-art { width: 34px; height: 24px; object-fit: cover;
                            border: 1.5px solid var(--ink); flex-shrink: 0; }
        .style-swatch-name { font-size: .68rem; font-weight: 700;
                             text-transform: uppercase; letter-spacing: .04em;
                             white-space: nowrap; }
        .style-swatch-current { outline: 3px solid var(--accent, #c62828);
                                outline-offset: 2px; }
        /* GHOST CARDS: work not yet inked — dashed frame, faded art, one CTA */
        .ghost-card { border-style: dashed !important; }
        .ghost-card .q-img { opacity: .3; filter: grayscale(55%); }

        /* THE OPEN BOOK: the issue view IS the comic — pages lie on the
           table in side-by-side spreads, the cover opening the book alone
           on the recto like a real one.  THE BOOKROOM is a CSS container:
           pages size to the room they're in, not the window — a narrow
           pane (chat open, split screen) stacks single pages instead of
           clipping the spread */
        .bookroom { container-type: inline-size; }
        .book { display: grid; --pw: min(380px, 42cqw);
                grid-template-columns: repeat(2, var(--pw));
                column-gap: 8px; row-gap: 34px; justify-content: center;
                padding: 18px 0 26px; }
        @container (max-width: 560px) {
            .book { --pw: min(420px, 88cqw);
                    grid-template-columns: var(--pw) !important; }
            .book-col-1 { grid-column: auto !important; }
            .book-masthead { flex-wrap: wrap !important; }
        }
        .book-page { width: var(--pw); aspect-ratio: 6.625 / 10.25; position: relative;
                     background: #fdfcf8; border-radius: 2px; overflow: hidden;
                     box-shadow: 0 6px 18px rgba(0,0,0,.35), 0 1px 4px rgba(0,0,0,.25);
                     cursor: default;
                     /* THE PAGE IS PAPER: identical in both themes — ink stays
                        ink even when the room around the table goes dark */
                     color: #1c1a17;
                     --ink: #181410; --caption: #f9df7b; --caption-ink: #181410; }
        .book-page .text-gray-500 { color: #6b7280 !important; }
        .book-col-1 { grid-column: 1; }
        .book-page--ghost-faint { opacity: .55; }
        /* ============ ONE GRAPHICAL METAPHOR ============================
           Every thing in the book — a panel, a scene, a story, a page —
           is a FRAME.  Every frame wears the same three marks:

             (+)  a circled + centered on each side: one click lays a new
                  placeholder of that same kind on that side
              ⣿   a GRIP at the top-left, on hover: the frame is dragged
                  by it, so the words inside stay selectable
             ┆    while something is carried, a frame answers two ways —
                  over its BODY it lights up (release to swap), over the
                  GUTTER at its edge a bar appears (release to insert)
           ================================================================ */

        /* THE CIRCLED + — a WHOLE circle, centred on the side it belongs
           to, and only on the frame you are pointing at.  It sits just
           INSIDE the edge because every frame clips to its own border
           (art must never spill past a panel) — a circle straddling that
           border would be sliced in half. */
        .add-side { position: absolute; top: 50%; z-index: 14;
                    transform: translateY(-50%);
                    width: 20px; height: 20px;
                    border-radius: 50%; cursor: copy;
                    background: var(--paper, #f2ead8);
                    border: 1.5px solid var(--ink); color: var(--ink);
                    display: flex; align-items: center; justify-content: center;
                    font-weight: 900; font-size: 13px; line-height: 1;
                    box-shadow: 0 1px 3px rgba(0,0,0,.35);
                    opacity: 0; pointer-events: none;
                    transition: opacity .12s, transform .12s; }
        .add-side--left { left: 4px; }
        .add-side--right { right: 4px; }
        /* the frame under the pointer shows its two circles, and nothing
           else does — so two neighbours can never crowd one gutter.  A page
           holds its panels, and hovering a panel hovers the page too, so a
           page stands down while the pointer is on one of its tiles: you
           get the circles of the ONE frame you are actually pointing at. */
        .tile:hover > .add-side,
        .book-page:hover:not(:has(.tile:hover)) > .add-side {
            opacity: .85; pointer-events: auto; }
        .add-side:hover { opacity: 1;
                          transform: translateY(-50%) scale(1.18); }
        /* on a TILE the circle is smaller — a panel is a smaller frame, so
           the same mark, scaled, exactly as the author asked */
        .tile > .add-side { width: 15px; height: 15px;
                            font-size: 11px; border-width: 1px; z-index: 8; }
        .tile > .add-side--left { left: 3px; }
        .tile > .add-side--right { right: 3px; }
        /* nothing but the drop bar sits on an edge while a drag is in
           flight — one thing at a time on any seam */
        body.book-carrying .add-side { opacity: 0 !important;
                                       pointer-events: none !important; }

        /* THE GRIP — the handle every frame is dragged by, on hover only
           (the author's call: the frames must not wear permanent furniture) */
        .grip { position: absolute; top: 2px; left: 2px; z-index: 15;
                width: 16px; height: 16px; border-radius: 3px;
                background: var(--paper, #f2ead8); border: 1px solid var(--ink);
                color: var(--ink); cursor: grab;
                display: flex; align-items: center; justify-content: center;
                font-size: 11px; line-height: 1; opacity: 0;
                transition: opacity .12s; }
        .grip:active { cursor: grabbing; }
        .tile:hover > .grip, .book-page:hover > .grip,
        .grip:hover, .grip:focus { opacity: .9; }
        .tile > .grip { width: 12px; height: 12px; font-size: 8px; }
        /* the caption sits top-left too — it steps aside for the grip */
        .tile:hover > .tile-cap { padding-left: 16px; }
        .book-page:hover > .page-cap { padding-left: 20px; }
        /* LONG WORDS GET ROOM: when an edit lands a manuscript in the
           conversation box, the box opens tall for that one edit */
        .input-tall textarea { max-height: 45vh !important; }
        .book-page--ghost { border: 2px dashed var(--ink); background: transparent;
                            box-shadow: none; cursor: pointer;
                            display: flex; flex-direction: column;
                            align-items: center; justify-content: center; }
        .book-page--tray { cursor: default; justify-content: flex-start;
                           align-items: stretch; }
        .page-cap { position: relative; align-self: flex-start; margin: 10px 0 4px 10px;
                    background: var(--caption, #f3e5ab); border: 1.5px solid var(--ink);
                    color: var(--caption-ink, #1c1a17); font-size: .6rem; font-weight: 800;
                    letter-spacing: .08em; padding: 1px 8px; z-index: 6; width: fit-content; }
        .book-page > .page-cap { position: absolute; top: 6px; left: 8px; margin: 0; }
        .page-cap--foot { position: relative !important; top: auto !important;
                          left: auto !important; margin: 6px 0 2px 10px !important; }
        .page-ghost-cta { font-size: 1rem; font-weight: 700; opacity: .7; }
        .page-ghost-hint { font-size: .72rem; opacity: .6; font-style: italic; }
        .page-folio { position: absolute; bottom: 4px; left: 50%; transform: translateX(-50%);
                      font-size: .62rem; color: #8a8378; z-index: 6; }
        .page-tools { position: absolute; top: 4px; right: 18px; z-index: 7;
                      background: rgba(255,255,255,.75); opacity: 0; transition: opacity .15s; }
        .book-page:hover .page-tools { opacity: 1; }
        .page-small-print { position: absolute; bottom: 10px; left: 10%; width: 80%;
                            text-align: center; font-size: .56rem; color: #8a8378;
                            font-style: italic; }
        /* the colophon's ledger rows FLOW — seven absolute lines on one
           spot is a smear, not a ledger */
        .ledger-line { font-size: .56rem; color: #8a8378; font-style: italic; }

        /* THE PRODUCTION BOARD: the colophon's dashboard — the eight stages
           from script to bound book, then the story/scene breakdown.  Set
           like an indicia block: small, inked, printed-looking. */
        .prod-cap { font-size: .52rem; font-weight: 800; letter-spacing: .16em;
                    text-transform: uppercase; color: #6b6459; margin: 14px 0 6px; }
        .prod-strip { display: flex; flex-wrap: wrap; gap: 5px; }
        .prod-stage { flex: 1 1 auto; min-width: 92px; padding: 4px 7px 5px;
                      border: 1px solid rgba(28,26,23,.22); border-radius: 3px;
                      cursor: default; background: rgba(255,255,255,.35); }
        .prod-stage--door { cursor: pointer; }
        .prod-stage--door:hover { border-color: #c62828;
                                  box-shadow: inset 0 0 0 1px rgba(198,40,40,.35); }
        .prod-stage--done { background: rgba(46,110,60,.12);
                            border-color: rgba(46,110,60,.42); }
        .prod-stage--empty { opacity: .5; }
        .prod-stage__lbl { font-size: .5rem; font-weight: 700; letter-spacing: .06em;
                           text-transform: uppercase; color: #4a453d; line-height: 1.25;
                           display: flex; align-items: center; gap: 3px; }
        .prod-stage__num { font-size: .62rem; font-variant-numeric: tabular-nums;
                           font-weight: 700; color: #2b2822; margin-top: 1px; }
        .prod-stage__num small { font-weight: 400; color: #8a8378; }
        .prod-bar { height: 3px; margin-top: 3px; border-radius: 2px;
                    background: rgba(28,26,23,.12); overflow: hidden; }
        .prod-bar__fill { height: 100%; background: #b98a2e; }
        .prod-bar__fill--done { background: #2e6e3c; }

        /* the story/scene breakdown */
        .prod-board { display: flex; flex-direction: column; gap: 1px;
                      margin-top: 4px; }
        .prod-story { display: flex; align-items: baseline; flex-wrap: wrap;
                      gap: 8px; margin-top: 9px; padding-bottom: 2px;
                      border-bottom: 1px solid rgba(28,26,23,.28); }
        .prod-story__ttl { font-size: .74rem; font-variant: small-caps;
                           font-weight: 700; letter-spacing: .02em; color: #201d19; }
        .prod-story__meta { font-size: .5rem; color: #8a8378; font-style: italic; }
        .prod-story__credits { margin-left: auto; font-size: .5rem; color: #6b6459;
                               font-variant: small-caps; letter-spacing: .03em;
                               cursor: pointer; }
        .prod-story__credits:hover { color: #c62828; }
        .prod-scene { display: grid; grid-template-columns: 1fr auto; gap: 6px;
                      align-items: center; padding: 2px 4px; border-radius: 2px;
                      cursor: pointer; }
        .prod-scene:hover { background: rgba(28,26,23,.06); }
        .prod-scene__name { display: flex; align-items: baseline; gap: 5px; min-width: 0; }
        .prod-scene__n { font-variant-numeric: tabular-nums; color: #8a8378;
                         font-size: .55rem; flex: none; }
        .prod-scene__t { font-size: .62rem; color: #3a362f; overflow: hidden;
                         text-overflow: ellipsis; white-space: nowrap; }
        /* the scene's production line, on its manuscript page */
        .scene-prod { border-top: 1px solid rgba(28,26,23,.14);
                      margin-top: 8px; padding-top: 6px; }
        /* a story's byline, set under its manuscript cap */
        .script-byline { font-size: .58rem; color: #6b6459; font-variant: small-caps;
                         letter-spacing: .04em; margin: 2px 0 6px 10px; cursor: pointer;
                         align-self: flex-start; }
        .script-byline:hover { color: #c62828; }
        .script-byline .unset { opacity: .45; font-style: italic; font-variant: normal; }
        .prod-gauges { display: flex; gap: 5px; flex: none; }
        .prod-g { font-size: .5rem; font-variant-numeric: tabular-nums;
                  letter-spacing: .03em; color: #8a8378; white-space: nowrap;
                  display: inline-flex; align-items: center; gap: 2px; }
        .prod-g__v { font-weight: 700; }
        .prod-g--done { color: #2e6e3c; }
        .prod-g--part { color: #b98a2e; }
        .prod-g--bare { color: #b4ada0; }
        .prod-g--empty { opacity: .4; }
        /* the coauthor must be readable in the dark room — Quasar pins
           message text to black unless told to inherit the theme's ink */
        .q-message-text-content { color: inherit !important; }

        /* tiles: the panels living on the page — art when inked, the beat's
           words on script paper until then */
        .tile { position: absolute; overflow: hidden; cursor: pointer;
                border: 1.5px solid #1c1a17; background: #fff;
                transition: box-shadow .12s; }
        .tile:hover { box-shadow: inset 0 0 0 2px #c62828; z-index: 5; }
        /* ---- the two answers a frame gives while something is carried --
           Over the BODY: the frame lights up — release and the two SWAP
           places in the book.  Over the GUTTER at an edge: a heavy bar
           stands in the seam — release and the carried thing is INSERTED
           there.  Over a frame that is a valid PARENT: the frame lights
           up in green — release and the thing moves into it. */
        [draggable='true'] { cursor: grab; }
        [draggable='true']:active { cursor: grabbing; }
        .carried { opacity: .3; }
        /* THE BAR IN THE GUTTER — drawn in the white channel between two
           frames, never on top of the art */
        .carry-before, .carry-after { position: relative; }
        .carry-before::after, .carry-after::after {
            content: ''; position: absolute; background: #2563eb;
            box-shadow: 0 0 0 1px rgba(255,255,255,.9); z-index: 40;
            pointer-events: none; border-radius: 2px; }
        .carry-before::after { inset: 2% auto 2% -7px; width: 5px; }
        .carry-after::after  { inset: 2% -7px 2% auto; width: 5px; }
        [data-carry-axis='y'].carry-before::after { inset: -7px 2% auto 2%; height: 5px; width: auto; }
        [data-carry-axis='y'].carry-after::after  { inset: auto 2% -7px 2%; height: 5px; width: auto; }
        /* THE HIGHLIGHT — this frame will trade places with the carried one */
        .carry-swap { outline: 3px solid #2563eb; outline-offset: -3px;
                      box-shadow: inset 0 0 0 100vmax rgba(37,99,235,.16); }
        /* THE PARENT — the carried thing will move INTO this frame */
        .carry-into { outline: 3px solid #2e7d32; outline-offset: -3px;
                      box-shadow: inset 0 0 0 100vmax rgba(46,125,50,.14); }
        /* ---- THE PLACEHOLDER, one look at every size --------------------
           An empty thing is a DOTTED FRAME that says how to fill it: the
           full page taught it, and a panel is simply the same frame,
           smaller.  A scene and a story wear it too. */
        .ghost-frame { border: 2px dashed var(--ink) !important;
                       background: transparent !important;
                       box-shadow: none !important; }
        .ghost-fill { position: absolute; inset: 0; display: flex;
                      flex-direction: column; align-items: center;
                      justify-content: center; gap: 4px; padding: 8px;
                      text-align: center; pointer-events: none; }
        .ghost-fill__icon { font-size: 2rem !important; opacity: .4; }
        .ghost-fill__what { font-size: .68rem; font-weight: 800;
                            letter-spacing: .06em; text-transform: uppercase;
                            opacity: .6; }
        .ghost-fill__how { font-size: .58rem; font-style: italic; opacity: .55;
                           line-height: 1.3; max-width: 90%; }
        /* a panel is the same frame at panel size — the type shrinks with it */
        .tile .ghost-fill { gap: 2px; padding: 3px; }
        .tile .ghost-fill__icon { font-size: 1.1rem !important; }
        .tile .ghost-fill__what { font-size: .46rem; letter-spacing: .04em; }
        .tile .ghost-fill__how { font-size: .42rem; line-height: 1.2; }
        /* the smallest tiles have room for the mark alone */
        .tile--tiny .ghost-fill__how { display: none; }
        .tile-beat { position: absolute; inset: 0; background: #f9f4e0;
                     padding: 4px 6px; overflow: hidden; }
        .tile-beat--capped { padding-top: 16px; }
        .tile-beat__text { font-size: .6rem; line-height: 1.25; color: #333;
                           display: -webkit-box; -webkit-line-clamp: 6;
                           -webkit-box-orient: vertical; overflow: hidden; }
        /* THE SWATCH BOOK: exact-fill page layouts as printer's swatches */
        .layout-swatch { position: relative; width: 84px; aspect-ratio: 6/10;
                         background: #fdfcf8; border: 1.5px solid var(--ink);
                         border-radius: 2px; cursor: pointer;
                         box-shadow: 2px 2px 0 rgba(0,0,0,.25);
                         transition: transform .1s; flex: 0 0 auto; }
        .layout-swatch:hover { transform: translate(-1px, -1px);
                               box-shadow: 3px 3px 0 rgba(0,0,0,.3); }
        .layout-swatch__piece { position: absolute; border: 1.2px solid #1c1a17;
                                background: #f9f4e0; }
        /* a rough face wears a pencil tag — clearly not ink yet */
        .tile-rough-tag { position: absolute; bottom: 2px; left: 2px; z-index: 6;
                          background: rgba(249,244,224,.9); color: #6b6455;
                          border: 1px solid #6b6455; border-radius: 2px;
                          font-size: .48rem; font-weight: 800; letter-spacing: .08em;
                          padding: 0 4px; }
        /* PROOFS placeholder: an un-inked panel with no proof yet — a plain
           hatched gap, clearly not art (and not a rough) */
        .tile-placeholder { position: absolute; inset: 0; display: flex;
                            flex-direction: column; align-items: center;
                            justify-content: center; gap: 4px; color: #b4ada0;
                            background: repeating-linear-gradient(45deg,
                              #efeade 0, #efeade 8px, #e7e1d2 8px, #e7e1d2 16px); }
        .tile-placeholder__icon { font-size: 1.4rem !important; opacity: .55; }
        .tile-placeholder__label { font-size: .5rem; letter-spacing: .08em;
                                   text-transform: uppercase; }
        .tile-cap { position: absolute; top: 0; left: 0; z-index: 6; cursor: pointer;
                    background: var(--caption, #f3e5ab); border: 1px solid var(--ink);
                    border-top: none; border-left: none; color: var(--caption-ink, #1c1a17);
                    font-size: .5rem; font-weight: 800; letter-spacing: .05em;
                    padding: 0 5px; max-width: 85%; overflow: hidden;
                    text-overflow: ellipsis; white-space: nowrap;
                    display: flex; align-items: stretch; }
        .tile-cap > :first-child { overflow: hidden; text-overflow: ellipsis;
                                   white-space: nowrap; align-self: center; }
        /* the tools clear the tile's + bar at the right edge — a control
           must never sit under another control */
        .tile-tools { position: absolute; bottom: 2px; right: 13px; z-index: 6;
                      background: rgba(255,255,255,.85); border-radius: 10px;
                      opacity: .45; transition: opacity .15s; }
        .tile:hover .tile-tools { opacity: 1; }
        .size-chip { cursor: pointer; border: 1.5px solid #1c1a17; border-radius: 9px;
                     padding: 0 6px; font-size: .6rem; font-weight: 800; line-height: 1.4;
                     background: #fff; color: #1c1a17; }
        .size-chip:hover { background: #f3e5ab; }

        /* the masthead stays put over the table */
        .book-masthead { position: sticky; top: 0; z-index: 40;
                         background: var(--paper); padding: 6px 0 4px;
                         border-bottom: 2px solid var(--ink); }
        /* THE DETAIL DIAL: stories · scenes · beats */
        .dial-chip { cursor: pointer; border: 2px solid var(--ink); border-radius: 3px;
                     padding: 1px 10px; font-size: .64rem; font-weight: 800;
                     letter-spacing: .06em; opacity: .55; transition: all .12s; }
        .dial-chip:hover { opacity: .85; }
        .dial-chip--on { opacity: 1; background: var(--caption, #f3e5ab);
                         color: var(--caption-ink, #1c1a17);
                         box-shadow: 2px 2px 0 rgba(0,0,0,.35); }

        .book-page--insert { gap: 8px; }
        .insert-foot { position: absolute; bottom: 0; left: 0; right: 16px;
                       background: rgba(255,255,255,.85); z-index: 6;
                       opacity: 0; transition: opacity .15s; }
        .book-page:hover .insert-foot { opacity: 1; }

        /* the script & colophon pages read like manuscript */
        .book-page--script { display: flex; flex-direction: column; }
        .script-body { flex: 1; overflow-y: auto; padding: 30px 16px 4px; min-height: 0; }
        .script-text { font-size: .72rem; line-height: 1.45; }
        .script-text p { margin-bottom: .5em; }
        .script-foot { padding: 2px 18px 2px 10px; }
        .script-bare { padding: 0 10px 10px; }
        /* THE PAGE NEVER SCROLLS: a long manuscript fades out like a real
           proof; the "continues" slip opens the whole text */
        .script-clamp { overflow: hidden !important;
                        -webkit-mask-image: linear-gradient(#000 72%, transparent 96%);
                        mask-image: linear-gradient(#000 72%, transparent 96%); }
        .script-continues { align-self: center; margin: -4px 0 2px; z-index: 6; }

        /* MANUSCRIPT SLIPS: 2-3 bare scenes clipped to one working sheet */
        .book-page--slips { padding-top: 4px; }
        .page-slip { flex: 1 1 0; min-height: 0; display: flex; flex-direction: column;
                     overflow: hidden; position: relative; padding-top: 2px; }
        .page-slip + .page-slip { border-top: 1.5px dashed rgba(28,26,23,.4); }
        .page-slip .slip-body { flex: 1; min-height: 0; overflow: hidden; padding: 0 14px;
                                -webkit-mask-image: linear-gradient(#000 70%, transparent 98%);
                                mask-image: linear-gradient(#000 70%, transparent 98%); }
        .page-slip .page-cap { position: relative; top: auto; left: auto;
                               margin: 4px 0 3px 10px; cursor: pointer; }
        /* hidden tools must not catch stray clicks — a ghost "tear this
           scene out" button is a trap, not a tool */
        .page-slip .script-foot { opacity: 0; pointer-events: none; transition: opacity .15s; }
        .page-slip:hover .script-foot { opacity: 1; pointer-events: auto; }

        /* THE CREDITS SET IN TYPE: the colophon prints like an indicia */
        .colophon-credits { display: flex; flex-direction: column; gap: 2px;
                            align-items: center; text-align: center; }
        .credit-line { gap: 8px; cursor: pointer; padding: 1px 8px; border-radius: 2px; }
        .credit-line:hover { background: rgba(28,26,23,.06); }
        .credit-role { font-size: .52rem; font-weight: 800; letter-spacing: .14em;
                       opacity: .6; }
        .credit-name { font-size: .7rem; font-variant: small-caps; }
        .credit-name--unset { opacity: .45; font-style: italic; font-variant: normal; }

        /* THE TRAY: loose panels waiting for a page */
        .tray-tiles { padding: 26px 10px 6px; overflow-y: auto; }
        .tray-tile { width: 30%; aspect-ratio: 3/2; position: relative; cursor: pointer;
                     border: 1.5px solid #1c1a17; background: #f9f4e0; overflow: hidden; }
        .tray-tile:hover { box-shadow: inset 0 0 0 2px #c62828; }
        .tray-tile__place { position: absolute; bottom: 1px; right: 1px; z-index: 6;
                            background: rgba(255,255,255,.85); }
        .comic-page > * { min-width: 0; }
        .cpanel { position: relative; background: var(--panel);
                  border: 2.5px solid var(--ink); border-radius: 2px;
                  box-shadow: 3px 3px 0 rgba(0,0,0,.4); padding: 10px; }
        .cspan-3 { grid-column: span 3; } .cspan-4 { grid-column: span 4; }
        .cspan-6 { grid-column: span 6; } .cspan-8 { grid-column: span 8; }
        .cspan-9 { grid-column: span 9; } .cspan-12 { grid-column: span 12; }
        @media (max-width: 900px) {
          .cspan-3, .cspan-4, .cspan-6, .cspan-8, .cspan-9 { grid-column: span 12; }
        }
        /* NARROW PAPER: below 800px the book and the conversation STACK —
           a sliver of chat beside a sliver of book serves neither */
        @media (max-width: 800px) {
          .q-splitter--vertical { flex-direction: column !important; }
          .q-splitter--vertical > .q-splitter__panel { width: 100% !important; }
          .q-splitter--vertical > .q-splitter__before { height: 58% !important; }
          .q-splitter--vertical > .q-splitter__after { height: 42% !important; }
          .q-splitter--vertical > .q-splitter__separator { display: none; }
        }
        /* markdown inside panels: no extra air */
        .cpanel .q-pa-md { padding: 4px 2px !important; }

        /* the conversation is comic PANELS: each message a square-cornered
           inked frame, its speaker's name a caption box riding the top
           rule, the speaker a drawn CHARACTER in the margin */
        .q-message-text { border: 2.5px solid var(--ink); border-radius: 4px;
                          box-shadow: 4px 4px 0 rgba(0,0,0,.45);
                          background: var(--panel) !important; color: var(--ink) !important;
                          padding: 14px 16px 12px; margin-top: 0;
                          position: relative; overflow: visible; }
        .q-message-sent .q-message-text { background: var(--caption) !important;
                                          color: var(--caption-ink) !important; }
        /* the balloon tail: an inked wedge pointing at the speaker's
           portrait — outline triangle underneath, fill triangle on top */
        .q-message-text::before { content: ''; position: absolute; top: 12px;
                                  border: 9px solid transparent; }
        .q-message-text::after  { content: ''; position: absolute; top: 16px;
                                  border: 5.5px solid transparent; }
        .q-message-received .q-message-text::before {
            left: -16px; border-right: 16px solid var(--ink); border-left: 0; }
        .q-message-received .q-message-text::after {
            left: -9px; border-right: 10px solid var(--panel); border-left: 0; }
        .q-message-sent .q-message-text::before {
            right: -16px; left: auto; border-left: 16px solid var(--ink); border-right: 0; }
        .q-message-sent .q-message-text::after {
            right: -9px; left: auto; border-left: 10px solid var(--caption); border-right: 0; }
        .q-message-name { font-weight: 800; text-transform: uppercase;
                          font-size: .7rem; letter-spacing: .5px;
                          background: var(--caption); color: var(--caption-ink);
                          border: 2px solid var(--ink); border-radius: 2px;
                          box-shadow: 2px 2px 0 rgba(0,0,0,.4);
                          display: inline-block; padding: 1px 10px;
                          position: relative; z-index: 2;
                          margin: 0 0 -7px 10px; }
        .q-message-sent .q-message-name { margin: 0 10px -7px 0; }
        .q-message-avatar { width: 46px; height: 46px; min-width: 46px;
                            border: 2.5px solid var(--ink); background: #faf6ec;
                            box-shadow: 2px 2px 0 rgba(0,0,0,.35); }
    """)

    # SET THE DARK MODE BASED ON THE ENVIRONMENT VARIABLE
    dark_mode = os.getenv('DARK_MODE', 'False').lower() in ['true', '1', 'yes']
    # INITIALIZE THE WINDOW LAYOUT
    ui.query('.nicegui-content').classes('w-full')
    ui.query('.q-page').classes('flex')   
    header = ui.header().classes().classes(HEADFOOT_STYLING_CLASSES)
    # w-full, never w-screen: w-screen ignores the vertical scrollbar's
    # 16px and pushes a phantom horizontal scroll onto every page
    middle = ui.row().classes('w-full flex-1 overflow-hidden ' + MIDDLE_STYLING_CLASSES).style('padding-left:12px; padding-right:12px;')
    footer = ui.footer().classes(HEADFOOT_STYLING_CLASSES)

    # INITIALIZE EACH OF THE REGIONS
    # Header region has breadcrums for navigation and the dark mode switch
    with header:
        breadcrumbs = ui.button_group()
        ui.space()
        # THE BUILD STAMP: which code is actually running — 'restart to get
        # the fix' is checkable at a glance (stamp changes = new build)
        ui.label(BUILD_STAMP).classes('text-xs opacity-50 self-center') \
            .style('font-family: ui-monospace, monospace;') \
            .tooltip('The running build — if a fix was committed after this '
                     'stamp, restart the studio to get it')
        darkswitch = ui.switch('Dark mode')


    # Middle region has the details and history sections, side by side with a movable splitter
    # The details shows the current selection while the history shows the conversation history
    with middle:
        with ui.splitter(limits=(20,80), value=70).classes('h-full w-full') as splitter:
            with splitter.before:
                # the details pane is THE BOOKROOM: a CSS container, so the
                # open book sizes its pages to this pane, not the window
                details = ui.scroll_area().classes("h-full w-full bookroom "+MIDDLE_STYLING_CLASSES).style('padding-left:12px; padding-right:12px;')
            with splitter.after:
                with ui.column().classes('h-full w-full').style('gap: 0;'):
                    history = ui.scroll_area().classes("w-full "+MIDDLE_STYLING_CLASSES+" border") \
                        .style('padding-left:12px; padding-right:12px; flex: 1; min-height: 0;')
                    # THE YOUR-TURN STRIP: the thread's standing last line —
                    # the room's opener and the NEXT: chips, pinned under
                    # the conversation, never scrolled away
                    suggestions_row = ui.row().classes('w-full') \
                        .style('gap: 6px; min-height: 0; padding: 4px 12px;')

    # Footer region holds the user input field
    with footer:
        with ui.column().classes('w-full').style('gap: 2px;'):
            input_row = ui.row().classes('w-full flex-nowrap items-center')
    if not os.getenv('OPENAI_API_KEY'):
        # VOLUNTEER THE TRUTH before the first message can fail in jargon
        with ui.row().classes('w-full items-center q-px-md q-py-xs').style(
                'background: rgba(243, 193, 75, .15); border-top: 1px solid rgba(243, 193, 75, .5); gap: 8px;'):
            ui.icon('key').classes('text-amber-8')
            ui.label("The studio needs its OpenAI key before the coauthors can speak or draw — "
                     "put OPENAI_API_KEY=sk-… in a .env file beside the app and restart.") \
                .classes('text-sm')
    with input_row:
        placeholder = "message"
        # A MANUSCRIPT-SIZED MOUTH: the Editor invites pasting a whole
        # story, so the box grows with it — Enter sends, Shift+Enter breaks
        # a line, and a pasted script keeps its paragraphs
        user_input = ui.textarea(placeholder=placeholder) \
            .props('rounded outlined autogrow input-class=mx-3 '
                   'input-style="max-height: 160px; overflow-y: auto"') \
            .classes('w-full self-center').style('flex-grow: 1; width: 100vh;') \
            .mark('conversation')

        send_button = ui.button('Send', icon='send').props('rounded unelevated').classes('q-ml-sm')

        # THE STOP DOOR: visible only while a turn runs — one click ends it
        stop_button = ui.button(icon='stop_circle', color='negative') \
            .props('flat round').tooltip('Stop this turn — receipts stay; a render already on the wire may still land')
        stop_button.set_visibility(False)

    return (
        breadcrumbs,
        details,
        history,
        user_input,
        send_button,
        stop_button,
        suggestions_row,
        darkswitch,
    )


def build_page(selection_override: list[SelectionItem] | None = None):
    """
    Build the studio page.   With no override, the page restores the last
    selection and chat history from the state file (the classic root behavior).
    With an override (a deep-linked URL), the page opens on that selection
    with the OBJECT'S OWN conversation from the shared store; every window
    persists (conversation writes merge by object key, never clobbering
    another window's chats).
    """
    # INITIALIZE THE LOGGER
    init_logger()

    # INITIALIZE THE UI LAYOUT WITH BASIC ELEMENTS
    (
        breadcrumbs,
        details,
        history,
        user_input,
        send_button,
        stop_button,
        suggestions_row,
        darkswitch,
    ) = init_layout(logger)

    # READ THE STATE DATA FROM FILE
    state_data = json.load(open(STATE_FILEPATH, 'r')) if os.path.exists(STATE_FILEPATH) else {}

    # SYNC THE APPLICATION STATE WITH THE STORED VALUES.  Every window
    # reads the shared conversation store — a deep link opens the OBJECT'S
    # existing conversation, not a blank one; only the restored selection
    # is root-window behavior
    conversations = state_data.get('conversations', {})
    if selection_override is None:
        # THE FRONT DOOR: / always lands in the lobby; the bench the author
        # left becomes the resume card's target, never a teleport
        stashed = [SelectionItem(**item) for item in state_data.get('selection', DEFAULT_SELECTION)]
        resume_selection = stashed if (stashed and stashed[0].kind.value not in
                                       ('lobby', 'all-series', 'all-publishers', 'all-styles', 'library')
                                       or len(stashed) > 1) else None
        selection = [SelectionItem(name="Studio", id=None, kind=SelectedKind.LOBBY)]
    else:
        selection = selection_override
        resume_selection = None
        # RELOAD KEEPS THE BENCH: when the persisted selection sits ON this
        # address and extends it only with address-less rooms (the healing
        # bench, a choices sheet, a picker), restore it — F5 on a bench
        # lands back on the bench, never ejects to the parent
        stashed = [SelectionItem(**item) for item in state_data.get('selection', [])]
        _unaddressed = {'image-editor', 'image-editor-choices',
                        'pick-publisher', 'reference-image', 'character-reference',
                        'style-example'}
        tail = selection[-1] if selection else None
        idx = next((i for i, it in enumerate(stashed)
                    if tail is not None and it.kind == tail.kind and it.id == tail.id), None)
        if idx is not None and len(stashed) > idx + 1 and all(
                it.kind.value in _unaddressed for it in stashed[idx + 1:]):
            selection = stashed
    dark_value = state_data.get('dark_mode', False)
    darkswitch.value = dark_value

    state: APPState = APPState(
        breadcrumbs = breadcrumbs,
        details = details,
        history = history,
        user_input = user_input,
        send_button = send_button,
        selection = [] ,  # Initially set selection to empty
        storage = LocalStorage(base_path="data"),
        persist = True,   # THE STUDIO REMEMBERS from every window —
                           # writes merge by object, never clobber
        suggestions_row = suggestions_row,
     )

    state.resume_selection = resume_selection
    # the newest page's state, reachable for tests and diagnosis
    global last_state
    last_state = state

    # STYLES MOVED INTO THE HOUSE: legacy '/styles…' threads re-key to the
    # canonical trail (bare style ids are ambiguous across houses by design —
    # first mounted hit wins, same as every legacy-link fallback)
    try:
        if any(k == "/styles" or k.startswith("/styles/") for k in conversations):
            from storage import registry as _reg
            from schema import Publisher as _Pub
            _pid = None
            for _h in _reg.registered():
                _pubs = _reg.storage_for(_h["slug"]).read_all_objects(_Pub)
                if _pubs:
                    _pid = _pubs[0].publisher_id
                    break
            conversations = APPState.migrate_style_threads(conversations, _pid)
    except Exception as _ex:
        logger.debug(f"legacy styles-thread migration skipped: {_ex}")

    # THE ONE THREAD: restore it; on first meeting an old per-room state
    # file, flatten every conversation into the single thread (the room the
    # author was in comes last) — after backing the old file up once.
    from gui.thread import flatten_conversations, render_thread
    if state_data.get('thread') is not None:
        state.thread = list(state_data.get('thread') or [])
    elif conversations or state_data.get('messages'):
        bak = STATE_FILEPATH + '.pre-thread.bak'
        try:
            if os.path.exists(STATE_FILEPATH) and not os.path.exists(bak):
                import shutil as _sh
                _sh.copyfile(STATE_FILEPATH, bak)
        except OSError as _ex:
            logger.warning(f"pre-thread backup skipped: {_ex}")
        convs = dict(conversations)
        if not convs and state_data.get('messages'):
            convs = {"/": state_data.get('messages')}
        state.thread = flatten_conversations(
            convs, state.conversation_key(selection), storage=state.storage)
    else:
        state.thread = []
    # heal on the way in: an older build's blind cap could save a thread
    # whose head was half a tool call — sent as-is, the API refuses EVERY
    # turn with 'No tool call found for function call output…'
    from helpers.agent_thread import sane_tail
    state.agent_thread = sane_tail(state_data.get('agent_thread') or [])

    state.dark_mode = dark_value
    render_thread(state, state.thread)
    state.change_selection(selection)   # update the selection to force the redraw of the breadcrumbs
    state.refresh_details()             # Redraw the details based on the current selection

    # The command palette: Cmd/Ctrl-K jumps to any object by name.
    # (no header button — the author's call; the shortcut is the door)
    from gui.palette import build_palette
    open_palette = build_palette(state)
    ui.keyboard(on_key=lambda e: open_palette()
                if e.key.name in ('k', 'K') and (e.modifiers.ctrl or e.modifiers.meta) and e.action.keydown and not e.action.repeat
                else None, ignore=[])

    # THE DRAWING BOARD: a quiet header chip while the studio renders —
    # you always know work is underway without watching the chat.
    with breadcrumbs.parent_slot.parent:
        with ui.row().classes('items-center no-wrap').style('gap: 6px; display: none;') as board_chip:
            ui.spinner('dots', size='1.4em', color='primary')
            board_label = ui.label('').classes('text-xs')
        board_chip.tooltip('The studio is at work — click for the docket')
        board_chip.classes('cursor-pointer')

        def open_docket():
            # THE DOCKET: what's on the drawing board right now, oldest first
            import json as _json
            import time as _time
            from helpers.render_queue import QUEUE_DIR
            slips = []
            if os.path.isdir(QUEUE_DIR):
                for f in os.listdir(QUEUE_DIR):
                    if not f.endswith('.json'):
                        continue
                    try:
                        slip = _json.load(open(os.path.join(QUEUE_DIR, f)))
                        age = _time.time() - slip.get('queued_at', 0)
                        if age < 900:
                            slips.append((age, slip.get('label', f)))
                    except (OSError, ValueError):
                        pass
            slips.sort(reverse=True)
            from gui.elements import studio_dialog
            with studio_dialog('On the drawing board', min_w=460, max_w=640) as dlg:
                if not slips:
                    ui.label('Nothing on the board — the last piece just came off.') \
                        .classes('text-sm q-mt-sm')
                for age, label in slips:
                    with ui.row().classes('w-full items-center q-mt-sm') \
                            .style('gap: 8px; flex-wrap: nowrap;'):
                        ui.spinner('dots', size='1.2em', color='primary')
                        ui.label(label).classes('text-sm').style(
                            'overflow: hidden; text-overflow: ellipsis; white-space: nowrap;')
                        ui.space()
                        m, sec = int(age // 60), int(age % 60)
                        ui.label(f"{m}m {sec}s" if m else f"{sec}s").classes(
                            'text-xs text-gray-500').style('flex-shrink: 0;')
                ui.label('Receipts land in the chat as each piece finishes.') \
                    .classes('text-xs text-gray-500 q-mt-md')
            dlg.open()
        board_chip.on('click', lambda _: open_docket())

        # THE WASTEBASKET: deletes are moves, and here's where they went —
        # open it, see what was struck and when, bring anything back
        def open_wastebasket():
            import time as _time
            from storage.trash import list_entries, restore_entry, purge
            from storage import registry as _reg
            # ONE WASTEBASKET across every mounted house — each entry
            # remembers which house's basket it sits in (a handed non-root
            # storage, e.g. a test fixture, stays authoritative)
            _handed = getattr(state, '_storage', None)
            mounts = (_reg.mounted_storages()
                      if _handed is not None and str(getattr(_handed, 'base_path', '')) == _reg.DATA_DIR
                      and _reg.registered()
                      else [(None, _handed or state.storage)])
            entries = []
            for _slug, _st in mounts:
                for en in list_entries(str(_st.base_path)):
                    en['house'], en['base'] = _slug, str(_st.base_path)
                    entries.append(en)
            entries.sort(key=lambda e: e.get('deleted_at', 0), reverse=True)
            with ui.dialog() as dlg, ui.card().classes('soft-card') \
                    .style('min-width: 560px; max-width: 760px; max-height: 70vh;'):
                with ui.row().classes('w-full items-center'):
                    ui.label('The wastebasket').classes('caption-box caption-box-sm')
                    ui.space()
                    if entries:
                        old_n = len([e for e in entries
                                     if (_time.time() - e['deleted_at']) > 30 * 86400])

                        def do_purge():
                            # THE ONLY TRUE DELETE ASKS FIRST, naming what goes
                            with ui.dialog() as confirm, ui.card().classes('soft-card') \
                                    .style('min-width: 420px;'):
                                ui.label('GONE FOR GOOD?').classes('caption-box caption-box-sm')
                                ui.label(f"{old_n} entr{'y' if old_n == 1 else 'ies'} older than "
                                         f"30 days will be deleted permanently — this is the "
                                         f"studio's only true delete.  Everything younger stays.") \
                                    .classes('text-sm q-mt-sm')
                                with ui.row().classes('w-full justify-end q-mt-sm').style('gap: 8px;'):
                                    ui.button('Keep everything').props('flat dense no-caps') \
                                        .on('click', lambda _: confirm.close())

                                    def go():
                                        n = sum(purge(str(_st.base_path), older_than_days=30)
                                                for _slug, _st in mounts)
                                        confirm.close()
                                        ui.notify(f"Emptied {n} entr{'y' if n == 1 else 'ies'} "
                                                  f"older than 30 days.", type='info')
                                        dlg.close()
                                    ui.button('Empty them', icon='delete_forever') \
                                        .props('unelevated dense no-caps color=negative') \
                                        .on('click', lambda _: go())
                            confirm.open()
                        if old_n:
                            ui.button(f'Empty {old_n} 30-day-old entr{"y" if old_n == 1 else "ies"}',
                                      icon='delete_forever') \
                                .props('outline dense size=sm no-caps color=negative') \
                                .tooltip('The only true delete in the studio — everything younger stays; it asks first') \
                                .on('click', lambda _: do_purge())
                if not entries:
                    ui.label('Empty — nothing has been struck.').classes('text-sm text-gray-500 q-mt-sm')
                # FINDING THE THING YOU LOST: type a few letters and the
                # pile narrows; day captions keep the timeline readable
                if len(entries) > 8:
                    _filter = ui.input(placeholder='Find it by name…') \
                        .props('dense outlined clearable').classes('w-full q-mt-xs')
                else:
                    _filter = None
                _rows_box = ui.column().classes('w-full q-mt-sm').style('gap: 4px; overflow-y: auto;')

                def _day_of(en):
                    return _time.strftime('%A, %b %-d', _time.localtime(en.get('deleted_at', 0)))

                def _paint(term: str = ''):
                    term = (term or '').strip().lower()
                    _rows_box.clear()
                    shown = [e for e in entries
                             if not term or term in (e.get('note') or '').lower()
                             or term in (e.get('original_path') or '').lower()]
                    with _rows_box:
                        if term and not shown:
                            ui.label('Nothing in the pile matches.').classes('text-xs text-gray-500')
                        _last_day = None
                        for en in shown:
                            _day = _day_of(en)
                            if _day != _last_day:
                                ui.label(_day.upper()).classes('comic-label-sm') \
                                    .style('opacity: .6; padding-top: 6px;')
                                _last_day = _day
                            _entry_row(en)

                if _filter is not None:
                    _filter.on_value_change(lambda e: _paint(e.value))

                def _entry_row(en):
                    for _ in [0]:
                        rel = os.path.relpath(en['original_path'], en['base']) if en['original_path'] else '?'
                        age_h = (_time.time() - en['deleted_at']) / 3600
                        age = (f"{age_h * 60:.0f}m ago" if age_h < 1
                               else f"{age_h:.0f}h ago" if age_h < 48 else f"{age_h / 24:.0f}d ago")
                        with ui.row().classes('w-full items-center flex-nowrap light-layer') \
                                .style('gap: 8px; padding: 2px 8px;'):
                            # the row speaks the studio's language: the note
                            # names what this WAS; art shows its face
                            payload = os.path.join(en['base'], '.trash', en['entry'], 'payload')
                            if os.path.isfile(payload) and payload.lower().endswith(
                                    ('.png', '.jpg', '.jpeg', '.webp')):
                                ui.image(source=payload).classes('light-thumb').props('fit=cover')
                            else:
                                ui.icon('folder' if not en['occupied'] else 'block') \
                                    .classes('text-sm text-gray-500')
                            _house_tag = f" · {en['house']}" if en.get('house') and len(mounts) > 1 else ''
                            ui.label((en['note'] or rel) + _house_tag).classes('text-xs') \
                                .style('overflow: hidden; text-overflow: ellipsis; white-space: nowrap; flex: 1;') \
                                .tooltip(rel)
                            ui.label(age).classes('text-xs text-gray-500').style('flex-shrink: 0;')
                            if en['occupied']:
                                def swap_back(entry=en['entry'], rel=rel, base=en['base']):
                                    from storage.trash import swap_entry
                                    restored = swap_entry(base, entry)
                                    if restored:
                                        ui.notify(f"Swapped {rel} back — the newer version "
                                                  f"waits in the wastebasket now.", type='positive')
                                        dlg.close()
                                        state.refresh_details()
                                    else:
                                        ui.notify('Could not swap it back.', type='warning')
                                ui.button(icon='swap_horiz').props('flat round dense size=sm') \
                                    .tooltip('Swap it back — the current version goes to the '
                                             'wastebasket in its place') \
                                    .on('click', lambda _, f=swap_back: f())
                            else:
                                def bring_back(entry=en['entry'], rel=rel, base=en['base']):
                                    restored = restore_entry(base, entry)
                                    if restored:
                                        ui.notify(f"Brought back {rel}.", type='positive')
                                        dlg.close()
                                        state.refresh_details()
                                    else:
                                        ui.notify("Couldn't restore — its place is occupied.",
                                                  type='warning')
                                ui.button(icon='restore_from_trash').props('flat round dense size=xs') \
                                    .tooltip('Bring it back exactly where it was') \
                                    .on('click', lambda _, e2=en['entry'], r2=rel, b2=en['base']: bring_back(e2, r2, b2))
                _paint()
            dlg.open()

        ui.button(icon='delete_outline').props('flat round dense') \
            .tooltip('The wastebasket — everything struck, ready to bring back') \
            .on('click', lambda _: open_wastebasket())

        # (the daybook door is gone — the author's call; receipts persist
        # in the thread and surface as quiet toasts)

        # THE SPEND METER: renders cost real money — the header tells the
        # truth quietly (today's count and a rough dollar estimate)
        spend_label = ui.label('').classes('text-xs text-gray-500 cursor-pointer') \
            .tooltip("Today's renders and a rough cost estimate — click for "
                     "the day's receipts")

        def open_receipts():
            # THE RECEIPTS: the meter's small print — what the studio inked,
            # at what quality, day by day.  Estimates, and it says so.
            import json as _json
            import time as _time
            from helpers.generator import SPEND_LEDGER, EST_COST
            ledger = {}
            try:
                if os.path.exists(SPEND_LEDGER):
                    ledger = _json.load(open(SPEND_LEDGER))
            except (ValueError, OSError):
                ledger = {}
            from gui.elements import studio_dialog
            with studio_dialog("The day's receipts", min_w=420, max_w=560) as dlg:
                days = sorted(ledger, reverse=True)[:7]
                today = _time.strftime("%Y-%m-%d")
                if not days:
                    ui.label('Nothing inked yet — the first render starts the bill.') \
                        .classes('text-sm q-mt-sm')
                for d in days:
                    counts = ledger.get(d, {})
                    n = sum(counts.values())
                    cost = sum(EST_COST.get(q, 0.1) * c for q, c in counts.items())
                    with ui.row().classes('w-full items-center q-mt-sm').style('gap: 8px;'):
                        ui.label('Today' if d == today else d).classes('text-sm text-bold')
                        ui.space()
                        ui.label(f"{n} piece{'s' if n != 1 else ''} · ~${cost:.2f}") \
                            .classes('text-sm')
                    for q in ('high', 'medium', 'low'):
                        if counts.get(q):
                            with ui.row().classes('w-full items-center').style(
                                    'gap: 8px; padding-left: 12px;'):
                                ui.label(f"{counts[q]} at {q} quality").classes(
                                    'text-xs text-gray-500')
                                ui.space()
                                ui.label(f"~${EST_COST.get(q, 0.1) * counts[q]:.2f}") \
                                    .classes('text-xs text-gray-500')
                ui.label('Estimates at published image rates — the invoice is the truth.') \
                    .classes('text-xs text-gray-500 q-mt-md')
            dlg.open()
        spend_label.on('click', lambda _: open_receipts())

        def _spend_tick():
            from helpers.generator import spend_today
            n, cost = spend_today()
            spend_label.set_text(f"🎨 {n} · ~${cost:.2f}" if n else '')
        _spend_tick()
        ui.timer(15.0, _spend_tick)

    # WORK THAT DIED WITH THE LAST SHUTDOWN: the docket's leftover slips —
    # report them once, in the chat, with the labels ready to re-run
    def _report_orphans():
        global _ORPHAN_SLIPS
        labels, _ORPHAN_SLIPS = _ORPHAN_SLIPS, []
        if not labels:
            return
        try:
            from gui.thread import thread_reply
            thread_reply(state, "⚠️ The studio went down with work still on the drawing board:\n"
                         + "\n".join(f"* {l}" for l in labels)
                         + "\n\nSay the word and I'll run them again.")
        except Exception as e:
            logger.debug(f"orphan-slip report skipped: {e}")
        else:
            # the report landed — now the dead slips can burn
            _orphaned_slips(burn=True)
    ui.timer(2.5, _report_orphans, once=True)

    # PASTE AN IMAGE anywhere: boards offer take/plate/reference; other
    # views file it as a reference on what you're working on
    from gui.light_table import handle_clipboard_image
    ui.on('clipboard_image', lambda e: handle_clipboard_image(state, e.args))

    def _drop_refused(e):
        # A REFUSED DROP SPEAKS: the JS caught something a drop zone can't
        # use — say what was needed instead of doing nothing
        why = (e.args or {}).get('why')
        logger.info(f"drop refused: {e.args}")
        if why == 'link':
            msg = ("That was a LINK, not a file — an image dragged straight off "
                   "a web page doesn't carry the picture.  Save it first and "
                   "drop the file, or copy the image and paste it here.")
        elif why == 'not-image':
            msg = "That file isn't an image — drop a PNG or JPG."
        elif why == 'missed':
            msg = ("That drop landed OUTSIDE every drop card — release the "
                   "file over the dashed card itself (it lights up green "
                   "when you're on target).")
        else:
            msg = "Nothing usable rode that drop — drag an image file in."
        ui.notify(msg, type='warning', timeout=6000)
    ui.on('drop_refused', _drop_refused)

    def _board_tick():
        # the chip reads the ON-DISK docket, so every window sees the work
        # in flight — not just the one that started it
        try:
            import time as _time
            from helpers.render_queue import QUEUE_DIR
            # count only living slips (younger than the orphan guard) so a
            # dead run's leftovers never make the chip lie forever
            n = 0
            if os.path.isdir(QUEUE_DIR):
                import json as _json
                for f in os.listdir(QUEUE_DIR):
                    if not f.endswith('.json'):
                        continue
                    try:
                        slip = _json.load(open(os.path.join(QUEUE_DIR, f)))
                        if _time.time() - slip.get('queued_at', 0) < 900:
                            n += 1
                    except (OSError, ValueError):
                        pass
        except OSError:
            n = len(getattr(state, '_render_pending', None) or [])
        if n:
            board_label.set_text(f"{n} on the drawing board")
        board_chip.style(f"display: {'flex' if n else 'none'}; gap: 6px;")
    ui.timer(1.0, _board_tick)

    # Browser back/forward re-resolves the selection from the URL.
    ui.add_body_html("<script>window.addEventListener('popstate', () => location.reload());</script>")

    # ENABLE THE EVENT HANDLERS
    darkswitch.bind_value_to(state, "dark_mode")
    # Enter sends only when it stands ALONE — Shift+Enter writes a newline
    # (client-side filter: NiceGUI's modifier list has no 'exact')
    user_input.on('keydown.enter',
                  js_handler='(e) => { if (!e.shiftKey) { e.preventDefault(); emit(); } }',
                  handler=lambda _: send(state=state))
    send_button.on('click', lambda _:send(state=state))
    state.stop_button = stop_button
    from messaging import stop_turn
    stop_button.on('click', lambda _: (stop_turn(state)
                                       and ui.notify('Stopping — receipts stay, nothing more happens.',
                                                     type='warning')))

    # (the paperclip, mic and read-aloud controls are gone — the author's
    # call; images land by drag/drop or paste, words by typing)


# ---------------------------------------------------------
# ROUTES (hierarchical resource routes, UX_ideas.md Alt 1)
# Every window/tab deep-links to its selection; reloads are safe.
# ---------------------------------------------------------
def _page_from_path(path: str):
    from gui.routes import selection_from_path
    parts = [p for p in path.split('/') if p]
    selection = selection_from_path(LocalStorage(base_path="data"), parts)
    lost = selection is None
    if lost:
        selection = [SelectionItem(**item) for item in DEFAULT_SELECTION]
    build_page(selection_override=selection)
    if lost:
        # NEVER a lobby that pretends nothing happened
        ui.timer(0.6, lambda p=path: ui.notify(
            f"'/{p}' didn't match anything — this is the front door.",
            type='info'), once=True)


# Serve the data directory (images) from app start, not first page build.
app.add_static_files('/data', './data', follow_symlink=True)


@ui.page('/')
def main_page(client):
    build_page()

@ui.page('/publishers')
def publishers_page():
    _page_from_path('publishers')

@ui.page('/publishers/{tail:path}')
def publisher_page(tail: str):
    _page_from_path('publishers/' + tail)

@ui.page('/library')
def library_page():
    _page_from_path('library')

@ui.page('/styles')
def styles_page():
    _page_from_path('styles')

@ui.page('/styles/{tail:path}')
def style_page(tail: str):
    _page_from_path('styles/' + tail)

@ui.page('/read')
def reading_room_wall():
    """THE SPINNER RACK: every readable issue in the studio as a tile —
    lights down, pick a book.  This is the Reading Room with no book in
    hand; each tile opens its spread."""
    from storage import registry as _rr
    from schema import Series as _Ser, Publisher as _Pub, Issue as _Iss
    ui.add_css(".spinner-rack-page { background: #211d1a !important; }")
    ui.query('body').classes('spinner-rack-page')
    ui.label('THE READING ROOM').classes('comic-title') \
        .style('color: #e8e2d8; display: block; text-align: center; margin: 26px 0 4px;')
    ui.label('pick a book').style('color: #8a8378; display: block; text-align: center; '
                                  'font-size: 13px; margin-bottom: 18px;')
    houses = (_rr.mounted_storages() if _rr.registered()
              else [(None, LocalStorage(base_path="data"))])
    any_book = False
    with ui.row().classes('w-full justify-center').style('gap: 18px; padding: 0 6vw;'):
        for _slug, _st in houses:
            for _sr in sorted(_st.read_all_objects(_Ser), key=lambda x: x.name):
                for _is in sorted(_st.read_all_objects(_Iss, {"series_id": _sr.series_id}),
                                  key=lambda i: i.issue_number or 0):
                    any_book = True
                    face = _st.find_issue_image(series_id=_sr.series_id, issue_id=_is.issue_id)
                    with ui.card().classes('cursor-pointer').style(
                            'width: 168px; background: #2a2521; border: 1px solid #3a342e;') as tile:
                        if face and os.path.exists(face):
                            ui.image(source=face).style('height: 236px;').props('fit=cover')
                        ui.label(f"{_sr.name} — № {_is.issue_number}") \
                            .classes('text-xs text-center w-full').style('color: #e8e2d8;')
                    tile.on('click', lambda _, s2=_sr.series_id, i2=_is.issue_id:
                            ui.navigate.to(f'/series/{s2}/issue/{i2}/read'))
    if not any_book:
        ui.label('Nothing to read yet — make a comic first; it will wait here under the lamp.') \
            .style('color: #8a8378; display: block; text-align: center; margin-top: 30px;')


@ui.page('/series/{series_id}/issue/{issue_id}/read')
def read_issue_page(series_id: str, issue_id: str):
    """
    THE READING ROOM: the bound issue held open in your hands — two pages
    side by side like a real comic, the cover opening the book alone on the
    recto.  A thumb on either edge (or the arrow keys) turns the spread.
    Every sheet is composed with the SAME math that binds the PDF, so what
    you read IS the book.  Read-only; no chat.
    """
    from helpers.binder import reader_sheets
    from schema import Issue
    from storage import registry as _reg
    _slug = _reg.house_of_series(series_id)
    storage = _reg.storage_for(_slug) if _slug else LocalStorage(base_path="data")
    issue = storage.read_object(cls=Issue, primary_key={"series_id": series_id, "issue_id": issue_id})
    # lights down: this page alone reads against a dark tabletop
    ui.add_css("""
        .reading-room { background: #211d1a !important; overflow: hidden; }
        .reader-stage { position: fixed; inset: 90px 0 34px; display: flex;
                        align-items: center; justify-content: center; }
        .reader-spread { display: flex; align-items: stretch; justify-content: center;
                         height: 100%; gap: 0; }
        .reader-sheet { height: 100%; aspect-ratio: 6.625 / 10.25; background: #fff;
                        position: relative; flex-shrink: 0;
                        box-shadow: 0 14px 44px rgba(0,0,0,.6), 0 2px 8px rgba(0,0,0,.4); }
        /* THE PHONE READS ONE PAGE AT A TIME: width-driven, never clipped */
        .reader-stage--single .reader-sheet { height: auto; width: min(96vw, calc((100vh - 124px) * 0.6503)); }
        .reader-sheet .q-img { position: absolute; inset: 0; width: 100%; height: 100%; }
        .reader-sheet--verso { border-radius: 4px 1px 1px 4px;
                               box-shadow: -10px 12px 40px rgba(0,0,0,.55), inset -14px 0 18px -14px rgba(0,0,0,.5); }
        .reader-sheet--recto { border-radius: 1px 4px 4px 1px;
                               box-shadow: 10px 12px 40px rgba(0,0,0,.55), inset 14px 0 18px -14px rgba(0,0,0,.5); }
        .reader-thumb { position: fixed; top: 0; bottom: 0; width: 12vw; min-width: 70px;
                        display: flex; align-items: center; z-index: 20;
                        color: #e8e2d8; cursor: pointer; opacity: .35;
                        transition: opacity .15s; border: none; background: transparent;
                        font-size: 64px; line-height: 1; }
        .reader-thumb:hover { opacity: .95; }
        .reader-thumb--left { left: 0; justify-content: flex-start; padding-left: 14px;
                              background: linear-gradient(to right, rgba(0,0,0,.35), transparent); }
        .reader-thumb--right { right: 0; justify-content: flex-end; padding-right: 14px;
                               background: linear-gradient(to left, rgba(0,0,0,.35), transparent); }
        .reader-counter { position: fixed; bottom: 8px; left: 50%; transform: translateX(-50%);
                          color: #8a8378; font-size: 12px; z-index: 20; cursor: pointer; }
        .reader-counter:hover { color: #e8e2d8; }
        .reader-jump { position: fixed; bottom: 30px; left: 50%; transform: translateX(-50%);
                       max-width: 86vw; max-height: 40vh; overflow: auto; display: none;
                       background: #2c2723; border: 1px solid #4a443c; border-radius: 8px;
                       padding: 8px; z-index: 30; }
        .reader-jump button { display: block; width: 100%; text-align: left; border: none;
                              background: transparent; color: #cfc8bb; font-size: 12px;
                              padding: 3px 10px; cursor: pointer; border-radius: 4px; }
        .reader-jump button:hover { background: #443d34; color: #fff; }
        .reader-dl { color: #211d1a; background: #e8e2d8; padding: 5px 14px; border-radius: 16px;
                     font-size: 13px; font-weight: 600; text-decoration: none; }
        .reader-dl:hover { background: #fff; }
    """)
    ui.query('body').classes('reading-room')
    if issue is None:
        ui.markdown(f"Issue `{issue_id}` not found.").style('color: #e8e2d8;')
        return

    # THE RACK: a left-hand drawer listing every house's series and issues —
    # pick another book without leaving the reading room
    from storage import registry as _rr
    from schema import Series as _Ser, Publisher as _Pub
    with ui.left_drawer(value=False, fixed=True).props('bordered overlay width=300') \
            .style('background: #2a2521; color: #e8e2d8;') as rack:
        with ui.row().classes('w-full items-center'):
            ui.label('THE RACK').classes('caption-box caption-box-sm')
            ui.space()
            ui.button(icon='close').props('flat round dense size=sm') \
                .style('color: #e8e2d8;') \
                .on('click', lambda _: rack.hide())
        for _slug, _st in (_rr.mounted_storages() if _rr.registered()
                           else [(None, storage)]):
            for _p2 in _st.read_all_objects(_Pub):
                ui.label(_p2.name.upper()).classes('text-xs text-bold q-mt-sm') \
                    .style('opacity: .7; letter-spacing: .06em;')
                for _sr in sorted([x for x in _st.read_all_objects(_Ser)
                                   if x.publisher_id == _p2.publisher_id],
                                  key=lambda x: x.name):
                    ui.label(_sr.name.title()).classes('text-sm q-ml-sm').style('opacity: .85;')
                    for _is in sorted(_st.read_all_objects(Issue, {"series_id": _sr.series_id}),
                                      key=lambda i: i.issue_number or 0):
                        _here = (_sr.series_id == series_id and _is.issue_id == issue_id)
                        lbl = ui.label(f"№ {_is.issue_number} — {_is.name}") \
                            .classes('text-sm q-ml-md cursor-pointer') \
                            .style('opacity: 1; color: #fcd838;' if _here else 'opacity: .75;')
                        if not _here:
                            lbl.on('click', lambda _, s2=_sr.series_id, i2=_is.issue_id:
                                   ui.navigate.to(f'/series/{s2}/issue/{i2}/read'))
    ui.button(icon='auto_stories').props('flat round') \
        .style('position: fixed; top: 48px; left: 10px; z-index: 2500; color: #e8e2d8;') \
        .tooltip('The rack — pick another book') \
        .on('click', lambda _: rack.toggle())

    sheets, missing = reader_sheets(storage, series_id, issue_id)
    _labels_js = json.dumps([l for l, _p in sheets])
    ui.add_body_html("""<script>
    window.readerSpread = 0;
    window.readerLabels = """ + _labels_js + """;
    // narrow viewport = ONE page per turn, width-driven — never clipped
    window.readerSingle = () => window.innerWidth < window.innerHeight * 0.95;
    window.showSpread = function (k) {
      const sheets = [...document.querySelectorAll('.reader-sheet')];
      if (!sheets.length) return;
      const n = sheets.length;
      const single = window.readerSingle();
      const stage = document.querySelector('.reader-stage');
      if (stage) stage.classList.toggle('reader-stage--single', single);
      const maxK = single ? n - 1 : Math.ceil((n - 1) / 2);
      k = Math.max(0, Math.min(maxK, k));
      window.readerSpread = k;
      // spreads: 0 = the cover alone on the recto; k = sheets 2k-1 | 2k
      const visible = single ? [k] : (k === 0 ? [0] : [2 * k - 1, 2 * k].filter(i => i < n));
      sheets.forEach((s, i) => {
        s.style.display = visible.includes(i) ? '' : 'none';
        s.classList.remove('reader-sheet--verso', 'reader-sheet--recto');
      });
      if (single || k === 0) { sheets[visible[0]].classList.add('reader-sheet--recto'); }
      else {
        sheets[visible[0]].classList.add('reader-sheet--verso');
        if (visible[1] !== undefined) sheets[visible[1]].classList.add('reader-sheet--recto');
      }
      // the counter QUOTES the page — folio, insert, cover — never a
      // sheet count that contradicts the number printed on the paper
      const counter = document.querySelector('.reader-counter');
      if (counter) {
        const names = visible.map(i => (window.readerLabels || [])[i] || `sheet ${i + 1}`);
        counter.textContent = names.join('  ·  ');
      }
      const lt = document.querySelector('.reader-thumb--left');
      const rt = document.querySelector('.reader-thumb--right');
      if (lt) lt.style.visibility = k === 0 ? 'hidden' : 'visible';
      if (rt) rt.style.visibility = k >= maxK ? 'hidden' : 'visible';
    };
    document.addEventListener('keydown', (e) => {
      if (!['ArrowRight','ArrowLeft','PageDown','PageUp'].includes(e.key)) return;
      e.preventDefault();
      const fwd = (e.key === 'ArrowRight' || e.key === 'PageDown');
      window.showSpread(window.readerSpread + (fwd ? 1 : -1));
    });
    // SWIPE turns the page on touch screens
    let _tx = null;
    document.addEventListener('touchstart', (e) => { _tx = e.touches[0].clientX; }, {passive: true});
    document.addEventListener('touchend', (e) => {
      if (_tx === null) return;
      const dx = e.changedTouches[0].clientX - _tx;
      _tx = null;
      if (Math.abs(dx) > 40) window.showSpread(window.readerSpread + (dx < 0 ? 1 : -1));
    }, {passive: true});
    // NO BOOT RACE: the first spread shows the moment the sheets MOUNT
    // (the websocket can land them after window.load on a slow open)
    const _boot = () => {
      if (document.querySelector('.reader-sheet')) { window.showSpread(0); return true; }
      return false;
    };
    if (!_boot()) {
      const mo = new MutationObserver(() => { if (_boot()) mo.disconnect(); });
      mo.observe(document.body, {childList: true, subtree: true});
    }
    window.readerWasSingle = null;
    window.addEventListener('resize', () => {
      // keep the PAGE, not the raw index — spread k holds sheets 2k-1|2k
      const single = window.readerSingle();
      let k = window.readerSpread;
      if (window.readerWasSingle !== null && single !== window.readerWasSingle) {
        k = single ? (k === 0 ? 0 : 2 * k - 1)          // spread -> its verso sheet
                   : (k === 0 ? 0 : Math.ceil(k / 2));  // sheet -> its spread
      }
      window.readerWasSingle = single;
      window.showSpread(k);
    });
    // THE COUNTER IS A DOOR: click it, pick any sheet, land there
    document.addEventListener('click', (e) => {
      const counter = e.target.closest('.reader-counter');
      const jump = document.querySelector('.reader-jump');
      if (!jump) return;
      if (counter) {
        if (jump.style.display === 'block') { jump.style.display = 'none'; return; }
        jump.innerHTML = '';
        (window.readerLabels || []).forEach((l, i) => {
          const b = document.createElement('button');
          b.textContent = l;
          b.onclick = () => {
            const single = window.readerSingle();
            window.showSpread(single ? i : (i === 0 ? 0 : Math.ceil(i / 2)));
            jump.style.display = 'none';
          };
          jump.appendChild(b);
        });
        jump.style.display = 'block';
      } else if (!e.target.closest('.reader-jump')) {
        jump.style.display = 'none';
      }
    });
    </script>""")
    with ui.row().classes('w-full items-center flex-nowrap').style(
            'padding: 14px 20px 0; gap: 14px; position: relative; z-index: 25;'):
        ui.label(f"{issue.name}").classes('text-2xl font-bold') \
            .style('color: #e8e2d8; margin-left: 52px;')   # clears the rack button
        # take the book with you: the bound exports, one click each
        exports_dir = os.path.join(str(storage.base_path), 'series', series_id, 'issues', issue_id, 'exports')
        import glob as _glob
        from helpers.binder import book_signature as _bsig
        _cur = None
        for ext, label in (('pdf', '⤓ PDF'), ('cbz', '⤓ CBZ')):
            found = sorted(_glob.glob(os.path.join(exports_dir, f'*.{ext}')),
                           key=os.path.getmtime, reverse=True)
            if found:
                _stale, _unknown = False, False
                try:
                    _meta = json.load(open(found[0] + '.meta.json'))
                    if _cur is None:
                        _cur = _bsig(storage, series_id, issue_id)
                    _stale = _meta.get('sig') != _cur
                except Exception:
                    _unknown = True
                _lab = label + (' · stale' if _stale else (' · old bind' if _unknown else ''))
                _tip = ('bound before your latest changes — bind again for the current book'
                        if _stale else ('bound before tonight\'s bookkeeping — bind again to be sure'
                                        if _unknown else 'this is the current book'))
                ui.html(f'<a class="reader-dl" href="/{found[0].replace(os.sep, "/")}" '
                        f'title="{_tip}" download>{_lab}</a>')
        ui.space()
        if missing:
            # the reading room quotes THE PRODUCTION LEDGER — the same
            # truth the studio's colophon prints
            from helpers.ledger import issue_ledger
            _led = issue_ledger(storage, series_id, issue_id)
            todo_items = [item for line in _led.todos for item in line.items] \
                or [line.text for line in _led.todos] or missing
            with ui.expansion(f"reading a proof — {_led.summary()}") \
                    .style('color: #8a8378; max-width: 380px;'):
                for m in todo_items:
                    ui.markdown(f"* {m}").style('color: #8a8378;')
    if not sheets:
        ui.label("Nothing rendered yet — render covers and panels, then come back.") \
            .style('color: #e8e2d8; padding: 40px;')
        return
    # THE BOOK IN HAND: all sheets in the spread; JS shows two at a time
    with ui.element('div').classes('reader-stage'):
        with ui.element('div').classes('reader-spread'):
            for i, (label, path) in enumerate(sheets):
                with ui.element('div').classes('reader-sheet') as sh:
                    ui.image(source=path).props('no-spinner')
                    sh.tooltip(label)
    ui.html('<button class="reader-thumb reader-thumb--left" '
            'onclick="window.showSpread(window.readerSpread - 1)">‹</button>')
    ui.html('<button class="reader-thumb reader-thumb--right" '
            'onclick="window.showSpread(window.readerSpread + 1)">›</button>')
    ui.html('<div class="reader-counter"></div>')
    ui.html('<div class="reader-jump"></div>')


@ui.page('/series/{tail:path}')
def series_page(tail: str):
    _page_from_path('series/' + tail)


# reload=False: hot reload restarts the server on every source edit, which
# drops every open tab AND silently kills any render on the drawing board.
# The studio restarts deliberately, not whenever a file changes.
# COMIC_STUDIO_PORT lets a second instance verify new code against the same
# data without dropping the author's live session.
# NO catch-all route: NiceGUI registers its image routes
# (/_nicegui/auto/static/…) DYNAMICALLY after startup, so any import-time
# catch-all shadows them and 404s every image on every page.  Dead tails on
# real routes still get the honest front-door notice via _page_from_path.


ui.run(title='Comic Studio', favicon='💥', reload=False,
       port=int(os.environ.get('COMIC_STUDIO_PORT', '8080')))

