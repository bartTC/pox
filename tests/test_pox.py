"""Tests for PO-to-Excel conversion (pox-convert)."""

from datetime import UTC, datetime
from pathlib import Path

import pytest
from openpyxl import load_workbook

import pox
from pox.spreadsheet import (
    SpreadsheetGenerator,
    escape_cell_text,
    format_references,
    parse_references,
    unescape_cell_text,
)

from .conftest import FIXTURES, build_context


def test_generates_xlsx(tmp_path: Path, singular_po: Path) -> None:
    """Generated xlsx file exists and has the correct suffix."""
    context = build_context(singular_po)
    gen = SpreadsheetGenerator(outdir=tmp_path)
    result = gen.generate(filename="test_{lang}.xlsx", context=context)
    assert result.exists()
    assert result.suffix == ".xlsx"


def test_translations_sheet_exists(singular_xlsx: Path) -> None:
    """Workbook contains a sheet starting with 'Translations'."""
    wb = load_workbook(str(singular_xlsx))
    assert any(s.startswith("Translations") for s in wb.sheetnames)
    wb.close()


def test_header_row(singular_xlsx: Path) -> None:
    """Header row contains expected column names."""
    wb = load_workbook(str(singular_xlsx))
    ws = wb.worksheets[0]
    header = [c.value for c in ws[1]]
    assert "id" in header
    assert "Context" in header
    assert "Source Language" in header
    assert any("Translation" in str(h) for h in header)
    wb.close()


def test_header_is_bold(singular_xlsx: Path) -> None:
    """Header cells use bold font."""
    wb = load_workbook(str(singular_xlsx))
    ws = wb.worksheets[0]
    header_cell = ws.cell(row=1, column=3)
    assert header_cell.font.bold is True
    wb.close()


def test_header_row_is_frozen(singular_xlsx: Path) -> None:
    """First row is frozen for scrolling."""
    wb = load_workbook(str(singular_xlsx))
    ws = wb.worksheets[0]
    assert ws.freeze_panes == "A2"
    wb.close()


def test_singular_entries(singular_xlsx: Path) -> None:
    """Singular message IDs appear in the spreadsheet."""
    wb = load_workbook(str(singular_xlsx))
    ws = wb.worksheets[0]
    rows = list(ws.iter_rows(values_only=True))
    msgids = [r[2] for r in rows[1:] if r[0]]
    assert "Hello" in msgids
    assert "Goodbye" in msgids
    assert "Open" in msgids
    wb.close()


def test_empty_translation_has_yellow_fill(singular_xlsx: Path) -> None:
    """Empty translation cells have yellow fill."""
    wb = load_workbook(str(singular_xlsx))
    ws = wb.worksheets[0]
    for row_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
        if row[2] == "Goodbye":
            cell = ws.cell(row=row_idx, column=4)
            assert cell.fill.fgColor.rgb == "FFFFF2CC"
            break
    wb.close()


def test_empty_translation_has_border(singular_xlsx: Path) -> None:
    """Empty translation cells have left and right borders."""
    wb = load_workbook(str(singular_xlsx))
    ws = wb.worksheets[0]
    for row_idx, row in enumerate(ws.iter_rows(values_only=True), start=1):
        if row[2] == "Goodbye":
            cell = ws.cell(row=row_idx, column=4)
            assert cell.border.left.style is not None
            assert cell.border.right.style is not None
            break
    wb.close()


def test_context_column(singular_xlsx: Path) -> None:
    """Context column contains the correct msgctxt value."""
    wb = load_workbook(str(singular_xlsx))
    ws = wb.worksheets[0]
    for row in ws.iter_rows(values_only=True):
        if row[2] == "Open":
            assert row[1] == "adjective"
            break
    wb.close()


def test_custom_properties(singular_xlsx: Path) -> None:
    """Custom document property Language is set correctly."""
    wb = load_workbook(str(singular_xlsx))
    lang_prop = None
    for prop in wb.custom_doc_props:
        if prop.name == "Language":
            lang_prop = prop.value
    assert lang_prop == "de"
    wb.close()


def test_version_property(singular_xlsx: Path) -> None:
    """The import tells sheets of older versions apart by this property."""
    wb = load_workbook(str(singular_xlsx))
    props = {prop.name: prop.value for prop in wb.custom_doc_props.props}
    wb.close()
    assert props["PoxConvert"] == pox.__version__


