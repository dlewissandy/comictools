"""
THE COMPOSITOR: one PIL pass that lays acetates over a base exactly the way
the light table displays them.  Flattening the table, merging a group down,
and composing the rough the inker finishes all share this math — one
implementation, no drift.
"""
import os

DIMS = {"landscape": (1536, 1024), "portrait": (1024, 1536), "square": (1024, 1024)}
PAPER = (250, 246, 236, 255)
# Past this many pixels a resized acetate is windowed to the frame (above).
_RESIZE_BUDGET = 32_000_000


# THE PLATE IS AN ACETATE, NEVER A BASE.  The light table renders the
# background through the same acetate loop as every figure and prop, so every
# composite has to as well or the book shows a plate the author never placed.
# These are the table's own defaults for it (gui/light_table.py) — it sits at
# the bottom of the stack and starts full-frame.
PLATE_KEY = 'background/plate'
# Bump when the composite MATH changes, so caches keyed on a board's contents
# (helpers/rough_face) rebuild instead of serving a face composed by old rules.
COMPOSITE_VERSION = 2
PLATE_DEFAULTS = {"x": 50, "y": 0, "h": 100, "z": -9}


def base_canvas(aspect: str, background: str | None, transparent: bool = False):
    """The board's base: blank paper, or full transparency for a merge-down.

    NOT THE PLACE FOR A PLATE.  `background` here is scaled-to-cover and
    center-cropped, which throws away the blocking the author dragged; the
    background belongs in the acetate list with PLATE_DEFAULTS instead.  No
    board composite passes it — see PLATE_KEY above."""
    from PIL import Image
    W, H = DIMS[aspect]
    if background and os.path.exists(background):
        base = Image.open(background).convert('RGBA')
        s = max(W / base.width, H / base.height)
        base = base.resize((max(1, round(base.width * s)), max(1, round(base.height * s))))
        left, top = (base.width - W) // 2, (base.height - H) // 2
        return base.crop((left, top, left + W, top + H))
    return Image.new('RGBA', DIMS[aspect], (0, 0, 0, 0) if transparent else PAPER)


def is_placeholder(text: str | None) -> bool:
    """Scaffold text the table lays down before the author writes — it must
    never reach a composite, a render brief, or the printed book."""
    return bool(text) and text.strip().rstrip('…').strip().lower() in ("say something", "narration")


def letter_blocks(text: str | None, cap: int = 8) -> list[str]:
    """A text insert's letters: the blank-line-separated blocks of its
    description — each block is one letter acetate on the table."""
    import re
    return [b.strip() for b in re.split(r'\n\s*\n', text or '') if b.strip()][:cap]


MAX_BALLOONS = 8


# A TEXT BOX IS SIZED, NOT MEASURED.  Balloons and captions grow to fit their
# words; a text box is a rectangle the author draws — width and height set
# independently, its own colours, its own type size — and the words flow inside
# it.  One box per blank-line-separated block of the board's `page_text`.
TEXTBOX_DEFAULTS = {"x": 50.0, "y": 60.0, "w": 84.0, "h": 22.0, "fs": 11.0,
                    "fill": "#fdf4c6", "ink": "#1c1a17"}


def textbox_default_pos(i: int) -> tuple[float, float]:
    """Fresh boxes stack down the page instead of landing on each other."""
    h = TEXTBOX_DEFAULTS["h"]
    return TEXTBOX_DEFAULTS["x"], max(4.0, 96.0 - (i + 1) * (h + 3.0))


def rgba(value, fallback=(0, 0, 0, 255)) -> tuple:
    """A blocking colour ('#rgb', '#rrggbb', '#rrggbbaa') as an RGBA tuple."""
    t = str(value or "").strip().lstrip("#")
    if len(t) == 3:
        t = "".join(c * 2 for c in t)
    if len(t) == 6:
        t += "ff"
    if len(t) != 8:
        return fallback
    try:
        return tuple(int(t[i:i + 2], 16) for i in (0, 2, 4, 6))
    except ValueError:
        return fallback




