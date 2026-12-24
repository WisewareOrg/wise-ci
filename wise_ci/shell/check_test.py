"""Specifies `shell`: twelve parts read the repository's shell files and the shell in its recipes and steps.

The parts run in the order `toolchain`, `floor`, `format`, `lint`, `length`, `set line`, `line length`, `utf-8`,
`interpreter`, `guide`, `complexity`, `inline`, each under a `shell: <part>` header; every part runs though an
earlier one failed. A tool's own text is printed under its part, so a row asserts the code or diff header of its seed
there; every line the check words itself is asserted whole.

Every seed is one file of the seed tree of `TestSeedTree`, built once beside the valid repository of
`fixtures.build_valid` and launched once; a row asserts its own marker in its own part's section and in no other. Every
seed meets every rule but its own: it has a header comment, lower-case function names, `main` last and called as
`main "$@"`, and two-space indent, and a seed that is no library is an executable extensionless file starting
`#!/usr/bin/env bash` with the `set` line. A row that edits a root or shared file, the tracked set or the environment
keeps its own launch. Nothing defective is committed to this repository.
"""

import re
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple, cast

import pytest

from wise_ci import _testing
from wise_ci._runner import Verdict
from wise_ci._testing import shell_project, wiring
from wise_ci._testing.repo import Executable, FixtureRepo, Run
from wise_ci.shell import check, fixtures

CHECK = "shell"
PARTS = (
    "toolchain",
    "floor",
    "format",
    "lint",
    "length",
    "set line",
    "line length",
    "utf-8",
    "interpreter",
    "guide",
    "complexity",
    "inline",
)
NOTHING_LINE = "shell: no shell — no tracked shell file and no recipe or step body."
NOT_RUN_LINE = "not run: no shell file"
NO_PIN_LINE = "no pin of bash, conda:bash in a root mise file"
SEEDS = "shsrc/seeds"
UNIT = "# shellcheck shell=bash\n# A seed.\n"
MAIN = 'main() {\n  :\n}\n\nmain "$@"\n'
SET_LINE = "set -euo pipefail\n"
EXECUTABLE_HEAD = "#!/usr/bin/env bash\n# A seed.\n"
SH1 = "(SH-1)"
COD3 = "# shellcheck disable names no code or carries no reason (COD-3)"
JUSTFILE = "justfile"
JUSTFILE_TEXT = f"inline:\n    echo $x\n\nlibrary:\n    bash {SEEDS}/run_library.sh\n"
BASH_ONLY_MARKER = "tried parsing as posix"
SHELLCHECK_OPTS = "-e SC2086"
NOT_JUDGED_STATUSES = (2, 3, 4)


class Seed(NamedTuple):
    """One seeded defect: the requirement it holds, its file and text, and where its marker appears.

    Attributes:
        rule: The requirement the seed holds.
        path: The seed's file.
        text: The seed's text.
        part: The part whose section holds the marker.
        marker: A text only that part's section holds for this seed; a whole line when `whole`.
        whole: Whether the marker is a line the check words itself.
        executable: Whether the file is tracked executable.
    """

    rule: str
    path: str
    text: str | bytes
    part: str
    marker: str
    whole: bool = False
    executable: bool = False


def unit(*body: str, head: str = UNIT) -> str:
    """Write a seed: a head, `main` holding the body and the call.

    Args:
        *body: The lines inside `main`, each indented two spaces; `:` when none.
        head: The head, its directive and header comment.

    Returns:
        The seed's text.
    """
    inside = "".join(f"  {line}\n" for line in body) or "  :\n"
    return f'{head}\nmain() {{\n{inside}}}\n\nmain "$@"\n'


def padded(count: int, head: str, tail: str) -> str:
    """Write a text of exactly some number of lines: a head, comment padding and a tail.

    Args:
        count: The number of lines.
        head: The head.
        tail: The tail.

    Returns:
        The text.
    """
    padding = count - head.count("\n") - tail.count("\n")
    return f"{head}{''.join(f'# padding line {number}\n' for number in range(padding))}{tail}"


