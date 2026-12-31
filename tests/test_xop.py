"""Tests for Excel-to-PO conversion (xop-convert) and roundtrip."""

import argparse
import zipfile
from pathlib import Path

import polib
import pytest
from openpyxl import Workbook, load_workbook
from openpyxl.packaging.custom import CustomPropertyList, StringProperty
from openpyxl.styles import Alignment, Font

from pox.base import ConverterError
from pox.cli.xop_convert import Excel2PoConverter, SheetLayout
from pox.spreadsheet import SpreadsheetGenerator

from .conftest import FIXTURES, build_context, entry_key


def test_singular_roundtrip(tmp_path: Path, singular_xlsx: Path) -> None:
    """Singular entries survive a PO-to-Excel-to-PO roundtrip."""
    opts = argparse.Namespace(
        xlsx_file=[str(singular_xlsx)],
        outdir=tmp_path,
        filename="{lang}_roundtrip.po",
    )
    converter = Excel2PoConverter(options=opts)
    converter.run()

    result_po = polib.pofile(str(tmp_path / "de_roundtrip.po"))
    msgids = [e.msgid for e in result_po]
    assert "Hello" in msgids
    assert "Goodbye" in msgids
    assert "Open" in msgids


def test_singular_translation_preserved(tmp_path: Path, singular_xlsx: Path) -> None:
    """Singular translation values are preserved through roundtrip."""
    opts = argparse.Namespace(
        xlsx_file=[str(singular_xlsx)],
        outdir=tmp_path,
        filename="{lang}.po",
    )
    converter = Excel2PoConverter(options=opts)
    converter.run()

    result_po = polib.pofile(str(tmp_path / "de.po"))
    entries = {e.msgid: e for e in result_po}
    assert entries["Hello"].msgstr == "Hallo"


def test_language_metadata_preserved(tmp_path: Path, singular_xlsx: Path) -> None:
    """Language metadata is preserved through roundtrip."""
    opts = argparse.Namespace(
        xlsx_file=[str(singular_xlsx)],
        outdir=tmp_path,
        filename="{lang}.po",
    )
    converter = Excel2PoConverter(options=opts)
    converter.run()

    result_po = polib.pofile(str(tmp_path / "de.po"))
    assert result_po.metadata["Language"] == "de"


def test_plural_roundtrip(tmp_path: Path, plurals_xlsx: Path) -> None:
    """Plural entries survive a PO-to-Excel-to-PO roundtrip."""
    opts = argparse.Namespace(
        xlsx_file=[str(plurals_xlsx)],
        outdir=tmp_path,
        filename="{lang}.po",
    )
    converter = Excel2PoConverter(options=opts)
    converter.run()

    result_po = polib.pofile(str(tmp_path / "de.po"))
    plural_entries = [e for e in result_po if e.msgid_plural]
    assert len(plural_entries) >= 1
    entry = plural_entries[0]
    assert entry.msgstr_plural[0] == "%d Gegenstand"
    assert entry.msgstr_plural[1] == "%d Gegenstaende"


def test_context_roundtrip(tmp_path: Path, singular_xlsx: Path) -> None:
    """Message context (msgctxt) is preserved through roundtrip."""
    opts = argparse.Namespace(
        xlsx_file=[str(singular_xlsx)],
        outdir=tmp_path,
        filename="{lang}.po",
    )
    converter = Excel2PoConverter(options=opts)
    converter.run()

    result_po = polib.pofile(str(tmp_path / "de.po"))
    entries = {e.msgid: e for e in result_po}
    assert entries["Open"].msgctxt == "adjective"


def test_bad_outdir_fails(tmp_path: Path) -> None:
    """Non-existent output directory raises ConverterError."""
    opts = argparse.Namespace(
        xlsx_file=[],
        outdir=tmp_path / "nonexistent",
        filename="{lang}.po",
    )
    with pytest.raises(ConverterError):
        Excel2PoConverter(options=opts)


def test_no_translations_sheet_fails(tmp_path: Path) -> None:
    """Missing Translations sheet raises ConverterError."""
    xlsx_path = tmp_path / "bad.xlsx"
    wb = Workbook()
    wb.worksheets[0].title = "NotTranslations"
    wb.save(str(xlsx_path))
    wb.close()

    opts = argparse.Namespace(
        xlsx_file=[str(xlsx_path)],
        outdir=tmp_path,
        filename="{lang}.po",
    )
    converter = Excel2PoConverter(options=opts)
    with pytest.raises(ConverterError):
        converter.run()


def test_not_enough_rows_fails(tmp_path: Path) -> None:
    """Sheet with insufficient rows raises ConverterError."""
    xlsx_path = tmp_path / "empty.xlsx"
    wb = Workbook()
    ws = wb.worksheets[0]
    ws.title = "Translations (de)"
    # Only one row (header), no data — but we need < 2 rows total
    # So leave the sheet completely empty
    wb.save(str(xlsx_path))
    wb.close()

    opts = argparse.Namespace(
        xlsx_file=[str(xlsx_path)],
        outdir=tmp_path,
        filename="{lang}.po",
    )
    converter = Excel2PoConverter(options=opts)
    with pytest.raises(ConverterError):
        converter.run()


def test_no_language_property_uses_filename(
    tmp_path: Path, no_language_xlsx: Path
) -> None:
    """Missing Language property falls back to filename extraction."""
    opts = argparse.Namespace(
        xlsx_file=[str(no_language_xlsx)],
        outdir=tmp_path,
        filename="{lang}.po",
    )
    converter = Excel2PoConverter(options=opts)
    converter.run()

    # Filename is test_en.xlsx, so language extracted from stem is "en"
    result_po = polib.pofile(str(tmp_path / "en.po"))
    assert result_po.metadata["Language"] == "en"


def test_empty_rows_skipped(tmp_path: Path) -> None:
    """Empty/None rows in the xlsx data are skipped."""
    xlsx_path = tmp_path / "gaps.xlsx"
    wb = Workbook()
    ws = wb.worksheets[0]
    ws.title = "Translations (de)"
    ws.append(["id", "Context", "Source Language", "Translation"])
    ws.append([1, None, "Hello", "Hallo"])
    ws.append([None, None, None, None])  # empty row
    ws.append(["", None, None, None])  # blank id row
    ws.append([2, None, "World", "Welt"])
    wb.custom_doc_props.append(StringProperty(name="Language", value="de"))
    wb.save(str(xlsx_path))
    wb.close()

    opts = argparse.Namespace(
        xlsx_file=[str(xlsx_path)],
        outdir=tmp_path,
        filename="{lang}.po",
    )
    converter = Excel2PoConverter(options=opts)
    converter.run()

    result_po = polib.pofile(str(tmp_path / "de.po"))
    msgids = [e.msgid for e in result_po]
    assert "Hello" in msgids
    assert "World" in msgids
    assert len(result_po) == 2


def test_obsolete_entry_roundtrip(tmp_path: Path, singular_xlsx: Path) -> None:
    """Obsolete entries have context set to None (not 'obsolete' string)."""
    opts = argparse.Namespace(
        xlsx_file=[str(singular_xlsx)],
        outdir=tmp_path,
        filename="{lang}.po",
    )
    converter = Excel2PoConverter(options=opts)
    converter.run()

    result_po = polib.pofile(str(tmp_path / "de.po"))
    # The obsolete marker in context column should not leak as msgctxt
    for entry in result_po:
        assert entry.msgctxt != "obsolete"


def test_singular_entry_in_plural_sheet_stays_singular(
    tmp_path: Path, plurals_xlsx: Path
) -> None:
    """A singular message in a sheet with plural columns imports as singular."""
    opts = argparse.Namespace(
        xlsx_file=[str(plurals_xlsx)],
        outdir=tmp_path,
        filename="{lang}.po",
    )
    Excel2PoConverter(options=opts).run()

    result_po = polib.pofile(str(tmp_path / "de.po"))
    entries = {e.msgid: e for e in result_po}
    assert entries["Hello"].msgstr == "Hallo"
    assert not entries["Hello"].msgid_plural
    assert not entries["Hello"].msgstr_plural


def _import(tmp_path: Path, xlsx_path: Path, lang: str = "de") -> polib.POFile:
    opts = argparse.Namespace(
        xlsx_file=[str(xlsx_path)],
        outdir=tmp_path,
        filename="{lang}.po",
    )
    Excel2PoConverter(options=opts).run()
    return polib.pofile(str(tmp_path / f"{lang}.po"))


