"""Specifies `python`: five tools, each under its own header, run in order every time against the tracked files.

Ruff check, ruff format, interrogate, pydoclint and ty each run, in that order, every run (ty against the
repository's `.venv`); a `python: <name>` header precedes each tool's own output. A tool's findings make the verdict
"failed"; ty with no `.venv` to check against is "not judged". A repository tracking no `.py` file has nothing to
judge and runs no tool.

Every case launches the check as the runner does, against the valid repository of `fixtures.build_valid` committed
to a real git repository, with the one seed the case writes. Each seed is one file that trips its own tool; the
valid repository carries the floor's ruff settings, so the interrogate and pydoclint seeds also trip ruff check's
`D` rules. Each tool's section must carry that tool's own native failure marker for its own seed and no tool's
marker otherwise, so a section can neither pass for another's failure nor report a seed it did not run. Nothing
defective is committed to this repository.
"""

import re
import shutil
import subprocess
from pathlib import Path

import pytest

from wise_ci import _testing
from wise_ci._runner import Verdict
from wise_ci._testing import python_project
from wise_ci._testing.repo import FixtureRepo, Run
from wise_ci.python import check, fixtures

TOOLS = ("toolchain", "ruff check", "ruff format", "interrogate", "pydoclint", "ty")
HEADER = re.compile(r"^python: (.+)$", re.MULTILINE)
NO_PYTHON_LINE = "python: no Python — no tracked .py files."
NOT_JUDGED_LINE = "not judged — no .venv at ./.venv; run uv sync first"
VENV = ".venv"
IGNORED_GITIGNORE = f"{python_project.GITIGNORE_TEXT}ignored/\n"

# Each pinned tool's own output when it fails the tool's seed, never when it passes.
MARKERS = {
    "toolchain": "not one X.Y.Z line",
    "ruff check": "F401",
    "ruff format": "would be reformatted",
    "interrogate": "FAILED",
    "pydoclint": "DOC103",
    "ty": "invalid-explicit-return",
}

# seed name -> (file name, text). Each trips its own tool.
SEEDS = {
    "toolchain": (".python-version", "3.12\n"),
    "ruff check": (
        "seed_ruff_check.py",
        '"""An unused import."""\n\nimport os\n',
    ),
    "ruff format": (
        "seed_ruff_format.py",
        '"""A string ruff format would requote."""\n\nVALUE = \'single\'\n',
    ),
    "interrogate": (
        "seed_interrogate.py",
        '"""A function with no docstring."""\n\n\ndef undocumented() -> int:\n    return 1\n',
    ),
    "pydoclint": (
        "seed_pydoclint.py",
        '''"""A docstring whose Args section names an argument the function lacks."""


def mismatched(x: int) -> int:
    """Return x.

    Args:
        y: Not an argument.

    Returns:
        x.
    """
    return x
''',
    ),
    "ty": (
        "seed_ty.py",
        '''"""A return value of the wrong type."""


def wrong() -> int:
    """Return an int.

    Returns:
        Not an int.
    """
    return "text"
''',
    ),
}

# ty setting row -> (file name, text, marker). Each is reported by ty alone, at the severity the shipped settings give.
TY_SETTING_SEEDS = {
    "a default warning-level rule": (
        "seed_ty_warning.py",
        '''"""A cast to the type the value already has."""

from typing import cast


def same(x: int) -> int:
    """Cast an int to int.

    Args:
        x: The number.

    Returns:
        The number.
    """
    return cast(int, x)
''',
        "redundant-cast",
    ),
    "an unused ty ignore comment": (
        "seed_ty_unused_ignore.py",
        '"""An ignore that hides nothing."""\n\nVALUE: int = 1  # ty: ignore[invalid-assignment]\n',
        "error[unused-ignore-comment]",
    ),
    "a bare type ignore comment over a real error": (
        "seed_ty_type_ignore.py",
        '"""A `type: ignore` ty does not honour."""\n\nVALUE: int = "a"  # type: ignore\n',
        "invalid-assignment",
    ),
    "a blanket ty ignore comment": (
        "seed_ty_blanket_ignore.py",
        '"""An ignore naming no rule."""\n\nVALUE: int = "a"  # ty: ignore\n',
        "blanket-ignore-comment",
    ),
}

# What a repository's own configuration would do to its seed, were the repository's file read.
# case id -> (file name, text, seed tool).
COPIES = {
    "interrogate in pyproject.toml": ("pyproject.toml", "[tool.interrogate]\nfail-under = 0\n", "interrogate"),
    "pydoclint in pyproject.toml": ("pyproject.toml", '[tool.pydoclint]\nexclude = "seed_pydoclint"\n', "pydoclint"),
    "ty rules in pyproject.toml": ("pyproject.toml", '[tool.ty.rules]\ninvalid-explicit-return = "ignore"\n', "ty"),
    "ty.toml": ("ty.toml", '[rules]\ninvalid-explicit-return = "ignore"\n', "ty"),
}