def line_of(text: str | bytes, needle: str) -> int:
    """Find the 1-based line of the first line holding some text.

    Args:
        text: The file's text.
        needle: What the line holds.

    Returns:
        The line's number.
    """
    decoded = text.decode("latin-1") if isinstance(text, bytes) else text
    return next(number for number, line in enumerate(decoded.split("\n"), start=1) if needle in line)


def diff_marker(path: str) -> str:
    """Name the marker of a misformatted file: the header of shfmt's diff for it.

    Args:
        path: The file.

    Returns:
        The diff's `+++` line.
    """
    return f"+++ {path}"


def seed_path(name: str) -> str:
    """Place a seed's file under the seed directory.

    Args:
        name: The file's name.

    Returns:
        Its repository path.
    """
    return f"{SEEDS}/{name}"


DIRECTIVES = {
    "directive_no_reason.sh": unit("# shellcheck disable=SC2034", ":"),
    "directive_all.sh": unit("# shellcheck disable=all # because", ":"),
    "directive_no_code.sh": unit("# shellcheck disable= # because", ":"),
}
LONG_LINE = "# " + " ".join(["word"] * 30)
BRANCHES = "".join(f'  if [[ "$1" == {number} ]]; then\n    echo {number}\n  fi\n' for number in range(15))
STALE_DISABLE = unit("# shellcheck disable=SC2086 # no finding follows", ":")
UNQUOTED = Seed("SH-1", seed_path("sc2086.sh"), unit('local x="a b"', "echo $x"), "lint", "SC2086")
TREE = (
    UNQUOTED,
    Seed("SH-1", seed_path("sc2006.sh"), unit("local d", "d=`date`", 'echo "${d}"'), "lint", "SC2006"),
    Seed("SH-1", seed_path("sc1091.sh"), unit("source ./missing.sh"), "lint", "SC1091"),
    Seed("SH-1", seed_path("double_brackets.sh"), unit('if [ -n "$1" ]; then', "  :", "fi"), "lint", "SC2292"),
    Seed("SH-1", seed_path("masked_return.sh"), unit('echo "$(date)"'), "lint", "SC2312"),
    Seed(
        "SH-1",
        seed_path("set_e_suppressed.sh"),
        unit("if helper; then", "  :", "fi", head=f"{UNIT}{SET_LINE}\nhelper() {{\n  return 0\n}}\n"),
        "lint",
        "SC2310",
    ),
    Seed(
        "SH-1",
        seed_path("no_shebang_or_directive.sh"),
        f"# A seed with neither a shebang nor a directive.\n\n{MAIN}",
        "lint",
        "SC2148",
    ),
    *(
        Seed(
            "COD-3",
            seed_path(name),
            text,
            "lint",
            f"{seed_path(name)}:{line_of(text, 'shellcheck disable')}: {COD3}",
            True,
        )
        for name, text in DIRECTIVES.items()
    ),
    Seed(
        "COD-3",
        seed_path("stale_disable.sh"),
        STALE_DISABLE,
        "lint",
        f"{seed_path('stale_disable.sh')}:{line_of(STALE_DISABLE, 'shellcheck disable')}: SC2086 suppresses no finding",
        True,
    ),
    Seed(
        "SH-4",
        seed_path("indent4.sh"),
        f'{UNIT}\nmain() {{\n    :\n}}\n\nmain "$@"\n',
        "format",
        diff_marker(seed_path("indent4.sh")),
    ),
    Seed(
        "SH-4",
        seed_path("case_body.sh"),
        unit('case "$1" in', "a) : ;;", "*) : ;;", "esac"),
        "format",
        diff_marker(seed_path("case_body.sh")),
    ),
    Seed(
        "SH-4",
        seed_path("binary_end.sh"),
        f'{UNIT}\nmain() {{\n  true &&\n    true\n}}\n\nmain "$@"\n',
        "format",
        diff_marker(seed_path("binary_end.sh")),
    ),
    Seed(
        "SH-4",
        seed_path("bash_in_sh.sh"),
        '#!/bin/sh\n# A seed.\n\nmain() {\n  [[ -n "$1" ]]\n}\n\nmain "$@"\n',
        "format",
        BASH_ONLY_MARKER,
    ),
    Seed(
        "SH-3",
        seed_path("hundred_one_lines.sh"),
        padded(101, UNIT, f"\n{MAIN}"),
        "length",
        f"{seed_path('hundred_one_lines.sh')}: 101 lines, over 100 (SH-3)",
        True,
    ),
    Seed(
        "SH-5",
        seed_path("no_set_line"),
        unit(head=EXECUTABLE_HEAD),
        "set line",
        f"{seed_path('no_set_line')}: first command is not set -euo pipefail (SH-5)",
        True,
        True,
    ),
    Seed(
        "SH-5",
        seed_path("run_library.sh"),
        unit(),
        "set line",
        f"{seed_path('run_library.sh')}: first command is not set -euo pipefail (SH-5)",
        True,
    ),
    Seed(
        "LANG-7",
        seed_path("long_line.sh"),
        unit(head=f"{UNIT}{LONG_LINE}\n"),
        "line length",
        f"{seed_path('long_line.sh')}:3: longer than 120 characters (LANG-7)",
        True,
    ),
    Seed(
        "LANG-10",
        seed_path("not_utf8.sh"),
        b"# shellcheck shell=bash\n# A seed.\n# \xff\xfe\n",
        "utf-8",
        f"{seed_path('not_utf8.sh')}: not UTF-8 (LANG-10)",
        True,
    ),
    Seed(
        "SH-2",
        seed_path("zsh_with_directive.sh"),
        unit(head=f"#!/usr/bin/env zsh\n{UNIT}"),
        "interpreter",
        f"{seed_path('zsh_with_directive.sh')}: interpreter zsh is not bash or sh (SH-2)",
        True,
    ),
    Seed(
        "SH-2",
        seed_path("zsh_script"),
        f"#!/bin/zsh\n# A seed.\n\n{MAIN}",
        "interpreter",
        f"{seed_path('zsh_script')}: interpreter zsh is not bash or sh (SH-2)",
        True,
    ),
    Seed(
        "SH-11",
        seed_path("old_shebang"),
        unit(head=f"#!/bin/bash\n# A seed.\n{SET_LINE}"),
        "interpreter",
        f"{seed_path('old_shebang')}: first line is not #!/usr/bin/env bash: #!/bin/bash",
        True,
        True,
    ),
    Seed(
        "SH-1",
        seed_path("capital_function.sh"),
        f'{UNIT}\nBad() {{\n  :\n}}\n\nmain() {{\n  :\n}}\n\nmain "$@"\n',
        "guide",
        f"{seed_path('capital_function.sh')}:4: function Bad: name is not lower case with _ or :: {SH1}",
        True,
    ),
    Seed(
        "SH-1",
        seed_path("executable_tool.sh"),
        unit(head=f"{EXECUTABLE_HEAD}{SET_LINE}"),
        "guide",
        f"{seed_path('executable_tool.sh')}: an executable file with a .sh suffix {SH1}",
        True,
        True,
    ),
    Seed(
        "LANG-6",
        seed_path("sixteen.sh"),
        f'{UNIT}\nbranchy() {{\n{BRANCHES}}}\n\nmain() {{\n  :\n}}\n\nmain "$@"\n',
        "complexity",
        f"{seed_path('sixteen.sh')}:4: branchy counts 16, above 15 (LANG-6)",
        True,
    ),
    Seed("SH-7", JUSTFILE, JUSTFILE_TEXT, "inline", f"{JUSTFILE}:2: a variable", True),
)
# case id -> (file name, text, whether it is executable). Each is a shape the rules allow: no part reports its file.
VARIANTS = {
    "a disable before a multi-line if whose finding is on its last line": (
        "stale_ok_block.sh",
        unit(
            'local x="a b"',
            "# shellcheck disable=SC2086 # the word is split on purpose",
            "if true; then",
            "  :",
            "fi >$x",
        ),
        False,
    ),
    "a disable before a file's first command whose finding is far below": (
        "stale_ok_file.sh",
        unit(
            'local x="a b"',
            ":",
            ":",
            "echo $x",
            head=f"{UNIT}# shellcheck disable=SC2086 # the words are split on purpose\n",
        ),
        False,
    ),
    "a library that keeps an old shebang": (
        "old_library.sh",
        "#!/bin/bash\n# A library started with the old shebang, which it may keep: it is only sourced.\n",
        False,
    ),
    "a bats file of 101 lines": (
        "hundred_one_lines.bats",
        padded(101, "# A bats seed.\n", '@test "x" {\n  :\n}\n'),
        False,
    ),
}