def _export(tmp_path: Path, po_content: str, header: str | None = None) -> Path:
    po_path = tmp_path / "input.po"
    po_path.write_text((header or PO_HEADER) + po_content, encoding="utf-8")
    gen = SpreadsheetGenerator(outdir=tmp_path)
    return gen.generate(filename="test_{lang}.xlsx", context=build_context(po_path))


PO_HEADER = """msgid ""
msgstr ""
"Content-Type: text/plain; charset=UTF-8\\n"
"Language: de\\n"
"Plural-Forms: nplurals=2; plural=(n != 1);\\n"

"""

MIXED_UNTRANSLATED_PO = """msgid "%d item"
msgid_plural "%d items"
msgstr[0] ""
msgstr[1] ""

msgid "%d file"
msgid_plural "%d files"
msgstr[0] "%d Datei"
msgstr[1] "%d Dateien"

msgid "Hello"
msgstr "Hallo"

msgid "Goodbye"
msgstr ""
"""


def test_untranslated_plural_entry_stays_plural(tmp_path: Path) -> None:
    """A plural row with every form empty imports as plural."""
    po = _import(tmp_path, _export(tmp_path, MIXED_UNTRANSLATED_PO))
    entries = {e.msgid: e for e in po}
    assert entries["%d item"].msgid_plural == "%d items"
    assert entries["%d item"].msgstr_plural == {0: "", 1: ""}


def test_plural_source_roundtrip(tmp_path: Path) -> None:
    """Both msgid and msgid_plural of a plural entry survive a roundtrip."""
    po = _import(tmp_path, _export(tmp_path, MIXED_UNTRANSLATED_PO))
    entries = {e.msgid: e for e in po}
    assert entries["%d file"].msgid_plural == "%d files"
    assert entries["%d file"].msgstr_plural == {0: "%d Datei", 1: "%d Dateien"}


def test_multiline_plural_source_roundtrip(tmp_path: Path) -> None:
    """Plural msgids containing newlines are split back apart exactly."""
    content = """msgid "One\\nline"
msgid_plural "Many\\nlines"
msgstr[0] "Eine\\nZeile"
msgstr[1] "Viele\\nZeilen"
"""
    po = _import(tmp_path, _export(tmp_path, content))
    assert po[0].msgid == "One\nline"
    assert po[0].msgid_plural == "Many\nlines"


def test_edited_plural_source_kept_as_plural(tmp_path: Path) -> None:
    """If the visible source cell was edited, it is kept whole as the plural."""
    xlsx_path = _export(tmp_path, MIXED_UNTRANSLATED_PO)
    wb = load_workbook(str(xlsx_path))
    wb.worksheets[0].cell(row=3, column=3).value = "%d documents"
    wb.save(str(xlsx_path))
    wb.close()

    po = _import(tmp_path, xlsx_path)
    entries = {e.msgid: e for e in po}
    assert entries["%d file"].msgid_plural == "%d documents"


def test_full_roundtrip_preserves_every_entry(tmp_path: Path) -> None:
    """Every entry type survives PO -> Excel -> PO unchanged."""
    source = polib.pofile(str(FIXTURES / "entry_types.po"))
    gen = SpreadsheetGenerator(outdir=tmp_path)
    xlsx_path = gen.generate(
        filename="test_{lang}.xlsx", context=build_context(FIXTURES / "entry_types.po")
    )
    result = _import(tmp_path, xlsx_path)
    assert [entry_key(e) for e in result] == [entry_key(e) for e in source]


# Exported with pox-convert 1.1.0 from fixtures/entry_types.po: no hatching on
# singular rows and no hidden singular-msgid column.
LEGACY_XLSX = FIXTURES / "legacy_v1.1.0.xlsx"


def test_legacy_sheet_entry_types(tmp_path: Path) -> None:
    """Old sheets import singular rows as singular and plural rows as plural."""
    po = _import(tmp_path, LEGACY_XLSX)
    plural = {e.msgid for e in po if e.msgid_plural}
    singular = {e.msgid for e in po if not e.msgid_plural}
    assert plural == {"%d files", "%d items", "%d folders", "%d olds"}
    assert singular == {"Hello", "Goodbye", "Open", "Thanks", "Gone"}


def test_legacy_sheet_translations(tmp_path: Path) -> None:
    """Old sheets keep every translation, context, and obsolete flag."""
    po = _import(tmp_path, LEGACY_XLSX)
    entries = {e.msgid: e for e in po}

    # Translated, untranslated, and partially translated plurals
    assert entries["%d files"].msgstr_plural == {0: "%d Datei", 1: "%d Dateien"}
    assert entries["%d items"].msgstr_plural == {0: "", 1: ""}
    assert entries["%d folders"].msgstr_plural == {0: "%d Ordner", 1: ""}

    # Old sheets only carry the plural msgid, so it is used for both
    assert entries["%d files"].msgid_plural == "%d files"

    assert entries["Hello"].msgstr == "Hallo"
    assert entries["Goodbye"].msgstr == ""
    assert entries["Open"].msgstr == "Offen"
    assert entries["Open"].msgctxt == "adjective"

    assert entries["%d olds"].obsolete
    assert entries["%d olds"].msgstr_plural == {0: "%d alt", 1: "%d alte"}
    assert entries["Gone"].obsolete
    assert entries["Gone"].msgstr == "Weg"


def test_hatched_cell_with_text_stays_singular(tmp_path: Path) -> None:
    """Text typed into a hatched cell doesn't turn a singular row into a plural."""
    xlsx_path = _export(tmp_path, MIXED_UNTRANSLATED_PO)
    wb = load_workbook(str(xlsx_path))
    ws = wb.worksheets[0]
    hello_row = next(r for r in ws.iter_rows(min_row=2) if r[2].value == "Hello")
    hello_row[4].value = "oops"
    wb.save(str(xlsx_path))
    wb.close()

    po = _import(tmp_path, xlsx_path)
    entries = {e.msgid: e for e in po}
    assert entries["Hello"].msgstr == "Hallo"
    assert not entries["Hello"].msgid_plural


@pytest.mark.parametrize(
    ("msgid", "msgstr"),
    [
        pytest.param("  padded  ", "  gepolstert  ", id="surrounding-spaces"),
        pytest.param("Tab\there", "Tab\thier", id="tab"),
        pytest.param("Line\n", "Zeile\n", id="trailing-newline"),
        pytest.param("One\nTwo", "Eins\nZwei", id="inner-newline"),
        pytest.param(
            '<b>Fish & Chips</b> 100% "quoted"',
            '<b>Fisch & Pommes</b> 100% "zitiert"',
            id="markup-and-quotes",
        ),
        pytest.param("%(count)s items", "%(count)s Dinge", id="format-placeholder"),
        pytest.param("Party 🎉", "Feier 🎉", id="emoji"),
        pytest.param("Hello", "שלום", id="rtl"),
        pytest.param("+49 phone", "-minus", id="leading-plus-minus"),
        pytest.param("x" * 5000, "y" * 5000, id="long-text"),
        pytest.param("x" * 32767, "y" * 32767, id="longest-text-a-cell-holds"),
        pytest.param("One\r\nTwo", "Eins\r\nZwei", id="carriage-return"),
        pytest.param("Bell\x07", "Form\x0cfeed\x0b", id="control-characters"),
        pytest.param("Press _x000D_ now", "_x005F_ and _x000A_", id="escape-lookalike"),
    ],
)
def test_text_survives_roundtrip(tmp_path: Path, msgid: str, msgstr: str) -> None:
    """Translations come back from the spreadsheet exactly as they went in."""
    po = polib.POFile()
    po.metadata = {"Language": "de"}
    po.append(polib.POEntry(msgid=msgid, msgstr=msgstr))
    po.save(str(tmp_path / "input.po"))

    gen = SpreadsheetGenerator(outdir=tmp_path)
    xlsx_path = gen.generate(
        filename="test_{lang}.xlsx", context=build_context(tmp_path / "input.po")
    )
    result = _import(tmp_path, xlsx_path)
    assert [(e.msgid, e.msgstr) for e in result] == [(msgid, msgstr)]


