"""End-to-end tests driving the pox-convert command line in-process."""

import shutil
import sys
from pathlib import Path

import polib
import pytest

from pox.cli.main import main

from .conftest import FIXTURES, entry_key


def _run(monkeypatch: pytest.MonkeyPatch, *args: str) -> None:
    monkeypatch.setattr(sys, "argv", ["pox-convert", *args])
    main()


def test_export_then_import_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Exporting and importing through the CLI gives back the same entries."""
    monkeypatch.chdir(tmp_path)
    shutil.copy(FIXTURES / "entry_types.po", tmp_path / "django.po")

    _run(monkeypatch, "export", "django.po")
    assert (tmp_path / "translations_de.xlsx").exists()

    _run(monkeypatch, "import", "translations_de.xlsx", "-f", "{lang}_back.po")

    source = polib.pofile(str(tmp_path / "django.po"))
    result = polib.pofile(str(tmp_path / "de_back.po"))
    assert [entry_key(e) for e in result] == [entry_key(e) for e in source]
    assert result.metadata == source.metadata


def test_full_po_header_survives_cli_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Every header field of a real-world PO file comes back unchanged."""
    monkeypatch.chdir(tmp_path)
    shutil.copy(FIXTURES / "demo.po", tmp_path / "django.po")

    _run(monkeypatch, "export", "--fuzzy", "include", "django.po")
    _run(monkeypatch, "import", "translations_pl.xlsx", "-f", "{lang}_back.po")

    source = polib.pofile(str(tmp_path / "django.po"))
    result = polib.pofile(str(tmp_path / "pl_back.po"))
    assert list(result.metadata.items()) == list(source.metadata.items())


def test_export_fuzzy_stop_exits_cleanly(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
) -> None:
    """Fuzzy entries abort the export with status 1 and a message, no traceback."""
    with pytest.raises(SystemExit) as exc:
        _run(monkeypatch, "export", "-o", str(tmp_path), str(FIXTURES / "fuzzy.po"))
    assert exc.value.code == 1
    err = capsys.readouterr().err
    assert "Found 1 fuzzy entries" in err
    assert "Traceback" not in err
    assert not list(tmp_path.glob("*.xlsx"))


def test_export_bad_outdir_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing output directory makes the export exit with status 1."""
    with pytest.raises(SystemExit) as exc:
        _run(
            monkeypatch,
            "export",
            "-o",
            str(tmp_path / "missing"),
            str(FIXTURES / "singular.po"),
        )
    assert exc.value.code == 1


def test_import_bad_outdir_exits(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """A missing output directory makes the import exit with status 1."""
    with pytest.raises(SystemExit) as exc:
        _run(monkeypatch, "import", "-o", str(tmp_path / "missing"), "x.xlsx")
    assert exc.value.code == 1


@pytest.mark.parametrize(
    "args",
    [
        pytest.param(["import", "missing.xlsx"], id="import-missing-file"),
        pytest.param(["import", "x.xlsx", "-f", "{date}.po"], id="import-bad-filename"),
        pytest.param(
            ["export", "django.po", "-f", "{x}.xlsx"], id="export-bad-filename"
        ),
    ],
)
def test_bad_input_exits_without_traceback(
    tmp_path: Path,
    monkeypatch: pytest.MonkeyPatch,
    capsys: pytest.CaptureFixture[str],
    args: list[str],
) -> None:
    """What the user got wrong ends in a message and status 1."""
    monkeypatch.chdir(tmp_path)
    shutil.copy(FIXTURES / "singular.po", tmp_path / "django.po")
    with pytest.raises(SystemExit) as exc:
        _run(monkeypatch, *args)
    assert exc.value.code == 1
    assert capsys.readouterr().err.startswith("❌")
    assert not list(tmp_path.glob("*.xlsx"))


def test_header_comment_survives_cli_roundtrip(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The comment above the PO header comes back through export and import."""
    monkeypatch.chdir(tmp_path)
    content = (FIXTURES / "singular.po").read_text(encoding="utf-8")
    comment = "# Translations of Demo\n# Jane Doe <jane@example.com>, 2026\n"
    (tmp_path / "django.po").write_text(comment + content, encoding="utf-8")

    _run(monkeypatch, "export", "django.po")
    _run(monkeypatch, "import", "translations_de.xlsx", "-f", "{lang}_back.po")

    source = polib.pofile(str(tmp_path / "django.po"))
    result = polib.pofile(str(tmp_path / "de_back.po"))
    assert source.header
    assert result.header == source.header