def write_seed(repo: FixtureRepo, seed: Seed) -> None:
    """Write one seed into the repository, executable or not.

    Args:
        repo: The repository.
        seed: The seed.
    """
    if isinstance(seed.text, str) and seed.executable:
        repo.seed({seed.path: Executable(seed.text)})
    else:
        repo.seed({seed.path: seed.text})


def holds(section: str, seed: Seed) -> bool:
    """Say whether a section holds a seed's marker, as a whole line or as text.

    Args:
        section: A part's section.
        seed: The seed.

    Returns:
        True when the marker is there.
    """
    return seed.marker in section.splitlines() if seed.whole else seed.marker in section


def lines_of(run: Run, part: str) -> list[str]:
    """Read the lines of one part's section.

    Args:
        run: The run.
        part: The part.

    Returns:
        The section's non-empty lines.
    """
    return [line for line in _testing.sections(run.output, CHECK).get(part, "").splitlines() if line]


@pytest.fixture(scope="class")
def tree(tmp_path_factory: pytest.TempPathFactory) -> Run:
    """Build and commit the valid repository with every seed and variant, and launch the check once.

    Args:
        tmp_path_factory: The session's temporary directory factory.

    Returns:
        The one launch.
    """
    repo = FixtureRepo(tmp_path_factory.mktemp("seed-tree") / "repo")
    fixtures.build_valid(repo)
    shell_project.assert_toolchain()
    for seed in TREE:
        write_seed(repo, seed)
    repo.seed({f"{SEEDS}/{name}": text for name, text, _executable in VARIANTS.values()})
    repo.commit()
    return repo.launch(CHECK)