def test_header_only_sheet_fails_cleanly(tmp_path: Path) -> None:
    """A sheet with a header but no entries fails with an error, not a traceback."""
    xlsx_path = tmp_path / "header_only.xlsx"
    wb = Workbook()
    ws = wb.worksheets[0]
    ws.title = "Translations (de)"
    ws.append(["id", "Context", "Source Language", "Translation"])
    wb.save(str(xlsx_path))
    wb.close()

    with pytest.raises(ConverterError, match="Not enough rows"):
        _import(tmp_path, xlsx_path)


def test_several_spreadsheets_in_one_run(tmp_path: Path) -> None:
    """Each spreadsheet given to the import produces its own PO file."""
    gen = SpreadsheetGenerator(outdir=tmp_path)
    paths = [
        str(gen.generate(filename="t_{lang}.xlsx", context=build_context(FIXTURES / f)))
        for f in ("singular.po", "plurals_polish.po")
    ]
    opts = argparse.Namespace(xlsx_file=paths, outdir=tmp_path, filename="{lang}.po")
    Excel2PoConverter(options=opts).run()
    assert polib.pofile(str(tmp_path / "de.po")).find("Hello").msgstr == "Hallo"
    assert polib.pofile(str(tmp_path / "pl.po")).metadata["Language"] == "pl"


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        pytest.param(42, "42", id="int"),
        pytest.param(3.5, "3.5", id="float"),
        pytest.param(42.0, "42", id="whole-float"),
    ],
)
def test_numeric_translation_cell_imports_as_text(
    tmp_path: Path, value: float, expected: str
) -> None:
    """A translation Excel stored as a number is imported as its text."""
    xlsx_path = _export(tmp_path, 'msgid "Answer"\nmsgstr ""\n')
    wb = load_workbook(str(xlsx_path))
    wb.worksheets[0].cell(row=2, column=4).value = value
    wb.save(str(xlsx_path))
    wb.close()

    po = _import(tmp_path, xlsx_path)
    assert po.find("Answer").msgstr == expected


def test_numeric_plural_cell_imports_as_text(tmp_path: Path) -> None:
    """A plural form Excel stored as a number is imported as its text."""
    xlsx_path = _export(
        tmp_path, 'msgid "%d"\nmsgid_plural "%d"\nmsgstr[0] ""\nmsgstr[1] ""\n'
    )
    wb = load_workbook(str(xlsx_path))
    wb.worksheets[0].cell(row=2, column=5).value = 7
    wb.save(str(xlsx_path))
    wb.close()

    po = _import(tmp_path, xlsx_path)
    assert po[0].msgstr_plural == {0: "", 1: "7"}


@pytest.mark.parametrize(
    ("msgid", "msgstr"),
    [
        pytest.param("=== Section ===", "=== Abschnitt ===", id="equals-signs"),
        pytest.param('=HYPERLINK("x")', "=SUMME(1;2)", id="formula-like"),
        pytest.param("=", "=", id="equals-only"),
    ],
)
def test_text_starting_with_equals_survives_roundtrip(
    tmp_path: Path, msgid: str, msgstr: str
) -> None:
    """Source and translation starting with '=' are stored and read as text."""
    po = polib.POFile()
    po.metadata = {"Language": "de"}
    po.append(polib.POEntry(msgid=msgid, msgstr=msgstr))
    po.save(str(tmp_path / "input.po"))
    gen = SpreadsheetGenerator(outdir=tmp_path)
    xlsx_path = gen.generate(
        filename="test_{lang}.xlsx", context=build_context(tmp_path / "input.po")
    )

    wb = load_workbook(str(xlsx_path))
    cells = wb.worksheets[0][2][2:4]
    assert [(c.data_type, c.quotePrefix) for c in cells] == [("s", True)] * 2
    wb.close()

    result = _import(tmp_path, xlsx_path)
    assert [(e.msgid, e.msgstr) for e in result] == [(msgid, msgstr)]


def test_obsolete_entry_keeps_context(tmp_path: Path) -> None:
    """An obsolete entry's msgctxt survives the roundtrip."""
    xlsx_path = _export(
        tmp_path, '#~ msgctxt "verb"\n#~ msgid "Run"\n#~ msgstr "Laufen"\n'
    )
    po = _import(tmp_path, xlsx_path)
    assert po[0].obsolete
    assert po[0].msgctxt == "verb"


def test_context_named_obsolete_is_not_an_obsolete_entry(tmp_path: Path) -> None:
    """The context value 'obsolete' doesn't mark an entry as obsolete."""
    xlsx_path = _export(tmp_path, 'msgctxt "obsolete"\nmsgid "Old"\nmsgstr "Alt"\n')
    po = _import(tmp_path, xlsx_path)
    assert not po[0].obsolete
    assert po[0].msgctxt == "obsolete"


def test_plural_forms_header_survives_roundtrip(tmp_path: Path) -> None:
    """The Plural-Forms header comes back from the spreadsheet."""
    source = polib.pofile(str(FIXTURES / "plurals_polish.po"))
    gen = SpreadsheetGenerator(outdir=tmp_path)
    xlsx_path = gen.generate(
        filename="test_{lang}.xlsx",
        context=build_context(FIXTURES / "plurals_polish.po"),
    )
    opts = argparse.Namespace(
        xlsx_file=[str(xlsx_path)], outdir=tmp_path, filename="{lang}.po"
    )
    Excel2PoConverter(options=opts).run()
    result = polib.pofile(str(tmp_path / "pl.po"))
    assert result.metadata.get("Plural-Forms") == source.metadata["Plural-Forms"]


def test_short_row_is_padded(tmp_path: Path) -> None:
    """A hand-edited row shorter than the header imports with empty values."""
    xlsx_path = tmp_path / "short.xlsx"
    wb = Workbook()
    ws = wb.worksheets[0]
    ws.title = "Translations (de)"
    ws.append(["id", "Context", "Source Language", "Translation"])
    ws.append([1, None, "Hello"])
    wb.custom_doc_props.append(StringProperty(name="Language", value="de"))
    wb.save(str(xlsx_path))
    wb.close()

    po = _import(tmp_path, xlsx_path)
    assert [(e.msgid, e.msgstr) for e in po] == [("Hello", "")]


def test_metadata_columns_are_hidden(tmp_path: Path) -> None:
    """The columns only the import needs are hidden from translators."""
    xlsx_path = _export(tmp_path, MIXED_UNTRANSLATED_PO)
    wb = load_workbook(str(xlsx_path))
    ws = wb.worksheets[0]
    hidden = [c.value for c in ws[1] if ws.column_dimensions[c.column_letter].hidden]
    assert hidden == [
        "Source Language (singular)",
        "Context (original)",
        "Obsolete",
        "Translator Comment",
        "Developer Comment",
        "References",
        "Flags",
    ]
    wb.close()


def test_po_without_plural_forms_gains_none(tmp_path: Path) -> None:
    """A PO file without Plural-Forms doesn't gain one through the roundtrip."""
    source = polib.POFile()
    source.metadata = {"Language": "de"}
    source.append(polib.POEntry(msgid="Hi", msgstr="Hallo"))
    source.save(str(tmp_path / "input.po"))
    gen = SpreadsheetGenerator(outdir=tmp_path)
    xlsx_path = gen.generate(
        filename="test_{lang}.xlsx", context=build_context(tmp_path / "input.po")
    )
    po = _import(tmp_path, xlsx_path)
    assert "Plural-Forms" not in po.metadata


def test_legacy_sheet_gets_minimal_header(tmp_path: Path) -> None:
    """Old sheets don't store the PO header, so only the basics are written."""
    po = _import(tmp_path, LEGACY_XLSX)
    assert po.metadata == {
        "Content-Type": "text/plain; charset=UTF-8",
        "Language": "de",
    }


def test_language_override_wins_over_stored_header(tmp_path: Path) -> None:
    """An export with --language writes that language into the imported header."""
    context = build_context(FIXTURES / "singular.po")
    context.language = "fr"
    gen = SpreadsheetGenerator(outdir=tmp_path)
    xlsx_path = gen.generate(filename="test_{lang}.xlsx", context=context)

    opts = argparse.Namespace(
        xlsx_file=[str(xlsx_path)], outdir=tmp_path, filename="{lang}.po"
    )
    Excel2PoConverter(options=opts).run()
    po = polib.pofile(str(tmp_path / "fr.po"))
    assert po.metadata["Language"] == "fr"
    assert po.metadata["Plural-Forms"] == "nplurals=2; plural=(n != 1);"