# case id -> module text. Each documents `Raises` in a way Google §3.8 allows, so the valid repository stays valid.
RAISES_CASES = {
    "a propagated error": '''"""A function that lets a callee's error propagate."""

import subprocess


def run(command: list[str]) -> None:
    """Run a command.

    Args:
        command: The command and its arguments.

    Raises:
        subprocess.CalledProcessError: The command exited non-zero.
    """
    subprocess.run(command, check=True)
''',
    "an own error and a propagated one": '''"""A function that raises one documented error and propagates another."""

import subprocess


def run(command: list[str]) -> None:
    """Run a command.

    Args:
        command: The command and its arguments.

    Raises:
        ValueError: The command is empty.
        subprocess.CalledProcessError: The command exited non-zero.
    """
    if not command:
        raise ValueError(command)
    subprocess.run(command, check=True)
''',
    "an own documented error": '''"""A function that raises and documents one error."""


def positive(n: int) -> int:
    """Return n if it is positive.

    Args:
        n: The number.

    Returns:
        The number.

    Raises:
        ValueError: The number is not positive.
    """
    if n <= 0:
        raise ValueError(n)
    return n
''',
}


class TestPython:
    """`python` launched over the valid repository, plus the seeds a case writes."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        self.repo.commit()

    def sections(self, run: Run) -> dict[str, str]:
        """Map each header's tool name to the output between it and the next header.

        Args:
            run: The launched check.

        Returns:
            The section text by tool name.
        """
        headers = list(HEADER.finditer(run.output))
        return {
            m.group(1): run.output[m.end() : headers[i + 1].start() if i + 1 < len(headers) else len(run.output)]
            for i, m in enumerate(headers)
        }

    def test_valid_repository_passes_with_all_five_sections_in_order(self) -> None:
        """The valid repository passes with all five sections in order."""
        run = self.repo.launch("python")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed'; output:\n{run.output}"
        assert HEADER.findall(run.output) == list(TOOLS), f"headers were {HEADER.findall(run.output)!r}"
        assert "not judged" not in run.output, f"standard output {run.output!r} holds a not-judged line"

    @pytest.mark.parametrize("seeded", TOOLS)
    def test_one_seeded_defect_is_reported_by_its_own_tool_alone(self, seeded: str) -> None:
        """One seeded defect is reported in its own tool's section and no other's marker appears, with verdict failed.

        Args:
            seeded: The tool whose seed the repository carries.
        """
        name, text = SEEDS[seeded]
        self.repo.write(name, text)

        run = self.repo.launch("python")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'; output:\n{run.output}"
        sections = self.sections(run)
        assert list(sections) == list(TOOLS), f"sections were {list(sections)!r}, expected every tool in order"
        for tool in TOOLS:
            present = MARKERS[tool] in sections[tool]
            assert present == (tool == seeded), f"{tool}'s marker present was {present} for the {seeded} seed"
        assert name in sections[seeded], f"{seeded}'s section does not name {name}: {sections[seeded]!r}"

    @pytest.mark.parametrize("case", RAISES_CASES)
    def test_a_raises_entry_google_allows_passes(self, case: str) -> None:
        """A `Raises` entry for a propagated or documented error passes every tool, pydoclint's section included.

        Args:
            case: The shape of the function's `Raises` section.
        """
        self.repo.write("raises_case.py", RAISES_CASES[case])

        run = self.repo.launch("python")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed'; output:\n{run.output}"
        assert "DOC5" not in self.sections(run)["pydoclint"], f"pydoclint's section was {run.output!r}"

    @pytest.mark.parametrize("seeded", TY_SETTING_SEEDS)
    def test_a_ty_setting_is_held_by_a_seed_only_ty_reports(self, seeded: str) -> None:
        """Each of ty's shipped settings is held: its seed is reported in ty's section and no other tool's.

        Args:
            seeded: The setting's seed.
        """
        name, text, marker = TY_SETTING_SEEDS[seeded]
        self.repo.write(name, text)

        run = self.repo.launch("python")

        sections = self.sections(run)
        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'; output:\n{run.output}"
        assert marker in sections["ty"], f"ty's section lacks {marker!r}: {sections['ty']!r}"
        assert name in sections["ty"], f"ty's section does not name {name}: {sections['ty']!r}"
        for tool in TOOLS[:-1]:
            assert MARKERS[tool] not in sections[tool], f"{tool}'s section holds its marker: {sections[tool]!r}"

    @pytest.mark.parametrize("copy", COPIES)
    def test_a_repositorys_copy_of_a_tools_settings_governs_nothing(self, copy: str) -> None:
        """A repository's own configuration, written to hide a seed, leaves the seed reported in its tool's section.

        Args:
            copy: The configuration the repository carries.
        """
        configuration, text, tool = COPIES[copy]
        name = SEEDS[tool][0]
        base = python_project.pyproject() if configuration == "pyproject.toml" else ""
        self.repo.write(configuration, base + text)
        self.repo.write(name, SEEDS[tool][1])

        run = self.repo.launch("python")

        sections = self.sections(run)
        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'; output:\n{run.output}"
        assert MARKERS[tool] in sections[tool], f"{tool}'s section lacks its marker: {sections[tool]!r}"
        assert name in sections[tool], f"{tool}'s section does not name {name}: {sections[tool]!r}"

    def test_without_mise_the_toolchain_part_is_not_judged_and_the_other_parts_still_run(self, tmp_path: Path) -> None:
        """With a tracked mise file and no `mise` on `PATH`, the toolchain section is the one not-judged line.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo.write("mise.toml", '[tools]\nnode = "24.22.3"\n')
        path = _testing.isolated_path(tmp_path / "bin", ["git"])

        run = self.repo.launch("python", PATH=path)

        sections = self.sections(run)
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}, expected 'not judged'; output:\n{run.output}"
        assert sections["toolchain"].strip() == "not judged: mise is not on PATH", (
            f"toolchain: {sections['toolchain']!r}"
        )
        assert list(sections) == list(TOOLS), f"sections were {list(sections)!r}, expected every part in order"

    def test_every_tool_runs_even_when_earlier_ones_fail(self) -> None:
        """Every tool runs and reports its own seed even when earlier tools fail."""
        for name, text in SEEDS.values():
            self.repo.write(name, text)

        run = self.repo.launch("python")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'; output:\n{run.output}"
        sections = self.sections(run)
        assert list(sections) == list(TOOLS), f"sections were {list(sections)!r}, expected every tool in order"
        for tool in TOOLS:
            assert MARKERS[tool] in sections[tool], f"{tool}'s section lacks {MARKERS[tool]!r}: {sections[tool]!r}"
            assert SEEDS[tool][0] in sections[tool], f"{tool}'s section does not name {SEEDS[tool][0]}"

    def test_without_a_venv_ty_is_not_judged_and_the_other_tools_still_run(self) -> None:
        """Without a `.venv`, ty is not judged, the verdict is not judged, and the other tools still run."""
        shutil.rmtree(self.repo.root / VENV)

        run = self.repo.launch("python")

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}, expected 'not judged'"
        sections = self.sections(run)
        assert list(sections) == list(TOOLS), f"sections were {list(sections)!r}, expected every tool in order"
        assert NOT_JUDGED_LINE in sections["ty"].splitlines(), f"ty's section was {sections['ty']!r}"
        for tool in TOOLS[:-1]:
            assert "not judged" not in sections[tool], f"{tool}'s section holds a not-judged line"
        for tool in TOOLS[1:-1]:
            assert sections[tool].strip(), f"{tool}'s section is empty"

    def test_a_nested_tracked_file_is_checked_by_interrogate_and_pydoclint(self) -> None:
        """Interrogate and pydoclint cover a tracked file below the root, not only root files."""
        self.repo.write("pkg/sub/test_undocumented.py", SEEDS["interrogate"][1])
        self.repo.write("pkg/sub/test_mismatched.py", SEEDS["pydoclint"][1])

        run = self.repo.launch("python")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'; output:\n{run.output}"
        sections = self.sections(run)
        assert "pkg/sub/test_undocumented.py" in sections["interrogate"], f"interrogate: {sections['interrogate']!r}"
        assert "pkg/sub/test_mismatched.py" in sections["pydoclint"], f"pydoclint: {sections['pydoclint']!r}"

    def test_an_ignored_python_file_is_in_no_section(self) -> None:
        """A gitignored `.py` file with a defect for every tool is not checked by any of them."""
        self.repo.write(python_project.GITIGNORE, IGNORED_GITIGNORE)
        for name, text in SEEDS.values():
            self.repo.write(f"ignored/{name}", text, tracked=False)
            self.repo.run("git", "check-ignore", "-q", f"ignored/{name}")

        run = self.repo.launch("python")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed'; output:\n{run.output}"
        assert "ignored/" not in run.output, f"standard output {run.output!r} names an ignored file"

    def test_a_seed_in_an_extensionless_python_script_is_reported(self) -> None:
        """A tracked script with no suffix and a Python shebang is judged: its seed is reported by its own tool."""
        text = SEEDS["pydoclint"][1]
        self.repo.write("bin/seeded", f"#!/usr/bin/env python3\n{text}")

        run = self.repo.launch("python")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'; output:\n{run.output}"
        sections = self.sections(run)
        assert MARKERS["pydoclint"] in sections["pydoclint"], f"pydoclint's section was {sections['pydoclint']!r}"
        assert "bin/seeded" in sections["pydoclint"], f"pydoclint's section does not name the script: {sections}"

    def test_a_python_script_alone_is_judged_and_passes_with_interrogate_reading_nothing(self) -> None:
        """A repository whose only Python is a documented script passes; interrogate has no file to read."""
        self.repo.remove(python_project.MODULE)
        self.repo.write("bin/only", '#!/usr/bin/env python3\n"""A script."""\n')

        run = self.repo.launch("python")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed'; output:\n{run.output}"
        assert self.sections(run)["interrogate"].strip() == "no .py or .pyi file to read", (
            f"interrogate's section was {self.sections(run)['interrogate']!r}"
        )

    def test_a_documented_script_beside_the_valid_project_passes(self) -> None:
        """An extensionless script with a docstring beside the valid project passes every tool."""
        self.repo.write("bin/documented", '#!/usr/bin/env python3\n"""A script."""\n')

        run = self.repo.launch("python")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed'; output:\n{run.output}"

    @pytest.mark.parametrize("seeded", TOOLS[1:])
    def test_a_tracked_file_under_a_gitignored_path_is_still_reported(self, seeded: str) -> None:
        """A tracked `.py` file under a gitignored path, holding a seed, is reported in its own tool's section.

        Args:
            seeded: The tool whose seed the file carries.
        """
        name, text = SEEDS[seeded]
        self.repo.write(python_project.GITIGNORE, IGNORED_GITIGNORE)
        self.repo.write(f"ignored/{name}", text, tracked=False)
        self.repo.run("git", "add", "--force", f"ignored/{name}")
        self.repo.run("git", "check-ignore", "--no-index", "-q", f"ignored/{name}")

        run = self.repo.launch("python")

        sections = self.sections(run)
        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'; output:\n{run.output}"
        assert MARKERS[seeded] in sections[seeded], f"{seeded}'s section was {sections[seeded]!r}"
        assert f"ignored/{name}" in sections[seeded], f"{seeded}'s section does not name the file: {sections[seeded]!r}"

    @pytest.mark.parametrize("venv", [True, False], ids=["with a venv", "without a venv"])
    def test_no_tracked_python_has_nothing_to_judge_and_runs_no_tool(self, venv: bool) -> None:
        """A repository tracking no `.py` has only the no-Python line: no tool section, no not-judged line.

        Args:
            venv: Whether the repository has a `.venv`.
        """
        self.repo.remove(python_project.MODULE)
        self.repo.write(python_project.GITIGNORE, IGNORED_GITIGNORE)
        self.repo.write("ignored/x.py", "x =", tracked=False)
        self.repo.run("git", "check-ignore", "-q", "ignored/x.py")
        if not venv:
            shutil.rmtree(self.repo.root / VENV)

        run = self.repo.launch("python")

        assert run.verdict == "nothing to judge", f"verdict was {run.verdict!r}, expected 'nothing to judge'"
        assert run.output.splitlines() == [NO_PYTHON_LINE], f"standard output was {run.output!r}"


