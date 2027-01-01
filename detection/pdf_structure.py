"""
Structure of a PDF: Docling for the layout, the PDF's own text layer for the text.

Docling finds where a page's headings, paragraphs and tables are, and each
table cell's row, column and box. The text inside each of them is read from the
PDF's text layer with pdfium, inside that box, rather than taken from Docling.
Docling puts a space at every line break and drops a hyphen that ends a line,
so a word, an ID or a date that a narrow column wrapped mid-word came back in
two pieces that no recogniser would match, and hyphenated text changed.

What comes out is the shape the Word walker produces, through the same
``_PositionCursor``, so the viewer, the export and attribution read a PDF the
way they read a Word file.
"""

import ctypes
import logging
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from html import escape as html_escape
from itertools import groupby, pairwise
from statistics import median

from django.conf import settings

from .extraction import _PositionCursor
from .issues import IssueKind, PlainTextReason
from .loader import PdfLayoutModelManager

logger = logging.getLogger(__name__)

# What pdfium reports for a hyphen it found at the end of a line.
_LINE_END_HYPHENS = ("\x02", "­")

# How far, in points, a character's centre may sit outside a box Docling drew
# and still count as inside it.
_BOX_TOLERANCE = 1.0

# A document "keeps spaces at word wraps" when at least this many of its line
# breaks inside a paragraph or cell, and this share of them, end in a space.
_WRAP_SPACES_MIN = 3
_WRAP_SPACES_SHARE = 0.2

# Docling labels left out, as Word headers, footers and images are. Page
# headers and footers are in Docling's furniture layer, not its body, but a
# stray one in the body is dropped too.
_DROPPED_LABELS = {"page_header", "page_footer", "picture", "chart"}

# A text item this close to the top or bottom of its page, as a share of the
# page's height, may be a running header or footer (see _running_furniture).
_PAGE_EDGE_BAND = 0.1

# How many of the text layer's characters may go missing from the structured
# text before the PDF is read as plain text instead. Every clean PDF tried,
# synthetic and real, loses none; the one real loss seen (a passage Docling's
# table model left out of a tall cell) lost 303. A name or an ID is only a
# few characters, so the allowance is a count, not a share: 1% of a long
# document would let whole names go silently. It leaves room for a stray
# glyph or two that pdfium reads but nothing prints.
_MAX_MISSING_CHARS = 5

# How far a line may sit above its table row's top, as a share of the line's
# height, and still be in that row (see _row_at).
_ROW_TOP_TOLERANCE = 0.5

# A space wider than this share of the line's height separates two phrases on
# one line, such as a label and its value. In a real report the space between
# them is well over this, and a space between words well under it.
_PHRASE_GAP = 0.45

# How far apart, in points, two phrases may start and still be in one column.
_COLUMN_TOLERANCE = 3.0

# How far a label's height may differ from its block's other labels', as a
# share: a section heading is often only slightly larger.
_LABEL_HEIGHT_TOLERANCE = 0.03

# How much more space than usual, as a share of a label's height, there may be
# above a row before it starts a block of its own.
_ROW_GAP_JUMP = 0.4

# The most space, as a share of a line's height, between two lines of one row.
_ROW_LINE_GAP = 1.5

# Heading levels by how much larger a heading's text is than the body text's.
# Docling gives almost every heading level 1. Below the last step, a "heading"
# is body-sized text (see _set_heading_levels).
_HEADING_SIZE_LEVELS = ((1.6, 1), (1.3, 2), (1.15, 3), (1.05, 4))

# The styles a Word table's cells get with and without borders. The export uses
# a cell's style as it is.
_BORDERED_CELL_STYLE = "border: 1px solid #000; padding: 6px 8px;"
_BORDERLESS_CELL_STYLE = "padding: 6px 8px;"

# The thickest a drawn line can be, in points. Anything thicker is a shape.
_LINE_THICKNESS = 3.0

# How far outside a table's box, in points, its borders may be. Docling's box
# can end at the text.
_BORDER_MARGIN = 6.0

# How much of a table's width or height lines must run along, as a share, to be
# its borders.
_BORDER_SHARE = 0.5

# A colour with every part at least this bright, out of 255, doesn't show on
# the page.
_WHITE = 250


@dataclass(frozen=True)
class _Char:
    text: str
    left: float
    bottom: float
    right: float
    top: float
    # pdfium's own, not the document's: a space it puts between two runs of
    # text on one baseline, such as neighbouring table cells.
    generated: bool = False

    @property
    def centre_x(self):
        return (self.left + self.right) / 2

    @property
    def centre_y(self):
        return (self.bottom + self.top) / 2


@dataclass(frozen=True)
class _Line:
    """One line of text inside a box, as the text layer has it."""

    text: str
    left: float
    right: float
    height: float  # of the font, from its characters' boxes
    top: float
    bottom: float
    # The characters it was made from, in the PDF's order.
    chars: tuple = field(default=(), repr=False, compare=False)

    @property
    def char_width(self):
        length = len(self.text.rstrip())
        return (self.right - self.left) / length if length else 0.0


def _shows(get_colour, shape):
    """True when *shape*'s colour, read with pdfium's *get_colour*, can be
    seen on white paper."""
    parts = [ctypes.c_uint() for _ in range(4)]
    if not get_colour(shape.raw, *parts):
        return True
    *rgb, alpha = (part.value for part in parts)
    return alpha > 0 and min(rgb) < _WHITE


def _outlines(shape):
    """The points of each outline that makes up *shape*, as the page has them."""
    import pypdfium2.raw as pdfium_c

    matrices = [shape.get_matrix()]
    container = shape.container
    while container is not None:
        matrices.append(container.get_matrix())
        container = container.container

    outlines = []
    for index in range(pdfium_c.FPDFPath_CountSegments(shape.raw)):
        segment = pdfium_c.FPDFPath_GetPathSegment(shape.raw, index)
        x, y = ctypes.c_float(), ctypes.c_float()
        pdfium_c.FPDFPathSegment_GetPoint(segment, x, y)
        point = (x.value, y.value)
        for matrix in matrices:
            point = matrix.on_point(*point)
        starts = pdfium_c.FPDFPathSegment_GetType(segment)
        if starts == pdfium_c.FPDF_SEGMENT_MOVETO or not outlines:
            outlines.append([])
        outlines[-1].append(point)
        if pdfium_c.FPDFPathSegment_GetClose(segment):
            outlines[-1].append(outlines[-1][0])
    return outlines


def _drawn_lines(page):
    """The straight lines drawn on *page*, as (left, bottom, right, top).

    Programs draw a table's borders as lines, as the outlines of boxes, or as
    very thin filled boxes. A box filled in, such as a cell's shading, isn't
    a line, and nor is anything in white.
    """
    import pypdfium2.raw as pdfium_c

    lines = []
    for shape in page.get_objects(filter=[pdfium_c.FPDF_PAGEOBJ_PATH]):
        fill, stroke = ctypes.c_int(), ctypes.c_int()
        pdfium_c.FPDFPath_GetDrawMode(shape.raw, fill, stroke)
        stroked = stroke.value and _shows(
            pdfium_c.FPDFPageObj_GetStrokeColor, shape
        )
        filled = fill.value and _shows(
            pdfium_c.FPDFPageObj_GetFillColor, shape
        )
        if not stroked and not filled:
            continue
        for outline in _outlines(shape):
            parts = [outline] if filled else []
            if stroked:
                parts.extend(pairwise(outline))
            for points in parts:
                xs, ys = zip(*points, strict=True)
                left, right = min(xs), max(xs)
                bottom, top = min(ys), max(ys)
                if min(right - left, top - bottom) <= _LINE_THICKNESS:
                    lines.append((left, bottom, right, top))
    return lines