def test_po_header_sheet_is_hidden(tmp_path: Path) -> None:
    """The header sheet is hidden, and the translations sheet stays in front."""
    xlsx_path = _export(tmp_path, MIXED_UNTRANSLATED_PO)
    wb = load_workbook(str(xlsx_path))
    assert wb.sheetnames == ["Translations (de)", "PO Header"]
    assert wb["PO Header"].sheet_state == "hidden"
    assert wb.active.title == "Translations (de)"
    wb.close()


def test_po_header_value_starting_with_equals(tmp_path: Path) -> None:
    """A header value starting with '=' is stored as text and comes back."""
    source = polib.POFile()
    source.metadata = {"Language": "de", "X-Note": "=keep me"}
    source.append(polib.POEntry(msgid="Hi", msgstr="Hallo"))
    source.save(str(tmp_path / "input.po"))
    gen = SpreadsheetGenerator(outdir=tmp_path)
    xlsx_path = gen.generate(
        filename="test_{lang}.xlsx", context=build_context(tmp_path / "input.po")
    )
    po = _import(tmp_path, xlsx_path)
    assert po.metadata["X-Note"] == "=keep me"


COMMENTED_PO = """# Translator note
# spanning two lines
#. Developer note
#: app/views.py:12 app/models.py:3 templates/base.html
#: docs/file:with:colons.txt:7 docs/a:b.html
#, python-format, no-wrap
msgid "Hello %(name)s"
msgstr "Hallo %(name)s"

#, fuzzy, python-format
msgid "Maybe %(name)s"
msgstr "Vielleicht %(name)s"

msgid "Plain"
msgstr "Schlicht"
"""


def test_comments_references_and_flags_survive_roundtrip(tmp_path: Path) -> None:
    """Comments, "#:" references and "#," flags come back unchanged."""
    po_path = tmp_path / "input.po"
    po_path.write_text(PO_HEADER + COMMENTED_PO)
    gen = SpreadsheetGenerator(outdir=tmp_path)
    xlsx_path = gen.generate(
        filename="test_{lang}.xlsx", context=build_context(po_path)
    )
    po = _import(tmp_path, xlsx_path)

    hello = po.find("Hello %(name)s")
    assert hello.tcomment == "Translator note\nspanning two lines"
    assert hello.comment == "Developer note"
    assert hello.occurrences == [
        ("app/views.py", "12"),
        ("app/models.py", "3"),
        ("templates/base.html", ""),
        ("docs/file:with:colons.txt", "7"),
        ("docs/a:b.html", ""),
    ]
    assert hello.flags == ["python-format", "no-wrap"]

    plain = po.find("Plain")
    assert (plain.tcomment, plain.comment, plain.occurrences, plain.flags) == (
        "",
        "",
        [],
        [],
    )


def test_fuzzy_flag_is_dropped_on_import(tmp_path: Path) -> None:
    """An exported fuzzy entry comes back reviewed: no fuzzy, other flags kept."""
    po_path = tmp_path / "input.po"
    po_path.write_text(PO_HEADER + COMMENTED_PO)
    gen = SpreadsheetGenerator(outdir=tmp_path)
    xlsx_path = gen.generate(
        filename="test_{lang}.xlsx", context=build_context(po_path)
    )
    po = _import(tmp_path, xlsx_path)
    assert po.find("Maybe %(name)s").flags == ["python-format"]


def test_legacy_sheet_has_no_comments_or_flags(tmp_path: Path) -> None:
    """Old sheets don't carry comments or flags, so entries come back without."""
    po = _import(tmp_path, LEGACY_XLSX)
    for e in po:
        assert (e.tcomment, e.comment, e.occurrences, e.flags) == ("", "", [], [])


# --- Languages with a single plural form (nplurals=1) ---------------------
#
# Japanese, Chinese, Korean and others use one form for every count, but the
# English source of a plural entry still has two strings.

JAPANESE_PO = FIXTURES / "plurals_japanese.po"

# Exported with pox-convert 1.2.0 from fixtures/plurals_japanese.po. That
# version wrote the singular msgid of plural rows without a header for it, so
# in those rows every hidden value sits one column to the right of its header.
SHIFTED_XLSX = FIXTURES / "legacy_v1.2.0_japanese.xlsx"

JA_HEADER = """msgid ""
msgstr ""
"Content-Type: text/plain; charset=UTF-8\\n"
"Language: ja\\n"
"Plural-Forms: nplurals=1; plural=0;\\n"

"""


def _set_version(wb: Workbook, version: str | None) -> None:
    """Change or remove the version of the export a workbook claims to be from."""
    props = CustomPropertyList()
    for prop in wb.custom_doc_props.props:
        if prop.name != "PoxConvert":
            props.append(prop)
    if version is not None:
        props.append(StringProperty(name="PoxConvert", value=version))
    wb.custom_doc_props = props


def full_key(e: polib.POEntry) -> tuple:
    """Return entry_key() plus the comments, references and flags."""
    return (*entry_key(e), e.comment, e.tcomment, list(e.occurrences), list(e.flags))


def _export_japanese(tmp_path: Path) -> Path:
    gen = SpreadsheetGenerator(outdir=tmp_path)
    return gen.generate(filename="test_{lang}.xlsx", context=build_context(JAPANESE_PO))


def test_single_form_plural_entry_stays_plural(tmp_path: Path) -> None:
    """The entry from the bug report: two source strings, one translation."""
    content = """msgid "file"
msgid_plural "files"
msgstr[0] "ファイル"
"""
    po = _import(tmp_path, _export(tmp_path, content, JA_HEADER), "ja")
    entry = po[0]
    assert (entry.msgid, entry.msgid_plural) == ("file", "files")
    assert entry.msgctxt is None
    assert entry.msgstr_plural == {0: "ファイル"}
    assert not entry.msgstr


def test_single_form_catalog_roundtrips_unchanged(tmp_path: Path) -> None:
    """Every entry of a Japanese catalog survives PO -> Excel -> PO."""
    source = polib.pofile(str(JAPANESE_PO))
    result = _import(tmp_path, _export_japanese(tmp_path), "ja")
    assert [full_key(e) for e in result] == [full_key(e) for e in source]
    assert result.metadata["Plural-Forms"] == "nplurals=1; plural=0;"


def test_single_form_untranslated_plural_stays_plural(tmp_path: Path) -> None:
    """A plural entry without a translation imports as plural, not singular."""
    po = _import(tmp_path, _export_japanese(tmp_path), "ja")
    entry = po.find("%d day")
    assert entry.msgid_plural == "%d days"
    assert entry.msgstr_plural == {0: ""}


def test_single_form_plural_keeps_its_context(tmp_path: Path) -> None:
    """The context of a plural entry is neither lost nor read as "obsolete"."""
    po = _import(tmp_path, _export_japanese(tmp_path), "ja")
    entry = po.find("%d message")
    assert entry.msgctxt == "inbox"
    assert entry.msgid_plural == "%d messages"
    assert not entry.obsolete
    assert entry.tcomment == "Keep it short"


def test_single_form_obsolete_plural_entry(tmp_path: Path) -> None:
    """An obsolete plural entry stays obsolete, plural and without context."""
    po = _import(tmp_path, _export_japanese(tmp_path), "ja")
    entry = po.find("%d apple", include_obsolete_entries=True)
    assert entry.obsolete
    assert entry.msgctxt is None
    assert entry.msgid_plural == "%d apples"
    assert entry.msgstr_plural == {0: "%d個のりんご"}


def test_single_form_singular_entries_stay_singular(tmp_path: Path) -> None:
    """Singular entries next to plural ones keep msgstr and gain no plural."""
    po = _import(tmp_path, _export_japanese(tmp_path), "ja")
    for msgid, msgctxt, msgstr in (
        ("Hello", None, "こんにちは"),
        ("Open", "button", "開く"),
        ("Goodbye", None, ""),
    ):
        entry = po.find(msgid)
        assert entry.msgctxt == msgctxt
        assert entry.msgstr == msgstr
        assert not entry.msgid_plural
        assert not entry.msgstr_plural


def test_single_form_translation_typed_into_the_sheet(tmp_path: Path) -> None:
    """What a translator fills in for a plural entry lands in msgstr[0]."""
    xlsx_path = _export_japanese(tmp_path)
    wb = load_workbook(str(xlsx_path))
    ws = wb.worksheets[0]
    row = next(r for r in ws.iter_rows(min_row=2) if r[2].value == "%d day\n%d days")
    row[3].value = "%d日"
    wb.save(str(xlsx_path))
    wb.close()

    entry = _import(tmp_path, xlsx_path, "ja").find("%d day")
    assert entry.msgid_plural == "%d days"
    assert entry.msgstr_plural == {0: "%d日"}


