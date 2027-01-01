import os
import tempfile
from types import SimpleNamespace
from unittest import skipUnless
from unittest.mock import MagicMock, patch

from django.test import SimpleTestCase, override_settings

from detection.extraction import (
    DocumentStructure,
    extract_document,
    extract_document_structure,
)
from detection.issues import IssueKind
from detection.loader import PDF_LAYOUT_MODELS_PATH, PdfLayoutModelManager
from detection.pdf_structure import (
    _drawn_lines,
    _has_borders,
    _Layout,
    _running_furniture,
)
from detection.pipeline import ExtractionPipeline
from detection.services import extract_entities_from_text
from detection.span_rules import OCCURRENCE_REPORT, RoleDependentFieldRule
from training.tests.base import NetworkBlockerMixin

from .pdf_fixtures import (
    PDF_FIXTURES,
    ReplayedLayoutConverter,
    fixture_pdf,
    replayed_layouts,
)

FIXTURES = [
    "bordered",
    "borderless",
    "merged_cells",
    "two_column",
    "wrapped_cells",
    "hyphen",
    "running_header",
    "page_split_table",
    "page_split_paragraphs",
    "split_row",
    "separate_tables",
    "borderless_log",
    "centred_log",
    "label_value",
    "label_value_report",
    "label_value_wrapped",
    "label_value_page_breaks",
    "label_value_missing",
    "label_value_lookalikes",
    "table_lines",
]

# The invented content the fixtures were built from (fixtures/pdf/build_fixtures.py).
PEOPLE_ROWS = [
    ["Name", "Telephone", "Address"],
    ["Alice Ashworth", "07700 900123", "12 Mill Lane, Newtown NT1 1AB"],
    ["Ben Bramley", "07700 900456", "4 Station Road, Newtown NT2 3CD"],
    ["Chloe Carver", "07700 900789", "88 Orchard Close, Newtown NT4 5EF"],
    ["Daniel Dunmore", "07700 900321", "7 High Street, Newtown NT6 7GH"],
]
TWO_COLUMN_PARAGRAPHS = [
    "The community hall reopened on Saturday after a month of repairs. "
    "Volunteers repainted the main room and replaced the kitchen units, "
    "and the roof was made watertight before the winter.",
    "Bookings for the spring term open next week. Groups that met in the "
    "hall last year are asked to confirm their usual slot with the "
    "caretaker, Erin Ellison, on 07700 900654 by the end of the month.",
    "A coffee morning to thank the volunteers is planned for the first "
    "Sunday in April, with cake donated by the bakery on Kings Avenue.",
    "Parking behind the hall stays closed until the resurfacing is "
    "finished, so visitors are asked to use the car park on Church View.",
]
LOG_ROWS = [
    ["Type", "Time", "Entry"],
    [
        "Investigator action",
        "01/02/2026 09:00",
        "Statement taken from the caller and filed with the record after the "
        "visit, with a copy sent to the duty team for review the next morning.",
    ],
    ["Attendance", "01/02/2026 09:25", "Officer attended the address."],
    [
        "Enquiry",
        "02/02/2026 14:10",
        "House-to-house enquiries made along Mill Lane and Station Road. No "
        "one at numbers 4 to 12 saw the van, and the occupant of number 14 "
        "was away until the weekend, so a card was left asking them to call.",
    ],
    ["Closure", "03/02/2026 16:45", "Closed with no further action."],
]
LABEL_VALUE_DETAILS = [
    ["Report no.:", "26000012345"],
    ["Dispatch type:", "Scheduled"],
    ["Occurrence type:", "Noise complaint"],
    ["Occurrence time:", "18/01/2026 22:10 - 18/01/2026 22:30"],
    ["Reported time:", "18/01/2026 22:35"],
    ["Place:", "MILL LANE / STATION ROAD JUNCTION, NEWTOWN NT1"],
    ["Source:", "Telephone"],
    ["Priority:", "Routine"],
    ["Status:", "Ongoing"],
    ["Summary:", "Noise complaint recorded; caller appears as witness."],
]
REPORT_DETAILS = LABEL_VALUE_DETAILS + [
    ["Concluded:", "No"],
    ["Concluded date:", ""],
    ["Remarks:", ""],
]
LABEL_VALUE_AUTHOR = [
    [
        "Author:",
        "#1234567 ASHWORTH, ALICE",
        "Report time:",
        "19/01/2026 12:00",
    ],
    [
        "Entered by:",
        "#7654321 BRAMLEY, BEN",
        "Entered time:",
        "19/01/2026 12:05",
    ],
]
WORD_CELL_KEYS = {
    "row",
    "col",
    "text",
    "start",
    "end",
    "style",
    "bgColor",
    "runs",
    "colspan",
    "rowspan",
    "isMergedContinuation",
}


def _rows(table):
    """Cell texts by row, leaving out merged continuations."""
    rows = {}
    for cell in table["cells"]:
        if not cell["isMergedContinuation"]:
            rows.setdefault(cell["row"], []).append(cell["text"])
    return [rows[row] for row in sorted(rows)]


def _cell(table, row, col):
    return next(
        c for c in table["cells"] if c["row"] == row and c["col"] == col
    )


