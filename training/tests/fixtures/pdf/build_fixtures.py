"""
Build the PDF fixtures and record Docling's layout of each.

Run from the repository root, with the layout models downloaded
(`python manage.py download_pdf_layout_models`):

    python training/tests/fixtures/pdf/build_fixtures.py [name ...]

Name fixtures to build only those. Each fixture is written as <name>.pdf, from the HTML below, with
<name>.layout.json beside it: the layout Docling found, which the tests replay
instead of running Docling. Rebuild them after upgrading Docling or WeasyPrint.

Every name, number and address is invented.
"""

import os
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parents[3]))
os.environ.setdefault("DJANGO_SETTINGS_MODULE", "backend.settings.development")

PAGE_HEADER = "Example Organisation - Case Record"

BASE_CSS = f"""
@page {{
  size: A4; margin: 2.2cm 2cm;
  @top-center {{ content: "{PAGE_HEADER}"; font-size: 9pt; }}
  @bottom-right {{ content: "Page " counter(page) " of " counter(pages); font-size: 9pt; }}
}}
body {{ font-family: 'Liberation Sans', Arial, sans-serif; font-size: 11pt; }}
table {{ border-collapse: collapse; width: 100%; margin: 10px 0; }}
th, td {{ text-align: left; vertical-align: top; }}
"""
BORDERED = "th, td { border: 1px solid #000; padding: 4px 6px; }"
BORDERLESS = "th, td { padding: 3px 10px 3px 0; }"

PEOPLE = [
    ("Alice Ashworth", "07700 900123", "12 Mill Lane, Newtown NT1 1AB"),
    ("Ben Bramley", "07700 900456", "4 Station Road, Newtown NT2 3CD"),
    ("Chloe Carver", "07700 900789", "88 Orchard Close, Newtown NT4 5EF"),
    ("Daniel Dunmore", "07700 900321", "7 High Street, Newtown NT6 7GH"),
]
PEOPLE_ROWS = "".join(
    f"<tr><td>{name}</td><td>{phone}</td><td>{address}</td></tr>"
    for name, phone, address in PEOPLE
)
PEOPLE_HEAD = "<tr><th>Name</th><th>Telephone</th><th>Address</th></tr>"
OPENING = (
    "Alice Ashworth called on 3 March to report a concern about a "
    "neighbour. The call was logged and passed to the duty team, who "
    "arranged a visit for the following week."
)
CLOSING = "No further action was recorded after the visit."


def _page(css, body):
    return (
        f"<html><head><style>{BASE_CSS}{css}</style></head>"
        f"<body>{body}</body></html>"
    )


def _people_record(css):
    return _page(
        css,
        f"""<h1>Contact Record</h1><p>{OPENING}</p>
        <h2>People involved</h2>
        <table>{PEOPLE_HEAD}{PEOPLE_ROWS}</table>
        <p>{CLOSING}</p>""",
    )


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

# Narrow columns that wrap long words mid-word. pre-wrap keeps the space that
# ends a wrapped line, as some report generators do; break-all splits words.
WRAPPED_CELLS_CSS = (
    BORDERED
    + " table { width: auto; }"
    + " td, th { width: 62px; white-space: pre-wrap; word-break: break-all; }"
)
WRAPPED_ROWS = [
    ("Investigator action", "01/02/2026 09:00", "ASHWORTH, A. #1234567"),
    ("Attendance", "01/02/2026 09:25", "BRAMLEY, B. #7654321"),
]
WRAPPED_NOTE = "Statement taken from the caller and filed with the record"
WRAPPED_ADDRESS_LINES = ("12 Mill Lane", "Newtown")
# A paragraph whose first line is its widest and ends on purpose, not a wrap.
WRAPPED_HEADER_LINES = ("Report version 6 (2020/07/20)", "Newtown Council")


def _wrapped_cells():
    rows = "".join(
        f"<tr><td>{kind}</td><td>{when}</td><td>{who}</td><td>{WRAPPED_NOTE}</td></tr>"
        for kind, when, who in WRAPPED_ROWS
    )
    address = "\n".join(WRAPPED_ADDRESS_LINES)
    header = "\n".join(WRAPPED_HEADER_LINES)
    return _page(
        WRAPPED_CELLS_CSS,
        f"""<h1>Enquiry Log</h1>
        <p style="white-space: pre-wrap">{header}</p>
        <table><tr><th>Type</th><th>Time</th><th>Author</th><th>Entry</th></tr>
        {rows}
        <tr><td>Visit</td><td>02/02/2026 10:00</td><td>{address}</td><td>Visited</td></tr>
        </table>""",
    )