class TestStatusTable:
    """A tool's error status is not judged, with no repository: the tools are mocked and answer one status."""

    @pytest.mark.parametrize("tool", ["ty", "interrogate", "pydoclint"])
    def test_a_tool_that_exits_2_is_not_judged_naming_it(
        self, tool: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """A status 2 from ty, interrogate or pydoclint makes the check not judged, with the tool and status printed.

        Args:
            tool: The tool that exits 2.
            tmp_path: The case's temporary directory, holding a `.venv`.
            monkeypatch: The case's patcher.
            capsys: Captures what the check prints.
        """
        (tmp_path / VENV).mkdir()
        monkeypatch.chdir(tmp_path)
        monkeypatch.setattr(check, "file_set", lambda _root: ("module.py",))

        def answer(command: list[str], **_kwargs: object) -> subprocess.CompletedProcess[str]:
            """Exit 2 for the tool under test and 0 for every other.

            Args:
                command: The tool's command.
                **_kwargs: The call's keyword arguments.

            Returns:
                The completed process.
            """
            return subprocess.CompletedProcess(command, 2 if Path(command[0]).name == tool else 0)

        monkeypatch.setattr(subprocess, "run", answer)

        verdict = check.main()

        printed = capsys.readouterr().out.splitlines()
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}, expected NOT_JUDGED"
        assert f"not judged: {tool} exited 2" in printed, f"standard output was {printed}"
