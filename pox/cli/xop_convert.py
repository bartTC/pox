"""Convert Excel to PO files."""

import argparse
import re
import sys
from dataclasses import dataclass
from pathlib import Path
from zipfile import BadZipFile

import polib
from openpyxl import Workbook, load_workbook
from openpyxl.utils.exceptions import InvalidFileException

from pox.base import ArgumentFormatter, BaseConverter, is_safe_language
from pox.spreadsheet import (
    COMMENT_HEADER,
    CONTEXT_HEADER,
    EMPTY_CONTEXT,
    FLAGS_HEADER,
    OBSOLETE_HEADER,
    OBSOLETE_MARKER,
    PO_HEADER_COMMENT_SHEET,
    PO_HEADER_SHEET,
    REFERENCES_HEADER,
    SOURCE_SINGULAR_HEADER,
    TCOMMENT_HEADER,
    parse_references,
    unescape_cell_text,
)
from pox.styles import NOT_APPLICABLE_PATTERN, YELLOW
from pox.utils import dedent
from pox.warnings import ConversionError as E

# The import always writes UTF-8, whatever the exported PO file was stored in
CHARSET = re.compile(r"charset=[^\s;]+", re.IGNORECASE)

# Headers of the visible context and source columns
LABEL_HEADER = "Context"
SOURCE_HEADER = "Source Language"

# The only release whose export shifted plural rows, see is_shifted_row()
SHIFTED_ROWS_VERSION = "1.2.0"


def is_singular_row(cells: tuple, layout: "SheetLayout") -> bool:
    """
    Return whether a row holds a singular message, judging by its cells alone.

    Only for sheets without the hidden singular-source column, which otherwise
    tells the two apart. Those sheets have plural rows only if they have
    several translation columns.

    The export hatches the extra plural columns of singular rows. Any hatched
    cell is enough, so a translator pasting over one of them doesn't turn the
    row into a plural entry.

    Sheets from 1.1.0 and older predate the hatching. Their exporter gave
    plural rows either a value in every plural cell or the yellow "empty" fill,
    so extra cells that are all blank and not yellow belong to a singular row.
    """
    if layout.num_translation_cols == 1:
        return True
    first = layout.translation_col + 1
    extra = cells[first : first + layout.num_translation_cols - 1]
    # A cell that was never written has no fill at all
    fills = [c.fill for c in extra if c.fill]
    if any(fill.fill_type == NOT_APPLICABLE_PATTERN for fill in fills):
        return True
    return all(not c.value for c in extra) and not any(
        fill.fgColor.rgb == YELLOW for fill in fills
    )


def wraps_text(cell: object) -> bool:
    """Return whether a cell still has the text wrapping the export gave it."""
    alignment = getattr(cell, "alignment", None)
    return bool(alignment and alignment.wrap_text)


def is_shifted_row(cells: tuple, row: list[str], layout: "SheetLayout") -> bool:
    r"""
    Return whether a row of a 1.2.0 sheet sits one column to the right.

    See pop_unlabeled_singular() for how such rows came about. They are the
    only ones with a cell past the "Flags" header, which holds their flags and,
    like every cell the export wrote, wraps its text. With that cell and two
    lines of source the row is shifted, even if the source was edited. A sheet
    with nothing past "Flags" has no shifted rows at all.

    An editor may have dropped the formatting or an empty flags cell. The row
    then counts as shifted if its source starts with the value under "Context
    (original)" and a newline, unless has_matching_context() says the value is
    a real context.
    """
    context_col, flags_col = layout.context_col, layout.flags_col
    if not layout.may_have_shifted_rows or context_col is None or flags_col is None:
        return False
    singular = row[context_col]
    if not singular or len(cells) <= flags_col + 1:
        return False
    source = row[layout.source_col]
    if wraps_text(cells[flags_col + 1]) and "\n" in source:
        return True
    if not source.startswith(f"{singular}\n"):
        return False
    return not has_matching_context(cells, row, layout, singular)


def has_matching_context(
    cells: tuple,
    row: list[str],
    layout: "SheetLayout",
    value: str,
) -> bool:
    """
    Tell a real context that matches the first source line from a singular.

    The value is the one under "Context (original)". In a row that isn't
    shifted, the visible context repeats it, or reads "obsolete" like the
    value under "Obsolete". A shifted row can read "obsolete" in both places
    too, if that is its real context, but then its translation isn't italic
    as in obsolete rows.
    """
    marker = row[layout.obsolete_col] if layout.obsolete_col is not None else ""
    label = row[layout.label_col]
    if not marker:
        return label == value
    font = getattr(cells[layout.translation_col], "font", None)
    return bool(marker == label == OBSOLETE_MARKER and font and font.italic)