def _longest_run(lines, start, end):
    """How much of the way from *start* to *end* the best-covered row of
    *lines* runs, as a share. Each line is (position, from, to), and lines at
    one position, such as the borders of cells side by side, count together."""
    best = 0.0
    rows = []
    for line in sorted(lines):
        if rows and line[0] - rows[-1][0][0] <= _LINE_THICKNESS:
            rows[-1].append(line)
        else:
            rows.append([line])
    for row in rows:
        covered, reached = 0.0, start
        for _, line_start, line_end in sorted(row, key=lambda line: line[1]):
            line_start, line_end = max(line_start, reached), min(line_end, end)
            if line_end > line_start:
                covered += line_end - line_start
                reached = line_end
        best = max(best, covered)
    return best / (end - start) if end > start else 0.0


def _has_borders(box, lines):
    """True when *lines* rule the table in *box* both across and down.

    Lines one way only are something else: rules between rows, or words
    underlined.
    """
    left, bottom, right, top = box
    across, down = [], []
    for line_left, line_bottom, line_right, line_top in lines:
        if (
            line_right < left - _BORDER_MARGIN
            or line_left > right + _BORDER_MARGIN
            or line_top < bottom - _BORDER_MARGIN
            or line_bottom > top + _BORDER_MARGIN
        ):
            continue
        if line_right - line_left > line_top - line_bottom:
            across.append((line_bottom, line_left, line_right))
        else:
            down.append((line_left, line_bottom, line_top))
    return (
        _longest_run(across, left, right) >= _BORDER_SHARE
        and _longest_run(down, bottom, top) >= _BORDER_SHARE
    )


class _TextLayer:
    """The characters pdfium reads from each page, with their positions.

    It notes every character a box takes (see lines_in), so the characters no
    box took can be found afterwards (see unclaimed_chars).
    """

    def __init__(self, pdf):
        self._pdf = pdf
        self._pages = {}
        self._claimed = {}
        self._lines = {}

    def chars(self, page_no):
        """Characters on 1-based page *page_no*, in the order the PDF has them."""
        if page_no not in self._pages:
            import pypdfium2.raw as pdfium_c

            textpage = self._pdf[page_no - 1].get_textpage()
            chars = []
            for index in range(textpage.count_chars()):
                code = pdfium_c.FPDFText_GetUnicode(textpage.raw, index)
                text = chr(code) if code else ""
                # pdfium marks line ends with "\r\n" of its own. Lines are
                # found from positions instead (see lines_in), because the
                # text of one table cell is interleaved with its neighbours'.
                if not text or text in "\r\n":
                    continue
                left, bottom, right, top = textpage.get_charbox(
                    index, loose=True
                )
                generated = (
                    pdfium_c.FPDFText_IsGenerated(textpage.raw, index) == 1
                )
                chars.append(_Char(text, left, bottom, right, top, generated))
            self._pages[page_no] = chars
        return self._pages[page_no]

    def right_margin(self, page_no):
        """Where the page's text column ends: as far right as any text on
        the page reaches, or the page's width less its left margin, whichever
        is further. The second holds when nothing on the page runs full width,
        since margins are usually even."""
        inked = [c for c in self.chars(page_no) if not c.text.isspace()]
        if not inked:
            return 0.0
        width = self._pdf[page_no - 1].get_width()
        return max(
            max(c.right for c in inked),
            width - min(c.left for c in inked),
        )

    def drawn_lines(self, page_no):
        """The straight lines drawn on 1-based page *page_no*, or none when
        they can't be read: they only decide how a table looks."""
        if page_no not in self._lines:
            try:
                self._lines[page_no] = _drawn_lines(self._pdf[page_no - 1])
            except Exception as e:
                logger.warning(
                    "Couldn't read the lines drawn on page %d of a PDF (%s).",
                    page_no,
                    type(e).__name__,
                )
                self._lines[page_no] = []
        return self._lines[page_no]

    def ink(self):
        """Every character the PDF's text layer holds, spaces aside, counted."""
        return _ink(
            char.text
            for page_no in range(1, len(self._pdf) + 1)
            for char in self.chars(page_no)
            if not char.generated
        )

    def has_text(self):
        return any(
            not char.text.isspace()
            for page_no in range(1, len(self._pdf) + 1)
            for char in self.chars(page_no)
        )

    def lines_in(self, page_no, left, bottom, right, top):
        """The lines of text whose characters sit inside the box, top to bottom.

        A letter counts when its centre is inside, or when it touches a letter
        that counts. A space counts when the character before it does: it is
        that word's space. Docling's boxes end at a line's last letter,
        sometimes part-way through it, so without these a cut word would lose
        its last letter, and the space ending a wrapped line would be lost,
        making a word wrap look like a word split mid-way.

        The characters it takes are noted as claimed.
        """

        def centre_inside(char):
            return (
                left - _BOX_TOLERANCE
                <= char.centre_x
                <= right + _BOX_TOLERANCE
                and bottom - _BOX_TOLERANCE
                <= char.centre_y
                <= top + _BOX_TOLERANCE
            )

        chars = self.chars(page_no)
        selected = [
            not char.text.isspace() and centre_inside(char) for char in chars
        ]
        # A word the box cuts through belongs to it whole: a letter touching
        # a selected one on the same line joins it, forwards and backwards.
        for index in range(1, len(chars)):
            if selected[index - 1] and _touching(
                chars[index - 1], chars[index]
            ):
                selected[index] = True
        for index in range(len(chars) - 2, -1, -1):
            if selected[index + 1] and _touching(
                chars[index], chars[index + 1]
            ):
                selected[index] = True
        # A space belongs to the character before it.
        for index, char in enumerate(chars):
            if char.text.isspace():
                selected[index] = index > 0 and selected[index - 1]
        claimed = self._claimed.setdefault(page_no, set())
        claimed.update(index for index, keep in enumerate(selected) if keep)
        return _group_lines(
            char for char, keep in zip(chars, selected, strict=True) if keep
        )

    def unclaimed_chars(self, page_no):
        """Characters on the page no box has taken so far, in the PDF's order."""
        claimed = self._claimed.get(page_no, set())
        return [
            char
            for index, char in enumerate(self.chars(page_no))
            if index not in claimed
        ]


def _group_lines(chars):
    """*chars*, in the PDF's order, as lines."""
    lines, current = [], []
    for char in chars:
        if current and not _same_line(current[-1], char):
            lines.append(_make_line(current))
            current = []
        current.append(char)
    if current:
        lines.append(_make_line(current))
    return lines


def _ink(texts):
    """The characters of *texts*, spaces aside, counted.

    A hyphen pdfium found at a line's end counts as the hyphen it becomes.
    """
    ink = Counter()
    for text in texts:
        for hyphen in _LINE_END_HYPHENS:
            text = text.replace(hyphen, "-")
        ink.update(char for char in text if not char.isspace())
    return ink


def _touching(left_char, right_char):
    """True when two letters run on from one another on one line, as in a word."""
    return (
        not left_char.text.isspace()
        and not right_char.text.isspace()
        and _same_line(left_char, right_char)
        and abs(right_char.left - left_char.right) < _BOX_TOLERANCE
    )


def _same_line(previous, char):
    height = max(previous.top - previous.bottom, char.top - char.bottom, 1.0)
    return abs(previous.centre_y - char.centre_y) < height / 2


