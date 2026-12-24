"""Specifies `python`: the floor, the toolchain rule, five tools and the records rule, each under its own header.

The parts run in order every run, against the tracked files (ty against the repository's `.venv`); a `python: <name>`
header precedes each part's own output. A part's findings make the verdict "failed"; a part that could not judge, ty
with no `.venv` to check against among them, is "not judged". A repository tracking no `.py` file has nothing to judge
and runs no part.

Every seed is one file in the seed tree of `TestSeedTree`, built once beside the valid repository of
`fixtures.build_valid` and launched once; each row asserts its own marker, in its own part's section and in no other,
beside the seed's file name. A row that edits a root or shared file, the tracked set or the environment keeps its own
launch. Nothing defective is committed to this repository.
"""

import re
import shutil
import subprocess
import tomllib
from pathlib import Path
from typing import NamedTuple

import pytest

from wise_ci import _testing
from wise_ci._runner import Verdict
from wise_ci._testing import python_project
from wise_ci._testing.gitleaks import MARKER
from wise_ci._testing.repo import FixtureRepo, Run
from wise_ci.python import check, fixtures

PARTS = (
    "utf-8",
    "floor",
    "toolchain",
    "ruff check",
    "ruff format",
    "interrogate",
    "pydoclint",
    "ty",
    "records",
    "line length",
)
HEADER = re.compile(r"^python: (.+)$", re.MULTILINE)
NO_PYTHON_LINE = "python: no Python — no tracked .py files."
NOT_JUDGED_LINE = "not judged — no .venv at ./.venv; run uv sync first"
VENV = ".venv"
IGNORED_GITIGNORE = f"{python_project.GITIGNORE_TEXT}ignored/\n"
LINE_LENGTH_DIFFERS = "pyproject.toml: [tool.ruff] line-length: differs from the floor"
SCRIPT = '#!/usr/bin/env python3\n"""A script."""\n'
# ruff prints a finding's code and its file on adjacent lines; the interrogate seed trips D103 too, so the code alone
# would not tell which file was reported.
UNDOCUMENTED_SCRIPT = "D103 Missing docstring in public function\n --> bin/undocumented:"


class Seed(NamedTuple):
    """One seeded defect: the requirement it holds, its file and text, and where its marker appears.

    Attributes:
        rule: The requirement the seed holds.
        path: The seed's file.
        text: The seed's text.
        part: The part whose section holds the marker.
        marker: A text only that part's section holds for this seed.
    """

    rule: str
    path: str
    text: str | bytes
    part: str
    marker: str


def module(*lines: str) -> str:
    """Join a module's lines, ending with a newline.

    Args:
        *lines: The module's lines.

    Returns:
        The module text.
    """
    return "\n".join(lines) + "\n"


def documented(signature: str, *body: str, args: tuple[str, ...] = ()) -> str:
    """Write a module whose one function documents its arguments and its return, so only its body can trip a rule.

    Args:
        signature: The function's `def` line.
        *body: The function's body lines, indented.
        args: The `Args` entries, written as `name: text`.

    Returns:
        The module text.
    """
    section = ("", "    Args:", *(f"        {entry}" for entry in args)) if args else ()
    return module(
        '"""Seed."""',
        "",
        "",
        signature,
        '    """Return a value.',
        *section,
        "",
        "    Returns:",
        "        A value.",
        '    """',
        *body,
    )


# part -> a seed of its own tool, written to a file of its own; each trips that tool and no other tool's marker.
SEEDS = {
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
        """\"\"\"A docstring whose Args section names an argument the function lacks.\"\"\"


def mismatched(x: int) -> int:
    \"\"\"Return x.

    Args:
        y: Not an argument.

    Returns:
        x.
    \"\"\"
    return x
""",
    ),
    "ty": (
        "seed_ty.py",
        """\"\"\"A return value of the wrong type.\"\"\"


def wrong() -> int:
    \"\"\"Return an int.

    Returns:
        Not an int.
    \"\"\"
    return "text"
""",
    ),
}

BRANCHES = module(
    '"""Seed."""',
    "",
    "",
    "def branchy(x: int) -> int:",
    '    """Return a number by x.',
    "",
    "    Args:",
    "        x: The value.",
    "",
    "    Returns:",
    "        A number.",
    '    """',
    *(line for number in range(15) for line in (f"    if x == {number}:", f"        return {number + 1}")),
    "    return 0",
)