def test_single_form_multiline_plural_source(tmp_path: Path) -> None:
    """Plural msgids containing newlines are split back apart exactly."""
    content = """msgid "One\\nline"
msgid_plural "Many\\nlines"
msgstr[0] "行"
"""
    po = _import(tmp_path, _export(tmp_path, content, JA_HEADER), "ja")
    assert po[0].msgid == "One\nline"
    assert po[0].msgid_plural == "Many\nlines"
    assert po[0].msgstr_plural == {0: "行"}


def test_single_form_singular_msgid_with_newline_stays_singular(
    tmp_path: Path,
) -> None:
    """A singular msgid that looks like "context, newline, text" isn't split."""
    content = """msgctxt "Total"
msgid "Total\\n%d files"
msgstr "合計\\n%d個のファイル"

msgid "file"
msgid_plural "files"
msgstr[0] "ファイル"
"""
    po = _import(tmp_path, _export(tmp_path, content, JA_HEADER), "ja")
    assert po[0].msgid == "Total\n%d files"
    assert po[0].msgctxt == "Total"
    assert po[0].msgstr == "合計\n%d個のファイル"
    assert not po[0].msgid_plural
    assert po[1].msgid_plural == "files"


def test_multiline_singular_without_plural_entries(tmp_path: Path) -> None:
    """A matching context must not shift the metadata of a singular row."""
    content = """# Keep the line break
#: ui.py:84
#, python-format
msgctxt "Total"
msgid "Total\\n%d files"
msgstr "合計\\n%d個のファイル"

#~ msgctxt "Archive"
#~ msgid "Archive\\nOld files"
#~ msgstr "過去のファイル"
"""
    po = _import(tmp_path, _export(tmp_path, content, JA_HEADER), "ja")
    source = polib.pofile(JA_HEADER + content)
    assert [full_key(e) for e in po] == [full_key(e) for e in source]


def test_single_form_catalog_without_plural_entries(tmp_path: Path) -> None:
    """A Japanese catalog with only singular entries roundtrips as before."""
    content = """msgctxt "button"
msgid "Open"
msgstr "開く"

msgid "Close"
msgstr ""
"""
    po = _import(tmp_path, _export(tmp_path, content, JA_HEADER), "ja")
    assert [entry_key(e) for e in po] == [
        ("button", "Open", "", "開く", {}, False),
        (None, "Close", "", "", {}, False),
    ]


@pytest.mark.parametrize(
    ("lang", "translation"),
    [
        ("ja", "%d個のファイル"),
        ("zh_CN", "%d 个文件"),
        ("zh_TW", "%d 個檔案"),
        ("ko", "파일 %d개"),
        ("vi", "%d tệp"),
        ("th", "%d ไฟล์"),
        ("id", "%d berkas"),
    ],
)
def test_languages_with_a_single_plural_form(
    tmp_path: Path, lang: str, translation: str
) -> None:
    """Plural entries roundtrip for each common language with nplurals=1."""
    header = JA_HEADER.replace("Language: ja", f"Language: {lang}")
    content = f"""msgid "%d file"
msgid_plural "%d files"
msgstr[0] "{translation}"

msgid "Hello"
msgstr "x"
"""
    po = _import(tmp_path, _export(tmp_path, content, header), lang)
    assert po.metadata["Language"] == lang
    assert entry_key(po[0]) == (
        None,
        "%d file",
        "%d files",
        "",
        {0: translation},
        False,
    )
    assert entry_key(po[1]) == (None, "Hello", "", "x", {}, False)


def test_entry_with_more_forms_than_the_header_announces(tmp_path: Path) -> None:
    """A second form in a nplurals=1 catalog gets its own column and survives."""
    content = """msgid "file"
msgid_plural "files"
msgstr[0] "ファイル"
msgstr[1] "ファイル群"
"""
    po = _import(tmp_path, _export(tmp_path, content, JA_HEADER), "ja")
    assert po[0].msgid_plural == "files"
    assert po[0].msgstr_plural == {0: "ファイル", 1: "ファイル群"}


def test_plural_entries_without_plural_forms_header(tmp_path: Path) -> None:
    """Without a Plural-Forms header the two usual forms still roundtrip."""
    header = """msgid ""
msgstr ""
"Content-Type: text/plain; charset=UTF-8\\n"
"Language: de\\n"

"""
    content = """msgid "%d file"
msgid_plural "%d files"
msgstr[0] "%d Datei"
msgstr[1] "%d Dateien"
"""
    po = _import(tmp_path, _export(tmp_path, content, header))
    assert po[0].msgid_plural == "%d files"
    assert po[0].msgstr_plural == {0: "%d Datei", 1: "%d Dateien"}


def test_two_form_sheet_with_deleted_singular_column(tmp_path: Path) -> None:
    """If the hidden column is gone, hatching still tells the row types apart."""
    xlsx_path = _export(tmp_path, MIXED_UNTRANSLATED_PO)
    wb = load_workbook(str(xlsx_path))
    ws = wb.worksheets[0]
    header = [c.value for c in ws[1]]
    ws.cell(
        row=1, column=header.index("Source Language (singular)") + 1
    ).value = "Something else"
    wb.save(str(xlsx_path))
    wb.close()

    # Without the column the exact singular is lost; the source cell is kept
    # whole, as for sheets from 1.1.0.
    entries = {e.msgid: e for e in _import(tmp_path, xlsx_path)}
    translated = entries["%d file\n%d files"]
    assert translated.msgstr_plural == {0: "%d Datei", 1: "%d Dateien"}
    assert entries["%d item\n%d items"].msgstr_plural == {0: "", 1: ""}
    assert not entries["Hello"].msgstr_plural
    assert not entries["Goodbye"].msgstr_plural


# --- Sheets exported by 1.2.0 for a language with a single plural form ------


def test_shifted_sheet_is_what_1_2_0_wrote() -> None:
    """The fixture has no singular header and one value beyond the header."""
    wb = load_workbook(str(SHIFTED_XLSX))
    ws = wb.worksheets[0]
    header = [c.value for c in ws[1]]
    assert "Source Language (singular)" not in header
    assert header[-1] is None
    assert ws.cell(row=2, column=header.index("Context (original)") + 1).value == (
        "%d file"
    )
    wb.close()


def test_shifted_sheet_imports_like_the_source(tmp_path: Path) -> None:
    """A 1.2.0 sheet imports to the catalog it was exported from."""
    source = polib.pofile(str(JAPANESE_PO))
    result = _import(tmp_path, SHIFTED_XLSX, "ja")
    assert [full_key(e) for e in result] == [full_key(e) for e in source]


def test_shifted_sheet_plural_entry(tmp_path: Path) -> None:
    """Its plural rows get msgid_plural back and no made-up context."""
    entry = _import(tmp_path, SHIFTED_XLSX, "ja").find("%d file")
    assert entry.msgid_plural == "%d files"
    assert entry.msgctxt is None
    assert entry.msgstr_plural == {0: "%d個のファイル"}
    assert entry.comment == "Shown in the file list"
    assert entry.occurrences == [("app/files.py", "12")]
    assert entry.flags == ["python-format"]


def test_shifted_sheet_plural_entry_with_context(tmp_path: Path) -> None:
    """A real context isn't mistaken for the obsolete flag one column on."""
    entry = _import(tmp_path, SHIFTED_XLSX, "ja").find("%d message")
    assert entry.msgctxt == "inbox"
    assert not entry.obsolete
    assert entry.tcomment == "Keep it short"
    assert entry.msgstr_plural == {0: "%d件のメッセージ"}


def test_shifted_sheet_obsolete_plural_entry(tmp_path: Path) -> None:
    """An obsolete plural row stays obsolete instead of gaining a comment."""
    po = _import(tmp_path, SHIFTED_XLSX, "ja")
    entry = po.find("%d apple", include_obsolete_entries=True)
    assert entry.obsolete
    assert entry.msgid_plural == "%d apples"
    assert not entry.tcomment