class PdfStructureTests(NetworkBlockerMixin, SimpleTestCase):
    """What a PDF looks like once extracted, from the replayed layouts."""

    def setUp(self):
        self.converter, _ = self.enterContext(replayed_layouts())

    def _extract(self, name):
        elements, tables, full_text = extract_document_structure(
            fixture_pdf(name)
        )
        self.assertIsNotNone(elements, f"{name} fell back to plain text")
        return elements, tables, full_text

    def test_headings_paragraphs_and_tables_come_out_in_reading_order(self):
        elements, _, _ = self._extract("bordered")

        self.assertEqual(
            [e["type"] for e in elements],
            ["heading", "paragraph", "heading", "table", "paragraph"],
        )
        headings = [e for e in elements if e["type"] == "heading"]
        self.assertEqual(
            [(h["text"], h["level"]) for h in headings],
            [("Contact Record", 1), ("People involved", 2)],
        )
        self.assertEqual(
            elements[-1]["text"],
            "No further action was recorded after the visit.",
        )

    def test_table_cells_hold_their_text_by_row_and_column(self):
        _, tables, full_text = self._extract("bordered")

        self.assertEqual(len(tables), 1)
        self.assertEqual(_rows(tables[0]), PEOPLE_ROWS)
        # Rows joined by newlines and cells by tabs, as in a Word table.
        self.assertIn(
            "\n".join("\t".join(row) for row in PEOPLE_ROWS), full_text
        )

    def test_borderless_table_is_read_as_a_table(self):
        _, tables, _ = self._extract("borderless")

        self.assertEqual(len(tables), 1)
        self.assertEqual(_rows(tables[0]), PEOPLE_ROWS)

    def test_tables_have_the_word_table_shape(self):
        _, tables, _ = self._extract("bordered")
        table = tables[0]

        self.assertTrue(table["hasBorders"])
        self.assertIn("<table", table["html"])
        self.assertIn("Alice Ashworth", table["html"])
        for cell in table["cells"]:
            self.assertEqual(set(cell), WORD_CELL_KEYS)
        self.assertEqual(len(table["colWidths"]), 3)
        self.assertAlmostEqual(sum(table["colWidths"]), 100, delta=0.1)

    def test_merged_cells_keep_their_spans(self):
        _, tables, _ = self._extract("merged_cells")
        table = tables[0]

        title = _cell(table, 0, 0)
        self.assertEqual(
            (title["text"], title["colspan"]), ("Visits in March", 3)
        )
        for col in (1, 2):
            continuation = _cell(table, 0, col)
            self.assertTrue(continuation["isMergedContinuation"])
            self.assertEqual(continuation["start"], continuation["end"])

        no_contact = _cell(table, 4, 1)
        self.assertEqual(
            (no_contact["text"], no_contact["colspan"]), ("No contact made", 2)
        )
        self.assertTrue(_cell(table, 4, 2)["isMergedContinuation"])

    def test_offsets_point_at_their_text_in_every_fixture(self):
        for name in FIXTURES:
            with self.subTest(name):
                elements, tables, full_text = self._extract(name)
                structure = DocumentStructure(
                    full_text=full_text,
                    elements=elements,
                    tables=tables,
                    is_structured=True,
                )
                self.assertEqual(structure.check_invariant(), [])

    def test_page_headers_and_footers_are_left_out(self):
        for name in FIXTURES:
            with self.subTest(name):
                _, _, full_text = self._extract(name)
                self.assertNotIn("Example Organisation", full_text)
                self.assertNotIn("Page 1 of", full_text)

    def test_a_running_header_read_as_a_heading_on_later_pages_is_left_out(
        self,
    ):
        """Docling marks this PDF's "PRIVATE" header as one on page 1 but
        reads it as a heading on pages 2 and 3."""
        elements, _, full_text = self._extract("running_header")

        self.assertNotIn("PRIVATE", full_text)
        # Text at the top of a page that doesn't repeat stays.
        self.assertEqual(elements[0]["text"], "Case Report")

    def test_headings_are_levelled_by_their_size_against_the_body_text(self):
        """The 22pt title is level 1, the 16.5pt heading level 2."""
        elements, _, _ = self._extract("bordered")

        headings = [
            (e["text"], e["level"]) for e in elements if e["type"] == "heading"
        ]
        self.assertEqual(
            headings, [("Contact Record", 1), ("People involved", 2)]
        )

    def test_a_bold_label_at_the_body_texts_size_is_a_paragraph(self):
        """Docling calls these section headers. In the Word file a PDF like
        this comes from, they're Normal paragraphs in bold."""
        elements, _, _ = self._extract("running_header")

        by_text = {e["text"]: e for e in elements if e["type"] != "table"}
        self.assertEqual(by_text["Case Report"]["type"], "heading")
        for label in ("Involved persons:", "Involved property:", "Summary:"):
            with self.subTest(label):
                self.assertEqual(by_text[label]["type"], "paragraph")
                self.assertIsNone(by_text[label]["level"])

    def test_a_table_over_two_page_breaks_is_one_table_with_its_header_once(
        self,
    ):
        elements, tables, _ = self._extract("page_split_table")

        self.assertEqual(
            [e["type"] for e in elements], ["heading", "table", "paragraph"]
        )
        people = [
            [
                f"Person {n:02d}",
                f"07700 9{n:05d}",
                f"{n} Station Road, Newtown",
            ]
            for n in range(1, 71)
        ]
        self.assertEqual(_rows(tables[0]), [PEOPLE_ROWS[0], *people])

    def test_a_row_cut_by_a_page_break_is_one_row(self):
        """The page cuts one row mid-cell: its type, time and author ID are
        each split mid-word, half on each page, and its Link cell is empty on
        the second page while every other row's says "No"."""
        _, tables, _ = self._extract("split_row")

        self.assertEqual(len(tables), 1)
        header, *rows = _rows(tables[0])
        self.assertEqual(header, ["Type", "Time", "Author", "Link", "Entry"])
        self.assertEqual(len(rows), 14)
        entry = (
            "Statement taken from the caller and filed with the record after "
            "the visit, with a copy sent to the duty team for review"
        )
        for row in rows:
            with self.subTest(row[1]):
                self.assertEqual(row[0], "Investigator action")
                self.assertRegex(row[1], r"^\d\d/02/2026 \d\d:\d\d$")
                self.assertEqual(
                    row[2:], ["ASHWORTH, A. #1234567", "No", entry]
                )

    def test_tables_of_other_widths_or_with_text_between_stay_separate(self):
        elements, tables, _ = self._extract("separate_tables")

        self.assertEqual(
            [e["type"] for e in elements],
            ["heading", "table", "table", "table", "paragraph", "table"],
        )
        self.assertEqual(
            [(_rows(t)[0], len(_rows(t))) for t in tables],
            [
                (PEOPLE_ROWS[0], 29),
                (["Name", "Telephone"], 6),
                (PEOPLE_ROWS[0], 29),
                (PEOPLE_ROWS[0], 29),
            ],
        )

    def test_paragraphs_wrapped_across_lines_read_whole(self):
        """The text layer of this PDF drops the space at every wrap, as
        browsers do: each break must still become a space, never glue."""
        elements, _, _ = self._extract("two_column")

        paragraphs = [e["text"] for e in elements if e["type"] == "paragraph"]
        self.assertEqual(paragraphs, TWO_COLUMN_PARAGRAPHS)

    def test_a_word_split_by_a_narrow_column_comes_back_whole(self):
        _, tables, _ = self._extract("wrapped_cells")

        rows = _rows(tables[0])
        note = "Statement taken from the caller and filed with the record"
        self.assertEqual(
            rows[1],
            [
                "Investigator action",
                "01/02/2026 09:00",
                "ASHWORTH, A. #1234567",
                note,
            ],
        )
        self.assertEqual(
            rows[2],
            ["Attendance", "01/02/2026 09:25", "BRAMLEY, B. #7654321", note],
        )

    def test_a_line_break_in_a_cell_that_isnt_a_wrap_is_a_space(self):
        _, tables, _ = self._extract("wrapped_cells")

        self.assertEqual(_rows(tables[0])[3][2], "12 Mill Lane Newtown")

    def test_a_paragraph_line_ended_on_purpose_is_a_space(self):
        """Its first line is its widest, so only the page's text column shows
        the line wasn't full, and wasn't a word split by a wrap."""
        elements, _, _ = self._extract("wrapped_cells")

        paragraphs = [e["text"] for e in elements if e["type"] == "paragraph"]
        self.assertEqual(
            paragraphs, ["Report version 6 (2020/07/20) Newtown Council"]
        )

    def test_a_hyphen_ending_a_line_is_kept(self):
        elements, _, _ = self._extract("hyphen")

        self.assertEqual(
            elements[1]["text"],
            "The duty officer arranged a follow-up visit with the neighbour "
            "for the next morning.",
        )

    def test_extract_document_marks_a_pdf_structured(self):
        ds = extract_document(fixture_pdf("bordered"))

        self.assertTrue(ds.is_structured)
        self.assertEqual(len(ds.tables), 1)

    def test_processing_gets_the_structure_and_detects_on_its_text(self):
        seen = []
        pipeline = ExtractionPipeline(
            stages=[lambda text: seen.append(text) or []]
        )

        ner_text, _, tables, structure = extract_entities_from_text(
            fixture_pdf("bordered"), pipeline=pipeline
        )

        self.assertEqual(seen, [ner_text])
        self.assertEqual(len(tables), 1)
        self.assertEqual(structure[0]["text"], "Contact Record")

    def test_the_layout_model_loads_once_per_process(self):
        self._extract("bordered")
        self._extract("hyphen")

        self.assertEqual(
            self.converter.converted,
            [fixture_pdf("bordered"), fixture_pdf("hyphen")],
        )
        self.assertIs(
            PdfLayoutModelManager.get_instance().get_model(), self.converter
        )