# Every seed of the tree, one file each. A row's marker is in its own part's section and in no other part's.
TREE = (
    Seed("PY-1", *SEEDS["ruff check"], "ruff check", "F401"),
    Seed(
        "PY-1",
        "seed_e.py",
        documented("def same(x: int | None) -> bool:", "    return x == None", args=("x: The value.",)),
        "ruff check",
        "E711",
    ),
    Seed("PY-1", "seed_w.py", module('"""Seed."""', "", 'PATTERN = "\\d"'), "ruff check", "W605"),
    Seed(
        "PY-1",
        "seed_i.py",
        module('"""Seed."""', "", "import sys", "import os", "", "PATH = (sys.path, os.sep)"),
        "ruff check",
        "I001",
    ),
    Seed("PY-1", "seed_n.py", documented("def Bad() -> int:", "    return 1"), "ruff check", "N802"),
    Seed(
        "PY-1",
        "seed_up.py",
        module('"""Seed."""', "", "", "class Seed(object):", '    """A class."""'),
        "ruff check",
        "UP004",
    ),
    Seed(
        "PY-1",
        "seed_b.py",
        documented("def collect(items: list[int] = []) -> list[int]:", "    return items", args=("items: The items.",)),
        "ruff check",
        "B006",
    ),
    Seed(
        "PY-1",
        "seed_sim.py",
        documented(
            "def has(key: str, table: dict[str, int]) -> bool:",
            "    return key in table.keys()",
            args=("key: The key.", "table: The table."),
        ),
        "ruff check",
        "SIM118",
    ),
    Seed(
        "PY-3",
        "seed_d.py",
        module('"""Seed."""', "", "", "def _one() -> int:", '    """Return one"""', "    return 1"),
        "ruff check",
        "D415",
    ),
    Seed(
        "PY-3",
        "seed_d417.py",
        documented("def add(a: int, b: int) -> int:", "    return a + b", args=("a: The first number.",)),
        "ruff check",
        "D417",
    ),
    Seed("PY-4", "seed_ann.py", documented("def one():", "    return 1"), "ruff check", "ANN201"),
    Seed(
        "PY-5",
        "seed_s602.py",
        module(
            '"""Seed."""',
            "",
            "import subprocess",
            "",
            "",
            "def run() -> None:",
            '    """Run a command in a shell."""',
            '    subprocess.run("ls", shell=True, check=True)',
        ),
        "ruff check",
        "S602",
    ),
    Seed("LANG-6", "seed_c901.py", BRANCHES, "ruff check", "C901"),
    Seed("COD-3", "seed_pgh004.py", module('"""Seed."""', "", "import os  # noqa"), "ruff check", "PGH004"),
    Seed(
        "COD-3",
        "seed_ruf100.py",
        module('"""Seed."""', "", "VALUE = 1  # noqa: E402 -- hides nothing"),
        "ruff check",
        "RUF100",
    ),
    Seed(
        "PY-3",
        "bin/undocumented",
        f"#!/usr/bin/env python3\n{SEEDS['interrogate'][1]}",
        "ruff check",
        UNDOCUMENTED_SCRIPT,
    ),
    Seed("PY-2", *SEEDS["ruff format"], "ruff format", "would be reformatted"),
    Seed("PY-3", *SEEDS["interrogate"], "interrogate", "FAILED"),
    Seed("PY-3", "pkg/sub/test_undocumented.py", SEEDS["interrogate"][1], "interrogate", "FAILED"),
    Seed("PY-3", *SEEDS["pydoclint"], "pydoclint", "DOC103"),
    Seed("PY-3", "pkg/sub/test_mismatched.py", SEEDS["pydoclint"][1], "pydoclint", "DOC103"),
    Seed("PY-3", "bin/seeded", f"#!/usr/bin/env python3\n{SEEDS['pydoclint'][1]}", "pydoclint", "DOC103"),
    Seed("PY-4", *SEEDS["ty"], "ty", "invalid-explicit-return"),
    Seed(
        "PY-4",
        "seed_ty_warning.py",
        module(
            '"""A cast to the type the value already has."""',
            "",
            "from typing import cast",
            "",
            "",
            "def same(x: int) -> int:",
            '    """Cast an int to int.',
            "",
            "    Args:",
            "        x: The number.",
            "",
            "    Returns:",
            "        The number.",
            '    """',
            "    return cast(int, x)",
        ),
        "ty",
        "redundant-cast",
    ),
    Seed(
        "COD-3",
        "seed_ty_unused_ignore.py",
        module(
            '"""An ignore that hides nothing."""',
            "",
            "VALUE: int = 1  # ty: ignore[invalid-assignment] -- hides nothing",
        ),
        "ty",
        "error[unused-ignore-comment]",
    ),
    Seed(
        "COD-3",
        "seed_ty_type_ignore.py",
        module('"""A `type: ignore` ty does not honour."""', "", 'VALUE: int = "a"  # type: ignore'),
        "ty",
        "invalid-assignment",
    ),
    Seed(
        "COD-3",
        "seed_ty_blanket_ignore.py",
        module('"""An ignore naming no rule."""', "", 'VALUE: int = "a"  # ty: ignore'),
        "ty",
        "blanket-ignore-comment",
    ),
    Seed(
        "LANG-7",
        "seed_long_line.py",
        module('"""Seed."""', "", "# " + " ".join(["word"] * 30)),
        "line length",
        "seed_long_line.py:3: longer than 120 characters (LANG-7)",
    ),
    Seed(
        "LANG-10",
        "seed_not_utf8.py",
        b'"""Seed."""\n\nVALUE = "\xff\xfe"\n',
        "utf-8",
        "seed_not_utf8.py: not UTF-8 (LANG-10)",
    ),
    Seed(
        "LANG-11",
        "seed_noqa_record.py",
        module('"""A noqa record with no reason."""', "", "import os  # noqa: F401"),
        "records",
        "seed_noqa_record.py:3: # noqa has no reason",
    ),
    Seed(
        "LANG-11",
        "seed_ty_record.py",
        module('"""A ty ignore record with no reason."""', "", 'VALUE: int = "a"  # ty: ignore[invalid-assignment]'),
        "records",
        "seed_ty_record.py:3: # ty: ignore has no reason",
    ),
)

