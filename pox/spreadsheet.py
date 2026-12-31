"""Spreadsheet generation for pox."""

import re
from pathlib import Path
from typing import Any

from openpyxl.packaging.custom import StringProperty
from openpyxl.styles import PatternFill
from openpyxl.styles.fills import FILL_SOLID
from openpyxl.utils import get_column_letter
from openpyxl.workbook import Workbook
from openpyxl.worksheet.worksheet import Worksheet

from . import __version__
from .datastructures import (
    Message,
    PluralTranslation,
    SingularTranslation,
    SpreadsheetContext,
)
from .styles import (
    EMPTY_BORDER,
    EMPTY_BORDER_BOTTOM,
    EMPTY_BORDER_SINGLE,
    EMPTY_BORDER_TOP,
    ROW_STRIPE,
)
from .styles import (
    SpreadsheetStyles as S,
)

# Header of the hidden column holding the exact singular msgid of plural
# entries. The visible source cell shows both forms, but splitting that text
# back apart is ambiguous when the msgid itself contains newlines. A value in
# this column is also what marks a row as a plural entry for the import.
SOURCE_SINGULAR_HEADER = "Source Language (singular)"

# Headers of hidden columns holding each entry's exact context and obsolete
# flag. The visible Context column shows "obsolete" for obsolete entries, which
# alone can't be told apart from a real context named "obsolete".
CONTEXT_HEADER = "Context (original)"
OBSOLETE_HEADER = "Obsolete"
OBSOLETE_MARKER = "obsolete"

# What the hidden context column holds for an entry with an empty context
# (msgctxt ""), which an empty cell couldn't tell from no context. A NUL can't
# be part of a real context and is stored as the escape sequence _x0000_.
EMPTY_CONTEXT = "\0"

# Excel's "Text" number format
TEXT_FORMAT = "@"

# Hidden sheet holding the PO file's header fields. Custom document
# properties would be simpler, but Excel limits their values to 255 characters.
PO_HEADER_SHEET = "PO Header"

# Hidden sheet holding the comment above the PO header in its first cell,
# usually the copyright and the translators. Only there if the file has one.
PO_HEADER_COMMENT_SHEET = "PO Header Comment"

# Headers of hidden columns carrying the rest of each entry through the
# roundtrip: "#" and "#." comments, "#:" references, and "#," flags.
TCOMMENT_HEADER = "Translator Comment"
COMMENT_HEADER = "Developer Comment"
REFERENCES_HEADER = "References"
FLAGS_HEADER = "Flags"

METADATA_HEADERS = (
    SOURCE_SINGULAR_HEADER,
    CONTEXT_HEADER,
    OBSOLETE_HEADER,
    TCOMMENT_HEADER,
    COMMENT_HEADER,
    REFERENCES_HEADER,
    FLAGS_HEADER,
)


# Excel's limit for the text of one cell. openpyxl cuts longer text off.
MAX_CELL_LENGTH = 32767

# A carriage return doesn't survive in a cell and other control characters
# aren't allowed in one. The file format writes them as _xHHHH_, and a literal
# _xHHHH_ with its first underscore written as _x005F_. Once Excel has saved
# the sheet, openpyxl drops that _x005F_ on reading, so a literal _xHHHH_ then
# comes back as the character it names.
ESCAPE_SEQUENCE = re.compile(r"_x([0-9A-Fa-f]{4})_")
UNSTORABLE_CHARACTERS = re.compile(r"[\x00-\x08\x0b-\x1f]")


class CellTooLongError(ValueError):
    """A text is longer than a spreadsheet cell can hold."""


def escape_cell_text(text: str) -> str:
    """
    Return the text as it can be stored in a cell.

    Raises:
        CellTooLongError: If the text doesn't fit into a cell.

    """
    text = ESCAPE_SEQUENCE.sub(lambda m: f"_x005F{m.group()}", text)
    text = UNSTORABLE_CHARACTERS.sub(lambda m: f"_x{ord(m.group()):04X}_", text)
    if len(text) > MAX_CELL_LENGTH:
        raise CellTooLongError(text)
    return text


def unescape_cell_text(text: str) -> str:
    """Return the text a cell written with escape_cell_text() stands for."""
    return ESCAPE_SEQUENCE.sub(lambda m: chr(int(m.group(1), 16)), text)