def balloon_default_pos(i: int) -> tuple[float, float]:
    """WHERE AN UNBLOCKED BALLOON LANDS.  One formula, used by the live rough
    AND the composite, so a balloon never jumps when it prints.  Four across,
    then a second bank below — the old `25 + 22*i` walked straight off the
    canvas past the fourth, which is why balloons used to be capped at four."""
    col, row = i % 4, i // 4
    return 18.0 + 21.0 * col, 76.0 - 30.0 * row - (col % 2) * 7.0


def collect_text_boxes(board) -> list[dict]:
    """The board's TEXT BOXES, geometry and colours resolved from its blocking.

    The words live in the `page_text` sidecar (prose belongs in prose files);
    the blocking carries only what the author dragged: place, width, height,
    type size and colours.
    """
    text = getattr(board, 'page_text', None)
    if not text:
        return []
    blk = getattr(board, 'figure_blocking', None) or {}
    boxes = []
    for i, block in enumerate(letter_blocks(text, cap=24)):
        b = blk.get(f'textbox/{i}') or {}
        if not b.get('on', 1) or is_placeholder(block):
            continue
        dx, dy = textbox_default_pos(i)
        boxes.append({"kind": "textbox", "text": block,
                      "x": float(b.get('x', dx)), "y": float(b.get('y', dy)),
                      "w": float(b.get('w', TEXTBOX_DEFAULTS["w"])),
                      "h": float(b.get('h', TEXTBOX_DEFAULTS["h"])),
                      "fs": float(b.get('fs', TEXTBOX_DEFAULTS["fs"])),
                      "fill": b.get('fill', TEXTBOX_DEFAULTS["fill"]),
                      "ink": b.get('ink', TEXTBOX_DEFAULTS["ink"])})
    return boxes


def collect_letters(board) -> list[dict]:
    """The board's letters with their table blocking resolved — the same
    defaults the rough displays, so a composite matches what the author saw.
    Letters the author switched off and unwritten placeholders are skipped
    (the guard against printing the table's training wheels)."""
    from helpers.trade_dress import collect_dress
    dress = collect_dress(getattr(board, 'figure_blocking', None))
    if not hasattr(board, 'dialogue'):
        # THE MAILBAG's letter blocks are captions; other inserts keep their
        # description as a render BRIEF only — production notes must never
        # print as letters
        # ONE HOME FOR PRINTED WORDS: `page_text` is it.  A mailbag written
        # before text boxes existed still prints its description as letters —
        # but the moment the page has page_text, that IS the page's words and
        # the description goes back to being a render brief like everywhere else.
        if (getattr(board, 'kind', None) == 'mailbag' and getattr(board, 'description', None)
                and not (getattr(board, 'page_text', None) or '').strip()):
            blk = getattr(board, 'figure_blocking', None) or {}
            blocks = letter_blocks(board.description)
            step = 84 / max(len(blocks), 1)
            letters = []
            for i, text in enumerate(blocks):
                b = blk.get(f'letterblock/{i}') or {}
                if not b.get('on', 1):
                    continue
                letters.append({"kind": "caption", "text": text,
                                "x": b.get('x', 8), "y": b.get('y', max(88 - i * step, 4)),
                                "fs": b.get('fs', 11)})
            return collect_text_boxes(board) + letters + dress
        return collect_text_boxes(board) + dress
    blk = getattr(board, 'figure_blocking', None) or {}

    def b_of(key):
        return blk.get(key) or {}

    letters = []
    narration = getattr(board, 'narration', None) or []
    for pos, defaults, cap in (('top', lambda i: (2, 88 - i * 12), 2),
                               ('bottom', lambda i: (2, 4), 1)):
        for i, n in enumerate([n for n in narration if n.position.value == pos][:cap]):
            b = b_of(f'caption/{pos}/{i}')
            if not b.get('on', 1) or is_placeholder(n.text):
                continue
            dx, dy = defaults(i)
            letters.append({"kind": "caption", "text": n.text,
                            "x": b.get('x', dx), "y": b.get('y', dy), "fs": b.get('fs', 11)})
    for i, d in enumerate((getattr(board, 'dialogue', None) or [])[:MAX_BALLOONS]):
        b = b_of(f'balloon/{i}')
        if not b.get('on', 1) or is_placeholder(d.text):
            continue
        # the balloon hangs near its speaker when they're on the table
        speaker = next((b_of(f"{r.character_id}/{r.variant_id}")
                        for r in (getattr(board, 'character_references', None) or [])
                        if r.character_id == d.character_id), {})
        _dx, _dy = balloon_default_pos(i)
        x = b.get('x', speaker.get('x', _dx))
        y = b.get('y', _dy)
        letters.append({"kind": "balloon", "text": d.text, "x": x, "y": y,
                        "fs": b.get('fs', 11), "emphasis": d.emphasis.value,
                        "tx": b.get('tx', x), "ty": b.get('ty', max(y - 14, 2))})
    return collect_text_boxes(board) + letters + dress