HYPHEN_TEXT = (
    "The duty officer arranged a follow-up visit with the neighbour for the "
    "next morning."
)

# A report with a running protective marking at the top of every page, and
# section labels in bold at the body text's size.
RUNNING_HEADER_CSS = """
@page { @top-center { content: "PRIVATE"; font-weight: bold; font-size: 11pt; } }
.label { font-weight: bold; margin: 12px 0 2px; }
"""
RUNNING_HEADER_SECTIONS = [
    ("Involved persons:", "Alice Ashworth, witness, 07700 900123."),
    (
        "Involved property:",
        "One bag of documents, stored at the front office.",
    ),
    ("Summary:", OPENING),
]


def _running_header():
    sections = "".join(
        f'<p class="label">{label}</p><p>{text}</p>'
        for label, text in RUNNING_HEADER_SECTIONS
    )
    filler = "".join(f"<p>{CLOSING} {OPENING}</p>" for _ in range(28))
    return (
        f"<html><head><style>{BASE_CSS}{RUNNING_HEADER_CSS}</style></head>"
        f"<body><h1>Case Report</h1>{sections}{filler}{sections}</body></html>"
    )


# A long table that runs over two page breaks, its header row repeated on each
# page (thead), as browsers and report software print it.
PAGE_SPLIT_PEOPLE = [
    (f"Person {n:02d}", f"07700 9{n:05d}", f"{n} Station Road, Newtown")
    for n in range(1, 71)
]


def _page_split_table():
    rows = "".join(
        f"<tr><td>{name}</td><td>{phone}</td><td>{address}</td></tr>"
        for name, phone, address in PAGE_SPLIT_PEOPLE
    )
    return _page(
        BORDERED,
        f"""<h1>Call Log</h1>
        <table><thead>{PEOPLE_HEAD}</thead><tbody>{rows}</tbody></table>
        <p>{CLOSING}</p>""",
    )


# An enquiry log in narrow columns that keep the space at a word wrap and split
# long words (as WRAPPED_CELLS_CSS), with entries tall enough that rows break
# across pages. Every row has "No" in the Link column.
SPLIT_ROW_ENTRY = (
    "Statement taken from the caller and filed with the record after "
    "the visit, with a copy sent to the duty team for review"
)


def _split_row_times():
    return [
        f"0{1 + n // 24}/02/2026 {9 + n % 10:02d}:{(n * 7) % 60:02d}"
        for n in range(14)
    ]


def _split_rows():
    rows = "".join(
        f"<tr><td>Investigator action</td><td>{when}</td>"
        f"<td>ASHWORTH, A. #1234567</td><td>No</td><td>{SPLIT_ROW_ENTRY}</td></tr>"
        for when in _split_row_times()
    )
    return _page(
        WRAPPED_CELLS_CSS
        + " td:last-child { width: 180px; }"
        # Let a page break cut a cell after any line, so a date or a word
        # split mid-way by its column is also split by the page.
        + " td { orphans: 1; widows: 1; }",
        f"""<h1>Enquiry Log</h1>
        <table><thead><tr><th>Type</th><th>Time</th><th>Author</th><th>Link</th><th>Entry</th></tr></thead>
        <tbody>{rows}</tbody></table>""",
    )


# An enquiry log without borders whose entries run to several lines: the shape
# where Docling's table model can leave a tall cell's lines out, or put its last
# line in the row below. Its rows' tops line up with the Type column's one line.
BORDERLESS_LOG_ROWS = [
    (
        "Investigator action",
        "01/02/2026 09:00",
        "Statement taken from the caller and filed with the record after the "
        "visit, with a copy sent to the duty team for review the next morning.",
    ),
    ("Attendance", "01/02/2026 09:25", "Officer attended the address."),
    (
        "Enquiry",
        "02/02/2026 14:10",
        "House-to-house enquiries made along Mill Lane and Station Road. No "
        "one at numbers 4 to 12 saw the van, and the occupant of number 14 "
        "was away until the weekend, so a card was left asking them to call.",
    ),
    ("Closure", "03/02/2026 16:45", "Closed with no further action."),
]