# case id -> (file, text). Each is a shape the floor allows, so the seed tree holds no finding in its file.
VALID_VARIANTS = {
    "an own error and a propagated one": (
        "valid_own_and_propagated.py",
        module(
            '"""A function that raises one documented error and propagates another."""',
            "",
            "import subprocess",
            "",
            "",
            "def run(command: list[str]) -> None:",
            '    """Run a command.',
            "",
            "    Args:",
            "        command: The command and its arguments.",
            "",
            "    Raises:",
            "        ValueError: The command is empty.",
            "        subprocess.CalledProcessError: The command exited non-zero.",
            '    """',
            "    if not command:",
            "        raise ValueError(command)",
            "    subprocess.run(command, check=True)",
        ),
    ),
    "an own documented error": (
        "valid_own.py",
        module(
            '"""A function that raises and documents one error."""',
            "",
            "",
            "def positive(n: int) -> int:",
            '    """Return n if it is positive.',
            "",
            "    Args:",
            "        n: The number.",
            "",
            "    Returns:",
            "        The number.",
            "",
            "    Raises:",
            "        ValueError: The number is not positive.",
            '    """',
            "    if n <= 0:",
            "        raise ValueError(n)",
            "    return n",
        ),
    ),
    "a zizmor ignore and an allow comment with no reason": (
        "valid_other_records.py",
        module(
            '"""A module whose comments record other tools\' suppressions, each with no reason."""',
            "",
            "# zizmor: ignore[unpinned-uses]",
            f"# {MARKER}",
        ),
    ),
    "a documented script": ("bin/documented", SCRIPT),
}

# What a repository's own configuration would do to its seed, were the repository's file read.
# case id -> (file name, text, seed part).
COPIES = {
    "interrogate in pyproject.toml": ("pyproject.toml", "[tool.interrogate]\nfail-under = 0\n", "interrogate"),
    "pydoclint in pyproject.toml": ("pyproject.toml", '[tool.pydoclint]\nexclude = "seed_pydoclint"\n', "pydoclint"),
    "ty rules in pyproject.toml": ("pyproject.toml", '[tool.ty.rules]\ninvalid-explicit-return = "ignore"\n', "ty"),
    "ty.toml": ("ty.toml", '[rules]\ninvalid-explicit-return = "ignore"\n', "ty"),
}


@pytest.fixture(scope="class")
def tree(tmp_path_factory: pytest.TempPathFactory) -> Run:
    """Build and commit the valid repository with every seed, and launch the check once.

    Args:
        tmp_path_factory: The session's temporary directory factory.

    Returns:
        The one launch.
    """
    repo = FixtureRepo(tmp_path_factory.mktemp("seed-tree") / "repo")
    fixtures.build_valid(repo)
    repo.seed({seed.path: seed.text for seed in TREE})
    for path, text in VALID_VARIANTS.values():
        repo.write(path, text)
    repo.commit()
    return repo.launch("python")