def _letter_font(size: int):
    """Comic lettering when the system has it, sans otherwise."""
    from PIL import ImageFont
    for name in ("Comic Sans MS.ttf", "Chalkboard.ttc", "Helvetica.ttc", "Arial.ttf", "DejaVuSans.ttf"):
        try:
            return ImageFont.truetype(name, size)
        except OSError:
            continue
    try:
        return ImageFont.load_default(size=size)
    except TypeError:
        return ImageFont.load_default()


def paste_letters(base, aspect: str, letters: list[dict]) -> None:
    """Draw caption boxes and balloons over the composite the way the rough
    shows them: left/bottom-anchored percents, font scaled to the canvas,
    speech tails aimed where the author dragged them."""
    from PIL import ImageDraw
    if not letters:
        return
    W, H = DIMS[aspect]
    draw = ImageDraw.Draw(base)
    INK = (28, 26, 23, 255)

    def wrap(text, font, max_w):
        lines, line = [], ""
        for word in text.split():
            trial = f"{line} {word}".strip()
            if draw.textlength(trial, font=font) <= max_w or not line:
                line = trial
            else:
                lines.append(line)
                line = word
        return lines + ([line] if line else [])

    for L in letters:
        if L['kind'] == 'textbox':
            # THE BOX IS THE SHAPE THE AUTHOR DREW.  Its width and height are
            # set independently and the words flow INSIDE it — nothing here
            # measures the text to decide the rectangle.
            px = max(8, round(float(L.get('fs', 11)) * H / 520))
            font = _letter_font(px)
            fill, ink = rgba(L.get('fill'), (253, 244, 198, 255)), rgba(L.get('ink'), INK)
            bw, bh = W * float(L['w']) / 100, H * float(L['h']) / 100
            x0 = W * float(L['x']) / 100 - bw / 2      # x is the box's CENTRE
            y1 = H - H * float(L['y']) / 100           # y is its BOTTOM edge
            box = (x0, y1 - bh, x0 + bw, y1)
            if fill[3]:
                draw.rectangle(box, fill=fill)
            draw.rectangle(box, outline=ink, width=max(2, px // 8))
            pad = round(px * 0.6)
            line_h = round(px * 1.3)
            lines = []
            for para in str(L['text']).splitlines():
                lines.extend(wrap(para, font, bw - 2 * pad) if para.strip() else [""])
            # words that do not fit are not drawn over the edge — the author
            # sizes the box or the type until they do
            room = max(1, int((bh - 2 * pad) // line_h))
            ty = box[1] + pad
            for line in lines[:room]:
                draw.text((box[0] + pad, ty), line, font=font, fill=ink)
                ty += line_h
            continue
        emphasis = L.get('emphasis', '')
        # LETTERS PRINT WHAT YOU BLOCK: fs means "px on a 520px-tall canvas"
        # on both sides of the glass; no hidden multipliers — the author
        # sizes shouts and effects by hand and the print honors it
        px = max(14, round(float(L.get('fs', 11)) * H / 520))
        font = _letter_font(px)
        lines = wrap(L['text'], font, W * (0.34 if L['kind'] == 'balloon' else 0.56))
        line_h = round(px * 1.3)
        text_w = max(draw.textlength(l, font=font) for l in lines)
        pad = round(px * 0.7)
        x0 = W * float(L['x']) / 100
        if L['kind'] != 'caption':
            # balloons hang CENTERED on x, exactly as the rough shows them
            x0 -= (text_w + 2 * pad) / 2
        y1 = H - H * float(L['y']) / 100          # the letter's bottom edge
        box = (x0, y1 - line_h * len(lines) - 2 * pad, x0 + text_w + 2 * pad, y1)

        if L['kind'] == 'credit':
            # THE CREDITS STRIP: a paper band with an ink shadow offset —
            # trade dress stands OFF the art, never melts into it
            off = max(3, px // 4)
            draw.rectangle([box[0] + off, box[1] + off, box[2] + off, box[3] + off],
                           fill=INK)
            draw.rectangle(box, fill=(250, 246, 236, 255), outline=INK, width=3)
        elif L['kind'] == 'badge':
            # THE CORNER BADGE: issue number and price wear a heavy stamp
            off = max(3, px // 4)
            draw.rectangle([box[0] + off, box[1] + off, box[2] + off, box[3] + off],
                           fill=INK)
            draw.rectangle(box, fill=(252, 216, 56, 255), outline=INK, width=5)
        elif L['kind'] == 'caption':
            draw.rectangle(box, fill=(253, 244, 198, 255), outline=INK, width=3)
        elif emphasis == 'sound effect':
            pass                                   # raw display lettering, no bubble
        elif L['kind'] not in ('credit', 'badge'):
            radius = min(round(px * 1.2), round((box[3] - box[1]) / 2))
            tip = (W * float(L.get('tx', L['x'])) / 100, H - H * float(L.get('ty', 0)) / 100)
            cx = (box[0] + box[2]) / 2
            if emphasis == 'thought':
                # a chain of shrinking thought-puffs toward the thinker
                for t, r in ((0.35, px * 0.45), (0.65, px * 0.3), (0.9, px * 0.18)):
                    px_, py_ = cx + (tip[0] - cx) * t, box[3] + (tip[1] - box[3]) * t
                    draw.ellipse([px_ - r, py_ - r, px_ + r, py_ + r],
                                 fill=(255, 255, 255, 255), outline=INK, width=2)
            elif tip[1] > box[3]:
                draw.polygon([(cx - px * 0.6, box[3] - 2), (cx + px * 0.6, box[3] - 2), tip],
                             fill=(255, 255, 255, 255), outline=INK)
            outline_w = 5 if emphasis == 'shout' else 2 if emphasis == 'whisper' else 3
            draw.rounded_rectangle(box, radius=radius, fill=(255, 255, 255, 255),
                                   outline=INK, width=outline_w)
            if emphasis != 'thought' and tip[1] > box[3]:
                # reopen the bubble where the tail leaves it
                draw.polygon([(cx - px * 0.6 + 3, box[3] - outline_w),
                              (cx + px * 0.6 - 3, box[3] - outline_w),
                              (cx, box[3] + 2)], fill=(255, 255, 255, 255))

        fill = (110, 106, 100, 255) if emphasis == 'whisper' else INK
        stroke = {}
        if emphasis == 'sound effect':
            # display lettering has no bubble to read against — knock it out
            # of the art with comic-yellow fill and a heavy ink stroke
            fill = (252, 216, 56, 255)
            stroke = {"stroke_width": max(3, px // 6), "stroke_fill": INK}
        ty0 = box[1] + pad
        for line in lines:
            lw = draw.textlength(line, font=font)
            draw.text(((box[0] + box[2] - lw) / 2, ty0), line, font=font, fill=fill, **stroke)
            ty0 += line_h


def _apply_clip(img, clip, full=None, off=(0, 0)):
    """HIDE PART OF AN ACETATE WITHOUT MOVING IT.  `clip` gives the percentage
    of the acetate to cut from each side — {'t','r','b','l'} — so a figure
    seated behind a table clips its legs with {'b': 40} and stays exactly where
    the author put it.  The pixels go transparent; the geometry does not change,
    which is what keeps the clipped figure from dropping down the frame.

    When `img` is only a WINDOW into the acetate — which is how a tight shot is
    pasted — `full` gives the whole acetate's size and `off` the window's
    top-left within it, so the percentages still mean what the author drew."""
    if not clip:
        return img
    from PIL import Image, ImageChops
    def pct(k):
        return max(0.0, min(100.0, float(clip.get(k, 0) or 0)))
    t, r, bo, l = pct('t'), pct('r'), pct('b'), pct('l')
    if not (t or r or bo or l):
        return img
    w, h = full or img.size
    ox, oy = off
    x0, x1 = int(round(w * l / 100)) - ox, w - int(round(w * r / 100)) - ox
    y0, y1 = int(round(h * t / 100)) - oy, h - int(round(h * bo / 100)) - oy
    x0, y0 = max(0, x0), max(0, y0)
    x1, y1 = min(img.width, x1), min(img.height, y1)
    keep = Image.new('L', img.size, 0)
    if x1 > x0 and y1 > y0:
        keep.paste(255, (x0, y0, x1, y1))
    img = img.copy()
    img.putalpha(ImageChops.multiply(img.getchannel('A'), keep))
    return img


def paste_acetates(base, aspect: str, layers) -> list[tuple]:
    """Paste acetates in z order, exactly as the rough displays them.

    layers: iterable of (path, blocking) where blocking holds x (percent from
    left, figure center), y (percent up from the bottom), h (height as
    percent of the frame), z, and flip.  Returns each pasted box
    (L, T, R, B) in canvas pixels, in paste order.
    """
    from PIL import Image
    W, H = DIMS[aspect]
    boxes = []
    for path, b in sorted(layers, key=lambda pb: pb[1].get('z', 0)):
        src = Image.open(path).convert('RGBA')
        if b.get('flip'):
            src = src.transpose(Image.FLIP_LEFT_RIGHT)
        th = H * float(b.get('h', 60)) / 100
        sc = th / src.height
        rw, rh = max(1, round(src.width * sc)), max(1, round(th))
        cx = W * float(b.get('x', 50)) / 100
        bottom = H - H * float(b.get('y', 0)) / 100
        rot = float(b.get('rot') or 0)
        if rot:
            # CSS rotates around the element's center — pivot the same way:
            # keep the pre-tilt center, expand the canvas so nothing crops
            img = _apply_clip(src.resize((rw, rh)), b.get('clip'))
            cy = bottom - th / 2
            img = img.rotate(-rot, expand=True, resample=Image.BICUBIC)
            base.paste(img, (round(cx - img.width / 2), round(cy - img.height / 2)), img)
            boxes.append((cx - img.width / 2, cy - img.height / 2,
                          cx + img.width / 2, cy + img.height / 2))
            continue
        ix, iy = round(cx - rw / 2), round(bottom - rh)
        # A TIGHT SHOT PAYS ONLY FOR WHAT LANDS.  Pushed to six frame-heights an
        # acetate is a 120-megapixel image with a postage stamp of itself on the
        # canvas, so past a budget resample just the window that shows.  The
        # window sits on the same integer grid as the whole would have and the
        # source box is exact, so geometry is identical and the pixels differ
        # only by resample phase (measured: <=2/255 on pixel noise).
        vx0, vy0 = max(0, -ix), max(0, -iy)
        vx1, vy1 = min(rw, W - ix), min(rh, H - iy)
        if rw * rh > _RESIZE_BUDGET and vx1 > vx0 and vy1 > vy0:
            img = src.resize((vx1 - vx0, vy1 - vy0),
                             box=(vx0 * src.width / rw, vy0 * src.height / rh,
                                  vx1 * src.width / rw, vy1 * src.height / rh))
            img = _apply_clip(img, b.get('clip'), full=(rw, rh), off=(vx0, vy0))
            base.paste(img, (ix + vx0, iy + vy0), img)
        else:
            img = _apply_clip(src.resize((rw, rh)), b.get('clip'))
            base.paste(img, (ix, iy), img)
        # the box is the WHOLE acetate's geometry, windowed or not — letters and
        # hit-tests are placed against the figure the author sees.
        boxes.append((cx - rw / 2, bottom - rh, cx + rw / 2, bottom))
    return boxes