class _EditedLayoutConverter(ReplayedLayoutConverter):
    """Replays a recorded layout after *edit* has changed it, to stand in for
    a layout Docling got wrong."""

    def __init__(self, edit):
        super().__init__()
        self.edit = edit

    def convert(self, path, page_range):
        result = super().convert(path, page_range)
        self.edit(result.document)
        return result


def _layout_cell(layout, text):
    return next(
        cell
        for table in layout.tables
        for cell in table.data.table_cells
        if cell.text == text
    )


class CoverageCheckTests(NetworkBlockerMixin, SimpleTestCase):
    """Text the layout loses sends the PDF to plain text; text left out on
    purpose doesn't."""

    def _extract_edited(self, name, edit):
        with replayed_layouts(_EditedLayoutConverter(edit)):
            return extract_document_structure(fixture_pdf(name))

    def test_a_paragraph_the_layout_misses_falls_back_to_plain_text(self):
        def drop_closing_paragraph(layout):
            closing = next(
                text
                for text in layout.texts
                if text.text.startswith("No further action")
            )
            layout.delete_items(node_items=[closing])

        with self.assertLogs("detection.pdf_structure", "WARNING") as logs:
            result = self._extract_edited("bordered", drop_closing_paragraph)

        self.assertEqual(result, (None, None))
        log = "\n".join(logs.output)
        self.assertIn("characters were missing", log)
        self.assertIn("(1 pages)", log)
        self.assertNotIn("No further action", log)

    def test_text_outside_every_table_still_falls_back(self):
        """A tall cell's lines Docling missed, below the table's own box,
        are in no table to put them back in."""

        def miss_lines_below_the_table(layout):
            _miss_last_entry_lines(layout)
            # The table's box ends above the missed lines (bottom-left origin).
            layout.tables[0].prov[0].bbox.b = 630

        with self.assertLogs("detection.pdf_structure", "WARNING"):
            result = self._extract_edited(
                "borderless_log", miss_lines_below_the_table
            )

        self.assertEqual(result, (None, None))

    def test_a_falling_back_pdf_is_processed_as_unstructured_text(self):
        def drop_table(layout):
            layout.delete_items(node_items=[layout.tables[0]])

        with replayed_layouts(_EditedLayoutConverter(drop_table)):
            with self.assertLogs("detection.pdf_structure", "WARNING"):
                ds = extract_document(fixture_pdf("bordered"))

        self.assertFalse(ds.is_structured)
        self.assertIn("Alice Ashworth", ds.full_text)

    def test_text_left_out_on_purpose_counts_as_accounted_for(self):
        """Page headers and footers, a running header Docling took for a
        heading, and a table's header row repeated on each page."""
        with replayed_layouts():
            with self.assertNoLogs("detection.pdf_structure", "WARNING"):
                for name in ("bordered", "running_header", "page_split_table"):
                    with self.subTest(name):
                        result = extract_document_structure(fixture_pdf(name))
                        self.assertIsNotNone(result[0])

    def test_a_word_the_box_cuts_through_stays_whole(self):
        """Docling's box can end part-way through a word's last letter."""

        def cut_into_last_letter(layout):
            cell = _layout_cell(layout, "12 Mill Lane, Newtown NT1 1AB")
            cell.bbox.r -= 5

        with self.assertNoLogs("detection.pdf_structure", "WARNING"):
            _, tables, _ = self._extract_edited(
                "bordered", cut_into_last_letter
            )

        self.assertEqual(
            _rows(tables[0])[1][2], "12 Mill Lane, Newtown NT1 1AB"
        )