def reported_in(part: str, section: str, path: str) -> bool:
    """Say whether a part's section holds a finding of a file.

    Args:
        part: The part.
        section: The part's section.
        path: The file.

    Returns:
        True when the file is named by a finding. pydoclint first lists every file it reads, each finding is then
        indented under its file, so for it the file counts only with an indented line after it.
    """
    return f"{path}\n    " in section if part == "pydoclint" else path in section


class TestSeedTree:
    """`python` launched once over the valid repository and every seed of `TREE` and `VALID_VARIANTS`."""

    def test_the_tree_fails_with_every_part_printed_in_order(self, tree: Run) -> None:
        """Every part reports under its own header, in order, though earlier parts failed.

        Args:
            tree: The one launch.
        """
        assert tree.verdict == "failed", f"verdict was {tree.verdict!r}, expected 'failed'; output:\n{tree.output}"
        assert list(_testing.sections(tree.output, "python")) == list(PARTS), (
            f"sections were {list(_testing.sections(tree.output, 'python'))!r}, expected {list(PARTS)!r}"
        )

    @pytest.mark.parametrize("seed", TREE, ids=lambda seed: f"{seed.rule}-{seed.part}-{seed.path}")
    def test_a_seed_is_reported_in_its_own_section_alone(self, tree: Run, seed: Seed) -> None:
        """A seed's marker is in its part's section, beside the seed's file, and in no other part's section.

        Args:
            tree: The one launch.
            seed: The row.
        """
        found = _testing.sections(tree.output, "python")

        assert seed.marker in found[seed.part], f"{seed.part}'s section lacks {seed.marker!r}: {found[seed.part]!r}"
        assert reported_in(seed.part, found[seed.part], seed.path), (
            f"{seed.part}'s section has no finding of {seed.path}: {found[seed.part]!r}"
        )
        for part in PARTS:
            assert part == seed.part or seed.marker not in found[part], f"{part}'s section holds {seed.marker!r}"

    def test_a_file_that_is_not_utf_8_is_in_no_tool_section(self, tree: Run) -> None:
        """The undecodable file is reported once, by the utf-8 part, and handed to no other part.

        Args:
            tree: The one launch.
        """
        path = "seed_not_utf8.py"

        named = [
            part
            for part, section in _testing.sections(tree.output, "python").items()
            if part != "utf-8" and path in section
        ]

        assert not named, f"{path} was named by {named}; output:\n{tree.output}"

    @pytest.mark.parametrize("variant", VALID_VARIANTS)
    def test_a_shape_the_floor_allows_has_no_finding_in_its_own_file(self, tree: Run, variant: str) -> None:
        """A valid variant's file has a finding in no part's section.

        Args:
            tree: The one launch.
            variant: The shape.
        """
        path = VALID_VARIANTS[variant][0]

        reported = [
            part
            for part, section in _testing.sections(tree.output, "python").items()
            if reported_in(part, section, path)
        ]

        assert not reported, f"{path} was reported by {reported}; output:\n{tree.output}"