def pop_unlabeled_singular(
    cells: tuple,
    row: list[str],
    layout: "SheetLayout",
) -> str | None:
    """
    Repair a plural row exported by 1.2.0 for a language with one plural form.

    That version left out the header of the singular-source column in such
    sheets but still wrote the value, so in plural rows every hidden value sits
    one column to the right of its header and the singular msgid sits under
    "Context (original)". The value is removed from the row, which puts the
    rest back under their headers, and returned.

    Return None for every other row, which is left as it is.
    """
    if layout.context_col is None or not is_shifted_row(cells, row, layout):
        return None
    return row.pop(layout.context_col)


def cell_text(value: object) -> str:
    """
    Return a cell value as the text the translator typed.

    Excel stores input like "42" or "3.5" as a number, but PO entries need
    strings. Characters a cell can't hold come back from their _xHHHH_ form.
    """
    if value is None:
        return ""
    return unescape_cell_text(str(value))


def split_plural_source(source: str, singular: str | None) -> tuple[str, str]:
    r"""
    Return (msgid, msgid_plural) for a plural row.

    The source cell shows "singular\nplural" and the hidden column holds the
    exact singular, so stripping it off yields the plural. If the source cell
    was edited, it is kept whole as the plural. Legacy sheets have no hidden
    column and only ever showed the plural msgid, so it is used for both.
    """
    if not singular:
        return source, source
    return singular, source.removeprefix(f"{singular}\n")


def read_po_header(wb: Workbook) -> dict[str, str]:
    """
    Return the PO header fields stored by the export.

    Older exports don't have the sheet; the import then writes only
    Content-Type and Language.
    """
    if PO_HEADER_SHEET not in wb.sheetnames:
        return {}
    rows = wb[PO_HEADER_SHEET].iter_rows(min_row=2, values_only=True)
    return {cell_text(key): cell_text(value) for key, value, *_ in rows if key}


def read_po_header_comment(wb: Workbook) -> str:
    """Return the comment above the PO header, if the export stored one."""
    if PO_HEADER_COMMENT_SHEET not in wb.sheetnames:
        return ""
    rows = wb[PO_HEADER_COMMENT_SHEET].iter_rows(max_row=1, values_only=True)
    return next((cell_text(row[0]) for row in rows if row), "")


@dataclass(frozen=True)
class SheetLayout:
    """Where each kind of value lives in a translations sheet."""

    # Columns: id, Context, Source Language, Translation, [extra plural cols...]
    # They are found by their headers, so a column a translator inserted for
    # notes doesn't shift them. Sheets with other headers use these positions.
    label_col: int
    source_col: int
    translation_col: int
    num_translation_cols: int
    # Holds the singular msgid of plural rows and is empty in singular rows.
    # Exports before this column existed only carry the plural msgid, and
    # 1.2.0 left it out for languages with a single plural form.
    singular_col: int | None
    # Older exports only have the visible Context column, where "obsolete"
    # replaces the context of obsolete entries.
    context_col: int | None
    obsolete_col: int | None
    # Exports before these columns existed don't carry comments or flags
    tcomment_col: int | None
    comment_col: int | None
    references_col: int | None
    flags_col: int | None
    width: int
    # Whether plural rows may sit one column to the right of their headers,
    # see is_shifted_row().
    may_have_shifted_rows: bool = False

    @classmethod
    def from_header(cls, header: list, version: str | None = None) -> "SheetLayout":
        """
        Find the columns by their header names.

        The version is the one of the export that wrote the sheet. Only 1.2.0
        shifted rows, and only in sheets with a single translation column and
        no singular-source header. A sheet that lost its version is treated as
        if it could be such a sheet.
        """

        def find(name: str) -> int | None:
            return header.index(name) if name in header else None

        translations = [
            i for i, h in enumerate(header) if h and str(h).startswith("Translation")
        ]
        singular_col = find(SOURCE_SINGULAR_HEADER)
        return cls(
            may_have_shifted_rows=(
                version in {None, SHIFTED_ROWS_VERSION}
                and singular_col is None
                and len(translations) == 1
            ),
            label_col=find(LABEL_HEADER) or 1,
            source_col=find(SOURCE_HEADER) or 2,
            translation_col=translations[0] if translations else 3,
            num_translation_cols=len(translations),
            singular_col=singular_col,
            context_col=find(CONTEXT_HEADER),
            obsolete_col=find(OBSOLETE_HEADER),
            tcomment_col=find(TCOMMENT_HEADER),
            comment_col=find(COMMENT_HEADER),
            references_col=find(REFERENCES_HEADER),
            flags_col=find(FLAGS_HEADER),
            width=len(header),
        )