def cell_value(value: object) -> object:
    """Return a value as it is written to a cell."""
    return escape_cell_text(value) if isinstance(value, str) else value


def count_translation_columns(
    messages: list[Message], plural_hints: dict[int, str]
) -> int:
    """
    Return how many translation columns the sheet needs.

    Without plural messages that is one. With them it is one per plural form
    of the language: two for German, one for Japanese. An entry with more
    forms than the Plural-Forms header announces still gets a column for each.
    """
    forms = [
        max(m.translation.msgstr, default=0) + 1
        for m in messages
        if isinstance(m.translation, PluralTranslation)
    ]
    if not forms:
        return 1
    return max(len(plural_hints), *forms)


def format_references(occurrences: tuple[tuple[str, str], ...]) -> str:
    """Return "#:" references as one "file:line" (or "file") per line."""
    return "\n".join(f"{f}:{line}" if line else f for f, line in occurrences)


def parse_references(text: str) -> list[tuple[str, str]]:
    """Turn format_references() output back into (file, line) pairs."""
    result = []
    for ref in text.splitlines():
        path, sep, line = ref.rpartition(":")
        result.append((path, line) if sep and line.isdigit() else (ref, ""))
    return result


def apply_styles(ws: Worksheet, row_idx: int, row_data: list | tuple) -> None:
    """Apply styles from (value, style) tuples to the cells of the given row."""
    for col_idx, cell_data in enumerate(row_data, start=1):
        if not isinstance(cell_data, tuple) or len(cell_data) <= 1:  # pragma: no cover
            continue
        style = cell_data[1]
        cell = ws.cell(row=row_idx, column=col_idx)
        style_dict = style.value
        for attr, value in style_dict.items():
            setattr(cell, attr, value)


def keep_formulas_as_text(ws: Worksheet, row_idx: int) -> None:
    """
    Store text starting with "=" as text, not as a formula.

    openpyxl writes such strings as formulas, so "=== Section ===" would come
    back empty on import, and a source string like "=HYPERLINK(...)" would run
    in the translator's Excel. quotePrefix makes Excel show and keep it as text.
    """
    for cell in ws[row_idx]:
        if isinstance(cell.value, str) and cell.value.startswith("="):
            cell.data_type = "s"
            cell.quotePrefix = True


def apply_empty_borders(ws: Worksheet, translation_col: int, num_cols: int) -> None:
    """
    Apply thick black borders around contiguous groups of empty translation cells.

    Scans translation columns and draws a thick black border box around each
    contiguous vertical run of empty (MSG_STR_EMPTY) cells.
    """
    # header is row 1, data starts at row 2
    data_start = 2
    data_end = ws.max_row

    for col in range(translation_col, translation_col + num_cols):
        # Collect row indices that have the empty style (yellow fill)
        empty_rows = []
        for row in range(data_start, data_end + 1):
            cell = ws.cell(row=row, column=col)
            if cell.fill and cell.fill.fgColor and cell.fill.fgColor.rgb == "FFFFF2CC":
                empty_rows.append(row)

        # Group contiguous rows and apply borders
        if not empty_rows:
            continue

        groups = []
        start = empty_rows[0]
        prev = empty_rows[0]
        for r in empty_rows[1:]:
            if r == prev + 1:
                prev = r
            else:
                groups.append((start, prev))
                start = r
                prev = r
        groups.append((start, prev))

        for group_start, group_end in groups:
            if group_start == group_end:
                ws.cell(row=group_start, column=col).border = EMPTY_BORDER_SINGLE
            else:
                ws.cell(row=group_start, column=col).border = EMPTY_BORDER_TOP
                for r in range(group_start + 1, group_end):
                    ws.cell(row=r, column=col).border = EMPTY_BORDER
                ws.cell(row=group_end, column=col).border = EMPTY_BORDER_BOTTOM


def format_as_text(ws: Worksheet, first_col: int, num_cols: int) -> None:
    """
    Format the data cells of the given columns as Text.

    Excel then keeps what translators type as typed, instead of turning "1/2"
    into a date, "42" into a number, or "=..." into a formula.
    """
    for row in ws.iter_rows(
        min_row=2, min_col=first_col, max_col=first_col + num_cols - 1
    ):
        for cell in row:
            cell.number_format = TEXT_FORMAT