def _make_line(chars):
    # A space pdfium added after a line's last word, before the next cell's
    # text on the same baseline, would read as the space a word wrap keeps.
    # It ends a table cell's line where a page break cut the cell.
    made_from = tuple(chars)
    while len(chars) > 1 and chars[-1].generated and chars[-1].text.isspace():
        chars = chars[:-1]
    text = "".join(char.text for char in chars)
    inked = [char for char in chars if not char.text.isspace()] or chars
    return _Line(
        text=text,
        left=min(char.left for char in inked),
        right=max(char.right for char in inked),
        height=median(char.top - char.bottom for char in inked),
        top=max(char.top for char in inked),
        bottom=min(char.bottom for char in inked),
        chars=made_from,
    )


def _keeps_wrap_spaces(line_groups):
    """
    True when this PDF's text layer keeps the space at a word wrap.

    Generators differ. Some (the report software we've seen) keep the space
    that ended a line, so a line ending without one was split mid-word.
    Others (browsers, WeasyPrint, LaTeX) drop it at every wrap, and there a
    missing space means nothing. Only the first kind can be repaired.
    """
    with_space = total = 0
    for lines in line_groups:
        for line in lines[:-1]:
            total += 1
            if line.text[-1:].isspace():
                with_space += 1
    return (
        with_space >= _WRAP_SPACES_MIN
        and with_space >= _WRAP_SPACES_SHARE * total
    )


def _join_lines(lines, right_edge, wrap_spaces):
    """
    The text of *lines* as one line, the way it reads.

    A line ending in a hyphen joins the next with the hyphen kept. In a PDF
    that keeps spaces at word wraps, a line that reaches *right_edge* without
    ending in a space was split mid-word, so it joins the next directly.
    Every other line break is a space.
    """
    text = ""
    previous = None
    for line in lines:
        if previous is None:
            text = line.text
        elif text.endswith(_LINE_END_HYPHENS):
            text = text[:-1] + "-" + line.text
        elif text[-1:].isspace():
            text += line.text
        elif (
            wrap_spaces
            and previous.right >= right_edge - 2 * previous.char_width
        ):
            text += line.text
        else:
            text += " " + line.text
        previous = line
    for hyphen in _LINE_END_HYPHENS:
        text = text.replace(hyphen, "-")
    return " ".join(text.split())


def _bottom_left_box(layout, page_no, bbox):
    """(left, bottom, right, top) in PDF coordinates, as pdfium uses them."""
    height = layout.pages[page_no].size.height
    box = bbox.to_bottom_left_origin(height)
    return box.l, box.b, box.r, box.t


@dataclass
class _Layout:
    """Docling's layout of the whole PDF, put together from its chunks."""

    pages: dict  # Docling's pages, by 1-based page number
    body: list  # items in reading order
    other: list  # items outside the body: page headers and footers


@dataclass(frozen=True)
class _Segment:
    """The part of a heading or paragraph on one page."""

    page_no: int
    lines: list


@dataclass
class _Text:
    """A heading or paragraph: a segment for each page it appears on."""

    kind: str
    level: int | None
    segments: list
    fallback: str


@dataclass
class _Cell:
    row: int
    col: int
    colspan: int
    rowspan: int
    end_col: int
    continuation: bool
    lines: list
    fallback: str
    left: float | None


@dataclass
class _Table:
    rows: list  # rows of _Cell, continuations included, as Docling's grid has them
    page_no: int
    last_page_no: int  # differs from page_no once a continuation is merged in
    box: tuple  # (left, bottom, right, top) on page_no


def _read_text(item, layout, layer):
    segments = []
    for prov in item.prov:
        box = _bottom_left_box(layout, prov.page_no, prov.bbox)
        segments.append(
            _Segment(prov.page_no, layer.lines_in(prov.page_no, *box))
        )
    label = item.label.value
    is_heading = label in ("title", "section_header")
    return _Text(
        kind="heading" if is_heading else "paragraph",
        level=None,  # set from its size once the body text's is known
        segments=segments,
        fallback=item.text or "",
    )


def _read_table(item, layout, layer):
    page_no = item.prov[0].page_no
    rows = []
    for row_index, grid_row in enumerate(item.data.grid):
        row = []
        for col_index, cell in enumerate(grid_row):
            continuation = (
                cell.start_row_offset_idx != row_index
                or cell.start_col_offset_idx != col_index
            )
            lines, left = [], None
            if not continuation and cell.bbox is not None:
                box = _bottom_left_box(layout, page_no, cell.bbox)
                lines = layer.lines_in(page_no, *box)
                left = box[0]
            row.append(
                _Cell(
                    row=row_index,
                    col=col_index,
                    colspan=cell.end_col_offset_idx
                    - cell.start_col_offset_idx,
                    rowspan=cell.end_row_offset_idx
                    - cell.start_row_offset_idx,
                    end_col=cell.end_col_offset_idx,
                    continuation=continuation,
                    lines=lines,
                    fallback=" ".join((cell.text or "").split()),
                    left=left,
                )
            )
        rows.append(row)
    return _Table(
        rows=rows,
        page_no=page_no,
        last_page_no=page_no,
        box=_bottom_left_box(layout, page_no, item.prov[0].bbox),
    )


def _normalise(text):
    return " ".join((text or "").split()).casefold()


def _at_page_edge(layout, prov):
    """True when *prov* sits in the band along its page's top or bottom."""
    height = layout.pages[prov.page_no].size.height
    _, bottom, _, top = _bottom_left_box(layout, prov.page_no, prov.bbox)
    band = height * _PAGE_EDGE_BAND
    return top >= height - band or bottom <= band


def _is_outermost(layout, prov):
    """True when no text on the page is above *prov*, or none is below it.
    Pictures don't count: a header can sit under a logo."""
    _, bottom, _, top = _bottom_left_box(layout, prov.page_no, prov.bbox)
    boxes = [
        _bottom_left_box(layout, other.page_no, other.bbox)
        for item in [*layout.body, *layout.other]
        if item.label.value not in ("picture", "chart")
        for other in getattr(item, "prov", None) or []
        if other is not prov and other.page_no == prov.page_no
    ]
    return not any(
        box_bottom >= top - _BOX_TOLERANCE for _, box_bottom, _, _ in boxes
    ) or not any(
        box_top <= bottom + _BOX_TOLERANCE for _, _, _, box_top in boxes
    )


def _running_furniture(layout):
    """
    Texts in the body that are really running headers or footers.

    Docling marks a running header as one on some pages and reads it as a
    heading or paragraph on others, which put a page's protective marking in
    the middle of the text. A body item at a page's top or bottom edge is
    furniture when it repeats something Docling did mark as furniture, or
    when it's the outermost text on more than half of the PDF's pages. Less
    isn't enough: a label or a stock sentence can fall at the edge of two
    pages by chance, and text left out here is never reviewed.
    """
    from docling_core.types.doc import ContentLayer

    marked = {
        _normalise(item.text)
        for item in layout.other
        if item.content_layer == ContentLayer.FURNITURE
        and getattr(item, "text", None)
    }
    pages_at_edge = {}
    for item in layout.body:
        if getattr(item, "text", None) and item.prov:
            prov = item.prov[0]
            if _at_page_edge(layout, prov):
                pages = pages_at_edge.setdefault(_normalise(item.text), set())
                if _is_outermost(layout, prov):
                    pages.add(prov.page_no)
    return {
        text
        for text, pages in pages_at_edge.items()
        if text in marked
        or (len(pages) > 1 and len(pages) * 2 > len(layout.pages))
    }


def _text_in_item(item, layout, layer):
    """The text-layer lines inside each of *item*'s boxes."""
    return [
        line.text
        for prov in item.prov
        for line in layer.lines_in(
            prov.page_no, *_bottom_left_box(layout, prov.page_no, prov.bbox)
        )
    ]