# Each line of the log fixtures is 12.3pt tall, and its cells' boxes have a
# top-left origin.
_LOG_LINE = 12.3


def _miss_last_entry_lines(layout):
    """Shrink the Enquiry entry's box to its first two of five lines, as
    Docling's table model does when it misses a tall cell's lines."""
    cell = _layout_cell(layout, LOG_ROWS[3][2])
    cell.bbox.b = cell.bbox.t + 2 * _LOG_LINE


def _slip_last_entry_line(layout):
    """Put the first entry's last line in the next row's box, as Docling's
    table model does with a tall cell's last line."""
    tall = _layout_cell(layout, LOG_ROWS[1][2])
    below = _layout_cell(layout, LOG_ROWS[2][2])
    tall.bbox.b = tall.bbox.t + 2 * _LOG_LINE
    below.bbox.t = tall.bbox.b


class TableRepairTests(NetworkBlockerMixin, SimpleTestCase):
    """Text Docling's table model puts in no cell, or in the row below, goes
    back in its own cell."""

    def _extract_edited(self, name, edit):
        with replayed_layouts(_EditedLayoutConverter(edit)):
            with self.assertNoLogs("detection.pdf_structure", "WARNING"):
                elements, tables, full_text = extract_document_structure(
                    fixture_pdf(name)
                )
        self.assertIsNotNone(elements, f"{name} fell back to plain text")
        return elements, tables, full_text

    def test_a_tall_cells_missed_lines_go_back_in_it_in_order(self):
        elements, tables, _ = self._extract_edited(
            "borderless_log", _miss_last_entry_lines
        )

        self.assertEqual(
            [e["type"] for e in elements], ["heading", "table", "paragraph"]
        )
        self.assertEqual(_rows(tables[0]), LOG_ROWS)

    def test_a_tall_cells_last_line_in_the_next_row_moves_back(self):
        _, tables, _ = self._extract_edited(
            "borderless_log", _slip_last_entry_line
        )

        self.assertEqual(_rows(tables[0]), LOG_ROWS)

    def test_both_repairs_in_one_table(self):
        def miss_and_slip(layout):
            _miss_last_entry_lines(layout)
            _slip_last_entry_line(layout)

        _, tables, _ = self._extract_edited("borderless_log", miss_and_slip)

        self.assertEqual(_rows(tables[0]), LOG_ROWS)

    def test_a_cell_the_layout_reads_empty_gets_its_text_back(self):
        def empty_a_cell(layout):
            cell = _layout_cell(layout, "12 Mill Lane, Newtown NT1 1AB")
            cell.text = ""
            cell.bbox = None

        _, tables, _ = self._extract_edited("bordered", empty_a_cell)

        self.assertEqual(_rows(tables[0]), PEOPLE_ROWS)

    def test_a_tall_cell_centred_in_its_row_keeps_its_first_line(self):
        """Centred, the first entry starts a line above its row's Type and
        Time, but runs on into its own next line rather than on from the
        cell above, so it isn't a line slipped from that row."""
        _, tables, _ = self._extract_edited("centred_log", lambda layout: None)

        self.assertEqual(_rows(tables[0])[1], LOG_ROWS[1])


def _as_one_paragraph(first, last):
    """An edit that joins the items from the one reading *first* to the one
    reading *last* into a single paragraph, as Docling often reads a block of
    labels and values."""

    def edit(layout):
        from docling_core.types.doc import DocItemLabel

        texts = [item for item in layout.texts if item.prov]
        start = next(i for i, t in enumerate(texts) if t.text == first)
        end = next(
            i for i, t in enumerate(texts) if i >= start and t.text == last
        )
        joined, rest = texts[start], texts[start + 1 : end + 1]
        for item in rest:
            box, other = joined.prov[0].bbox, item.prov[0].bbox
            # Bottom-left origin.
            box.l, box.b = min(box.l, other.l), min(box.b, other.b)
            box.r, box.t = max(box.r, other.r), max(box.t, other.t)
        joined.text = " ".join(item.text for item in [joined, *rest])
        joined.label = DocItemLabel.TEXT
        layout.delete_items(node_items=rest)

    return edit