def add_po_header_sheet(wb: Workbook, metadata: dict[str, str]) -> None:
    """Store the PO header fields in a hidden sheet for the import."""
    ws = wb.create_sheet(PO_HEADER_SHEET)
    ws.sheet_state = "hidden"
    ws.append(["Field", "Value"])
    for row_idx, (key, value) in enumerate(metadata.items(), start=2):
        ws.append([cell_value(key), cell_value(value)])
        keep_formulas_as_text(ws, row_idx)


def add_po_header_comment_sheet(wb: Workbook, comment: str) -> None:
    """Store the comment above the PO header in a hidden sheet for the import."""
    ws = wb.create_sheet(PO_HEADER_COMMENT_SHEET)
    ws.sheet_state = "hidden"
    ws.append([cell_value(comment)])
    keep_formulas_as_text(ws, 1)


def apply_row_stripes(ws: Worksheet, data_start: int, data_end: int) -> None:
    """Apply alternating row stripes to data rows for readability."""
    stripe_fill = PatternFill(fill_type=FILL_SOLID, fgColor=ROW_STRIPE)
    for row in range(data_start, data_end + 1):
        if (row - data_start) % 2 == 1:
            for col in range(1, ws.max_column + 1):
                cell = ws.cell(row=row, column=col)
                # Only apply stripe if the cell doesn't already have a fill
                if (
                    not cell.fill
                    or not cell.fill.fgColor
                    or cell.fill.fgColor.rgb == "00000000"
                ):
                    cell.fill = stripe_fill