def _borderless_log(css=""):
    rows = "".join(
        f"<tr><td>{kind}</td><td>{when}</td><td>{entry}</td></tr>"
        for kind, when, entry in BORDERLESS_LOG_ROWS
    )
    return _page(
        BORDERLESS + " td:last-child { width: 55%; }" + css,
        f"""<h1>Enquiry Log</h1>
        <table><tr><th>Type</th><th>Time</th><th>Entry</th></tr>{rows}</table>
        <p>{CLOSING}</p>""",
    )


# A report's details as label/value pairs in tables without borders, as report
# software prints them: one pair per row, and an author block of two pairs per
# row whose values run to two lines.
LABEL_VALUE_DETAILS = [
    ("Report no.:", "26000012345"),
    ("Dispatch type:", "Scheduled"),
    ("Occurrence type:", "Noise complaint"),
    ("Occurrence time:", "18/01/2026 22:10 - 18/01/2026 22:30"),
    ("Reported time:", "18/01/2026 22:35"),
    ("Place:", "MILL LANE / STATION ROAD JUNCTION, NEWTOWN NT1"),
    ("Source:", "Telephone"),
    ("Priority:", "Routine"),
    ("Status:", "Ongoing"),
    ("Summary:", "Noise complaint recorded; caller appears as witness."),
]
LABEL_VALUE_AUTHOR = [
    (
        ("Author:", "#1234567\nASHWORTH, ALICE"),
        ("Report time:", "19/01/2026 12:00"),
    ),
    (
        ("Entered by:", "#7654321\nBRAMLEY, BEN"),
        ("Entered time:", "19/01/2026 12:05"),
    ),
]


def _label_value():
    details = "".join(
        f'<tr><td class="label">{label}</td><td>{value}</td></tr>'
        for label, value in LABEL_VALUE_DETAILS
    )
    author = "".join(
        "<tr>"
        + "".join(
            f'<td class="label">{label}</td>'
            f'<td style="white-space: pre-line">{value}</td>'
            for label, value in pairs
        )
        + "</tr>"
        for pairs in LABEL_VALUE_AUTHOR
    )
    return _page(
        BORDERLESS
        + " .label { font-weight: bold; width: 22%; }"
        + " .author .label { width: 15%; }",
        f"""<h1>Occurrence Report</h1>
        <table>{details}</table>
        <table class="author">{author}</table>
        <p>{CLOSING}</p>""",
    )


# A whole report as report software prints one: rows set tight, labels that wrap,
# fields left empty, section headings and bullets straight below the details at
# the same spacing, then the author block.
REPORT_DETAILS = LABEL_VALUE_DETAILS + [
    ("Concluded:", "No"),
    ("Concluded date:", ""),
    ("Remarks:", ""),
]
REPORT_SECTIONS = [
    ("Associated occurrences:", []),
    (
        "Involved persons:",
        [
            "ASHWORTH, Alice / Witness / DOB: 02/01/1960",
            "BRAMLEY, Ben / Person reporting / DOB: 03/04/1971",
        ],
    ),
    ("Involved addresses:", ["MILL LANE, NEWTOWN NT1"]),
    ("Involved vehicles:", []),
]


def _pairs_table(rows):
    """A table of label/value *rows*, each a list of (label, value) pairs."""
    return (
        "<table>"
        + "".join(
            "<tr>"
            + "".join(
                f'<td class="label">{label}</td>'
                f'<td style="white-space: pre-line">{value}</td>'
                for label, value in pairs
            )
            + "</tr>"
            for pairs in rows
        )
        + "</table>"
    )


def _label_value_report():
    sections = "".join(
        f'<div class="section">{heading}</div>'
        + "".join(f"<div>&bull; {line}</div>" for line in lines)
        for heading, lines in REPORT_SECTIONS
    )
    return _page(
        "table { margin: 0; table-layout: fixed; }"
        " td { padding: 0 10px 0 0; }"
        " .label { font-weight: bold; width: 85px; }"
        " .section { font-weight: bold; font-size: 11.6pt; }",
        f"""<h1>Occurrence Report</h1>
        <div class="section">Occurrence details:</div>
        {_pairs_table([[pair] for pair in REPORT_DETAILS])}
        {sections}
        {_pairs_table(LABEL_VALUE_AUTHOR)}
        <div class="section">Reports:</div>
        <p>{CLOSING}</p>""",
    )