def test_filename_variables(tmp_path: Path, singular_po: Path) -> None:
    """{lang} and {date} in the filename stand for the language and the day."""
    context = build_context(singular_po)
    context.created = datetime(2026, 1, 2, 23, 59, tzinfo=UTC)
    gen = SpreadsheetGenerator(outdir=tmp_path)
    path = gen.generate(filename="{lang}_{date}.xlsx", context=context)
    assert path == tmp_path / "de_2026-01-02.xlsx"
    assert path.exists()


@pytest.mark.parametrize(
    ("text", "stored"),
    [
        pytest.param("plain\ttext\n", "plain\ttext\n", id="tab-and-newline-stay"),
        pytest.param("a\r\nb", "a_x000D_\nb", id="carriage-return"),
        pytest.param("\x00\x1f", "_x0000__x001F_", id="control-characters"),
        pytest.param("_x000D_", "_x005F_x000D_", id="escape-lookalike"),
        pytest.param("_x005F_", "_x005F_x005F_", id="escaped-underscore-lookalike"),
        pytest.param("_xyz1_ _x12_", "_xyz1_ _x12_", id="not-an-escape"),
    ],
)
def test_cell_text_escaping(text: str, stored: str) -> None:
    """Text is stored the way the file format writes what a cell can't hold."""
    assert escape_cell_text(text) == stored
    assert unescape_cell_text(stored) == text


def test_plural_columns(plurals_xlsx: Path) -> None:
    """Plural entries produce two translation columns."""
    wb = load_workbook(str(plurals_xlsx))
    ws = wb.worksheets[0]
    header = [c.value for c in ws[1]]
    translation_headers = [h for h in header if h and "Translation" in str(h)]
    assert len(translation_headers) == 2
    wb.close()


def test_plural_entry_values(plurals_xlsx: Path) -> None:
    """Plural rows show both source forms and every translated form."""
    wb = load_workbook(str(plurals_xlsx))
    ws = wb.worksheets[0]
    rows = [r[2:5] for r in ws.iter_rows(min_row=2, values_only=True)]
    assert rows == [
        ("%d item\n%d items", "%d Gegenstand", "%d Gegenstaende"),
        ("Hello", "Hallo", None),
    ]
    wb.close()


def test_gridlines_disabled(singular_xlsx: Path) -> None:
    """Sheet gridlines are turned off."""
    wb = load_workbook(str(singular_xlsx))
    ws = wb.worksheets[0]
    assert ws.sheet_view.showGridLines is False
    wb.close()


def test_obsolete_entry(tmp_path: Path, obsolete_po: Path) -> None:
    """Obsolete entries are marked with 'obsolete' context."""
    context = build_context(obsolete_po)
    gen = SpreadsheetGenerator(outdir=tmp_path)
    result = gen.generate(filename="test_{lang}.xlsx", context=context)
    wb = load_workbook(str(result))
    ws = wb.worksheets[0]
    rows = [r[1:4] for r in ws.iter_rows(min_row=2, values_only=True)]
    assert rows == [(None, "Hello", "Hallo"), ("obsolete", "Old", "Alt")]
    wb.close()


def test_no_style_cells_handled(tmp_path: Path, singular_po: Path) -> None:
    """Cells with no style tuple (None) are handled without error."""
    context = build_context(singular_po)
    gen = SpreadsheetGenerator(outdir=tmp_path)
    result = gen.generate(filename="test_{lang}.xlsx", context=context)
    assert result.exists()


def test_non_contiguous_empty_borders(tmp_path: Path, mixed_empty_po: Path) -> None:
    """Non-contiguous empty rows get separate border groups."""
    context = build_context(mixed_empty_po)
    gen = SpreadsheetGenerator(outdir=tmp_path)
    result = gen.generate(filename="test_{lang}.xlsx", context=context)
    wb = load_workbook(str(result))
    ws = wb.worksheets[0]

    # "Goodbye" (row 3) is a single empty, should have top+bottom border
    cell_goodbye = ws.cell(row=3, column=4)
    assert cell_goodbye.border.top.style is not None
    assert cell_goodbye.border.bottom.style is not None

    # "Foo" and "Bar" (rows 5-6) are contiguous empties
    cell_foo = ws.cell(row=5, column=4)
    assert cell_foo.border.top.style is not None  # top of group

    cell_bar = ws.cell(row=6, column=4)
    assert cell_bar.border.bottom.style is not None  # bottom of group
    wb.close()