class SpreadsheetGenerator:
    """Generate Excel spreadsheets from translation data."""

    outdir: Path

    def __init__(self, outdir: Path) -> None:
        """Initialize generator with output directory."""
        self.outdir = outdir

    def get_tabledata(
        self,
        messages: list[Message],
        context: SpreadsheetContext,
    ) -> list[Any]:
        """
        Generate a matrix array of messages for a table.

        id  Context     Singular Form   Translation
         1              Hello World     Hallo Welt
         2  Keep short  Sausage         Wurst
         3  obsolete    ~~Nudel~~       ~~Noodle~~

        Attach a format to each cell.
        """
        plural_hints = context.plural_form_hints or {}
        # Whether an entry is plural doesn't depend on the number of forms:
        # Japanese has one, yet its plural entries still have two source strings.
        has_plurals = any(m.is_plural for m in messages)
        num_plurals = count_translation_columns(messages, plural_hints)

        # Extra columns beyond the base "Translation" column (which holds form 0)
        extra_cols = num_plurals - 1

        base_translation_label = "Translation"
        if num_plurals > 1:
            hint = plural_hints.get(0, "Singular")
            base_translation_label = f"Translation ({hint})"

        header = [
            ("id", S.HEADER),
            ("Context", S.HEADER),
            ("Source Language", S.HEADER),
            (base_translation_label, S.HEADER),
        ]

        # Add extra plural translation headers (forms 1, 2, ...)
        for i in range(1, num_plurals):
            hint = plural_hints.get(i, f"Plural Form {i + 1}")
            header.append((f"Translation ({hint})", S.HEADER))
        if has_plurals:
            header.append((SOURCE_SINGULAR_HEADER, S.HEADER))
        header.extend(
            (h, S.HEADER)
            for h in (
                CONTEXT_HEADER,
                OBSOLETE_HEADER,
                TCOMMENT_HEADER,
                COMMENT_HEADER,
                REFERENCES_HEADER,
                FLAGS_HEADER,
            )
        )

        data = []
        for i, m in enumerate(messages):
            metadata = [
                (EMPTY_CONTEXT if m.context == "" else m.context, S.MSG_ID),
                (OBSOLETE_MARKER if m.obsolete else "", S.MSG_ID),
                (m.tcomment, S.MSG_ID),
                (m.comment, S.MSG_ID),
                (format_references(m.occurrences), S.MSG_ID),
                (", ".join(m.flags), S.MSG_ID),
            ]
            t = m.translation
            msg_str_style = S.MSG_ID
            if m.obsolete:
                msg_str_style = S.MSG_STR_OBSOLETE
            elif isinstance(t, SingularTranslation) and t.msgstr == "":
                msg_str_style = S.MSG_STR_EMPTY

            row: list[tuple[Any, S]]
            if isinstance(t, PluralTranslation):
                # For plural messages, the first translation is form 0 (singular),
                # the second is form 1 (plural), and any additional go into extra cols.
                msgstr_dict = t.msgstr

                # Check if any plural form is empty
                if any(v == "" for v in msgstr_dict.values()):
                    msg_str_style = S.MSG_STR_EMPTY

                source = f"{t.msgid}\n{t.msgid_plural}"
                row = [
                    (i + 1, S.ID),
                    (OBSOLETE_MARKER if m.obsolete else m.context, S.CONTEXT),
                    (source, S.MSG_ID),
                    (msgstr_dict.get(0, ""), msg_str_style),
                ]
                row.extend(
                    (msgstr_dict.get(pi, ""), msg_str_style)
                    for pi in range(1, num_plurals)
                )
                row.append((t.msgid, S.MSG_ID))
            else:
                row = [
                    (i + 1, S.ID),
                    (OBSOLETE_MARKER if m.obsolete else m.context, S.CONTEXT),
                    (t.msgid, S.MSG_ID),
                    (t.msgstr, msg_str_style),
                ]
                row.extend([("", S.MSG_STR_NOT_APPLICABLE)] * extra_cols)
                if has_plurals:
                    row.append(("", S.MSG_ID))
            row.extend(metadata)
            data.append(row)

        return [
            header,
            *data,
        ]

    def generate(self, filename: str, context: SpreadsheetContext) -> Path:
        """Generate the spreadsheet file."""
        wb = Workbook()

        # Attach the language as a custom property
        props = [
            StringProperty(name="Language", value=context.language),
            StringProperty(name="PoxConvert", value=__version__),
        ]

        for p in props:
            wb.custom_doc_props.append(p)

        # Delete the auto generated "Sheet" worksheet
        del wb[wb.sheetnames[0]]

        ws: Worksheet = wb.create_sheet(f"Translations ({context.language})", index=0)

        # Remove all gridlines
        ws.sheet_view.showGridLines = False

        # Generate the main spreadsheet for translations
        data = self.get_tabledata(
            messages=context.messages,
            context=context,
        )

        for row_idx, row in enumerate(data, start=1):
            ws.append([cell_value(cell[0]) for cell in row])
            apply_styles(ws, row_idx, row)
            keep_formulas_as_text(ws, row_idx)

        # Freeze the header row
        ws.freeze_panes = "A2"

        # Set column widths
        ws.column_dimensions["A"].width = 6  # id
        ws.column_dimensions["B"].width = 20  # Context
        ws.column_dimensions["C"].width = 55  # Singular Form
        ws.column_dimensions["D"].width = 55  # Translation
        # Extra plural columns
        for i in range(5, ws.max_column + 1):
            ws.column_dimensions[get_column_letter(i)].width = 55

        # Hide the columns that only exist for the import
        for cell in ws[1]:
            if cell.value in METADATA_HEADERS:
                ws.column_dimensions[cell.column_letter].hidden = True

        # Apply alternating row stripes (data starts at row 2)
        if ws.max_row > 1:
            apply_row_stripes(ws, data_start=2, data_end=ws.max_row)

        # Apply thick black borders around empty translation columns
        num_translation_cols = count_translation_columns(
            context.messages, context.plural_form_hints or {}
        )
        apply_empty_borders(ws, translation_col=4, num_cols=num_translation_cols)

        format_as_text(ws, first_col=4, num_cols=num_translation_cols)

        add_po_header_sheet(wb, context.metadata)
        if context.header_comment:
            add_po_header_comment_sheet(wb, context.header_comment)

        # Write out the Excel spreadsheet and return its generated filename.
        path = self.output_path(filename, context)
        wb.save(path)
        return path

    def output_path(self, filename: str, context: SpreadsheetContext) -> Path:
        """Return where generate() writes the spreadsheet for this context."""
        return self.outdir / filename.format(
            lang=context.language,
            date=context.created.strftime("%Y-%m-%d"),
        )