def _read_layout(layout, layer):
    """
    Docling's body items, in reading order, with their text-layer lines.

    Returns (blocks, set_aside): *set_aside* is the text left out on purpose
    (page headers and footers, pictures), which the coverage check counts as
    accounted for.
    """
    set_aside = []
    for item in layout.other:
        if getattr(item, "prov", None):
            set_aside.extend(_text_in_item(item, layout, layer))

    furniture = _running_furniture(layout)
    blocks = []
    for item in layout.body:
        label = item.label.value
        if label == "table":
            blocks.append(_read_table(item, layout, layer))
        elif label in _DROPPED_LABELS:
            if item.prov:
                set_aside.extend(_text_in_item(item, layout, layer))
        elif getattr(item, "text", None) is not None and item.prov:
            if _normalise(item.text) in furniture and _at_page_edge(
                layout, item.prov[0]
            ):
                set_aside.extend(_text_in_item(item, layout, layer))
                continue
            blocks.append(_read_text(item, layout, layer))
    return blocks, set_aside


def _owners(table):
    """The cell holding the text at each (row, col): itself, or the one a
    span starts from."""
    owners = {}
    for row in table.rows:
        for cell in row:
            if cell.continuation:
                continue
            for row_index in range(cell.row, cell.row + cell.rowspan):
                for col in range(cell.col, cell.end_col):
                    owners.setdefault((row_index, col), cell)
    return owners


def _row_tops(table):
    """Where each row starts: the top of its first line, by row index.

    Taken from the column with the most rows of exactly one line (a type or
    time column, say), since a tall column's first line may be one that
    belongs to the row above. A row with nothing in that column takes the
    middle of its other cells' tops. A row with no lines has no top.
    """

    def single(cell):
        return cell.rowspan == 1 and cell.colspan == 1 and len(cell.lines) == 1

    starting = [
        [cell for cell in row if not cell.continuation and cell.lines]
        for row in table.rows
    ]
    counts = Counter(
        cell.col for cells in starting for cell in cells if single(cell)
    )
    anchor = (
        min(counts, key=lambda col: (-counts[col], col)) if counts else None
    )
    tops = {}
    for row_index, cells in enumerate(starting):
        own = [cell for cell in cells if cell.col == anchor]
        if own:
            tops[row_index] = max(line.top for line in own[0].lines)
        elif cells:
            tops[row_index] = median(
                max(line.top for line in cell.lines) for cell in cells
            )
    return tops


def _row_at(row_tops, line):
    """The row whose top is the nearest at or above *line*, or None."""
    reach = line.top - _ROW_TOP_TOLERANCE * line.height
    above = [(top, row) for row, top in row_tops.items() if top >= reach]
    return min(above)[1] if above else None


def _col_starts(table):
    """Where each column starts: the leftmost of its own cells' boxes."""
    starts = {}
    for row in table.rows:
        for cell in row:
            if cell.continuation or cell.colspan != 1 or cell.left is None:
                continue
            starts[cell.col] = min(starts.get(cell.col, cell.left), cell.left)
    return starts


def _col_at(starts, x):
    """The column that *x* falls in: the last to start at or before it."""
    started = [
        col for col, start in starts.items() if start <= x + _BOX_TOLERANCE
    ]
    if not started:
        return min(starts, key=starts.get)
    return max(started, key=starts.get)


def _top_down(lines):
    return sorted(lines, key=lambda line: -line.top)


def _place_missed_text(table, layer, owners, row_tops):
    """
    Put text-layer lines inside *table*'s box that no box took into their cell.

    Docling's table model can leave out lines of a tall cell in a table without
    borders. Each line goes in the column it falls in, by where the columns
    start, and the row whose top is nearest above it, among the cell's lines
    from top to bottom. A line in no row, or a table with a column whose start
    isn't known, stays out, and the coverage check sees it.
    """
    starts = _col_starts(table)
    if len(starts) < len(table.rows[0]) or not row_tops:
        return
    left, bottom, right, top = table.box
    by_col, col = {}, None
    for char in layer.unclaimed_chars(table.page_no):
        # A space goes where the character before it went.
        if not char.text.isspace():
            inside = (
                left - _BOX_TOLERANCE
                <= char.centre_x
                <= right + _BOX_TOLERANCE
                and bottom - _BOX_TOLERANCE
                <= char.centre_y
                <= top + _BOX_TOLERANCE
            )
            col = _col_at(starts, char.centre_x) if inside else None
        if col is not None:
            by_col.setdefault(col, []).append(char)
    for col, chars in by_col.items():
        for line in _group_lines(chars):
            row = _row_at(row_tops, line)
            cell = owners.get((row, col))
            if cell is not None:
                cell.lines = _top_down([*cell.lines, line])


def _move_slipped_lines(table, owners, row_tops):
    """
    Move a tall cell's last lines that Docling put in the row below back up.

    Lines at the top of a cell that sit above its row's top belong to the row
    above, in the same column, when they are nearer that cell's last line than
    the rest of their own cell. Without that test, a table whose cells are
    centred vertically would lose the top of every tall cell to the row
    above, since a tall cell there starts above its row's one-line cells.
    """
    for row in table.rows:
        for cell in row:
            if cell.continuation or cell.rowspan != 1 or not cell.lines:
                continue
            lines = _top_down(cell.lines)
            slipped, target = [], None
            for line in lines:
                row_index = _row_at(row_tops, line)
                if row_index is None or row_index >= cell.row:
                    break
                if target not in (None, row_index):
                    break
                target = row_index
                slipped.append(line)
            if not slipped:
                continue
            above = owners.get((target, cell.col))
            if above is None or (
                above.row,
                above.col,
                above.end_col,
                above.rowspan,
            ) != (target, cell.col, cell.end_col, 1):
                continue
            rest = lines[len(slipped) :]
            gap_up = (
                min(line.bottom for line in above.lines) - slipped[0].top
                if above.lines
                else float("inf")
            )
            gap_down = (
                slipped[-1].bottom - rest[0].top if rest else float("inf")
            )
            if gap_up > gap_down + _BOX_TOLERANCE:
                continue
            above.lines = _top_down([*above.lines, *slipped])
            cell.lines = rest


def _repair_tables(blocks, layer):
    """Put the text Docling's table model misplaced back in its cells.

    Runs once every box has taken its text, and before tables split across
    pages are merged, while each table is on one page.
    """
    for block in blocks:
        if not isinstance(block, _Table) or not block.rows:
            continue
        owners = _owners(block)
        row_tops = _row_tops(block)
        _place_missed_text(block, layer, owners, row_tops)
        _move_slipped_lines(block, owners, row_tops)


def _phrases_by_line(chars):
    """
    *chars*, in the PDF's order, as the page's lines from top to bottom, each
    a list of its phrases from left to right.

    A phrase is text with no wide space in it (_PHRASE_GAP), as a _Line. A
    label and the value beside it are on one line and are two phrases.
    """
    # Each character with the spaces that follow it, so a phrase keeps the
    # space that ended a wrapped line.
    letters = []
    for char in chars:
        if not char.text.isspace():
            letters.append([char])
        elif letters:
            letters[-1].append(char)

    lines = []
    for order, letter in sorted(
        enumerate(letters), key=lambda entry: -entry[1][0].centre_y
    ):
        if not lines or not _same_line(lines[-1][0][1][0], letter[0]):
            lines.append([])
        lines[-1].append((order, letter))

    phrases_by_line = []
    for line in lines:
        height = median(letter[0].top - letter[0].bottom for _, letter in line)
        phrases, right = [], None
        for order, letter in sorted(line, key=lambda entry: entry[1][0].left):
            if right is None or letter[0].left - right > _PHRASE_GAP * height:
                phrases.append([])
                right = letter[0].right
            phrases[-1].append((order, letter))
            right = max(right, letter[0].right)
        phrases_by_line.append(
            [
                _make_line(
                    [char for _, letter in sorted(phrase) for char in letter]
                )
                for phrase in phrases
            ]
        )
    return phrases_by_line