def test_empty_plural_form_highlighted(tmp_path: Path) -> None:
    """A plural entry with one empty form gets yellow fill."""
    context = build_context(FIXTURES / "plural_empty.po")
    gen = SpreadsheetGenerator(outdir=tmp_path)
    result = gen.generate(filename="test_{lang}.xlsx", context=context)
    wb = load_workbook(str(result))
    ws = wb.worksheets[0]
    # Row 2 is the plural entry, column 5 (plural form 2) should be yellow
    cell = ws.cell(row=2, column=5)
    assert cell.fill.fgColor.rgb == "FFFFF2CC"
    wb.close()


def test_three_plural_columns(tmp_path: Path, plurals_polish_po: Path) -> None:
    """Polish has 3 plural forms, should produce 3 translation columns."""
    context = build_context(plurals_polish_po)
    gen = SpreadsheetGenerator(outdir=tmp_path)
    result = gen.generate(filename="test_{lang}.xlsx", context=context)
    wb = load_workbook(str(result))
    ws = wb.worksheets[0]
    header = [c.value for c in ws[1]]
    translation_headers = [h for h in header if h and "Translation" in str(h)]
    assert len(translation_headers) == 3
    wb.close()


def test_three_plural_values(tmp_path: Path, plurals_polish_po: Path) -> None:
    """All 3 Polish plural forms are written to the spreadsheet."""
    context = build_context(plurals_polish_po)
    gen = SpreadsheetGenerator(outdir=tmp_path)
    result = gen.generate(filename="test_{lang}.xlsx", context=context)
    wb = load_workbook(str(result))
    ws = wb.worksheets[0]
    for row in ws.iter_rows(values_only=True):
        if row[2] == "%d items":
            assert row[3] == "%d element"
            assert row[4] == "%d elementy"
            assert row[5] == "%d elementow"
            break
    wb.close()


def test_six_plural_columns_arabic(tmp_path: Path) -> None:
    """Arabic has 6 plural forms, should produce 6 translation columns."""
    context = build_context(FIXTURES / "plurals_arabic.po")
    gen = SpreadsheetGenerator(outdir=tmp_path)
    result = gen.generate(filename="test_{lang}.xlsx", context=context)
    wb = load_workbook(str(result))
    ws = wb.worksheets[0]
    header = [c.value for c in ws[1]]
    translation_headers = [h for h in header if h and "Translation" in str(h)]
    assert len(translation_headers) == 6

    # Verify all 6 forms are present in the data row
    for row in ws.iter_rows(values_only=True):
        if row[2] == "%d items":
            for col in range(3, 9):
                assert row[col] is not None
                assert row[col] != ""
            break
    wb.close()


def test_no_language_po_defaults_to_en(tmp_path: Path, no_language_po: Path) -> None:
    """PO file without Language metadata defaults to 'en'."""
    context = build_context(no_language_po)
    assert context.language == "en"
    gen = SpreadsheetGenerator(outdir=tmp_path)
    result = gen.generate(filename="test_{lang}.xlsx", context=context)
    assert result.exists()


def test_singular_row_plural_cells_hatched(plurals_xlsx: Path) -> None:
    """Plural columns of a singular message are hatched as not applicable."""
    wb = load_workbook(str(plurals_xlsx))
    ws = wb.worksheets[0]
    # Row 3 is the singular "Hello" entry, column 5 is the plural form
    assert ws.cell(row=3, column=3).value == "Hello"
    cell = ws.cell(row=3, column=5)
    assert cell.value is None
    assert cell.fill.fill_type == "lightUp"
    # The plural entry's own plural cell is not hatched
    assert ws.cell(row=2, column=5).fill.fill_type != "lightUp"
    wb.close()


def test_translation_cells_are_formatted_as_text(tmp_path: Path) -> None:
    """Translation cells use Excel's Text format; other columns don't."""
    context = build_context(FIXTURES / "plurals_polish.po")
    gen = SpreadsheetGenerator(outdir=tmp_path)
    result = gen.generate(filename="test_{lang}.xlsx", context=context)
    wb = load_workbook(str(result))
    ws = wb.worksheets[0]
    for row in ws.iter_rows(min_row=2):
        formats = [c.number_format for c in row]
        # id, Context, Source, then the 3 Polish forms, then hidden columns
        assert formats[3:6] == ["@"] * 3
        assert "@" not in formats[:3] + formats[6:]
    assert ws[1][3].number_format != "@"  # header row
    wb.close()