def test_shifted_sheet_singular_entries(tmp_path: Path) -> None:
    """Singular rows of such a sheet were never shifted and stay as they are."""
    po = _import(tmp_path, SHIFTED_XLSX, "ja")
    assert entry_key(po.find("Open")) == ("button", "Open", "", "開く", {}, False)
    assert entry_key(po.find("Hello")) == (None, "Hello", "", "こんにちは", {}, False)


def test_shifted_sheet_multiline_singular(tmp_path: Path) -> None:
    """A 1.2.0 sheet can have both shifted and unshifted multiline rows."""
    xlsx_path = tmp_path / "mixed_ja.xlsx"
    wb = load_workbook(str(SHIFTED_XLSX))
    ws = wb.worksheets[0]
    row = next(r for r in ws.iter_rows(min_row=2) if r[2].value == "Open")
    row[2].value = "button\nOpen"
    # The obsolete plural row has a real context under "Obsolete".
    apple = next(r for r in ws.iter_rows(min_row=2) if r[1].value == "obsolete")
    apple[5].value = "obsolete"
    wb.save(str(xlsx_path))
    wb.close()

    po = _import(tmp_path, xlsx_path, "ja")
    entry = po.find("button\nOpen")
    assert entry is not None
    assert entry_key(entry) == ("button", "button\nOpen", "", "開く", {}, False)
    plural = po.find("%d apple", include_obsolete_entries=True)
    assert plural.msgctxt == "obsolete"
    assert plural.msgid_plural == "%d apples"


@pytest.mark.parametrize("version", ["1.1.0", "1.2.1", "1.3.0", "2.0.0"])
def test_sheet_of_another_version_is_never_repaired(
    tmp_path: Path,
    version: str,
) -> None:
    """Only 1.2.0 shifted rows, so sheets of other versions are left alone."""
    content = """msgctxt "Total"
msgid "Total\\n%d files"
msgstr "合計\\n%d個のファイル"
"""
    xlsx_path = _export(tmp_path, content, JA_HEADER)
    wb = load_workbook(str(xlsx_path))
    _set_version(wb, version)
    ws = wb.worksheets[0]
    # The translator changed the visible context and took notes in a column
    # past "Flags". Only the version tells the row from a shifted one.
    ws["B2"].value = "Sum"
    ws.cell(row=2, column=ws.max_column + 1).value = "Ask Yuki"
    wb.save(str(xlsx_path))
    wb.close()

    entry = _import(tmp_path, xlsx_path, "ja")[0]
    assert entry_key(entry) == (
        "Total",
        "Total\n%d files",
        "",
        "合計\n%d個のファイル",
        {},
        False,
    )


def test_shifted_sheet_without_version_is_repaired(tmp_path: Path) -> None:
    """A 1.2.0 sheet that lost its properties still gets its rows realigned."""
    xlsx_path = tmp_path / "noprops_ja.xlsx"
    wb = load_workbook(str(SHIFTED_XLSX))
    wb.custom_doc_props = CustomPropertyList()
    wb.save(str(xlsx_path))
    wb.close()

    entry = _import(tmp_path, xlsx_path, "ja").find("%d message")
    assert (entry.msgid_plural, entry.msgctxt) == ("%d messages", "inbox")


def test_shifted_sheet_with_translation_filled_in(tmp_path: Path) -> None:
    """A translator's work in a 1.2.0 sheet is imported into msgstr[0]."""
    xlsx_path = tmp_path / "translated_ja.xlsx"
    wb = load_workbook(str(SHIFTED_XLSX))
    ws = wb.worksheets[0]
    row = next(r for r in ws.iter_rows(min_row=2) if r[2].value == "%d day\n%d days")
    row[3].value = "%d日"
    wb.save(str(xlsx_path))
    wb.close()

    entry = _import(tmp_path, xlsx_path, "ja").find("%d day")
    assert entry.msgid_plural == "%d days"
    assert entry.msgstr_plural == {0: "%d日"}


MATCHING_CONTEXT_PO = """# Keep the line break
#: ui.py:84
#, python-format
msgctxt "Total"
msgid "Total\\n%d files"
msgstr "合計\\n%d個のファイル"

#~ msgctxt "Archive"
#~ msgid "Archive\\nOld files"
#~ msgstr "過去のファイル"
"""


@pytest.mark.parametrize("version", ["1.2.0", None], ids=["1.2.0", "no-version"])
@pytest.mark.parametrize(
    "visible_context",
    ["Total", "Sum", None],
    ids=["untouched", "edited", "cleared"],
)
@pytest.mark.parametrize("header", [PO_HEADER, JA_HEADER], ids=["de", "ja"])
def test_sheet_without_plural_entries_is_never_repaired(
    tmp_path: Path,
    version: str | None,
    visible_context: str | None,
    header: str,
) -> None:
    """Without a column past "Flags" no row is shifted, whatever it looks like."""
    xlsx_path = _export(tmp_path, MATCHING_CONTEXT_PO, header)
    wb = load_workbook(str(xlsx_path))
    _set_version(wb, version)
    wb.worksheets[0]["B2"].value = visible_context
    wb.save(str(xlsx_path))
    wb.close()

    lang = "ja" if header == JA_HEADER else "de"
    po = _import(tmp_path, xlsx_path, lang)
    source = polib.pofile(header + MATCHING_CONTEXT_PO)
    assert [full_key(e) for e in po] == [full_key(e) for e in source]


def test_shifted_sheet_obsolete_multiline_singular(tmp_path: Path) -> None:
    """An obsolete row whose context matches its first line is left alone."""
    xlsx_path = tmp_path / "obsolete_ja.xlsx"
    wb = load_workbook(str(SHIFTED_XLSX))
    ws = wb.worksheets[0]
    row = next(r for r in ws.iter_rows(min_row=2) if r[2].value == "Open")
    # What the export writes for an obsolete entry with the context "button"
    row[1].value = row[5].value = "obsolete"
    row[2].value = "button\nOpen"
    row[3].font = Font(italic=True)
    wb.save(str(xlsx_path))
    wb.close()

    po = _import(tmp_path, xlsx_path, "ja")
    entry = po.find("button\nOpen", include_obsolete_entries=True)
    assert entry_key(entry) == ("button", "button\nOpen", "", "開く", {}, True)


def test_shifted_sheet_context_named_obsolete(tmp_path: Path) -> None:
    """A shifted row with the context "obsolete" isn't taken for an obsolete one."""
    xlsx_path = tmp_path / "context_ja.xlsx"
    wb = load_workbook(str(SHIFTED_XLSX))
    ws = wb.worksheets[0]
    row = next(r for r in ws.iter_rows(min_row=2) if r[1].value == "inbox")
    # The real context sits under "Obsolete" in a shifted row
    row[1].value = row[5].value = "obsolete"
    # An editor dropped the empty flags cell past the header
    row[-1].alignment = Alignment()
    wb.save(str(xlsx_path))
    wb.close()

    entry = _import(tmp_path, xlsx_path, "ja").find("%d message")
    assert (entry.msgctxt, entry.msgid_plural) == ("obsolete", "%d messages")
    assert not entry.obsolete


@pytest.mark.parametrize(
    ("translations", "expected"),
    [
        pytest.param(["Translation"], True, id="one-form"),
        pytest.param(
            ["Translation (Singular)", "Translation (Plural)"],
            False,
            id="two-forms",
        ),
    ],
)
def test_only_single_form_sheets_can_have_shifted_rows(
    translations: list[str],
    *,
    expected: bool,
) -> None:
    """1.2.0 left the singular header out only with a single translation column."""
    header = ["id", "Context", "Source Language", *translations]
    header += ["Context (original)", "Obsolete", "Flags", None]
    layout = SheetLayout.from_header(header, version="1.2.0")
    assert layout.may_have_shifted_rows is expected


def test_shifted_sheet_with_edited_source(tmp_path: Path) -> None:
    """An edited source is kept whole as the plural, as in current sheets."""
    xlsx_path = tmp_path / "edited_ja.xlsx"
    wb = load_workbook(str(SHIFTED_XLSX))
    ws = wb.worksheets[0]
    row = next(r for r in ws.iter_rows(min_row=2) if r[1].value == "inbox")
    row[2].value = "%d msg\n%d messages"
    wb.save(str(xlsx_path))
    wb.close()

    po = _import(tmp_path, xlsx_path, "ja")
    entry = po.find("%d message")
    assert entry_key(entry) == (
        "inbox",
        "%d message",
        "%d msg\n%d messages",
        "",
        {0: "%d件のメッセージ"},
        False,
    )
    assert entry.tcomment == "Keep it short"
    assert len(po) == len(polib.pofile(str(JAPANESE_PO)))