class TestSeedTree:
    """`shell` launched once over the valid repository and every seed of `TREE` and `VARIANTS`."""

    def test_the_tree_fails_with_every_part_printed_in_order(self, tree: Run) -> None:
        """Every part reports under its own header, in order, though earlier parts failed.

        Args:
            tree: The one launch.
        """
        found = list(_testing.sections(tree.output, CHECK))

        assert tree.verdict == "failed", f"verdict was {tree.verdict!r}; output:\n{tree.output}\n{tree.stderr}"
        assert found == list(PARTS), f"sections were {found!r}, expected {list(PARTS)!r}"

    @pytest.mark.parametrize("seed", TREE, ids=lambda seed: f"{seed.rule}-{seed.part}-{Path(seed.path).name}")
    def test_a_seed_is_reported_in_its_own_section_alone(self, tree: Run, seed: Seed) -> None:
        """A seed's marker is in its part's section, beside the seed's file, and in no other part's section.

        Args:
            tree: The one launch.
            seed: The row.
        """
        found = _testing.sections(tree.output, CHECK)

        assert holds(found[seed.part], seed), f"{seed.part}'s section lacks {seed.marker!r}: {found[seed.part]!r}"
        assert seed.path in found[seed.part], (
            f"{seed.part}'s section has no finding of {seed.path}: {found[seed.part]!r}"
        )
        for part in PARTS:
            assert part == seed.part or not holds(found[part], seed), f"{part}'s section holds {seed.marker!r}"

    def test_a_file_that_is_not_utf_8_is_in_no_other_section(self, tree: Run) -> None:
        """The undecodable file is reported once, by the `utf-8` part, and handed to no other part.

        Args:
            tree: The one launch.
        """
        path = seed_path("not_utf8.sh")

        named = [
            part
            for part, section in _testing.sections(tree.output, CHECK).items()
            if part != "utf-8" and path in section
        ]

        assert not named, f"{path} was named by {named}; output:\n{tree.output}"

    @pytest.mark.parametrize("part", ["format", "lint", "set line", "guide", "complexity"])
    def test_a_script_with_no_dialect_is_read_by_no_tool_or_tree_part(self, tree: Run, part: str) -> None:
        """A `zsh` script has no dialect, so the tools and the tree parts skip it; only `interpreter` names it.

        Args:
            tree: The one launch.
            part: The part that must not name it.
        """
        path = seed_path("zsh_script")

        section = _testing.sections(tree.output, CHECK)[part]

        assert path not in section, f"{part}'s section names {path}: {section!r}"

    def test_a_file_with_no_shebang_has_no_interpreter_finding(self, tree: Run) -> None:
        """A `.sh` with no `#!` line is the `lint` part's (SC2148), never the `interpreter` part's.

        Args:
            tree: The one launch.
        """
        path = seed_path("no_shebang_or_directive.sh")

        section = _testing.sections(tree.output, CHECK)["interpreter"]

        assert path not in section, f"interpreter's section names {path}: {section!r}"

    @pytest.mark.parametrize("variant", VARIANTS)
    def test_a_shape_the_rules_allow_has_no_finding_in_its_own_file(self, tree: Run, variant: str) -> None:
        """A valid variant's file is named in no part's section.

        Args:
            tree: The one launch.
            variant: The shape.
        """
        path = f"{SEEDS}/{VARIANTS[variant][0]}"

        reported = [part for part, section in _testing.sections(tree.output, CHECK).items() if path in section]

        assert not reported, f"{path} was reported by {reported}; output:\n{tree.output}"

    def test_the_valid_projects_files_are_in_no_finding(self, tree: Run) -> None:
        """No file of the shared valid project is named in any section.

        Args:
            tree: The one launch.
        """
        valid = {
            shell_project.RUN,
            shell_project.TOOL,
            shell_project.POSIX,
            shell_project.VERSION,
            shell_project.HUNDRED,
            shell_project.LIBRARY,
            shell_project.SCRIPT_TESTS,
            shell_project.VERSION_TESTS,
            shell_project.SYSTEM_TESTS,
        }

        named = valid & set(re.split(r"[:\s]+", tree.output))

        assert not named, f"the valid project's files {sorted(named)} were named; output:\n{tree.output}"