# A label/value block in narrow columns that keep the space at a word wrap and
# split long words (as WRAPPED_CELLS_CSS). The lines straight above and below it
# are in its labels' own font: a title, and a heading that ends in a colon.
LABEL_VALUE_WRAPPED = [
    ("Author:", "ASHWORTH, ALICE #1234567"),
    ("Entered by:", "BRAMLEY, BEN #7654321"),
    ("Report time:", "19/01/2026 12:00"),
    ("Remarks:", "Filed with the record after the visit"),
]


def _label_value_wrapped():
    return _page(
        BORDERLESS
        + " table { width: auto; margin: 0; }"
        + " td { white-space: pre-wrap !important; word-break: break-all;"
        + " width: 62px; } .label { width: 90px; }",
        f"""<h1>Report Author</h1>
        <div><b>Written by</b></div>
        {_pairs_table([[pair] for pair in LABEL_VALUE_WRAPPED])}
        <div><b>Persons involved in the report:</b></div>
        <p>{CLOSING}</p>""",
    )


# Label/value blocks over page breaks, one after another. In order: the next page
# starts with a field left empty; a two-pair block has one row on each page; a
# value is cut by the break; a table of the same width follows a block; one row
# is left over on the next page; a block with borders, which Docling reads as a
# table on each page, has a field left empty after the break; and both values of a
# two-pair row are cut.
SPLIT_SUMMARY = (
    "Caller reports loud music from the flat above, most nights since the "
    "start of the month,",
    "and has asked for a visit. A letter was sent to both flats.",
)
PAGE_BREAK = '<div style="break-before: page"></div>'


def _label_value_page_breaks():
    details = LABEL_VALUE_DETAILS
    people = "".join(
        f"<tr><td>{name}</td><td>{phone}</td></tr>"
        for name, phone, _ in PEOPLE[:3]
    )

    def block(*pairs):
        return _pairs_table([[pair] for pair in pairs])

    pages = [
        "<h1>Occurrence Reports</h1>"
        + block(*details[:3], ("Concluded:", "No")),
        block(("Concluded date:", ""), ("Remarks:", "None"))
        + f"<p>{CLOSING}</p>"
        + _pairs_table(LABEL_VALUE_AUTHOR[:1]),
        _pairs_table(LABEL_VALUE_AUTHOR[1:])
        + f"<p>{CLOSING}</p>"
        + block(details[6], ("Summary:", SPLIT_SUMMARY[0])),
        block(("", SPLIT_SUMMARY[1]), details[7])
        + f"<p>{CLOSING}</p>"
        + block(*details[6:9]),
        f'<table class="bordered">{people}</table><p>{CLOSING}</p>'
        + block(*details[6:9]),
        block(("Remarks:", "None"))
        + f"<p>{CLOSING}</p>"
        + block(*details[6:9]).replace("<table", '<table class="bordered"'),
        block(("Concluded date:", ""), ("Remarks:", "None")).replace(
            "<table", '<table class="bordered"'
        )
        + f"<p>{CLOSING}</p>"
        + _pairs_table(
            [[("Author:", "#1234567"), ("Report time:", "19/01/2026")]]
        ),
        _pairs_table(
            [[("", "ASHWORTH, ALICE"), ("", "12:00")], LABEL_VALUE_AUTHOR[1]]
        )
        + f"<p>{CLOSING}</p>",
    ]
    return _page(
        BORDERLESS
        + " table { table-layout: fixed; }"
        + " .label { font-weight: bold; width: 105px; }"
        + " .bordered td { border: 1px solid #000; padding: 4px 6px; }",
        PAGE_BREAK.join(pages),
    )


# Two-pair blocks with values missing, a paragraph after each: below a complete
# row, with each value missing in turn and then both; above one, straight after a
# one-pair block that ends in an empty field; a complete row straight after such a
# block; and with no complete row at all.
MISSING_AUTHOR = [("Author:", ""), ("Report time:", "19/01/2026 12:00")]
MISSING_TIME = [("Checked by:", "#7654321"), ("Checked time:", "")]
MISSING_BOTH = [("Closed by:", ""), ("Closed time:", "")]