def _same_height(phrase, other):
    """True when two labels, or two lines of one, are in one size of font."""
    return (
        abs(phrase.height - other.height)
        <= _LABEL_HEIGHT_TOLERANCE * other.height
    )


def _is_label(phrases):
    return phrases[-1].text.rstrip().endswith(":")


@dataclass
class _LabelRow:
    """A row of a label/value block: a label, its value, and perhaps another
    label and value. Each cell is a list of phrases, top to bottom."""

    cells: list
    gap_above: float | None  # the space above it, or None at a page's top
    page_no: int
    last_page_no: int  # differs from page_no when a page break cuts a value
    # The rest of each value a page break cut, by column.
    overleaf: dict = field(default_factory=dict)

    def phrases(self):
        """Each (column, phrase) of the row, on both sides of a page break."""
        for cells in (enumerate(self.cells), self.overleaf.items()):
            for col, cell in cells:
                for phrase in cell:
                    yield col, phrase

    @property
    def width(self):
        """How many columns it fills, with one for a missing last value."""
        return len(self.cells) + len(self.cells) % 2

    @property
    def label_right(self):
        return max(phrase.right for phrase in self.cells[0])

    @property
    def value_left(self):
        """Where its first value starts, or None when it has none."""
        return self.starts().get(1)

    def starts(self):
        """Where each of its columns starts, leaving out missing values."""
        return {
            col: min(phrase.left for phrase in cell)
            for col, cell in enumerate(self.cells)
            if cell
        }


def _row_lines(lines, index):
    """How many of *lines* from *index* make one label/value row, or 0.

    The row's label is the leftmost phrases down to the first ending in a
    colon, all in one size of font. The row runs on to the next label, over
    the rest of its value. The value starts beside the label's first line, so
    a title above a label isn't taken for the start of it.
    """
    label_left = lines[index][0].left
    value_left, label_ended = None, False
    end = index
    while end < len(lines):
        first = lines[end][0]
        if end > index:
            above = lines[end - 1][0]
            if above.bottom - first.top > _ROW_LINE_GAP * first.height:
                break
        if abs(first.left - label_left) <= _COLUMN_TOLERANCE:
            if label_ended:
                break
            if not _same_height(first, lines[index][0]):
                return 0
            label_ended = _is_label([first])
            if len(lines[end]) > 1 and value_left is None:
                if end > index:
                    return 0
                value_left = lines[end][1].left
        elif not label_ended:
            return 0
        elif value_left is None or first.left < value_left - _COLUMN_TOLERANCE:
            # Not under the value: a value starts beside its label.
            break
        end += 1
    return end - index if label_ended else 0


def _read_label_row(lines, index, page_no):
    """The label/value row starting at *lines*[*index*], and how many lines it
    takes, or None when no row starts there."""
    count = _row_lines(lines, index)
    if not count:
        return None
    columns = []
    for phrase in sorted(
        (phrase for line in lines[index : index + count] for phrase in line),
        key=lambda phrase: phrase.left,
    ):
        if columns and phrase.left - columns[-1][0].left <= _COLUMN_TOLERANCE:
            columns[-1].append(phrase)
        else:
            columns.append([phrase])
    cells = []
    for column in map(_top_down, columns):
        # Columns alternate label, value. One where a label should be that
        # doesn't end in a colon is the rest of the value, past a wide space.
        if cells and len(cells) % 2 == 0 and not _is_label(column):
            cells[-1].extend(column)
        else:
            cells.append(column)
    gap_above = None
    if index:
        gap_above = (
            min(phrase.bottom for phrase in lines[index - 1])
            - lines[index][0].top
        )
    cells = [_top_down(cell) for cell in cells]
    return _LabelRow(cells, gap_above, page_no, page_no), count


def _with_missing_values(row, block):
    """
    *row* with an empty cell for each value it's missing, or None when it
    doesn't fit the columns of *block*, whose rows are next to it.

    On its own, a two-pair row with no first value looks like one pair: its
    second label sits where a value would. Where the columns start comes from
    the block's complete rows. The row must have both its labels, so a
    one-pair row next to a two-pair block isn't taken for one.
    """
    complete = [other.starts() for other in block if len(other.starts()) == 4]
    if not complete or row.overleaf:
        return None
    starts = {
        col: min(row_starts[col] for row_starts in complete)
        for col in range(4)
    }
    cells = [[], [], [], []]
    for _, phrase in row.phrases():
        cells[_col_at(starts, phrase.left)].append(phrase)
    if not all(cell and _is_label(_top_down(cell)) for cell in cells[::2]):
        return None
    filled = _LabelRow(
        [_top_down(cell) for cell in cells],
        row.gap_above,
        row.page_no,
        row.last_page_no,
    )
    if any(
        abs(left - starts[col]) > _COLUMN_TOLERANCE
        for col, left in filled.starts().items()
    ):
        return None
    return filled


def _belongs(row, block):
    """True when *row* carries on *block*, the rows directly above it.

    A heading, a bullet or a title line can end in a colon too. It differs
    from a label by running past where the values start, by its font, or by
    the space above it.
    """
    if row.width != block[0].width:
        return False
    label = block[0].cells[0][0]
    if not _same_height(row.cells[0][0], label):
        return False
    rows = [*block, row]
    value_lefts = [r.value_left for r in rows if r.value_left is not None]
    if value_lefts:
        if max(value_lefts) - min(value_lefts) > _COLUMN_TOLERANCE:
            return False
        if max(r.label_right for r in rows) > min(value_lefts):
            return False
    gaps = [r.gap_above for r in block[1:] if r.gap_above is not None]
    return (
        not gaps
        or row.gap_above is None
        or row.gap_above <= median(gaps) + _ROW_GAP_JUMP * label.height
    )