def row_to_entry(cells: tuple, layout: SheetLayout) -> polib.POEntry | None:
    """
    Build a PO entry from a sheet row, or return None for a row without source.

    The id isn't needed: a row whose id a translator cleared is still an entry.
    """
    row = [cell_text(c.value) for c in cells]
    # Hand-edited sheets can have rows shorter than the header
    row += [""] * (layout.width - len(row))
    if not row[layout.source_col]:
        return None

    unlabeled_singular = pop_unlabeled_singular(cells, row, layout)
    row += [""] * (layout.width - len(row))

    entry = _row_to_bare_entry(cells, row, layout, unlabeled_singular)
    if layout.tcomment_col is not None:
        entry.tcomment = row[layout.tcomment_col]
    if layout.comment_col is not None:
        entry.comment = row[layout.comment_col]
    if layout.references_col is not None:
        entry.occurrences = parse_references(row[layout.references_col])
    if layout.flags_col is not None:
        entry.flags = [f.strip() for f in row[layout.flags_col].split(",") if f.strip()]
    return entry


def _row_to_bare_entry(
    cells: tuple,
    row: list[str],
    layout: SheetLayout,
    unlabeled_singular: str | None,
) -> polib.POEntry:
    """
    Build a PO entry's context, msgids and translations from a sheet row.

    A row is a plural entry if it has a singular msgid in the hidden column,
    however many translation columns the language has. Sheets without that
    column fall back to pop_unlabeled_singular() and is_singular_row().
    """
    if layout.context_col is not None and layout.obsolete_col is not None:
        context = row[layout.context_col] or None
        if context == EMPTY_CONTEXT:
            context = ""
        obsolete = bool(row[layout.obsolete_col])
    else:
        label = row[layout.label_col]
        obsolete = label == OBSOLETE_MARKER
        context = None if obsolete else label or None
    msgid = row[layout.source_col]

    n = layout.num_translation_cols
    first = layout.translation_col
    if layout.singular_col is not None:
        singular: str | None = row[layout.singular_col]
        is_plural = bool(singular)
    elif unlabeled_singular:
        singular, is_plural = unlabeled_singular, True
    else:
        singular, is_plural = None, not is_singular_row(cells, layout)

    if is_plural:
        msgid, msgid_plural = split_plural_source(msgid, singular)
        entry = polib.POEntry(
            msgid=msgid,
            msgid_plural=msgid_plural,
            msgctxt=context,
            obsolete=obsolete,
        )
        entry.msgstr_plural = {pi: row[first + pi] for pi in range(n)}
        return entry

    return polib.POEntry(
        msgid=msgid,
        msgstr=row[first],
        msgctxt=context,
        obsolete=obsolete,
    )


