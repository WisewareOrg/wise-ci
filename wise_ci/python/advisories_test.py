"""Specifies the advisory records read from `wise-ci.toml`."""

from pathlib import Path

import pytest

from wise_ci.python import advisories


@pytest.fixture(autouse=True)
def in_tmp(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Run each case in an empty directory.

    Args:
        tmp_path: The case's temporary directory.
        monkeypatch: The case's patcher.
    """
    monkeypatch.chdir(tmp_path)


def test_no_file_or_no_entry_records_nothing(capsys: pytest.CaptureFixture[str]) -> None:
    """A repository with no `wise-ci.toml`, or none with an `[[advisory]]`, records no advisory.

    Args:
        capsys: The captured output.
    """
    assert advisories.main() == 0
    Path("wise-ci.toml").write_text('[cpp]\ntest = ["true"]\n')
    assert advisories.main() == 0
    assert capsys.readouterr().out == ""


def test_each_complete_entry_is_printed(capsys: pytest.CaptureFixture[str]) -> None:
    """An entry holding the advisory, the package and the reason prints its advisory, in file order.

    Args:
        capsys: The captured output.
    """
    Path("wise-ci.toml").write_text(
        '[[advisory]]\nadvisory = "GHSA-aaaa"\npackage = "one"\nreason = "unreachable"\n\n'
        '[[advisory]]\nadvisory = "CVE-2000-1"\npackage = "two"\nreason = "not called"\n'
    )

    assert advisories.main() == 0
    assert capsys.readouterr().out == "GHSA-aaaa\nCVE-2000-1\n"


@pytest.mark.parametrize("field", advisories.FIELDS)
@pytest.mark.parametrize("lacking", ["absent", "blank", "number"])
def test_an_entry_lacking_a_field_is_refused_naming_it(
    capsys: pytest.CaptureFixture[str], field: str, lacking: str
) -> None:
    """An entry whose field is absent, blank or not a string fails and names the field, whatever else is recorded.

    Args:
        capsys: The captured output.
        field: The field the entry lacks.
        lacking: How it lacks it.
    """
    entry = {"advisory": '"GHSA-aaaa"', "package": '"one"', "reason": '"unreachable"'}
    if lacking == "absent":
        del entry[field]
    else:
        entry[field] = '" "' if lacking == "blank" else "1"
    lines = "".join(f"{key} = {value}\n" for key, value in entry.items())
    Path("wise-ci.toml").write_text(
        f'[[advisory]]\nadvisory = "GHSA-bbbb"\npackage = "two"\nreason = "fine"\n\n[[advisory]]\n{lines}'
    )

    assert advisories.main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "entry 2 " in captured.err
    assert f"has no `{field}`" in captured.err


def test_an_advisory_that_is_not_an_array_of_tables_is_refused(capsys: pytest.CaptureFixture[str]) -> None:
    """A single table or a list of strings under `advisory` fails naming the form.

    Args:
        capsys: The captured output.
    """
    for stated in ('[advisory]\nadvisory = "GHSA-aaaa"\n', 'advisory = ["GHSA-aaaa"]\n'):
        Path("wise-ci.toml").write_text(stated)
        assert advisories.main() == 1
        assert "`advisory` is not an array of tables" in capsys.readouterr().err


def test_an_advisory_holding_whitespace_is_refused_naming_it(capsys: pytest.CaptureFixture[str]) -> None:
    """An `advisory` of two ids in one string is refused, since it would ignore both.

    Args:
        capsys: The captured output.
    """
    Path("wise-ci.toml").write_text('[[advisory]]\nadvisory = "GHSA-aaaa GHSA-bbbb"\npackage = "one"\nreason = "r"\n')

    assert advisories.main() == 1
    captured = capsys.readouterr()
    assert captured.out == ""
    assert "('GHSA-aaaa GHSA-bbbb') names more than one id" in captured.err