@pytest.mark.parametrize("version", ["1.2.0", None], ids=["1.2.0", "no-version"])
def test_shifted_sheet_without_formatting(tmp_path: Path, version: str | None) -> None:
    """A 1.2.0 sheet that an editor stripped of its formatting is repaired."""
    xlsx_path = tmp_path / "plain_ja.xlsx"
    wb = load_workbook(str(SHIFTED_XLSX))
    _set_version(wb, version)
    for row in wb.worksheets[0].iter_rows(min_row=2):
        for cell in row:
            cell.alignment = Alignment()
            cell.font = Font()
    wb.save(str(xlsx_path))
    wb.close()

    source = polib.pofile(str(JAPANESE_PO))
    result = _import(tmp_path, xlsx_path, "ja")
    assert [full_key(e) for e in result] == [full_key(e) for e in source]


def test_shifted_sheet_with_values_moved_between_rows(tmp_path: Path) -> None:
    """Sorting the values leaves the formatting behind, which must not mislead."""
    xlsx_path = tmp_path / "sorted_ja.xlsx"
    wb = load_workbook(str(SHIFTED_XLSX))
    ws = wb.worksheets[0]
    values = [[c.value for c in row] for row in ws.iter_rows(min_row=2)]
    for row, new_values in zip(ws.iter_rows(min_row=2), reversed(values), strict=True):
        for cell, value in zip(row, new_values, strict=True):
            cell.value = value
    wb.save(str(xlsx_path))
    wb.close()

    source = polib.pofile(str(JAPANESE_PO))
    result = _import(tmp_path, xlsx_path, "ja")
    assert sorted((full_key(e) for e in result), key=repr) == sorted(
        (full_key(e) for e in source),
        key=repr,
    )


# --- Sheets as released versions wrote them ----------------------------------
#
# Exported with the pox-convert release in the file name, from the PO fixture
# next to it, and never regenerated. The other tests export with the current
# code, so only these show that sheets already out there still import.

RELEASED_SHEETS = [
    pytest.param("legacy_v1.2.0.xlsx", "entry_types.po", "1.2.0", id="1.2.0"),
    pytest.param(
        "legacy_v1.2.0_japanese.xlsx",
        "plurals_japanese.po",
        "1.2.0",
        id="1.2.0-japanese",
    ),
    pytest.param("legacy_v1.3.0.xlsx", "entry_types.po", "1.3.0", id="1.3.0"),
    pytest.param(
        "legacy_v1.3.0_japanese.xlsx",
        "plurals_japanese.po",
        "1.3.0",
        id="1.3.0-japanese",
    ),
]


@pytest.mark.parametrize(("xlsx", "po", "version"), RELEASED_SHEETS)
def test_released_sheet_imports_like_the_source(
    tmp_path: Path,
    xlsx: str,
    po: str,
    version: str,
) -> None:
    """A sheet from a released version imports to the catalog it came from."""
    wb = load_workbook(str(FIXTURES / xlsx))
    props = {p.name: p.value for p in wb.custom_doc_props.props}
    wb.close()
    assert props["PoxConvert"] == version

    source = polib.pofile(str(FIXTURES / po))
    result = _import(tmp_path, FIXTURES / xlsx, source.metadata["Language"])
    assert [full_key(e) for e in result] == [full_key(e) for e in source]
    assert result.metadata == source.metadata


# --- What a translator or an odd PO file can do to a sheet -------------------


def _options(
    tmp_path: Path, *xlsx: Path, filename: str = "{lang}.po"
) -> argparse.Namespace:
    return argparse.Namespace(
        xlsx_file=[str(p) for p in xlsx],
        outdir=tmp_path,
        filename=filename,
    )


def test_non_utf8_po_comes_back_as_utf8(tmp_path: Path) -> None:
    """The import writes UTF-8, so the header must not announce another charset."""
    po_path = tmp_path / "latin1.po"
    po_path.write_bytes(
        'msgid ""\nmsgstr ""\n'
        '"Content-Type: text/plain; charset=ISO-8859-1\\n"\n'
        '"Language: de\\n"\n\n'
        'msgid "Over"\nmsgstr "Über"\n'.encode("iso-8859-1"),
    )
    gen = SpreadsheetGenerator(outdir=tmp_path)
    xlsx_path = gen.generate(filename="t_{lang}.xlsx", context=build_context(po_path))

    result = _import(tmp_path, xlsx_path)
    assert result.metadata["Content-Type"] == "text/plain; charset=UTF-8"
    assert result.find("Over").msgstr == "Über"


def test_header_comment_survives_roundtrip(tmp_path: Path) -> None:
    """The comment above the PO header, with copyright and translators, is kept."""
    header = "# Translations of Demo\n# Copyright (C) 2026 Jane\n#\n" + PO_HEADER
    xlsx_path = _export(tmp_path, 'msgid "Hello"\nmsgstr "Hallo"\n', header)

    wb = load_workbook(str(xlsx_path))
    assert wb["PO Header Comment"].sheet_state == "hidden"
    wb.close()

    result = _import(tmp_path, xlsx_path)
    assert result.header == "Translations of Demo\nCopyright (C) 2026 Jane\n"


def test_po_without_header_comment_gets_no_sheet_for_it(tmp_path: Path) -> None:
    """Most PO files have no such comment, and neither does what comes back."""
    xlsx_path = _export(tmp_path, 'msgid "Hello"\nmsgstr "Hallo"\n')
    wb = load_workbook(str(xlsx_path))
    assert "PO Header Comment" not in wb.sheetnames
    wb.close()
    assert not _import(tmp_path, xlsx_path).header