class Excel2PoConverter(BaseConverter):
    """Convert Excel spreadsheets back to PO files."""

    options: argparse.Namespace
    # Output path -> spreadsheet it was written from, to catch overwrites
    outputs: dict[Path, Path]

    def __init__(self, options: argparse.Namespace) -> None:
        """Initialize converter and validate output directory."""
        self.options = options
        self.outputs = {}

        if options.outdir and not options.outdir.is_dir():
            self.fail(f'The output directory "{options.outdir}" does not exist.')

        self.check_filename(options.filename, lang="")

    def run(self) -> None:
        """Convert all provided xlsx files to PO format."""
        for xlsx_path in self.options.xlsx_file:
            self.convert_xlsx(Path(xlsx_path))

    def convert_xlsx(self, path: Path) -> None:
        """Parse an xlsx file and write a corresponding PO file."""
        try:
            wb = load_workbook(str(path), read_only=True, data_only=True)
        except (OSError, BadZipFile, InvalidFileException):
            self.fail(E.XLSX_UNREADABLE.value.format(p=path))

        # Read custom properties for metadata
        props = {prop.name: prop.value for prop in wb.custom_doc_props}
        language = props.get("Language")

        if not language:
            self.warning(f'No "Language" property found in "{path}". Using filename.')
            language = path.stem.split("_", 1)[-1] if "_" in path.stem else "unknown"

        out_path = self.claim_output(path, language)
        if out_path is None:
            wb.close()
            return

        po = self.read_catalog(wb, path, language, version=props.get("PoxConvert"))
        wb.close()

        po.save(str(out_path))
        self.ok(f"Created {out_path}")

    def claim_output(self, path: Path, language: str) -> Path | None:
        """
        Return where the PO file of a spreadsheet goes, or None to skip it.

        Two spreadsheets of one language would write the same PO file. The
        first is kept instead of overwritten.
        """
        if not is_safe_language(language):
            self.fail(E.UNSAFE_LANGUAGE.value.format(p=path, language=language))

        out_path: Path = self.options.outdir / self.options.filename.format(
            lang=language,
        )
        if other := self.outputs.get(out_path.resolve()):
            self.warning(
                E.SAME_PO_OUTPUT.value.format(p=path, other=other, out=out_path),
            )
            return None
        self.outputs[out_path.resolve()] = path
        return out_path

    def read_catalog(
        self,
        wb: Workbook,
        path: Path,
        language: str,
        version: str | None,
    ) -> polib.POFile:
        """Build the PO file from the sheets of a workbook."""
        ws = next(
            (wb[name] for name in wb.sheetnames if name.startswith("Translations")),
            None,
        )
        if ws is None:
            self.fail(f'No "Translations" sheet found in "{path}".')

        po = polib.POFile()
        po.metadata = read_po_header(wb) or {
            "Content-Type": "text/plain; charset=UTF-8",
        }
        po.metadata["Language"] = language
        if content_type := po.metadata.get("Content-Type"):
            po.metadata["Content-Type"] = CHARSET.sub("charset=UTF-8", content_type)
        po.header = read_po_header_comment(wb)

        rows = list(ws.iter_rows())
        if len(rows) <= 1:
            self.fail(f'Not enough rows in "{path}".')

        layout = SheetLayout.from_header([c.value for c in rows[0]], version=version)
        if not layout.num_translation_cols:
            self.fail(E.NO_TRANSLATION_COLUMN.value.format(p=path))

        # A copied row would make a PO file that msgfmt rejects, so only the
        # first row of each message is used.
        seen: dict[tuple[str | None, str, bool], int] = {}
        for number, cells in enumerate(rows[1:], start=2):  # Skip header
            entry = row_to_entry(cells, layout)
            if entry is None:
                continue
            key = (entry.msgctxt, entry.msgid, bool(entry.obsolete))
            if key in seen:
                self.warning(
                    E.DUPLICATE_ROW.value.format(
                        row=number,
                        p=path,
                        other=seen[key],
                        msgid=entry.msgid,
                    ),
                )
                continue
            seen[key] = number
            po.append(entry)
        return po


def main() -> None:  # pragma: no cover - standalone CLI, see pox.cli.main
    """Run the Excel-to-PO CLI command."""
    parser = argparse.ArgumentParser(
        prog="xop-convert",
        formatter_class=ArgumentFormatter,
        description=dedent(
            """
            Convert Excel Spreadsheets back to .po files.

                %(prog)s path/to/translations.xlsx
            """,
        ),
    )
    parser.add_argument(
        nargs="+",
        type=str,
        dest="xlsx_file",
        metavar="PATH_TO_XLSX_FILE",
        help="Space separated path to one or more .xlsx files.",
    )
    parser.add_argument(
        "-o",
        "--outdir",
        type=Path,
        default=Path(),
        help="The path to store the generated .po files. Default: .",
    )
    parser.add_argument(
        "-f",
        "--filename",
        type=str,
        default="{lang}.po",
        help=dedent(
            """
            The filename format for the generated .po files. You can use
            the variable `{lang}`.

            Default: {lang}.po
            """,
        ),
    )
    options = parser.parse_args()

    convert = Excel2PoConverter(options=options)
    convert.run()


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        sys.stdout.write("\nOK, bye \U0001f622\n")