class TestShell:
    """`shell` launched over the valid repository, plus the files and environment a case gives it."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        shell_project.assert_toolchain()
        self.repo.commit()

    def test_the_valid_repository_passes_with_every_part_in_order(self) -> None:
        """Every part prints under its own header, in order, and the verdict is passed."""
        run = self.repo.launch(CHECK)

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(_testing.sections(run.output, CHECK)) == list(PARTS), f"output:\n{run.output}"

    def seed_finding(self) -> Seed:
        """Write the SC2086 seed of the tree into the repository.

        Returns:
            The seed.
        """
        write_seed(self.repo, UNQUOTED)
        return UNQUOTED

    def test_a_callers_shellcheck_opts_is_not_applied(self) -> None:
        """`SHELLCHECK_OPTS=-e SC2086` in the caller's environment leaves SC2086 reported: the check removes it."""
        seed = self.seed_finding()

        run = self.repo.launch(CHECK, SHELLCHECK_OPTS=SHELLCHECK_OPTS)

        section = _testing.sections(run.output, CHECK)["lint"]
        assert holds(section, seed) and seed.path in section, f"lint's section was {section!r}"

    def test_a_repositorys_shellcheckrc_is_not_read(self) -> None:
        """A `.shellcheckrc` disabling SC2086 leaves it reported, since the check runs ShellCheck with `--norc`."""
        seed = self.seed_finding()
        self.repo.write(".shellcheckrc", "disable=SC2086\n")

        run = self.repo.launch(CHECK)

        section = _testing.sections(run.output, CHECK)["lint"]
        assert holds(section, seed) and seed.path in section, f"lint's section was {section!r}"

    def test_a_four_space_editorconfig_fails_the_floor_while_format_passes_a_two_space_file(self) -> None:
        """`indent_size = 4` is lacking from the floor in every file, and `format` reports no two-space file."""
        self.repo.write(
            shell_project.EDITORCONFIG, shell_project.EDITORCONFIG_TEXT.replace("indent_size = 2", "indent_size = 4")
        )

        run = self.repo.launch(CHECK)

        found = _testing.sections(run.output, CHECK)
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}"
        assert f"{shell_project.RUN}: .editorconfig lacks indent_size = 2" in found["floor"].splitlines(), found[
            "floor"
        ]
        assert "+++ " not in found["format"], f"format's section was {found['format']!r}"

    def test_ignore_true_on_a_misformatted_file_fails_the_floor_and_format_still_reports_it(self) -> None:
        """A file `.editorconfig` tells shfmt to skip fails `floor`; `format` is given it by name and reports it."""
        path = seed_path("ignored.sh")
        write_seed(
            self.repo, Seed("SH-4", path, f'{UNIT}\nmain() {{\n    :\n}}\n\nmain "$@"\n', "format", diff_marker(path))
        )
        self.repo.write(shell_project.EDITORCONFIG, f"{shell_project.EDITORCONFIG_TEXT}\n[{path}]\nignore = true\n")

        run = self.repo.launch(CHECK)

        found = _testing.sections(run.output, CHECK)
        assert f"{path}: .editorconfig lacks ignore = false" in found["floor"].splitlines(), found["floor"]
        assert diff_marker(path) in found["format"], f"format's section was {found['format']!r}"

    @pytest.mark.parametrize(
        ("files", "lines"),
        [
            pytest.param({"mise.toml": '[tools]\nbash = "5.3.0"\n'}, [], id="the-bare-bash-key-as-the-root-pin-passes"),
            pytest.param(
                {".tool-versions": "bash 5.3.0\n"}, [".tool-versions: bash 5.3.0: a second pin"], id="tool-versions"
            ),
            pytest.param(
                {"app/mise.toml": '[tools]\n"conda:bash" = "5.3.0"\n'},
                ["app/mise.toml: conda:bash 5.3.0: a second pin"],
                id="a-second-mise-file",
            ),
            pytest.param({"mise.toml": None}, [NO_PIN_LINE], id="no-root-pin"),
            pytest.param({"Dockerfile": "FROM bash:5.2\n"}, ["Dockerfile: bash 5.2: a second pin"], id="a-from-image"),
            pytest.param(
                {"justfile": 'set shell := ["/bin/bash", "-c"]\n\nbuild:\n    true\n'},
                ["justfile: set shell: a second pin"],
                id="a-justfiles-set-shell",
            ),
        ],
    )
    def test_the_bash_pin_is_one_exact_version_in_a_root_mise_file(
        self, files: Mapping[str, str | None], lines: list[str]
    ) -> None:
        """Each reader's pin of bash outside the one root pin is a second pin; no root pin is its own line.

        Args:
            files: The files to write over the valid repository; None removes one.
            lines: The `toolchain` section's lines.
        """
        self.repo.seed(dict(files))

        run = self.repo.launch(CHECK)

        found = lines_of(run, "toolchain")
        assert found == lines, f"toolchain's section was {found}; output:\n{run.output}\n{run.stderr}"
        assert (run.verdict == "passed") == (not lines), f"verdict was {run.verdict!r}; output:\n{run.output}"

    def test_a_recipe_shfmt_cannot_parse_makes_set_line_and_inline_not_judged_and_every_part_still_prints(self) -> None:
        """A stray `fi` in a recipe leaves `set line` and `inline` one not-judged line each, and prints every part."""
        self.repo.write(JUSTFILE, "build:\n    echo a\n    fi\n")
        line = f"not judged: {JUSTFILE}:2: does not parse"

        run = self.repo.launch(CHECK)

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(_testing.sections(run.output, CHECK)) == list(PARTS), f"output:\n{run.output}"
        assert lines_of(run, "set line") == [line], f"set line's section was {lines_of(run, 'set line')!r}"
        assert lines_of(run, "inline") == [line], f"inline's section was {lines_of(run, 'inline')!r}"

    def test_a_repository_with_a_justfile_and_no_shell_file_runs_inline_alone(self, tmp_path: Path) -> None:
        """`inline` fails the recipe's variable; every other part prints that there is no shell file.

        Args:
            tmp_path: The case's temporary directory.
        """
        repo = FixtureRepo(tmp_path / "bare" / "repo")
        repo.write(JUSTFILE, "inline:\n    echo $x\n")
        repo.commit()

        run = repo.launch(CHECK)

        found = _testing.sections(run.output, CHECK)
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(found) == list(PARTS), f"sections were {list(found)}"
        assert lines_of(run, "inline") == [f"{JUSTFILE}:2: a variable"], f"inline's section was {found['inline']!r}"
        for part in PARTS[:-1]:
            assert lines_of(run, part) == [NOT_RUN_LINE], f"{part}'s section was {found[part]!r}"