class LabelValueTests(NetworkBlockerMixin, SimpleTestCase):
    """Labels with their values beside them, and no borders, are tables."""

    def _extract(self, name, edit=lambda layout: None):
        with replayed_layouts(_EditedLayoutConverter(edit)):
            with self.assertNoLogs("detection.pdf_structure", "WARNING"):
                elements, tables, full_text = extract_document_structure(
                    fixture_pdf(name)
                )
        self.assertIsNotNone(elements, f"{name} fell back to plain text")
        return elements, tables, full_text

    def _outline(self, elements):
        """Each element's text, or "table"."""
        return [e.get("text", e["type"]) for e in elements]

    def test_one_and_two_pair_blocks_are_tables(self):
        elements, tables, _ = self._extract("label_value")

        self.assertEqual(
            [e["type"] for e in elements],
            ["heading", "table", "table", "paragraph"],
        )
        self.assertEqual(_rows(tables[0]), LABEL_VALUE_DETAILS)
        self.assertEqual(_rows(tables[1]), LABEL_VALUE_AUTHOR)

    def test_a_block_read_as_one_paragraph_gives_the_same_tables(self):
        separate = self._extract("label_value")
        joined = self._extract(
            "label_value", _as_one_paragraph("Report no.:", "19/01/2026 12:05")
        )

        self.assertEqual(joined, separate)

    def test_wrapped_labels_and_empty_values_keep_their_rows(self):
        _, tables, _ = self._extract("label_value_report")

        self.assertEqual(_rows(tables[0]), REPORT_DETAILS)
        self.assertEqual(_rows(tables[1]), LABEL_VALUE_AUTHOR)

    def test_headings_and_bullets_around_a_block_stay_out_of_it(self):
        elements, _, _ = self._extract("label_value_report")

        self.assertEqual(
            self._outline(elements),
            [
                "Occurrence Report",
                "Occurrence details:",
                "table",
                "Associated occurrences:",
                "Involved persons:",
                "• ASHWORTH, Alice / Witness / DOB: 02/01/1960 "
                "• BRAMLEY, Ben / Person reporting / DOB: 03/04/1971",
                "Involved addresses:",
                "• MILL LANE, NEWTOWN NT1",
                "Involved vehicles:",
                "table",
                "Reports:",
                "No further action was recorded after the visit.",
            ],
        )

    def test_a_paragraph_partly_in_a_block_keeps_its_other_lines(self):
        elements, tables, _ = self._extract(
            "label_value_report",
            _as_one_paragraph(
                "Occurrence details:", "Associated occurrences:"
            ),
        )

        self.assertEqual(
            self._outline(elements)[:5],
            [
                "Occurrence Report",
                "Occurrence details:",
                "table",
                "Associated occurrences:",
                "Involved persons:",
            ],
        )
        self.assertEqual(_rows(tables[0]), REPORT_DETAILS)

    def test_a_word_split_by_a_narrow_value_column_comes_back_whole(self):
        _, tables, _ = self._extract("label_value_wrapped")

        self.assertEqual(
            _rows(tables[0]),
            [
                ["Author:", "ASHWORTH, ALICE #1234567"],
                ["Entered by:", "BRAMLEY, BEN #7654321"],
                ["Report time:", "19/01/2026 12:00"],
                ["Remarks:", "Filed with the record after the visit"],
            ],
        )

    def test_lines_in_the_labels_own_font_around_a_block_stay_out_of_it(self):
        """A title straight above isn't the start of the first label, and a
        heading straight below isn't a label with no value."""
        elements, _, _ = self._extract("label_value_wrapped")

        self.assertEqual(
            self._outline(elements)[:4],
            [
                "Report Author",
                "Written by",
                "table",
                "Persons involved in the report:",
            ],
        )

    def test_a_block_over_a_page_break_is_one_table(self):
        """In turn: a field left empty at the top of the new page, a two-pair
        row on each page, a value cut by the break, one row left over, the
        same in a table with borders, and a two-pair row cut in both values."""
        _, tables, _ = self._extract("label_value_page_breaks")
        tables = [_rows(table) for table in tables]
        source, priority, status = LABEL_VALUE_DETAILS[6:9]
        remarks = ["Remarks:", "None"]

        self.assertEqual(
            tables[0],
            LABEL_VALUE_DETAILS[:3]
            + [["Concluded:", "No"], ["Concluded date:", ""], remarks],
        )
        self.assertEqual(tables[1], LABEL_VALUE_AUTHOR)
        self.assertEqual(
            tables[2],
            [
                source,
                [
                    "Summary:",
                    "Caller reports loud music from the flat above, most "
                    "nights since the start of the month, and has asked for a "
                    "visit. A letter was sent to both flats.",
                ],
                priority,
            ],
        )
        self.assertEqual(tables[5], [source, priority, status, remarks])
        self.assertEqual(
            tables[6],
            [source, priority, status, ["Concluded date:", ""], remarks],
        )
        self.assertEqual(tables[7], LABEL_VALUE_AUTHOR)
        self.assertEqual(len(tables), 8)

    def test_another_table_of_the_same_width_on_the_next_page_stays_separate(
        self,
    ):
        _, tables, _ = self._extract("label_value_page_breaks")

        self.assertEqual(_rows(tables[3]), LABEL_VALUE_DETAILS[6:9])
        self.assertEqual(
            _rows(tables[4]), [row[:2] for row in PEOPLE_ROWS[1:4]]
        )

    def test_a_two_pair_row_with_a_value_missing_keeps_its_columns(self):
        """Each value missing in turn, then both, below a complete row."""
        _, tables, _ = self._extract("label_value_missing")

        self.assertEqual(
            _rows(tables[0]),
            [
                LABEL_VALUE_AUTHOR[1],
                ["Author:", "", "Report time:", "19/01/2026 12:00"],
                ["Checked by:", "#7654321", "Checked time:", ""],
                ["Closed by:", "", "Closed time:", ""],
            ],
        )

    def test_rows_with_values_missing_above_the_first_complete_row(self):
        """They join the block below them, and the one-pair block above keeps
        its own last row, which has no value either."""
        _, tables, _ = self._extract("label_value_missing")

        self.assertEqual(
            _rows(tables[1]),
            [*LABEL_VALUE_DETAILS[6:8], ["Remarks:", ""]],
        )
        self.assertEqual(
            _rows(tables[2]),
            [
                ["Closed by:", "", "Closed time:", ""],
                ["Author:", "", "Report time:", "19/01/2026 12:00"],
                LABEL_VALUE_AUTHOR[1],
            ],
        )

    def test_a_one_pair_block_straight_above_a_two_pair_row_keeps_its_rows(
        self,
    ):
        _, tables, _ = self._extract("label_value_missing")

        self.assertEqual(
            _rows(tables[3]),
            [*LABEL_VALUE_DETAILS[6:8], ["Remarks:", ""]],
        )
        self.assertEqual(_rows(tables[4]), [LABEL_VALUE_AUTHOR[1]])

    def test_with_no_complete_row_a_missing_value_isnt_guessed_at(self):
        elements, _, _ = self._extract("label_value_missing")

        self.assertEqual(
            self._outline(elements)[-5:-2],
            ["Author:", "Report time:", "19/01/2026 12:00"],
        )

    def test_text_that_only_looks_like_a_block_is_not_a_table(self):
        """Headings above paragraphs, bullets, a label and value on one line,
        justified text, and two columns with lines ending in a colon."""
        elements, tables, full_text = self._extract("label_value_lookalikes")

        self.assertEqual(tables, [])
        self.assertIn("Please do not bring: a dog or a bicycle", full_text)

    def test_a_role_dependent_field_in_a_block_is_recognised(self):
        """Its label starts a line once the block is a table, even when
        Docling read the block as one paragraph."""
        _, _, full_text = self._extract(
            "label_value_report",
            _as_one_paragraph("Report no.:", "Remarks:"),
        )

        result = RoleDependentFieldRule(OCCURRENCE_REPORT).apply(full_text, [])

        self.assertEqual(
            [span["text"] for span in result.added],
            [
                "Reported time:\t18/01/2026 22:35",
                "Summary:\tNoise complaint recorded; "
                "caller appears as witness.",
            ],
        )


