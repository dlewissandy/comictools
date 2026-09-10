# Points of friction — a walk across the whole product (2026-07-27)

A pass over every room, looking for two things: **friction** (steps, waits and bills the
work doesn't need) and **inconsistency** (the same act wearing a different face depending
on which room you're standing in).

Grounded in the running app on a copy of the Witchlight house and in the code, not in
hypotheticals — every item cites what it was measured or read from. Nothing here is
fixed; this is the list to rule on.

An earlier adversarial pass lives in [ux-critique.md](ux-critique.md) (2026-07-10); its
big item — the coauthor's amnesia — has since been answered by the one thread.

---

## The shape of the problem

The book has just been through a hard consistency pass: one frame, one grip, one `+`, two
drop faces, one placeholder. **That work stopped at the book's edge.** Most of what
follows is the rest of the studio not yet speaking the language the book now speaks — and
in two places, the book contradicting itself.

---

## A. One act, many faces

### A1. Six different ways to add a thing — *severe, and the through-line of everything below*

| Room | The gesture |
| --- | --- |
| the book | a circled `+` on a frame's side |
| the book, again | `+ story` and `+ insert` **chips** on the last story sheet |
| the lobby | a dashed `+` **card** at the end of a row |
| the lobby, again | a dashed `+ new series` / `+ found a house` **pill** below the row |
| the series room | a `CHARACTERS +` / `SETTINGS +` **caption chip** |
| the series room, again | a **drop card** — "Drop an image to…" |
| the light table | an **icon row** — "lay a new acetate: + 👤 🎭 🖼" |

Seven, counting the two inside the book. The book's own answer is the newest and the most
deliberate; nothing else knows about it.

**Direction.** Decide whether the circled `+` on a frame is the studio's add gesture or
just the book's. If it is the studio's, the lobby's cards, the series room's caption chips
and the book's own leftover chips all become it. If it is not, say what governs the others.

### A2. The book still carries the old chips it replaced

`+ story` and `+ insert` chips still sit on the last story sheet
([gui/issue.py](gui/issue.py)), doing what the frame's `+` circles now do — and the
`+ insert` chip asks the Editor to *"ask me what kind and where it goes,"* which is the
kind quiz the page-turn ruling explicitly threw out.

**Direction.** Delete both; the frames already carry the act.

### A3. Deleting: two rules, no visible logic

Strike directly (one click, wastebasket, no turn): panel, scene, insert, cover, prop,
outfit, setting shot. Route through the Editor: story, issue, series, publisher,
character.

Blast radius explains *some* of that split — but not `character`, which strikes nothing
below it, and not `story`, which now sits beside `scene` wearing an identical `✕`.

**Direction.** State the rule in one sentence and make the code match it. Candidate: *a
thing that owns other things asks; a leaf strikes.* Under that rule, character joins the
strikers and story stays conversational.

### A4. Editing a field: two rules, one of them billed

The **intercept editor** (the field's words prefill the conversation box, Enter saves, no
turn) is used by the book, the light table and the style room. The **billed editor**
(`markdown_field_editor` → `post_user_message` → a full agent round-trip to write one
field) is still used by the series room, the setting room, the character room, the
publisher room, the asset wall and the panel page.

This is exactly the ruling already made in *THE PENCIL WRITES DIRECTLY* (commit 1967fe5),
applied to look attributes only. The same argument covers every remaining field.

**Direction.** Give `markdown_field_editor` a setter, as the look page got. Where a setter
exists it intercepts; where none does it still asks. One control, two behaviours by
capability rather than by room.

### A5. Rendering: direct in five rooms, billed in one

`enqueue_renders` puts a render on the queue with a receipt, no agent
(book, light table, setting, variant, asset wall). `elements.py` still has *"I would like
to render the {kind}"* going the long way round.

**Direction.** One path. The straggler is a single site.

---

## B. Turns spent on mechanical work

**75 buttons in the GUI hand a sentence to the Editor.** Many earn it — *"break this scene
into panels"*, *"interview me, this story is thin"*, *"create a setting"* are real
coauthoring. These are not:

| Button | What it costs | What it needs |
| --- | --- | --- |
| **Export the issue as a PDF** | a full agent round-trip | the binder is right there |
| **Add another panel to this scene** (scene menu) | a round-trip | the tile `+` already does it directly |
| **Add another story** / **+ insert** | a round-trip each | the frame `+` already does it directly |
| **Create a {front,back,inside} cover** | a round-trip | a `Cover` object with a location |
| **Set the writer / artist / letterer credits** | a round-trip for three strings | the intercept editor |
| **Edit creative minds / publication date / price** (colophon) | a round-trip per scalar | the intercept editor |
| **Create a character / setting / prop / outfit** | a round-trip *before the object exists* | create directly, queue the render |

The last one has a shape worth naming: the create dialog already collects the name and the
description, then asks the Editor to *"create X, then render its sheet."* The create half
is mechanical and the render half is queued work — so the author waits on an agent turn
before the thing they just named appears at all.

**Direction.** Create locally, enqueue the render, show the placeholder immediately. That
is exactly how the book's *Ink it* already behaves.

---

## C. Visible at rest

The author's own law from the page-turn saga: affordances are visible at rest, direct, and
cost no layout space. Two rooms break the first clause.

### C1. Asset names in the series room are hover-only

Measured on the Witchlight series room: **32 cards, every caption `opacity: 0` until
hover.** With eleven characters on screen you can read exactly one name — the one under
the cursor. The book, by contrast, captions every frame permanently.

**Direction.** Captions on. If the art must breathe, dim the caption rather than hide it.

### C2. An issue with no cover is a blank card labelled "№ 3"

The lobby shows uncovered issues as empty rectangles with a number and no title. The book
solved this class of problem with the placeholder — a dotted frame that says what it is
and how to fill it.

**Direction.** The book's placeholder, in the lobby and the series room.

### C3. Destructive controls wear a bare glyph

The series room, the panel page and the issue masthead each carry an unlabelled 🗑 in the
top-right corner. On the panel page it sits inches from the prev/next arrows.

**Direction.** A label or a caption, and never adjacent to navigation.

---

## D. The placeholder metaphor stops at the book

The series room renders a not-yet-drawn character as a solid card reading *"NEW CHARACTER
/ no artwork yet"* — a different shape, a different voice and no instruction, next to the
book's *"EMPTY PANEL — drop an image here, or click for the light table."*

**Direction.** One placeholder, everywhere, at every size: dotted frame, what it is, how to
fill it. The CSS already exists (`.ghost-frame` / `.ghost-fill`).

---

## E. The work surface is smaller than the empty chat column

Measured at 1280px: work pane **857px**, conversation pane **366px**, and the light
table's actual drawing surface **394px**. The primary creative surface of the application
is narrower than a column that is empty most of the time, and neither pane can be
collapsed or dragged.

The conversation is the app's premise, so it earns permanent space — but not a fixed 29%
while the author is blocking figures in a 394px box.

**Direction.** Let the split move: a drag handle, a collapse, or a room-aware default (the
light table opens wide, the lobby opens even). Remember it per room.

---

## F. Only the book keeps your place

The book now repaints inside its own frame and holds the reader's scroll. Every other room
still goes through `clear_details()` on every edit: the pane empties, the scrollbar jumps
to the top, and you find your spot again by hand — most painfully on the light table,
where the stack is long and every acetate nudge repaints.

**Direction.** `state.live_repaint` is generic; it wants a second and third caller. The
light table is the one that would be felt most.

---

## G. Four words for two things

**look** (88), **wardrobe** (46), **variant** (105), **outfit** (66) — in user-facing
strings, sometimes stacked in one breath: *"the wardrobe (variant) they wear"*, *"swap
their look (wardrobe variant)"*.

There genuinely are two concepts — a character's dressed look (`CharacterVariant`) and a
reusable garment asset (`Outfit`) — but the UI uses "wardrobe" for both and "look" and
"variant" interchangeably for the first.

**Direction.** Pick one word per concept and hold it. Candidate: a character has **looks**;
the series room stocks **outfits**. Retire "wardrobe" and "variant" from anything the
author reads. (The same collision on panels — *script* vs *beat* vs *brief* — was the last
thing fixed, so the pattern is fresh.)

---

## H. You can walk between panels, but not between anything else

`‹ 6/7 ›` sibling navigation exists on the panel page, the cover page and the insert board.
There is none between scenes, stories, issues, characters or settings — to reach the next
character you go up to the series room and back down.

**Direction.** Either sibling arrows everywhere a sibling exists, or nowhere and the
grid is the way. Present state teaches that some things have neighbours and others don't.

---

## I. Two feedback channels, chosen ad hoc

99 mutation sites leave a **receipt** (the studio's paper trail, kept in the thread); 85
raise a transient **notify** that vanishes. Which you get is not predictable from what you
did — a dropped image leaves a receipt, a failed drop leaves a toast, a budget change
leaves a receipt, a warning about a thin scene leaves a toast.

**Direction.** A rule: anything that *changed the book* leaves a receipt; anything that
*refused* speaks a toast. Then audit against it.

---

## Suggested order

Cheap and high-signal, in this order:

1. **A2** — delete the two leftover chips in the book (minutes; removes a self-contradiction)
2. **B** — the mechanical buttons, starting with *Export as PDF* and the three *add* asks
3. **C1** — captions on in the series room (one CSS rule; the biggest read-ability win)
4. **A5**, **A4** — one render path, then the field editor's setter
5. **D**, **C2** — the placeholder everywhere
6. **F** — live repaint for the light table
7. **G** — the naming pass
8. **E**, **H**, **A3**, **I** — structural or ruling-dependent; worth deciding before building

Items **A1**, **A3**, **E**, **G** and **H** are rulings first and code second — they need
your call on what the rule *is* before there is anything to build.