class TestPython:
    """`python` launched over the valid repository, plus the files a case writes."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        self.repo.commit()

    def remove_project_python(self) -> None:
        """Remove every Python file of the shared project, leaving the repository with no Python of its own."""
        for path in python_project.PYTHON_FILES:
            self.repo.remove(path)

    def test_valid_repository_passes_with_every_section_in_order(self) -> None:
        """The valid repository passes with exactly the parts' sections, in order, and no marker in any."""
        run = self.repo.launch("python")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed'; output:\n{run.output}"
        assert HEADER.findall(run.output) == list(PARTS), f"headers were {HEADER.findall(run.output)!r}"
        assert "not judged" not in run.output, f"standard output {run.output!r} holds a not-judged line"

    def test_a_pin_that_is_not_exact_fails_only_the_toolchain_part(self) -> None:
        """A `.python-version` of two components fails the toolchain section, with every part still printed."""
        self.repo.write(".python-version", "3.12\n")

        run = self.repo.launch("python")

        found = _testing.sections(run.output, "python")
        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'; output:\n{run.output}"
        assert list(found) == list(PARTS), f"sections were {list(found)!r}, expected every part in order"
        assert found["toolchain"].strip().splitlines() == [".python-version: not one X.Y.Z line"], f"toolchain: {found}"

    @pytest.mark.parametrize("copy", COPIES)
    def test_a_repositorys_copy_of_a_tools_settings_governs_nothing(self, copy: str) -> None:
        """A repository's own configuration, written to hide a seed, leaves the seed reported in its tool's section.

        Args:
            copy: The configuration the repository carries.
        """
        configuration, text, part = COPIES[copy]
        name, seed_text = SEEDS[part]
        base = python_project.pyproject() if configuration == "pyproject.toml" else ""
        self.repo.write(configuration, base + text)
        self.repo.write(name, seed_text)
        marker = next(seed.marker for seed in TREE if seed.path == name)

        run = self.repo.launch("python")

        found = _testing.sections(run.output, "python")
        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'; output:\n{run.output}"
        assert marker in found[part], f"{part}'s section lacks its marker: {found[part]!r}"
        assert reported_in(part, found[part], name), f"{part}'s section has no finding of {name}: {found[part]!r}"

    def test_an_untracked_nested_ruff_toml_governs_nothing(self) -> None:
        """A nested `ruff.toml` ignoring `F401` leaves the seed beside it reported by ruff check."""
        self.repo.write("nested/ruff.toml", '[lint]\nignore = ["F401"]\n', tracked=False)
        self.repo.write("nested/seed.py", SEEDS["ruff check"][1])

        run = self.repo.launch("python")

        found = _testing.sections(run.output, "python")
        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'; output:\n{run.output}"
        assert "F401" in found["ruff check"], f"ruff check's section was {found['ruff check']!r}"
        assert reported_in("ruff check", found["ruff check"], "nested/seed.py"), f"ruff check: {found['ruff check']!r}"

    def test_a_line_length_differing_from_the_floor_fails_the_floor_part_and_every_part_still_runs(self) -> None:
        """A `line-length = 100` fails the floor section naming the key, with every part's section printed."""
        shipped = tomllib.loads(python_project.floor_text())["tool"]["ruff"]["line-length"]
        text = python_project.pyproject()
        edited = text.replace(f"line-length = {shipped}", "line-length = 100")
        assert edited != text, f"the shipped text holds no 'line-length = {shipped}'"
        self.repo.write(python_project.PYPROJECT, edited)

        run = self.repo.launch("python")

        found = _testing.sections(run.output, "python")
        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'; output:\n{run.output}"
        assert list(found) == list(PARTS), f"sections were {list(found)!r}, expected every part in order"
        assert LINE_LENGTH_DIFFERS in found["floor"].splitlines(), f"floor's section was {found['floor']!r}"

    def test_a_line_length_ruff_cannot_read_is_not_judged_by_ruff_and_failed_by_the_floor(self) -> None:
        """A `line-length = "x"` is not judged by either ruff part and fails the floor on the key."""
        shipped = tomllib.loads(python_project.floor_text())["tool"]["ruff"]["line-length"]
        text = python_project.pyproject()
        edited = text.replace(f"line-length = {shipped}", 'line-length = "x"')
        assert edited != text, f"the shipped text holds no 'line-length = {shipped}'"
        self.repo.write(python_project.PYPROJECT, edited)

        run = self.repo.launch("python")

        found = _testing.sections(run.output, "python")
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}, expected 'not judged'; output:\n{run.output}"
        assert "not judged: ruff exited 2" in found["ruff check"].splitlines(), f"ruff check: {found['ruff check']!r}"
        assert "not judged: ruff exited 2" in found["ruff format"].splitlines(), (
            f"ruff format: {found['ruff format']!r}"
        )
        assert LINE_LENGTH_DIFFERS in found["floor"].splitlines(), f"floor's section was {found['floor']!r}"

    def test_a_mise_file_that_cannot_be_read_makes_the_toolchain_part_not_judged_and_the_others_still_run(self) -> None:
        """A tracked mise file that is not TOML leaves the toolchain section one not-judged line, every part printed."""
        self.repo.write("mise.toml", "[tools\n")

        run = self.repo.launch("python")

        found = _testing.sections(run.output, "python")
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}, expected 'not judged'; output:\n{run.output}"
        assert found["toolchain"].strip() == "not judged: mise.toml: does not parse", (
            f"toolchain: {found['toolchain']!r}"
        )
        assert list(found) == list(PARTS), f"sections were {list(found)!r}, expected every part in order"

    def test_without_a_venv_ty_is_not_judged_and_the_other_parts_still_run(self) -> None:
        """Without a `.venv`, ty is not judged, the verdict is not judged, and the other parts still run."""
        shutil.rmtree(self.repo.root / VENV)

        run = self.repo.launch("python")

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}, expected 'not judged'"
        found = _testing.sections(run.output, "python")
        assert list(found) == list(PARTS), f"sections were {list(found)!r}, expected every part in order"
        assert NOT_JUDGED_LINE in found["ty"].splitlines(), f"ty's section was {found['ty']!r}"
        for part in PARTS:
            assert part == "ty" or "not judged" not in found[part], f"{part}'s section holds a not-judged line"

    def test_an_ignored_python_file_is_in_no_section(self) -> None:
        """A gitignored `.py` file with a defect for every tool is not checked by any of them."""
        self.repo.write(python_project.GITIGNORE, IGNORED_GITIGNORE)
        for name, text in SEEDS.values():
            self.repo.write(f"ignored/{name}", text, tracked=False)
            self.repo.run("git", "check-ignore", "-q", f"ignored/{name}")

        run = self.repo.launch("python")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed'; output:\n{run.output}"
        assert "ignored/" not in run.output, f"standard output {run.output!r} names an ignored file"

    def test_a_python_script_alone_is_judged_and_passes_with_interrogate_reading_nothing(self) -> None:
        """A repository whose only Python is a documented script passes; interrogate has no file to read."""
        self.remove_project_python()
        self.repo.write("bin/only", SCRIPT)

        run = self.repo.launch("python")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed'; output:\n{run.output}"
        assert _testing.sections(run.output, "python")["interrogate"].strip() == "no .py or .pyi file to read", (
            f"interrogate's section was {_testing.sections(run.output, 'python')['interrogate']!r}"
        )

    def test_the_floor_runs_for_a_repository_whose_only_python_is_a_script(self) -> None:
        """A script-only repository whose `[tool.ruff]` differs from the floor fails the floor naming the key."""
        shipped = tomllib.loads(python_project.floor_text())["tool"]["ruff"]["line-length"]
        text = python_project.pyproject()
        edited = text.replace(f"line-length = {shipped}", "line-length = 100")
        assert edited != text, f"the shipped text holds no 'line-length = {shipped}'"
        self.remove_project_python()
        self.repo.write("bin/only", SCRIPT)
        self.repo.write(python_project.PYPROJECT, edited)

        run = self.repo.launch("python")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'; output:\n{run.output}"
        assert LINE_LENGTH_DIFFERS in _testing.sections(run.output, "python")["floor"].splitlines(), (
            f"floor's section was {_testing.sections(run.output, 'python')!r}"
        )

    @pytest.mark.parametrize("part", list(SEEDS))
    def test_a_tracked_file_under_a_gitignored_path_is_still_reported(self, part: str) -> None:
        """A tracked `.py` file under a gitignored path, holding a seed, is reported in its own part's section.

        Args:
            part: The part whose seed the file carries.
        """
        name, text = SEEDS[part]
        marker = next(seed.marker for seed in TREE if seed.path == name)
        self.repo.write(python_project.GITIGNORE, IGNORED_GITIGNORE)
        self.repo.write(f"ignored/{name}", text, tracked=False)
        self.repo.run("git", "add", "--force", f"ignored/{name}")
        self.repo.run("git", "check-ignore", "--no-index", "-q", f"ignored/{name}")

        run = self.repo.launch("python")

        found = _testing.sections(run.output, "python")
        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'; output:\n{run.output}"
        assert marker in found[part], f"{part}'s section was {found[part]!r}"
        assert reported_in(part, found[part], f"ignored/{name}"), f"{part}'s section has no finding: {found[part]!r}"

    @pytest.mark.parametrize("venv", [True, False], ids=["with a venv", "without a venv"])
    def test_no_tracked_python_has_nothing_to_judge_and_runs_no_part(self, venv: bool) -> None:
        """A repository tracking no `.py` has only the no-Python line: no section, no not-judged line.

        Args:
            venv: Whether the repository has a `.venv`.
        """
        self.remove_project_python()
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
        monkeypatch.setattr(check.floor, "problems", lambda _root: ())
        monkeypatch.setattr(check.toolchain, "problems", lambda _root: ())
        (tmp_path / "module.py").write_text('"""A module."""\n')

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