class TableBorderTests(NetworkBlockerMixin, SimpleTestCase):
    """A table has borders only when the PDF draws them."""

    def _borders(self, name):
        with replayed_layouts():
            _, tables, _ = extract_document_structure(fixture_pdf(name))
        return [table["hasBorders"] for table in tables]

    def test_a_table_has_borders_only_when_the_pdf_draws_them(self):
        for name, borders in (
            ("bordered", [True]),
            ("merged_cells", [True]),
            ("page_split_table", [True]),
            ("borderless", [False]),
            ("borderless_log", [False]),
            ("label_value_report", [False, False]),
        ):
            with self.subTest(name):
                self.assertEqual(self._borders(name), borders)

    def test_other_lines_and_shading_are_not_borders(self):
        """In turn: a grid of thin filled boxes, which is one, then a white
        grid, shaded rows, a line under each row, and underlined headers."""
        self.assertEqual(
            self._borders("table_lines"), [True, False, False, False, False]
        )

    def test_each_table_is_judged_by_its_own_lines(self):
        self.assertEqual(
            self._borders("label_value_page_breaks"),
            [False, False, False, False, True, False, True, False],
        )

    def test_cells_are_styled_as_a_word_tables_are(self):
        with replayed_layouts():
            _, tables, _ = extract_document_structure(
                fixture_pdf("table_lines")
            )

        with_borders, without = tables[:2]
        self.assertEqual(
            {cell["style"] for cell in with_borders["cells"]},
            {"border: 1px solid #000; padding: 6px 8px;"},
        )
        self.assertEqual(
            {cell["style"] for cell in without["cells"]},
            {"padding: 6px 8px;"},
        )
        self.assertNotIn("border: 1px", without["html"])

    def test_a_shaded_box_is_not_a_line_whichever_way_it_runs(self):
        import pypdfium2
        from weasyprint import HTML

        boxes = "".join(
            f'<div style="background: #ddd; width: {width}px; '
            f'height: {height}px"></div>'
            for width, height in ((200, 20), (20, 200))
        )
        pdf = pypdfium2.PdfDocument(HTML(string=boxes).write_pdf())
        self.addCleanup(pdf.close)

        self.assertEqual(_drawn_lines(pdf[0]), [])

    def test_lines_elsewhere_on_the_page_are_not_a_tables_borders(self):
        """A line down the margin beside the table, and a rule above it."""
        table = (100, 400, 300, 500)
        across, down = (100, 450, 300, 450), (200, 400, 200, 500)
        margin, above = (50, 400, 50, 500), (100, 600, 300, 600)

        self.assertTrue(_has_borders(table, [across, down]))
        self.assertFalse(_has_borders(table, [across, margin]))
        self.assertFalse(_has_borders(table, [above, down]))

    def test_lines_that_cant_be_read_cost_only_the_borders(self):
        with (
            patch(
                "detection.pdf_structure._drawn_lines",
                side_effect=ValueError("quotes the document"),
            ),
            self.assertLogs("detection.pdf_structure", "WARNING") as logs,
        ):
            borders = self._borders("bordered")

        self.assertEqual(borders, [False])
        self.assertNotIn("quotes", "\n".join(logs.output))


class RunningHeaderNeverMarkedTests(NetworkBlockerMixin, SimpleTestCase):
    def test_text_repeated_at_the_top_of_pages_is_left_out(self):
        """With no page marked as having a header, the repeat alone shows
        "PRIVATE" is one."""
        from docling_core.types.doc import ContentLayer

        converter = ReplayedLayoutConverter()
        replay = converter.convert

        def convert_without_marked_header(path, page_range):
            result = replay(path, page_range)
            for item, _ in result.document.iterate_items(
                included_content_layers={ContentLayer.FURNITURE}
            ):
                if item.text == "PRIVATE":
                    item.text = "Another marking"
            return result

        converter.convert = convert_without_marked_header
        with replayed_layouts(converter):
            _, _, full_text = extract_document_structure(
                fixture_pdf("running_header")
            )

        self.assertNotIn("PRIVATE", full_text)

    def test_body_text_that_repeats_at_page_edges_is_kept(self):
        """The same sentence starts pages 2 and 3, under the header, and a
        label starts two pages of the other PDF by chance."""
        with replayed_layouts():
            _, _, report = extract_document_structure(
                fixture_pdf("running_header")
            )
            _, _, blocks = extract_document_structure(
                fixture_pdf("label_value_page_breaks")
            )

        self.assertEqual(report.count("No further action was recorded"), 28)
        self.assertEqual(blocks.count("Concluded date:"), 2)

    def test_text_first_on_only_a_few_pages_is_not_a_running_header(self):
        """With no header above it, a label is the first text on two of the
        eight pages."""
        from docling_core.types.doc import DoclingDocument

        layout = DoclingDocument.load_from_json(
            PDF_FIXTURES / "label_value_page_breaks.layout.json"
        )
        body = [item for item, _ in layout.iterate_items()]

        self.assertEqual(
            _running_furniture(_Layout(layout.pages, body, [])), set()
        )


