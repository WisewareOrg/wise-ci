"""Specifies the adapter that reads govulncheck's JSON stream into findings.

The streams are captured from the real govulncheck 1.11.0 over the advisory snapshot, at `_testing/captures/go_audit/`,
and trimmed to what a row needs. The standard-library stream is the real tool's, run over a one-advisory database a row
needs because the pinned Go has no applicable standard-library advisory.
"""

import json
from pathlib import Path

import pytest

from wise_ci._audit import Finding
from wise_ci.go_audit import report

CAPTURES = Path(__file__).resolve().parents[1] / "_testing" / "captures" / "go_audit"
MODULE = "services/api/go.mod"
TEXT_ALIASES = frozenset({"CVE-2022-32149", "GHSA-69ch-w2m2-3vjp"})
TEXT_FINDING = Finding(MODULE, "golang.org/x/text", "GO-2022-1059", TEXT_ALIASES)


def captured(name: str) -> bytes:
    """Read one captured stream.

    Args:
        name: The capture's file name.

    Returns:
        The stream's bytes.
    """
    return (CAPTURES / name).read_bytes()


def without_config() -> bytes:
    """Make the function-frame stream with its `config` object removed.

    Returns:
        The stream's bytes: the one JSON object per line govulncheck prints, less the `config` one.
    """
    decoder = json.JSONDecoder()
    text = captured("function-frame.json").decode()
    kept = []
    place = 0
    while place < len(text):
        while place < len(text) and text[place].isspace():
            place += 1
        if place >= len(text):
            break
        document, place = decoder.raw_decode(text, place)
        if "config" not in document:
            kept.append(document)
    assert kept, "the stream held nothing but its config object"
    return "".join(json.dumps(document) + "\n" for document in kept).encode()


class TestFindings:
    """`findings`: the stream's findings, one per `finding` object, or None for a stream that cannot be read."""

    @pytest.mark.parametrize(
        "name",
        [
            pytest.param("module-frame.json", id="a-first-frame-of-a-module-only"),
            pytest.param("package-frame.json", id="a-first-frame-of-a-package"),
            pytest.param("function-frame.json", id="a-first-frame-of-a-function"),
        ],
    )
    def test_a_finding_of_any_class_is_one_finding_of_its_module_path_its_id_and_its_aliases(self, name: str) -> None:
        """Every class fails, so a module, a package and a function frame each give the finding, joined to its `osv`.

        Args:
            name: The capture holding one finding of the class.
        """
        found = report.findings(captured(name), MODULE)

        assert found == (TEXT_FINDING,), f"findings were {found!r}"

    def test_a_finding_in_the_standard_library_has_the_package_stdlib(self) -> None:
        """The module of a standard-library finding is `stdlib`, which is the package the finding carries."""
        found = report.findings(captured("stdlib-frame.json"), MODULE)

        assert found == (Finding(MODULE, "stdlib", "GO-2099-0001", frozenset({"CVE-2099-0001"})),), (
            f"findings were {found!r}"
        )

    def test_a_stream_with_no_config_object_is_none(self) -> None:
        """A stream that parses but holds no `config` object is a run that did not reach the database."""
        found = report.findings(without_config(), MODULE)

        assert found is None, f"findings were {found!r}"

    def test_text_that_does_not_parse_is_none(self) -> None:
        """Bytes that are not JSON are a stream that cannot be read."""
        found = report.findings(b"govulncheck: not json", MODULE)

        assert found is None, f"findings were {found!r}"

    def test_a_config_and_no_finding_is_no_finding(self) -> None:
        """A run that reached the database and found nothing is an empty tuple, not None."""
        found = report.findings(captured("no-finding.json"), MODULE)

        assert found == (), f"findings were {found!r}"