def _label_value_missing():
    complete = LABEL_VALUE_AUTHOR[1]
    blocks = [
        [complete, MISSING_AUTHOR, MISSING_TIME, MISSING_BOTH],
        [MISSING_BOTH, MISSING_AUTHOR, complete],
        [MISSING_AUTHOR, MISSING_TIME],
    ]
    details = _pairs_table(
        [[pair] for pair in [*LABEL_VALUE_DETAILS[6:8], ("Remarks:", "")]]
    )
    first, second, third = (
        _pairs_table(rows) + f"<p>{CLOSING}</p>" for rows in blocks
    )
    return _page(
        BORDERLESS
        + " table { table-layout: fixed; margin: 0; }"
        + " .label { font-weight: bold; width: 105px; }",
        f"<h1>Report Authors</h1>{first}{details}{second}"
        f"{details}{_pairs_table([complete])}<p>{CLOSING}</p>{third}",
    )


# The same table with its lines drawn in different ways, or not at all, and a
# paragraph after each. A grid of thin filled boxes, as some report software
# draws one; a grid in white, which doesn't show; shaded rows; a line under each
# row; and a line under the header's words.
TABLE_LINES = {
    "filled": "td, th { position: relative; } .rule { position: absolute;"
    " left: 0; top: 0; background: #000; }"
    " .across { width: 100%; height: 0.7px; }"
    " .down { width: 0.7px; height: 100%; }",
    "white": "td, th { border: 1px solid #fff; }",
    "shaded": "tr:nth-child(odd) { background: #ddd; }",
    "ruled": "tr { border-bottom: 1px solid #000; }",
    "underlined": "th { text-decoration: underline; }",
}


def _table_lines():
    css, tables = "", ""
    for name, style in TABLE_LINES.items():
        css += f" .{name} {{ {style} }}"
        rows = PEOPLE_HEAD + PEOPLE_ROWS
        if name == "filled":
            for cell in ("<td>", "<th>"):
                rows = rows.replace(
                    cell,
                    cell + '<div class="rule across"></div>'
                    '<div class="rule down"></div>',
                )
        tables += f'<table class="{name}">{rows}</table><p>{CLOSING}</p>'
    return _page(
        "th, td { padding: 4px 10px 4px 6px; }" + css,
        f"<h1>Contacts</h1>{tables}",
    )


# Text that looks a little like a label/value block and isn't one, a page each:
# headings above paragraphs; bullets; a label and value on one line, with one
# space or two between them; justified text; and two columns of text whose left
# column has lines ending in a colon.
LOOKALIKE_COLUMNS = (
    "Please bring:<br>a warm coat and boots<br>Please do not bring:<br>"
    "a dog or a bicycle<br>Meet the others at:<br>the gate on Church View<br>",
    "The walk starts at the hall and follows the river as far as the old "
    "mill, where there is a bench and a view of the weir. It returns by "
    "Station Road and takes about two hours at an easy pace.",
)


def _label_value_lookalikes():
    headings = "".join(
        f"<p><b>{heading}</b></p><p>{OPENING}</p>"
        for heading in ("Summary:", "Persons:", "Property:")
    )
    bullets = "".join(
        f"<li>{item}</li>"
        for item in ("Bring:", "a coat", "Do not bring:", "a dog")
    )
    inline = [
        ("Name:", "Alice Ashworth"),
        ("Telephone:", "07700 900123"),
        ("Address:", "12 Mill Lane"),
    ]
    one_space = "<br>".join(f"{label} {value}" for label, value in inline)
    two_spaces = "<br>".join(
        f"{label}&nbsp; {value}" for label, value in inline
    )
    # Labels so alike in width that their values nearly line up.
    nearly_level = "Date:&nbsp; 3 March<br>Place:&nbsp; Mill Lane"
    left, right = LOOKALIKE_COLUMNS
    pages = [
        headings,
        f"<ul>{bullets}</ul>",
        f"<p>{one_space}</p><p>{two_spaces}</p><p>{nearly_level}</p>",
        f'<p style="text-align: justify; width: 190px">Note: {OPENING} '
        f"The following applies: {OPENING}</p>",
        f'<div class="columns"><p>{left}</p><p>{right}</p></div>',
    ]
    return _page(
        ".page + .page { break-before: page; }"
        " .columns { display: flex; }"
        " .columns p { width: 45%; margin: 0 5% 0 0; }",
        "".join(f'<div class="page">{page}</div>' for page in pages),
    )