class PageChunkTests(NetworkBlockerMixin, SimpleTestCase):
    """A long PDF's layout is read some pages at a time."""

    def _extract(self, name, chunk, is_cancelled=None):
        with override_settings(PDF_STRUCTURE_PAGE_CHUNK=chunk):
            with replayed_layouts() as (converter, _):
                result = extract_document_structure(
                    fixture_pdf(name), is_cancelled
                )
        return result, converter.page_ranges

    def test_pages_are_converted_a_chunk_at_a_time(self):
        _, page_ranges = self._extract("page_split_table", chunk=2)

        self.assertEqual(page_ranges, [(1, 2), (3, 3)])

    def test_the_chunk_size_doesnt_change_the_structure(self):
        for name in (
            "page_split_table",
            "page_split_paragraphs",
            "running_header",
            "separate_tables",
            "split_row",
            "label_value_page_breaks",
        ):
            whole, page_ranges = self._extract(name, chunk=20)
            self.assertEqual(len(page_ranges), 1)
            self.assertIsNotNone(whole[0], f"{name} fell back to plain text")
            for chunk in (1, 2):
                with self.subTest(name, chunk=chunk):
                    chunked, _ = self._extract(name, chunk)
                    self.assertEqual(chunked, whole)

    def test_a_table_over_a_chunks_end_is_one_table(self):
        (_, tables, _), _ = self._extract("page_split_table", chunk=1)

        self.assertEqual(len(tables), 1)
        self.assertEqual(len(_rows(tables[0])), 71)

    def test_a_paragraph_over_a_chunks_end_is_one_paragraph(self):
        """Docling joins its halves itself only when it sees both pages."""
        (elements, _, _), _ = self._extract("page_split_paragraphs", chunk=1)

        paragraphs = [e["text"] for e in elements if e["type"] == "paragraph"]
        self.assertEqual(len(paragraphs), 18)
        for number, text in enumerate(paragraphs, start=1):
            with self.subTest(number):
                self.assertTrue(text.startswith(f"Visit {number} was made"))
                self.assertTrue(text.endswith("The visit was logged."))

    def test_cancelling_between_chunks_stops_the_conversion(self):
        checks = iter([False, True])

        with self.assertNoLogs("detection.pdf_structure", "WARNING"):
            result, page_ranges = self._extract(
                "page_split_table", 1, lambda: next(checks)
            )

        self.assertEqual(result, (None, None))
        self.assertEqual(page_ranges, [(1, 1)])

    @override_settings(PDF_STRUCTURE_PAGE_CHUNK=1)
    def test_processing_cancelled_between_chunks_skips_the_detectors(self):
        seen = []
        pipeline = ExtractionPipeline(
            stages=[lambda text: seen.append(text) or []]
        )

        with replayed_layouts() as (converter, _):
            extract_entities_from_text(
                fixture_pdf("page_split_table"),
                pipeline=pipeline,
                is_cancelled=lambda: bool(converter.page_ranges),
            )

        self.assertEqual(converter.page_ranges, [(1, 1)])
        self.assertEqual(seen, [])


class PageLimitTests(NetworkBlockerMixin, SimpleTestCase):
    """page_split_table has three pages."""

    @override_settings(PDF_STRUCTURE_MAX_PAGES=2)
    def test_a_pdf_over_the_limit_is_read_as_plain_text(self):
        with replayed_layouts() as (_, load):
            with self.assertLogs("detection.pdf_structure", "WARNING") as logs:
                ds = extract_document(fixture_pdf("page_split_table"))

        load.assert_not_called()
        self.assertFalse(ds.is_structured)
        self.assertIn("Person 70", ds.full_text)
        self.assertIn("(3 pages)", logs.output[0])
        self.assertIn("over PDF_STRUCTURE_MAX_PAGES (2)", logs.output[0])

    @override_settings(PDF_STRUCTURE_MAX_PAGES=3)
    def test_a_pdf_at_the_limit_is_structured(self):
        with replayed_layouts():
            ds = extract_document(fixture_pdf("page_split_table"))

        self.assertTrue(ds.is_structured)


class _FailingConverter:
    def __init__(self, error=None, status="success"):
        self.error = error
        self.status = status

    def convert(self, path, page_range):
        if self.error:
            raise self.error
        return SimpleNamespace(
            status=SimpleNamespace(value=self.status), document=None
        )


class PdfFallbackTests(NetworkBlockerMixin, SimpleTestCase):
    """When a PDF can't be read as structured, it is read as plain text."""

    def test_layout_detection_failing_falls_back_to_plain_text(self):
        error = RuntimeError("Alice Ashworth 07700 900123")
        with replayed_layouts(_FailingConverter(error)):
            with self.assertLogs("detection.pdf_structure", "WARNING") as logs:
                result = extract_document_structure(fixture_pdf("bordered"))
                ds = extract_document(fixture_pdf("bordered"))

        self.assertEqual(result, (None, None))
        self.assertFalse(ds.is_structured)
        self.assertIn("Alice Ashworth", ds.full_text)
        log = "\n".join(logs.output)
        self.assertIn("RuntimeError", log)
        # The exception's message quotes the document; the log must not.
        self.assertNotIn("Alice", log)
        self.assertNotIn("07700", log)

    def test_a_partial_conversion_falls_back_to_plain_text(self):
        with replayed_layouts(_FailingConverter(status="partial_success")):
            with self.assertLogs("detection.pdf_structure", "WARNING"):
                result = extract_document_structure(fixture_pdf("bordered"))

        self.assertEqual(result, (None, None))

    def test_a_pdf_with_no_text_layer_skips_layout_detection(self):
        import pypdfium2

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "scan.pdf")
            pdf = pypdfium2.PdfDocument.new()
            pdf.new_page(595, 842)
            pdf.save(path)
            pdf.close()

            with replayed_layouts() as (_, load):
                result = extract_document_structure(path)

        self.assertEqual(result, (None, None))
        load.assert_not_called()

    def test_a_file_that_isnt_a_pdf_skips_layout_detection(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "broken.pdf")
            with open(path, "wb") as f:
                f.write(b"not a pdf")

            with replayed_layouts() as (_, load):
                with self.assertLogs("detection.pdf_structure", "WARNING"):
                    result = extract_document_structure(path)

        self.assertEqual(result, (None, None))
        load.assert_not_called()