@pytest.mark.parametrize(
    "occurrences",
    [
        pytest.param((), id="none"),
        pytest.param((("app/views.py", "12"),), id="file-and-line"),
        pytest.param((("templates/base.html", ""),), id="file-only"),
        pytest.param((("docs/a:b.html", ""),), id="colon-in-name-no-line"),
        pytest.param((("C:/proj/x.py", "7"),), id="colon-in-name-with-line"),
        pytest.param((("a.py", "1"), ("b.py", "")), id="several"),
    ],
)
def test_references_format_and_parse_back(
    occurrences: tuple[tuple[str, str], ...],
) -> None:
    """References written to a cell parse back to the same (file, line) pairs."""
    assert parse_references(format_references(occurrences)) == list(occurrences)


# --- Languages with a single plural form (nplurals=1) ---------------------


def _japanese_sheet(tmp_path: Path) -> Path:
    gen = SpreadsheetGenerator(outdir=tmp_path)
    return gen.generate(
        filename="test_{lang}.xlsx",
        context=build_context(FIXTURES / "plurals_japanese.po"),
    )


def test_single_form_has_one_translation_column(tmp_path: Path) -> None:
    """Japanese plural entries need one translation column, without a hint."""
    wb = load_workbook(str(_japanese_sheet(tmp_path)))
    header = [c.value for c in wb.worksheets[0][1]]
    assert header[:5] == [
        "id",
        "Context",
        "Source Language",
        "Translation",
        "Source Language (singular)",
    ]
    wb.close()


def test_single_form_plural_row_shows_both_source_forms(tmp_path: Path) -> None:
    """The source cell of a plural row has the singular and the plural."""
    wb = load_workbook(str(_japanese_sheet(tmp_path)))
    ws = wb.worksheets[0]
    assert [c.value for c in ws[2][:4]] == [
        1,
        None,
        "%d file\n%d files",
        "%d個のファイル",
    ]
    wb.close()


def test_single_form_hidden_values_sit_under_their_headers(tmp_path: Path) -> None:
    """No row is wider than the header, and each value is in its own column."""
    wb = load_workbook(str(_japanese_sheet(tmp_path)))
    ws = wb.worksheets[0]
    header = [c.value for c in ws[1]]
    assert None not in header
    rows = [
        dict(zip(header, r, strict=True))
        for r in ws.iter_rows(min_row=2, values_only=True)
    ]
    assert [r["Source Language (singular)"] for r in rows] == [
        "%d file",
        "%d message",
        "%d day",
        None,
        None,
        None,
        "%d apple",
    ]
    assert [r["Context (original)"] for r in rows] == [
        None,
        "inbox",
        None,
        None,
        "button",
        None,
        None,
    ]
    assert [r["Obsolete"] for r in rows] == [None] * 6 + ["obsolete"]
    assert rows[0]["Flags"] == "python-format"
    assert rows[0]["References"] == "app/files.py:12"
    wb.close()


def test_single_form_singular_column_is_hidden(tmp_path: Path) -> None:
    """The singular-source column is hidden like the other import columns."""
    wb = load_workbook(str(_japanese_sheet(tmp_path)))
    ws = wb.worksheets[0]
    assert ws.column_dimensions["E"].hidden
    assert not ws.column_dimensions["D"].hidden
    wb.close()


def test_single_form_untranslated_plural_is_highlighted(tmp_path: Path) -> None:
    """An untranslated plural entry gets the yellow fill and Text format."""
    wb = load_workbook(str(_japanese_sheet(tmp_path)))
    ws = wb.worksheets[0]
    cell = ws.cell(row=4, column=4)  # "%d day"
    assert cell.value is None
    assert cell.fill.fgColor.rgb == "FFFFF2CC"
    assert cell.number_format == "@"
    wb.close()


def test_single_form_without_plural_entries_has_no_singular_column(
    tmp_path: Path,
) -> None:
    """A catalog with only singular entries keeps the plain layout."""
    po_path = tmp_path / "input.po"
    po_path.write_text(
        'msgid ""\nmsgstr ""\n'
        '"Content-Type: text/plain; charset=UTF-8\\n"\n'
        '"Language: ja\\n"\n'
        '"Plural-Forms: nplurals=1; plural=0;\\n"\n\n'
        'msgid "Hello"\nmsgstr "こんにちは"\n',
        encoding="utf-8",
    )
    gen = SpreadsheetGenerator(outdir=tmp_path)
    result = gen.generate(filename="test_{lang}.xlsx", context=build_context(po_path))
    wb = load_workbook(str(result))
    header = [c.value for c in wb.worksheets[0][1]]
    assert header[:5] == [
        "id",
        "Context",
        "Source Language",
        "Translation",
        "Context (original)",
    ]
    wb.close()