# Paragraphs that run over page breaks. With no page header or footer between
# its halves, Docling joins one back together.
def _page_split_paragraphs():
    paragraphs = "".join(
        f"<p>Visit {n} was made to {n} Station Road, where the occupant said "
        + "that the van had been parked outside since the weekend and that "
        "nobody had been seen near it, although the engine was heard running "
        "late in the evening and again before it was light. "
        * 3
        + "The visit was logged.</p>"
        for n in range(1, 19)
    )
    return _page(
        "@page { @top-center { content: none } @bottom-right { content: none } }",
        f"<h1>Visit Statements</h1>{paragraphs}",
    )


# Tables on consecutive pages that are not one table: different widths, and a
# paragraph between two of the same width.
def _separate_tables():
    three = "".join(
        f"<tr><td>{name}</td><td>{phone}</td><td>{address}</td></tr>"
        for name, phone, address in PAGE_SPLIT_PEOPLE[:28]
    )
    two = "".join(
        f"<tr><td>{name}</td><td>{phone}</td></tr>"
        for name, phone, _ in PAGE_SPLIT_PEOPLE[:5]
    )
    return _page(
        BORDERED,
        f"""<h1>Contacts</h1>
        <table>{PEOPLE_HEAD}{three}</table>
        <table style="break-before: page"><tr><th>Name</th><th>Telephone</th></tr>{two}</table>
        <table style="break-before: page">{PEOPLE_HEAD}{three}</table>
        <p style="break-before: page">{CLOSING}</p>
        <table>{PEOPLE_HEAD}{three}</table>""",
    )


FIXTURES = {
    "bordered": _people_record(BORDERED),
    "borderless": _people_record(BORDERLESS),
    "merged_cells": _page(
        BORDERED,
        """<h1>Visit Log</h1>
        <table>
          <tr><th colspan="3">Visits in March</th></tr>
          <tr><th>Date</th><th>Visitor</th><th>Notes</th></tr>
          <tr><td rowspan="2">3 March</td><td>Alice Ashworth</td><td>Called on 07700 900123</td></tr>
          <tr><td>Ben Bramley</td><td>Visited 4 Station Road</td></tr>
          <tr><td>9 March</td><td colspan="2">No contact made</td></tr>
        </table>""",
    ),
    "two_column": _page(
        "main { column-count: 2; column-gap: 1cm; }",
        "<h1>Community Newsletter</h1><main>"
        + "".join(f"<p>{text}</p>" for text in TWO_COLUMN_PARAGRAPHS)
        + "</main>",
    ),
    "wrapped_cells": _wrapped_cells(),
    "running_header": _running_header(),
    "page_split_table": _page_split_table(),
    "page_split_paragraphs": _page_split_paragraphs(),
    "split_row": _split_rows(),
    "separate_tables": _separate_tables(),
    "borderless_log": _borderless_log(),
    # The same log with each cell centred in its row, as a browser prints a
    # table by default: a tall entry starts above its row's Type and Time.
    "centred_log": _borderless_log("th, td { vertical-align: middle; }"),
    "label_value": _label_value(),
    "label_value_report": _label_value_report(),
    "label_value_wrapped": _label_value_wrapped(),
    "label_value_page_breaks": _label_value_page_breaks(),
    "label_value_missing": _label_value_missing(),
    "table_lines": _table_lines(),
    "label_value_lookalikes": _label_value_lookalikes(),
    "hyphen": _page(
        "p { width: 225px; }",
        f"<h1>Visit Note</h1><p>{HYPHEN_TEXT}</p>",
    ),
}


def main():
    import django

    django.setup()
    from weasyprint import HTML

    from training.loader import PDF_LAYOUT_MODELS_PATH, _load_pdf_layout_model

    # Names on the command line build only those fixtures.
    names = sys.argv[1:] or list(FIXTURES)
    converter = _load_pdf_layout_model(PDF_LAYOUT_MODELS_PATH)
    for name in names:
        html = FIXTURES[name]
        pdf_path = HERE / f"{name}.pdf"
        HTML(string=html).write_pdf(pdf_path)
        layout = converter.convert(str(pdf_path)).document
        layout.save_as_json(HERE / f"{name}.layout.json")
        print(pdf_path.name)


if __name__ == "__main__":
    main()