class TestStatusTable:
    """A tool's error status is not judged, with no repository change: the tool answers one status, the rest run."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Build and commit the valid repository, and make it the working directory.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
        """
        repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(repo)
        shell_project.assert_toolchain()
        repo.commit()
        monkeypatch.chdir(repo.root)

    def answer(self, monkeypatch: pytest.MonkeyPatch, tool: str, status: int, call: int) -> None:
        """Make one call of a tool exit with a status, and let every other call really run.

        Args:
            monkeypatch: The case's patcher.
            tool: The tool's name; `shfmt`'s call is its `-d` run.
            status: The exit status.
            call: Which call of the tool answers, counted from 1.
        """
        seen = {"calls": 0}

        def run(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            """Answer the chosen call, and pass every other through.

            Args:
                args: The command.
                **kwargs: The call's keyword arguments.

            Returns:
                The completed process.
            """
            if Path(str(args[0])).name == tool and (tool != "shfmt" or "-d" in args):
                seen["calls"] += 1
                if seen["calls"] == call:
                    return subprocess.CompletedProcess(args, status, stdout="", stderr="")
            return real(args, **cast(dict[str, Any], kwargs))

        real = subprocess.run
        monkeypatch.setattr(subprocess, "run", run)

    @pytest.mark.parametrize(
        ("tool", "part", "status"),
        [
            pytest.param("shfmt", "format", 2, id="shfmt-2"),
            pytest.param("shellcheck", "lint", 2, id="shellcheck-2"),
            pytest.param("shellcheck", "lint", 3, id="shellcheck-3"),
            pytest.param("shellcheck", "lint", 4, id="shellcheck-4"),
        ],
    )
    def test_a_tool_that_exits_with_an_error_status_is_not_judged_naming_it(
        self,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        tool: str,
        part: str,
        status: int,
    ) -> None:
        """A status of shfmt's 2 or ShellCheck's 2, 3 or 4 makes its part not judged, the tool and status printed.

        Args:
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor, since mise streams its installs to standard error.
            tool: The tool that fails.
            part: The part that runs it.
            status: The status it exits with.
        """
        self.answer(monkeypatch, tool, status, 1)

        verdict = check.main()

        found = _testing.sections(capfd.readouterr().out, CHECK)
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}, expected NOT_JUDGED"
        assert f"not judged: {tool} exited {status}" in found[part].splitlines(), (
            f"{part}'s section was {found[part]!r}"
        )

    @pytest.mark.parametrize("status", NOT_JUDGED_STATUSES)
    def test_a_stale_disable_rerun_that_exits_with_an_error_status_makes_lint_not_judged(
        self, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str], status: int
    ) -> None:
        """The second ShellCheck run, over the blanked copy, exiting 2, 3 or 4 makes `lint` not judged.

        Args:
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor, since mise streams its installs to standard error.
            status: The status the rerun exits with.
        """
        self.answer(monkeypatch, "shellcheck", status, 2)

        verdict = check.main()

        found = _testing.sections(capfd.readouterr().out, CHECK)
        line = f"not judged: shellcheck exited {status} over the blanked copy"
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}, expected NOT_JUDGED"
        assert line in found["lint"].splitlines(), f"lint's section was {found['lint']!r}"


class TestWiring(wiring.MiseWiring, wiring.NothingToJudge, wiring.ToolchainWiring):
    """The shapes every static check carries, instantiated for `shell`.

    Attributes:
        CHECK: The check's name.
        PARTS: The check's parts, in the order its output prints them.
        NOTHING_LINE: The line printed with nothing to judge.
        build_valid: The check's builder of its valid repository.
    """

    CHECK = CHECK
    PARTS = PARTS
    NOTHING_LINE = NOTHING_LINE
    build_valid = staticmethod(fixtures.build_valid)