class PlainTextReportTests(NetworkBlockerMixin, SimpleTestCase):
    """Why a PDF is read as plain text is reported, unless it's expected."""

    def _reported(self, path, converter=None, is_cancelled=None):
        on_issue = MagicMock()
        with replayed_layouts(*([converter] if converter else [])):
            extract_document_structure(path, is_cancelled, on_issue)
        return [(args[0], kwargs) for _, args, kwargs in on_issue.mock_calls]

    def _reason(self, reason):
        return [(IssueKind.PDF_READ_AS_TEXT, {"reason": reason})]

    @override_settings(PDF_STRUCTURE_MAX_PAGES=2)
    def test_over_the_page_limit(self):
        self.assertEqual(
            self._reported(fixture_pdf("page_split_table")),
            self._reason("over_page_limit"),
        )

    def test_layout_detection_failing(self):
        self.assertEqual(
            self._reported(
                fixture_pdf("bordered"),
                _FailingConverter(RuntimeError("secret")),
            ),
            self._reason("layout_failed"),
        )

    def test_text_missing_from_the_layout(self):
        def drop_table(layout):
            layout.delete_items(node_items=[layout.tables[0]])

        self.assertEqual(
            self._reported(
                fixture_pdf("bordered"), _EditedLayoutConverter(drop_table)
            ),
            self._reason("text_missing"),
        )

    def test_nothing_is_reported_when_it_is_read_with_its_layout(self):
        self.assertEqual(self._reported(fixture_pdf("bordered")), [])

    @override_settings(PDF_STRUCTURE_MAX_PAGES=0)
    def test_nothing_is_reported_when_layout_detection_is_off(self):
        self.assertEqual(self._reported(fixture_pdf("bordered")), [])

    def test_nothing_is_reported_for_a_cancelled_run(self):
        self.assertEqual(
            self._reported(fixture_pdf("bordered"), is_cancelled=lambda: True),
            [],
        )

    def test_nothing_is_reported_without_a_text_layer(self):
        import pypdfium2

        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "scan.pdf")
            pdf = pypdfium2.PdfDocument.new()
            pdf.new_page(595, 842)
            pdf.save(path)
            pdf.close()

            self.assertEqual(self._reported(path), [])


class LoadPdfLayoutModelTests(SimpleTestCase):
    def test_reads_layout_and_tables_without_ocr_from_the_local_models(self):
        from docling.datamodel.base_models import InputFormat

        from detection.loader import _load_pdf_layout_model

        with tempfile.TemporaryDirectory() as tmp:
            for folder in (
                "docling-project--docling-layout-heron",
                "docling-project--docling-models",
            ):
                os.mkdir(os.path.join(tmp, folder))
            converter = _load_pdf_layout_model(tmp)

            with override_settings(DOCLING_MODEL="example/other-layout"):
                other = _load_pdf_layout_model(tmp)

        options = converter.format_to_options[InputFormat.PDF].pipeline_options
        self.assertFalse(options.do_ocr)
        self.assertTrue(options.do_table_structure)
        self.assertEqual(str(options.artifacts_path), tmp)

        # Not downloaded there, so Docling fetches it.
        options = other.format_to_options[InputFormat.PDF].pipeline_options
        self.assertEqual(
            options.layout_options.model_spec.repo_id, "example/other-layout"
        )
        self.assertIsNone(options.artifacts_path)

    def test_the_shipped_layout_model_is_doclings_default(self):
        from docling.datamodel.pipeline_options import LayoutOptions

        from detection.loader import docling_layout_spec

        spec = docling_layout_spec("docling-project/docling-layout-heron")
        default = LayoutOptions().model_spec
        self.assertEqual(
            spec.model_dump(exclude={"name"}),
            default.model_dump(exclude={"name"}),
        )

    def test_without_local_models_docling_fetches_its_own(self):
        from docling.datamodel.base_models import InputFormat

        from detection.loader import _load_pdf_layout_model

        converter = _load_pdf_layout_model("/nonexistent/docling")

        options = converter.format_to_options[InputFormat.PDF].pipeline_options
        self.assertIsNone(options.artifacts_path)


@skipUnless(
    os.path.isdir(PDF_LAYOUT_MODELS_PATH),
    "Docling's models aren't downloaded (manage.py download_models)",
)
class RealLayoutDetectionTests(NetworkBlockerMixin, SimpleTestCase):
    """The real Docling still reads the fixtures as their recorded layouts do.

    Skipped where the models aren't downloaded, as in CI. When it fails after
    an upgrade, rebuild the fixtures (fixtures/pdf/build_fixtures.py).
    """

    def setUp(self):
        PdfLayoutModelManager._instance = None
        self.addCleanup(setattr, PdfLayoutModelManager, "_instance", None)

    def test_live_and_recorded_layouts_give_the_same_structure(self):
        for name in (
            "bordered",
            "wrapped_cells",
            "split_row",
            "label_value_report",
            "label_value_page_breaks",
        ):
            with self.subTest(name):
                live = extract_document_structure(fixture_pdf(name))
                with replayed_layouts():
                    recorded = extract_document_structure(fixture_pdf(name))
                self.assertEqual(live, recorded)

    def test_live_chunks_give_the_same_structure_as_the_whole_recording(self):
        for name in ("page_split_paragraphs", "split_row"):
            with self.subTest(name):
                with override_settings(PDF_STRUCTURE_PAGE_CHUNK=1):
                    live = extract_document_structure(fixture_pdf(name))
                with replayed_layouts():
                    recorded = extract_document_structure(fixture_pdf(name))
                self.assertEqual(live, recorded)
