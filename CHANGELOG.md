# Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).

## [Unreleased]

## [1.4.0] - 2026-12-31

### Added

- The comment above the PO header, usually the copyright and the translators,
  survives the roundtrip. It is stored in a hidden "PO Header Comment" sheet.

### Changed

- `import` skips a spreadsheet with a warning if an earlier one in the same
  run already wrote the same `.po` file. Previously the last one silently
  overwrote the others.
- `export` skips a PO file with a warning if one of its texts is longer than
  the 32,767 characters a spreadsheet cell can hold. Previously the text was
  cut off without notice.
- The import always writes UTF-8 and now says so in `Content-Type`, also for
  PO files that were exported from another charset.
- Spreadsheets exported with this version should be imported with it too.
  Older versions still read them, but leave the `_xHHHH_` form of control
  characters and the marker of an empty context in the text. Spreadsheets
  from older versions import as before.

### Fixed

- Import could split a singular message into a plural entry and lose its
  context when the first line of the source matched the context. The repair
  of spreadsheets exported with 1.2.0 now only runs on those, and only on
  rows that have a cell past the "Flags" column.
- A plural entry in a spreadsheet exported with 1.2.0 for a language with a
  single plural form was imported as an obsolete singular one if its source
  cell had been edited.
- Carriage returns in a text were lost in the roundtrip, and other control
  characters made the export crash.
- A column inserted into the spreadsheet, for notes for example, shifted the
  columns the import reads. They are now found by their headers.
- A row whose id cell was cleared was dropped on import.
- A language containing a path separator, in the PO header, `--language` or
  the spreadsheet, could write the output outside the output directory.
- `import` ended in a traceback for a missing or broken spreadsheet and for
  a spreadsheet without a translation column, and both commands for a
  filename with an unknown variable. They now exit with a message.
- `export` crashed on a `Plural-Forms` formula that divides by zero or is
  nested too deeply, and hung on a header announcing millions of forms.
- An entry with an empty context (`msgctxt ""`) came back without one.
- A row copied in the spreadsheet was imported twice, which `msgfmt` rejects.
  Only the first row of a message is used now, with a warning for the others.

## [1.3.0] - 2026-12-29

### Added

- Python 3.15 is supported and tested.

### Fixed

- A roundtrip turned plural entries into singular ones, with a made-up
  context, for languages with a single plural form, such as Japanese, Chinese
  and Korean. The export now stores the singular `msgid` of plural entries
  for these languages too, and the import recognizes plural entries by it
  instead of by the number of translation columns. Spreadsheets exported with
  1.2.0 are repaired on import.
- A plural entry with more forms than the `Plural-Forms` header announces
  lost the additional ones on export.

## [1.2.0] - 2026-11-16

### Added

- The import restores every PO header field, such as `Project-Id-Version`,
  `Last-Translator` and `Plural-Forms`, stored in a hidden "PO Header" sheet.
- The import keeps translator comments, developer comments, `#:` references
  and `#,` flags, stored in hidden columns. The `fuzzy` flag is dropped, since
  the imported translation counts as reviewed.
- `export` warns about each path or pattern that matches no files.

### Changed

- Plural entries show both source forms, singular and plural, on two lines.
- Plural columns that don't apply to a singular message are hatched gray, so
  they no longer look like missing translations.
- Translation cells are formatted as Text, so Excel keeps what translators
  type as typed instead of turning `1/2` into a date, `42` into a number, or
  `=...` into a formula.
- `export` exits with status 1 if no `.po` files are found at all. Previously
  it silently did nothing.
- If several `.po` files would write the same spreadsheet, because they have
  the same language or the filename has no `{lang}`, the first one is kept and
  the others are skipped with a warning. Previously the last one silently
  overwrote the others.

### Fixed

- Import turned singular messages into plural entries when the spreadsheet
  had plural columns. Spreadsheets from older versions are detected and
  imported correctly too.
- Import lost the singular `msgid` of plural entries. Spreadsheets from older
  versions only contain the plural form, which is still used for both.
- Import dropped the PO header, including `Plural-Forms`, which made
  `msgfmt --check` fail and gettext fall back to its two-form rule.
  Spreadsheets from older versions don't store the header, so only
  `Content-Type` and `Language` are written for them.
- Obsolete entries lost their context, and entries with the context
  `obsolete` were imported as obsolete. The real context and obsolete status
  are now stored in hidden columns; the visible Context column is unchanged.
- Import crashed when a translation cell held a number, such as a `42` that
  Excel converted on entry.
- Text starting with `=` was exported as an Excel formula. It was lost on
  import, and a source string like `=HYPERLINK(...)` would run as a formula
  when the spreadsheet was opened.
- `export` failed with `NotImplementedError` for absolute paths and patterns.
- The help for a PO file without a `Language` header suggested a `--locale`
  option that doesn't exist. It now names `--language`.

## [1.1.0] - 2026-02-11

### Added

- Programmatic plural hint generation using a safe formula parser.

### Changed

- Improved CI coverage reporting.
- 100% test coverage.

## [1.0.1] - 2026-02-09

### Added

- Unified CLI with `pox-convert` entry point.
- Excel-to-PO reverse conversion (`xop`).
- MIT license, README, and GitHub Actions CI workflow.

### Changed

- Redesigned spreadsheet styles and column headers.
- Full type annotations and stricter linting.

## [1.0.0] - 2026-02-09

### Added

- Initial release with PO-to-Excel conversion.

[Unreleased]: https://github.com/bartTC/pox/compare/v1.4.0...HEAD
[1.4.0]: https://github.com/bartTC/pox/compare/v1.3.0...v1.4.0
[1.3.0]: https://github.com/bartTC/pox/compare/v1.2.0...v1.3.0
[1.2.0]: https://github.com/bartTC/pox/compare/v1.1.0...v1.2.0
[1.1.0]: https://github.com/bartTC/pox/compare/v1.0.1...v1.1.0
[1.0.1]: https://github.com/bartTC/pox/releases/tag/v1.0.1
[1.0.0]: https://github.com/bartTC/pox/commit/57925a7