def _is_label_block(rows, item_of):
    """True when *rows* are a label/value block, not text that looks like one.

    A block has at least two labels, and values beside half of them or more. *item_of* gives the item each character came from. Two columns of
    ordinary text can look like a block too, but there an item runs down one
    side of it: over every row, or over several rows on each side. Docling
    does sometimes read the values of two neighbouring rows as one item, so
    less than that is still a block.
    """
    labels = sum(row.width // 2 for row in rows)
    values = sum(col % 2 for row in rows for col in row.starts())
    if labels < 2 or values * 2 < labels:
        return False
    rows_of, sides_of = {}, {}
    for index, row in enumerate(rows):
        for col, phrase in row.phrases():
            for char in phrase.chars:
                item = item_of[id(char)]
                rows_of.setdefault(item, set()).add(index)
                sides_of.setdefault(item, set()).add(col % 2)
    one_sided = [
        item
        for item in rows_of
        if len(rows_of[item]) > 1 and len(sides_of[item]) == 1
    ]
    return (
        not any(len(rows_of[item]) == len(rows) for item in one_sided)
        and len({side for item in one_sided for side in sides_of[item]}) < 2
    )


def _take_overleaf(row, lines, page_no):
    """Give *row*, the last on its page, the rest of its values from the top
    of *lines*, the next page's. Returns how many lines that took.

    Such a line has no label: it starts where one of the row's values does,
    in the same size of font.
    """
    starts = row.starts()
    taken = 0
    for line in lines:
        cols = [_col_at(starts, phrase.left) for phrase in line]
        if (
            abs(line[0].left - starts[cols[0]]) > _COLUMN_TOLERANCE
            or any(col % 2 == 0 for col in cols)
            or not _same_height(line[0], row.cells[cols[0]][-1])
        ):
            break
        if taken:
            above = lines[taken - 1][0]
            if above.bottom - line[0].top > _ROW_LINE_GAP * line[0].height:
                break
        for col, phrase in zip(cols, line, strict=True):
            row.overleaf.setdefault(col, []).append(phrase)
        taken += 1
        row.last_page_no = page_no
    return taken


def _rows_missing_values_above(row, above):
    """The start of a new block: *row*, after any rows at the end of *above*
    that turn out to be its own with values missing, which move over."""
    block = [row]
    while above:
        filled = _with_missing_values(above[-1], block)
        if filled is None or not _belongs(row, [filled]):
            break
        block.insert(0, filled)
        above.pop()
    return block


def _label_blocks(lines_by_page, item_of):
    """
    The label/value blocks among *lines_by_page*, each page's lines by its
    number, each a list of rows.

    A block at the foot of a page carries on at the top of the next, so a
    block with one row over the page is still whole.
    """
    candidates, open_block = [], False
    for page_no, lines in sorted(lines_by_page.items()):
        index = 0
        if open_block and candidates[-1][-1].last_page_no == page_no - 1:
            index = _take_overleaf(candidates[-1][-1], lines, page_no)
        else:
            open_block = False
        while index < len(lines):
            read = _read_label_row(lines, index, page_no)
            if read is None:
                open_block = False
                index += 1
                continue
            row, count = read
            above = candidates[-1] if open_block else []
            filled = _with_missing_values(row, above)
            if filled is not None and _belongs(filled, above):
                above.append(filled)
            elif above and _belongs(row, above):
                above.append(row)
            else:
                candidates.append(_rows_missing_values_above(row, above))
            open_block = True
            index += count
    return [
        rows for rows in candidates if rows and _is_label_block(rows, item_of)
    ]


def _label_table(rows):
    """A label/value block's *rows* as a table, each phrase a line of its cell."""

    def make_cell(row_index, col, row):
        lines = []
        for phrases in (
            row.cells[col] if col < len(row.cells) else [],
            row.overleaf.get(col, []),
        ):
            for _, together in groupby(phrases, key=lambda phrase: phrase.top):
                # Phrases on one line of a value, with a wide space between.
                together = sorted(together, key=lambda phrase: phrase.left)
                lines.append(
                    _make_line([char for p in together for char in p.chars])
                )
        return _Cell(
            row=row_index,
            col=col,
            colspan=1,
            rowspan=1,
            end_col=col + 1,
            continuation=False,
            lines=lines,
            fallback="",
            left=min((line.left for line in lines), default=None),
        )

    first_page = [
        phrase
        for row in rows
        if row.page_no == rows[0].page_no
        for cell in row.cells
        for phrase in cell
    ]
    return _Table(
        rows=[
            [make_cell(index, col, row) for col in range(row.width)]
            for index, row in enumerate(rows)
        ],
        page_no=rows[0].page_no,
        last_page_no=rows[-1].last_page_no,
        box=(
            min(phrase.left for phrase in first_page),
            min(phrase.bottom for phrase in first_page),
            max(phrase.right for phrase in first_page),
            max(phrase.top for phrase in first_page),
        ),
    )


def _find_label_tables(texts, layer):
    """The table each character of *texts* belongs in, by the character's id,
    for the characters of a label/value block."""
    item_of, pages = {}, set()
    for item, text in enumerate(texts):
        for segment in text.segments:
            pages.add(segment.page_no)
            for line in segment.lines:
                for char in line.chars:
                    item_of.setdefault(id(char), item)
    lines_by_page = {}
    for page_no in pages:
        chars = [char for char in layer.chars(page_no) if id(char) in item_of]
        lines_by_page[page_no] = _phrases_by_line(chars)
    table_of = {}
    for rows in _label_blocks(lines_by_page, item_of):
        table = _label_table(rows)
        for row in rows:
            for _, phrase in row.phrases():
                for char in phrase.chars:
                    table_of[id(char)] = table
    return table_of


def _split_at_tables(text, table_of):
    """*text* as the pieces a label/value block leaves of it, in order: its
    tables, and the lines before, between and after them as paragraphs."""
    pieces = []
    for segment in text.segments:
        for line in segment.lines:
            for table, chars in groupby(
                line.chars, key=lambda char: table_of.get(id(char))
            ):
                chars = list(chars)
                if table is not None:
                    if not pieces or pieces[-1] is not table:
                        pieces.append(table)
                    continue
                if all(char.text.isspace() for char in chars):
                    continue
                if not pieces or isinstance(pieces[-1], _Table):
                    pieces.append(_Text("paragraph", None, [], ""))
                segments = pieces[-1].segments
                if not segments or segments[-1].page_no != segment.page_no:
                    segments.append(_Segment(segment.page_no, []))
                segments[-1].lines.append(_make_line(chars))
    return pieces


def _rebuild_label_tables(blocks, layer):
    """
    Put a table in place of each block of labels and values without borders.

    Docling reads such a block (*Author:* beside a name, *Report time:* beside
    a time) as text: one paragraph for the lot, or one for each label and each
    value. The table is found from where the text sits on the page, and goes
    where the first item it takes text from was. An item only partly in the
    block keeps its other lines.

    Only text items are looked at, and only those with no table between them,
    so a table Docling did find is never part of a block.
    """
    rebuilt = []
    for is_text, run in groupby(
        blocks, key=lambda block: isinstance(block, _Text)
    ):
        run = list(run)
        table_of = _find_label_tables(run, layer) if is_text else {}
        if not table_of:
            rebuilt.extend(run)
            continue
        placed = set()
        for text in run:
            if not any(
                id(char) in table_of
                for segment in text.segments
                for line in segment.lines
                for char in line.chars
            ):
                rebuilt.append(text)
                continue
            for piece in _split_at_tables(text, table_of):
                if isinstance(piece, _Table):
                    if id(piece) in placed:
                        continue
                    placed.add(id(piece))
                rebuilt.append(piece)
    return rebuilt


def _set_heading_levels(blocks):
    """Level each heading by its text's size against the body text's.

    A PDF has no paragraph styles, so Docling judges headings by their look,
    and calls a short bold line followed by text a section header. Word only
    calls a paragraph a heading when it has a heading style, and a report's
    labels in bold at the body text's size are Normal paragraphs there. So a
    "heading" no larger than the body text is a paragraph here too.

    Body text is the commonest line height among paragraphs (or, with none,
    among all lines). A heading with no text-layer lines keeps level 3.
    """
    paragraph_heights = [
        line.height
        for block in blocks
        if isinstance(block, _Text) and block.kind == "paragraph"
        for segment in block.segments
        for line in segment.lines
    ]
    heights = paragraph_heights or [
        line.height for lines in _line_groups(blocks) for line in lines
    ]
    body = median(heights) if heights else 0.0
    for block in blocks:
        if not isinstance(block, _Text) or block.kind != "heading":
            continue
        own = [line.height for seg in block.segments for line in seg.lines]
        if not own or not body:
            block.level = 3
            continue
        ratio = max(own) / body
        block.level = next(
            (level for floor, level in _HEADING_SIZE_LEVELS if ratio >= floor),
            None,
        )
        if block.level is None:
            block.kind = "paragraph"


def _cell_preview(cell):
    """A cell's text, roughly, for comparing cells before lines are joined."""
    if cell.continuation:
        return ""
    return _normalise(
        " ".join(line.text for line in cell.lines) or cell.fallback
    )


def _is_split_row(row, other_rows):
    """
    True when *row*, at the top of a page, is the rest of a row the page
    break cut.

    Either its first cell is empty, or it has an empty cell in a column that
    every other row fills (a "Link" or "Type" column, say). The first test
    alone misses a row whose first cell itself ran over the page.
    """
    texts = [_cell_preview(cell) for cell in row]
    if not texts[0] and not row[0].continuation:
        return True
    for col, cell in enumerate(row):
        if cell.continuation or texts[col]:
            continue
        if other_rows and all(
            _cell_preview(other[col]) for other in other_rows
        ):
            return True
    return False


def _origin_cell(row, col):
    """The cell holding the text at *col*: itself, or the one a span starts from."""
    while col > 0 and row[col].continuation:
        col -= 1
    return row[col]


def _join_split_row(row, rest):
    """Add each cell of *rest*, the part on the next page, to *row*'s cell.

    Lines, not text, are joined, so a word or date cut by the page break is
    rejoined by the same rule as one wrapped within a page.
    """
    for col, cell in enumerate(rest):
        if cell.continuation:
            continue
        target = _origin_cell(row, col)
        if cell.lines:
            target.lines = target.lines + cell.lines
        elif cell.fallback and not target.lines:
            target.fallback = " ".join(
                filter(None, [target.fallback, cell.fallback])
            )


def _is_label_value(table):
    """True when *table*'s first column is labels, False when it's anything
    else, and None when it's empty: the rest of a value a page break cut."""
    firsts = [_cell_preview(row[0]) for row in table.rows]
    firsts = [first for first in firsts if first]
    if not firsts:
        return None
    return sum(first.endswith(":") for first in firsts) * 2 > len(firsts)


def _continues(table, following):
    """True when *following* carries on *table* on the next page. A table of
    labels and values is only carried on by another."""
    if following.page_no != table.last_page_no + 1 or len(
        following.rows[0]
    ) != len(table.rows[0]):
        return False
    kinds = {_is_label_value(table), _is_label_value(following)}
    return None in kinds or len(kinds) == 1


def _append_continuation(table, following):
    """Add *following*'s rows to *table*. Returns the text of a repeated
    header row it leaves out."""
    rows = list(following.rows)
    first = [_cell_preview(cell) for cell in table.rows[0]]
    set_aside = []
    if rows and [_cell_preview(cell) for cell in rows[0]] == first:
        # The header row, repeated on the new page.
        set_aside = [line.text for cell in rows[0] for line in cell.lines]
        rows = rows[1:]
    # In a table of labels and values, a row with its own label is a new row,
    # however empty, unless it's the end of a label the page break cut.
    new_label = (
        rows
        and _is_label_value(table)
        and _cell_preview(rows[0][0])
        and _cell_preview(table.rows[-1][0]).endswith(":")
    )
    if (
        rows
        and not new_label
        and _is_split_row(rows[0], table.rows + rows[1:])
    ):
        _join_split_row(table.rows[-1], rows[0])
        rows = rows[1:]
    for row in rows:
        index = len(table.rows)
        for cell in row:
            cell.row = index
        table.rows.append(row)
    table.last_page_no = following.last_page_no
    return set_aside


def _merge_page_split_tables(blocks):
    """
    Join each table that runs over a page break back into one.

    Docling reads one table per page. A table directly after another, on the
    next page and as wide, carries it on: its first row is dropped when it
    repeats the header, and a row the page break cut is joined back together.
    A table with anything between it and the last, or of another width, is a
    table of its own.
    """
    merged, set_aside = [], []
    for block in blocks:
        previous = merged[-1] if merged else None
        if (
            isinstance(block, _Table)
            and isinstance(previous, _Table)
            and block.rows
            and previous.rows
            and _continues(previous, block)
        ):
            set_aside.extend(_append_continuation(previous, block))
        else:
            merged.append(block)
    return merged, set_aside


def _line_groups(blocks):
    for block in blocks:
        if isinstance(block, _Table):
            for row in block.rows:
                for cell in row:
                    yield cell.lines
        else:
            for segment in block.segments:
                yield segment.lines


def _text_of(block, wrap_spaces, layer):
    """A heading's or paragraph's text.

    Its lines wrap at the page's right margin, not at its own widest line:
    measured against itself, a short paragraph's first line would always look
    full, and a line ended on purpose would read as a split word.
    """
    parts = [
        _join_lines(
            segment.lines, layer.right_margin(segment.page_no), wrap_spaces
        )
        for segment in block.segments
    ]
    text = " ".join(part for part in parts if part)
    return text or " ".join(block.fallback.split())


def _cell_texts(table, wrap_spaces):
    """Each cell's text, keyed by (row, col).

    A cell's right edge is the furthest any cell ending at the same column
    reaches, not its own text's: a cell's box is only as wide as its text, so
    only the column shows how far a line can go before it wraps.
    """
    edges = {}
    for row in table.rows:
        for cell in row:
            for line in cell.lines:
                edges[cell.end_col] = max(
                    edges.get(cell.end_col, 0.0), line.right
                )
    texts = {}
    for row in table.rows:
        for cell in row:
            if cell.continuation:
                continue
            text = _join_lines(
                cell.lines, edges.get(cell.end_col, 0.0), wrap_spaces
            )
            texts[(cell.row, cell.col)] = text if cell.lines else cell.fallback
    return texts


def _col_widths(table):
    """Each column's share of the table's width, in percent, from where its cells start."""
    cells = [cell for row in table.rows for cell in row]
    if not cells:
        return []
    num_cols = max(cell.end_col for cell in cells)
    starts = {}
    for cell in cells:
        if cell.left is not None and not cell.continuation:
            starts[cell.col] = min(starts.get(cell.col, cell.left), cell.left)
    right = max(
        (line.right for cell in cells for line in cell.lines), default=None
    )
    if right is None or any(col not in starts for col in range(num_cols)):
        return []
    edges = [starts[col] for col in range(num_cols)] + [right]
    total = edges[-1] - edges[0]
    if total <= 0:
        return []
    return [
        round((edges[col + 1] - edges[col]) / total * 100, 2)
        for col in range(num_cols)
    ]


def _write_table(table, table_index, cursor, wrap_spaces, has_borders):
    """Lay *table* out in the Word walker's shape at the cursor."""
    cell_style = (
        _BORDERED_CELL_STYLE if has_borders else _BORDERLESS_CELL_STYLE
    )
    texts = _cell_texts(table, wrap_spaces)
    position = cursor.position
    cells, text_rows = [], []
    html = ['<table style="border-collapse: collapse; width: 100%;">']
    for row in table.rows:
        row_texts = []
        html.append("<tr>")
        for cell in row:
            if cell.continuation:
                cells.append(
                    {
                        "row": cell.row,
                        "col": cell.col,
                        "text": "",
                        "start": position,
                        "end": position,
                        "style": "",
                        "bgColor": None,
                        "runs": [],
                        "colspan": cell.colspan,
                        "rowspan": cell.rowspan,
                        "isMergedContinuation": True,
                    }
                )
                continue
            text = texts[(cell.row, cell.col)]
            start, end = position, position + len(text)
            position = end + 1
            row_texts.append(text)
            cells.append(
                {
                    "row": cell.row,
                    "col": cell.col,
                    "text": text,
                    "start": start,
                    "end": end,
                    "style": cell_style,
                    "bgColor": None,
                    "runs": [{"text": text, "style": None}] if text else [],
                    "colspan": cell.colspan,
                    "rowspan": cell.rowspan,
                    "isMergedContinuation": False,
                }
            )
            span_attrs = ""
            if cell.colspan > 1:
                span_attrs += f' colspan="{cell.colspan}"'
            if cell.rowspan > 1:
                span_attrs += f' rowspan="{cell.rowspan}"'
            html.append(
                f'<td{span_attrs} style="{cell_style}">{html_escape(text)}</td>'
            )
        html.append("</tr>")
        if row_texts:
            text_rows.append("\t".join(row_texts))
    html.append("</table>")

    table_text = "\n".join(text_rows)
    start, end = cursor.consume(table_text)
    table_data = {
        "id": table_index,
        "html": "".join(html),
        "text": table_text,
        "cells": cells,
        "hasBorders": has_borders,
        "colWidths": _col_widths(table),
        "ner_start": start,
        "ner_end": end,
    }
    element = {
        "type": "table",
        "table_id": table_index,
        "start": start,
        "end": end,
    }
    return table_data, element


def _build_structure(layout, layer):
    blocks, set_aside = _read_layout(layout, layer)
    _repair_tables(blocks, layer)
    # Before label/value blocks become tables: their text is body text, which
    # headings are measured against.
    _set_heading_levels(blocks)
    blocks = _rebuild_label_tables(blocks, layer)
    blocks, repeated_headers = _merge_page_split_tables(blocks)
    set_aside.extend(repeated_headers)
    wrap_spaces = _keeps_wrap_spaces(_line_groups(blocks))

    cursor = _PositionCursor()
    elements, tables = [], []
    for block in blocks:
        if isinstance(block, _Table):
            # A table over a page break is judged by its first page.
            has_borders = _has_borders(
                block.box, layer.drawn_lines(block.page_no)
            )
            table_data, element = _write_table(
                block, len(tables), cursor, wrap_spaces, has_borders
            )
            tables.append(table_data)
            elements.append(element)
            continue
        text = _text_of(block, wrap_spaces, layer)
        if not text:
            continue
        start, end = cursor.consume(text)
        elements.append(
            {
                "type": block.kind,
                "level": block.level,
                "text": text,
                "start": start,
                "end": end,
            }
        )
    return elements, tables, cursor.build_full_text(), set_aside


def _missing_ink(layer, full_text, set_aside):
    """(characters of the text layer the extraction lost, characters in all).

    Characters are compared as counts, spaces aside, so how lines and words
    were joined doesn't matter: only text that went nowhere counts as lost.
    """
    reference = layer.ink()
    missing = reference - _ink([full_text, *set_aside])
    return sum(missing.values()), sum(reference.values())


def _runs_on(last, first):
    """
    True when Docling would read *first*, the item after *last* on a later
    page, as the rest of the same paragraph.

    This is Docling's own rule (ReadingOrderPredictor.predict_merges), needed
    here for a paragraph cut by a chunk's end, whose halves Docling never sees
    together. It joins items in pairs, so one already joined isn't joined
    again. A page header or footer between the two keeps them apart, so
    *last* and *first* must be neighbours with every layer counted.
    """
    return (
        last is not None
        and last.label.value == first.label.value == "text"
        and last.parent.cref == first.parent.cref == "#/body"
        and len(last.prov) == 1
        and re.fullmatch(r".+[a-z,\-]\s*", last.text) is not None
        and re.fullmatch(r"\s*[a-z].+", first.text) is not None
    )


def _detect_layout(path, pages, is_cancelled=None):
    """Docling's layout of the PDF at *path*, which has *pages* pages.

    Docling's memory grows with the pages it converts at once, so it gets
    PDF_STRUCTURE_PAGE_CHUNK of them at a time. Only the items found are kept
    from each chunk. Page numbers are the PDF's own throughout.

    Returns None once *is_cancelled* returns True, which is checked before
    each chunk. Raises if any chunk can't be read.
    """
    from docling_core.types.doc import ContentLayer

    chunk = settings.PDF_STRUCTURE_PAGE_CHUNK
    layout = _Layout(pages={}, body=[], other=[])
    last = None
    for first_page in range(1, pages + 1, chunk):
        if is_cancelled is not None and is_cancelled():
            return None
        converter = PdfLayoutModelManager.get_instance().get_model()
        result = converter.convert(
            path, page_range=(first_page, min(first_page + chunk - 1, pages))
        )
        if result.status.value != "success":
            raise RuntimeError(f"layout detection ended {result.status.value}")
        layout.pages.update(result.document.pages)
        items = [
            item
            for item, _level in result.document.iterate_items(
                included_content_layers=set(ContentLayer)
            )
        ]
        if items and _runs_on(last, items[0]):
            rest = items.pop(0)
            last.text = f"{last.text} {rest.text}"
            last.prov.extend(rest.prov)
        for item in items:
            in_body = item.content_layer == ContentLayer.BODY
            (layout.body if in_body else layout.other).append(item)
        if items:
            last = items[-1]
    return layout


def _fall_back(name, pages, reason):
    """Log why a PDF is being read as plain text. *reason* never quotes it."""
    logger.warning(
        "Reading PDF %s (%d pages) as plain text: %s.", name, pages, reason
    )


def extract_pdf_structure(path, is_cancelled=None, on_issue=None):
    """Headings, paragraphs and tables of the PDF at *path*.

    Returns (elements, tables, full_text) in the shape the Word walker
    produces, or None when the PDF can't be read as structured: it has no text
    layer, it has more than PDF_STRUCTURE_MAX_PAGES pages, layout detection
    failed, or the structured text lost some of the PDF's text (see
    _MAX_MISSING_CHARS). The caller then reads its text with pypdf, as it did
    before PDFs had structure.

    Also returns None, without a warning, when *is_cancelled* (a no-argument
    callable) returns True between chunks of pages: the run's results are
    discarded, so the rest isn't converted.

    *on_issue* is told why a PDF can't be read as structured (see
    detection.issues), but not when it has no text layer, or when
    PDF_STRUCTURE_MAX_PAGES is 0: that turns layout detection off.
    """
    import pypdfium2

    def report(reason):
        if on_issue is not None:
            on_issue(IssueKind.PDF_READ_AS_TEXT, reason=reason.value)

    name = os.path.basename(path)
    try:
        pdf = pypdfium2.PdfDocument(path)
    except Exception as e:
        logger.warning("Couldn't open PDF %s (%s).", name, type(e).__name__)
        report(PlainTextReason.LAYOUT_FAILED)
        return None

    pages = len(pdf)
    try:
        layer = _TextLayer(pdf)
        if not layer.has_text():
            return None
        if pages > settings.PDF_STRUCTURE_MAX_PAGES:
            _fall_back(
                name,
                pages,
                "it is over PDF_STRUCTURE_MAX_PAGES "
                f"({settings.PDF_STRUCTURE_MAX_PAGES})",
            )
            if settings.PDF_STRUCTURE_MAX_PAGES:
                report(PlainTextReason.OVER_PAGE_LIMIT)
            return None
        layout = _detect_layout(path, pages, is_cancelled)
        if layout is None:
            return None
        elements, tables, full_text, set_aside = _build_structure(
            layout, layer
        )
        missing, total = _missing_ink(layer, full_text, set_aside)
    except Exception as e:
        # Only the exception's type: its message can quote the document.
        _fall_back(
            name, pages, f"layout detection failed ({type(e).__name__})"
        )
        report(PlainTextReason.LAYOUT_FAILED)
        return None
    finally:
        pdf.close()

    if missing > _MAX_MISSING_CHARS:
        _fall_back(
            name,
            pages,
            f"{missing} of its {total} characters were missing from the "
            "structured text",
        )
        report(PlainTextReason.TEXT_MISSING)
        return None
    if not full_text.strip():
        return None
    return elements, tables, full_text