def test_spreadsheets_of_one_language_do_not_overwrite(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A second spreadsheet of the same language is skipped, not written over."""
    paths = []
    for name, msgid in (("first", "One"), ("second", "Two")):
        (tmp_path / name).mkdir()
        paths.append(_export(tmp_path / name, f'msgid "{msgid}"\nmsgstr ""\n'))

    Excel2PoConverter(options=_options(tmp_path, *paths)).run()

    assert [e.msgid for e in polib.pofile(str(tmp_path / "de.po"))] == ["One"]
    err = capsys.readouterr().err
    assert f'Skipped "{paths[1]}": "{paths[0]}" already writes' in err


def test_row_with_cleared_id_is_imported(tmp_path: Path) -> None:
    """The id is only there for the translator; without it the entry stays."""
    xlsx_path = _export(
        tmp_path, 'msgid "One"\nmsgstr "1"\n\nmsgid "Two"\nmsgstr "2"\n'
    )
    wb = load_workbook(str(xlsx_path))
    wb.worksheets[0]["A3"].value = None
    wb.save(str(xlsx_path))
    wb.close()

    assert [(e.msgid, e.msgstr) for e in _import(tmp_path, xlsx_path)] == [
        ("One", "1"),
        ("Two", "2"),
    ]


def test_row_without_source_is_skipped(tmp_path: Path) -> None:
    """A row with an id but no source would become a second PO header."""
    xlsx_path = _export(
        tmp_path, 'msgid "One"\nmsgstr "1"\n\nmsgid "Two"\nmsgstr "2"\n'
    )
    wb = load_workbook(str(xlsx_path))
    wb.worksheets[0]["C2"].value = None
    wb.save(str(xlsx_path))
    wb.close()

    assert [e.msgid for e in _import(tmp_path, xlsx_path)] == ["Two"]


@pytest.mark.parametrize(
    "position",
    [
        pytest.param(2, id="before-context"),
        pytest.param(3, id="before-source"),
        pytest.param(4, id="before-translation"),
    ],
)
@pytest.mark.parametrize("header", [PO_HEADER, JA_HEADER], ids=["de", "ja"])
def test_inserted_column_does_not_shift_the_others(
    tmp_path: Path,
    position: int,
    header: str,
) -> None:
    """A column a translator adds for notes isn't taken for another one."""
    content = (
        COMMENTED_PO
        + """
msgctxt "menu"
msgid "%d file"
msgid_plural "%d files"
msgstr[0] "eins"
"""
    )
    if header == PO_HEADER:
        content += 'msgstr[1] "viele"\n'
    xlsx_path = _export(tmp_path, content, header)
    wb = load_workbook(str(xlsx_path))
    ws = wb.worksheets[0]
    ws.insert_cols(position)
    ws.cell(row=1, column=position).value = "Notes"
    for row in range(2, ws.max_row + 1):
        ws.cell(row=row, column=position).value = "Ask Yuki"
    wb.save(str(xlsx_path))
    wb.close()

    lang = "ja" if header == JA_HEADER else "de"
    result = _import(tmp_path, xlsx_path, lang)
    source = polib.pofile(header + content)
    assert [full_key(e) for e in result] == [
        (*full_key(e)[:-1], [f for f in e.flags if f != "fuzzy"]) for e in source
    ]


@pytest.mark.parametrize("language", ["../escaped", "sub/dir", "..", "a\\b"])
def test_language_that_leaves_the_output_directory_fails(
    tmp_path: Path,
    language: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The language of a spreadsheet can't send the PO file somewhere else."""
    outdir = tmp_path / "out"
    (outdir / "sub").mkdir(parents=True)
    xlsx_path = _export(tmp_path, 'msgid "Hello"\nmsgstr "Hallo"\n')
    wb = load_workbook(str(xlsx_path))
    next(p for p in wb.custom_doc_props.props if p.name == "Language").value = language
    wb.save(str(xlsx_path))
    wb.close()

    with pytest.raises(ConverterError):
        Excel2PoConverter(options=_options(outdir, xlsx_path)).run()
    assert "can't be used in a filename" in capsys.readouterr().err
    assert [p.name for p in tmp_path.rglob("*.po")] == ["input.po"]


@pytest.mark.parametrize(
    ("name", "content"),
    [
        pytest.param("missing.xlsx", None, id="missing"),
        pytest.param("broken.xlsx", b"not a zip archive", id="not-a-spreadsheet"),
        pytest.param("notes.txt", b"some text", id="other-file-type"),
    ],
)
def test_unreadable_spreadsheet_fails_cleanly(
    tmp_path: Path,
    name: str,
    content: bytes | None,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A file that is no spreadsheet gives an error message, not a traceback."""
    path = tmp_path / name
    if content is not None:
        path.write_bytes(content)
    with pytest.raises(ConverterError):
        Excel2PoConverter(options=_options(tmp_path, path)).run()
    assert f'The spreadsheet "{path}" is unreadable.' in capsys.readouterr().err


@pytest.mark.parametrize("filename", ["{date}.po", "{}.po", "{lang.po", "{lang.x}.po"])
def test_filename_with_unknown_variable_fails(
    tmp_path: Path,
    filename: str,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """The import only knows {lang}; anything else is reported before it starts."""
    with pytest.raises(ConverterError):
        Excel2PoConverter(options=_options(tmp_path, filename=filename))
    assert "Use only {lang}." in capsys.readouterr().err


def test_sheet_without_translation_column_fails(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A sheet whose translation column was deleted can't be imported."""
    xlsx_path = _export(tmp_path, 'msgid "Hello"\nmsgstr "Hallo"\n')
    wb = load_workbook(str(xlsx_path))
    wb.worksheets[0].delete_cols(4)
    wb.save(str(xlsx_path))
    wb.close()

    with pytest.raises(ConverterError):
        Excel2PoConverter(options=_options(tmp_path, xlsx_path)).run()
    assert 'No "Translation" column found' in capsys.readouterr().err
    assert not (tmp_path / "de.po").exists()


def test_inserted_column_in_a_sheet_without_hidden_columns(tmp_path: Path) -> None:
    """Sheets from 1.1.0 read context and obsolete state from the visible column."""
    xlsx_path = tmp_path / "notes_de.xlsx"
    wb = load_workbook(str(LEGACY_XLSX))
    ws = wb.worksheets[0]
    ws.insert_cols(2)
    ws.cell(row=1, column=2).value = "Notes"
    for row in range(2, ws.max_row + 1):
        ws.cell(row=row, column=2).value = "Ask Yuki"
    wb.save(str(xlsx_path))
    wb.close()

    expected = _import(tmp_path, LEGACY_XLSX)
    result = _import(tmp_path, xlsx_path)
    assert [entry_key(e) for e in result] == [entry_key(e) for e in expected]
    assert {e.msgid: e.msgctxt for e in result}["Open"] == "adjective"


def test_empty_context_is_not_the_same_as_none(tmp_path: Path) -> None:
    """An empty msgctxt and no msgctxt are two messages in gettext, and stay two."""
    content = """msgctxt ""
msgid "Open"
msgstr "Offen"

msgid "Open"
msgstr "Öffnen"

#~ msgctxt ""
#~ msgid "Old"
#~ msgstr "Alt"
"""
    result = _import(tmp_path, _export(tmp_path, content))
    assert [entry_key(e) for e in result] == [
        ("", "Open", "", "Offen", {}, False),
        (None, "Open", "", "Öffnen", {}, False),
        ("", "Old", "", "Alt", {}, True),
    ]


def test_copied_row_is_imported_once(
    tmp_path: Path,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """A second row for the same message is skipped; msgfmt rejects duplicates."""
    content = """msgid "One"
msgstr "Eins"

msgctxt "menu"
msgid "One"
msgstr "Erste"

#~ msgid "One"
#~ msgstr "Alt"
"""
    xlsx_path = _export(tmp_path, content)
    wb = load_workbook(str(xlsx_path))
    ws = wb.worksheets[0]
    copy = [c.value for c in ws[2]]
    copy[3] = "Uno"
    ws.append(copy)
    wb.save(str(xlsx_path))
    wb.close()

    result = _import(tmp_path, xlsx_path)
    # Same msgid with another context or as an obsolete entry is no duplicate
    assert [entry_key(e) for e in result] == [
        (None, "One", "", "Eins", {}, False),
        ("menu", "One", "", "Erste", {}, False),
        (None, "One", "", "Alt", {}, True),
    ]
    err = capsys.readouterr().err
    assert (
        f'Skipped row 5 of "{xlsx_path}": row 2 already has the message "One".' in err
    )


# --- Sheets that Excel opened and saved ---------------------------------------
#
# Each is a sheet exported by pox-convert that Excel for Mac then opened and
# saved, as a translator's Excel does: it rewrites the whole file, with shared
# strings and its own styles. The first two are the legacy fixtures of those
# versions, the last one was exported from the PO fixture next to it by the
# code after 1.3.0, and holds what is hard to keep in a cell. Never regenerate
# them without Excel.

EXCEL_SAVED_SHEETS = [
    pytest.param(
        "excel_saved_v1.2.0_japanese.xlsx",
        "plurals_japanese.po",
        id="1.2.0-japanese",
    ),
    pytest.param("excel_saved_v1.3.0.xlsx", "entry_types.po", id="1.3.0"),
    pytest.param("excel_saved_roundtrip.xlsx", "excel_roundtrip.po", id="current"),
]

# A literal _xHHHH_ in a text, see test_escape_lookalike_survives_excel()
ESCAPE_LOOKALIKE = "Press _x000D_ now"


@pytest.mark.parametrize(("xlsx", "po"), EXCEL_SAVED_SHEETS)
def test_sheet_saved_by_excel_imports_like_the_source(
    tmp_path: Path,
    xlsx: str,
    po: str,
) -> None:
    """What a translator's Excel saves imports to the catalog it came from."""
    with zipfile.ZipFile(FIXTURES / xlsx) as archive:
        assert b"Microsoft Macintosh Excel" in archive.read("docProps/app.xml")

    source = polib.pofile(str(FIXTURES / po))
    result = _import(tmp_path, FIXTURES / xlsx, source.metadata["Language"])
    # The known exception has its own test below
    known = {i for i, e in enumerate(source) if e.msgid == ESCAPE_LOOKALIKE}
    assert [full_key(e) for i, e in enumerate(result) if i not in known] == [
        full_key(e) for i, e in enumerate(source) if i not in known
    ]
    assert len(result) == len(source)
    assert result.metadata == source.metadata
    assert result.header == source.header


@pytest.mark.xfail(
    strict=True,
    reason="openpyxl drops the _x005F_ that marks a literal _xHHHH_ in Excel's files",
)
def test_escape_lookalike_survives_excel(tmp_path: Path) -> None:
    """A text that spells out an escape sequence is not that character."""
    result = _import(tmp_path, FIXTURES / "excel_saved_roundtrip.xlsx")
    assert result.find(ESCAPE_LOOKALIKE) is not None
