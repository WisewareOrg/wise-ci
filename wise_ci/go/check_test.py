"""Specifies `go`: the Go toolchain is pinned once, the shipped linter set judges every module, and UTF-8 holds.

The parts run in the order `toolchain`, `lint`, `utf-8`, each under a `go: <name>` header. `lint` runs the pinned
golangci-lint once per module from the module's directory under the shipped settings, so a finding's path is the
repository's (`relative-path-mode: gitroot`). The seed tree holds every seed that changes only one Go package, each in
its own package, and is launched once; a row that changes the environment, a repository file or the tracked set at the
root has its own launch. Each row asserts its marker, under its own file, in its own part and in no other.
"""

import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple, cast

import pytest

from wise_ci import _testing
from wise_ci._runner import Verdict
from wise_ci._testing import go_project, go_proxy, wiring
from wise_ci._testing.repo import FixtureRepo, Run
from wise_ci.go import check, fixtures

CHECK = "go"
PARTS = ("toolchain", "lint", "utf-8")
GOSRC = go_project.DIRECTORY
GO_MOD = go_project.GO_MOD
MODULE_HEAD = f"module {go_project.MODULE_PATH}\n\ngo "
REASON = "the reason is stated here"
NOLINT_REASON = "the call is best effort and its error is deliberately ignored."
TWO_ERRORS = ("defer os.Remove(", "defer os.Remove(")


class Seed(NamedTuple):
    """One package that fails one rule, and what the failure is read as.

    Attributes:
        rule: The standard the rule comes from.
        unit: The package's directory under the module, which is its name.
        file: The file's name in that directory.
        text: The file's text.
        part: The part that prints the failure.
        marker: What the failure's line holds, beside the file's path.
    """

    rule: str
    unit: str
    file: str
    text: str
    part: str
    marker: str

    @property
    def path(self) -> str:
        """Give the file's path in the repository.

        Returns:
            The path under the repository's root.
        """
        return f"{GOSRC}/{self.unit}/{self.file}"


def package(unit: str, body: str, comment: bool = True) -> str:
    """Write a Go file of one package, with the package comment every other rule needs.

    Args:
        unit: The package's name.
        body: Everything after the package clause.
        comment: Whether the package comment is written.

    Returns:
        The file's text.
    """
    head = f"// Package {unit} is a seed.\n" if comment else ""
    return f"{head}package {unit}\n\n{body}"


def at(text: str, needle: str) -> int:
    """Find the line of a text that holds a needle.

    Args:
        text: The file's text.
        needle: What the line holds.

    Returns:
        The line's 1-based number.
    """
    return next(number for number, line in enumerate(text.splitlines(), start=1) if needle in line)


def many_unused(count: int) -> str:
    """Write `count` unexported functions nothing calls.

    Args:
        count: How many.

    Returns:
        The declarations.
    """
    return (
        "".join(f"func helper{number}() {{}}\n\n" for number in range(count))
        + "// Public is exported.\nfunc Public() {}\n"
    )


def sixteen() -> str:
    """Write a function of cyclomatic complexity 16.

    Returns:
        The declaration.
    """
    branches = "".join(f"\tif n == {number} {{\n\t\treturn {number}\n\t}}\n" for number in range(1, 16))
    return (
        f"// Classify returns its argument for fifteen values.\nfunc Classify(n int) int {{\n{branches}\treturn 0\n}}\n"
    )


SEEDS = (
    Seed(
        "GO-1, GO-4",
        "errcheck",
        "errcheck.go",
        package("errcheck", 'import "os"\n\n// Remove drops its error.\nfunc Remove() {\n\tdefer os.Remove("x")\n}\n'),
        "lint",
        "(errcheck)",
    ),
    Seed(
        "GO-1, GO-4",
        "govet",
        "govet.go",
        package(
            "govet",
            'import "fmt"\n\n// Describe formats a string with the verb of a number.\nfunc Describe() string {\n'
            '\treturn fmt.Sprintf("%d", "x")\n}\n',
        ),
        "lint",
        "(govet)",
    ),
    Seed(
        "GO-1, GO-4",
        "ineffassign",
        "ineffassign.go",
        package(
            "ineffassign",
            "// Assign assigns a value nothing reads.\nfunc Assign() int {\n\tx := 1\n\tx = 2\n\treturn x\n}\n",
        ),
        "lint",
        "(ineffassign)",
    ),
    Seed(
        "GO-1, GO-4",
        "staticcheck",
        "staticcheck.go",
        package("staticcheck", "// Same compares a value with itself.\nfunc Same(x int) bool {\n\treturn x == x\n}\n"),
        "lint",
        "(staticcheck)",
    ),
    Seed(
        "GO-1, GO-4",
        "unused",
        "unused.go",
        package("unused", "func helper() {}\n\n// Public is exported.\nfunc Public() {}\n"),
        "lint",
        "(unused)",
    ),
    Seed(
        "GO-2",
        "gofmt",
        "gofmt.go",
        package("gofmt", "// Add returns the sum.\nfunc Add(a, b int) int {\n    return a + b\n}\n"),
        "lint",
        "(gofmt)",
    ),
    Seed(
        "GO-3",
        "nopackagecomment",
        "nopackagecomment.go",
        package("nopackagecomment", "// Add returns the sum.\nfunc Add(a, b int) int {\n\treturn a + b\n}\n", False),
        "lint",
        "(godoclint)",
    ),
    Seed(
        "GO-3",
        "undocumented",
        "undocumented.go",
        package("undocumented", "func Add(a, b int) int {\n\treturn a + b\n}\n"),
        "lint",
        "(godoclint)",
    ),
    Seed(
        "GO-3",
        "wrongstart",
        "wrongstart.go",
        package("wrongstart", "// Returns the sum.\nfunc Add(a, b int) int {\n\treturn a + b\n}\n"),
        "lint",
        "(godoclint)",
    ),
    Seed(
        "GO-5",
        "gosec",
        "gosec.go",
        package(
            "gosec",
            'import "math/rand"\n\n// Pick picks a number.\nfunc Pick() int {\n\treturn rand.Intn(10)\n}\n',
        ),
        "lint",
        "(gosec)",
    ),
    Seed(
        "GO-5",
        "gosectest",
        "gosectest_test.go",
        package(
            "gosectest",
            'import (\n\t"math/rand"\n\t"testing"\n)\n\nfunc TestPick(t *testing.T) {\n\tif rand.Intn(10) < 0 {\n'
            '\t\tt.Fatal("negative")\n\t}\n}\n',
        ),
        "lint",
        "(gosec)",
    ),
    Seed(
        "COD-3",
        "barenosec",
        "barenosec.go",
        package(
            "barenosec",
            'import "math/rand"\n\n// Pick picks a number.\nfunc Pick() int {\n\treturn rand.Intn(10) // #nosec\n}\n',
        ),
        "lint",
        "(gosec)",
    ),
    Seed(
        "COD-3",
        "nojustification",
        "nojustification.go",
        package(
            "nojustification",
            'import "math/rand"\n\n// Pick picks a number.\nfunc Pick() int {\n\treturn rand.Intn(10) // #nosec G404\n}\n',
        ),
        "lint",
        "(gosec)",
    ),
    Seed(
        "COD-3",
        "unexplained",
        "unexplained.go",
        package(
            "unexplained",
            'import "os"\n\n// Remove drops its error.\nfunc Remove() {\n\tdefer os.Remove("x") //nolint:errcheck\n}\n',
        ),
        "lint",
        "(nolintlint)",
    ),
    Seed(
        "COD-3",
        "unspecific",
        "unspecific.go",
        package(
            "unspecific",
            'import "os"\n\n// Remove drops its error.\nfunc Remove() {\n'
            f'\tdefer os.Remove("x") //nolint // {NOLINT_REASON}\n}}\n',
        ),
        "lint",
        "(nolintlint)",
    ),
    Seed("LANG-6", "complex", "complex.go", package("complex", sixteen()), "lint", "(gocyclo)"),
    Seed(
        "LANG-1, LANG-2",
        "generated",
        "generated.go",
        "// Code generated by a seed. DO NOT EDIT.\n\n// Package generated is a seed.\npackage generated\n\n"
        'import "os"\n\n// Remove drops its error.\nfunc Remove() {\n\tdefer os.Remove("x")\n}\n',
        "lint",
        "(errcheck)",
    ),
    Seed(
        "GO-1",
        "godot",
        "godot.go",
        package("godot", "// Add returns the sum\nfunc Add(a, b int) int {\n\treturn a + b\n}\n"),
        "lint",
        "(godot)",
    ),
    Seed(
        "GO-1",
        "containedctx",
        "containedctx.go",
        package(
            "containedctx",
            'import "context"\n\n// Holder holds a context.\ntype Holder struct {\n\tCtx context.Context\n}\n',
        ),
        "lint",
        "(containedctx)",
    ),
    Seed(
        "GO-1",
        "recvcheck",
        "recvcheck.go",
        package(
            "recvcheck",
            "// Counter counts.\ntype Counter struct{ n int }\n\n"
            "// Value returns the count.\nfunc (c Counter) Value() int {\n"
            "\treturn c.n\n}\n\n// Add adds to the count.\nfunc (c *Counter) Add() {\n\tc.n++\n}\n",
        ),
        "lint",
        "(recvcheck)",
    ),
    Seed(
        "GO-1",
        "checkblank",
        "checkblank.go",
        package(
            "checkblank",
            "func fail() error {\n\treturn nil\n}\n\n"
            "// Drop assigns an error to the blank identifier.\nfunc Drop() {\n\t_ = fail()\n}\n",
        ),
        "lint",
        "(errcheck)",
    ),
    Seed(
        "GO-1",
        "st1003",
        "st1003.go",
        package("st1003", "// My_var has an underscore in its name.\nvar My_var = 1\n"),
        "lint",
        "ST1003",
    ),
    Seed(
        "GO-1",
        "st1016",
        "st1016.go",
        package(
            "st1016",
            "// Box holds a number.\ntype Box struct{ n int }\n\n// First returns the number.\nfunc (b Box) First() int {\n"
            "\treturn b.n\n}\n\n// Second returns the number.\nfunc (x Box) Second() int {\n\treturn x.n\n}\n",
        ),
        "lint",
        "ST1016",
    ),
    Seed(
        "GO-1",
        "contextargument",
        "contextargument.go",
        package(
            "contextargument",
            'import "context"\n\n// Wait takes its context last.\nfunc Wait(n int, ctx context.Context) int {\n'
            "\t_ = ctx\n\treturn n\n}\n",
        ),
        "lint",
        "(revive)",
    ),
    Seed(
        "GO-1",
        "blankimport",
        "blankimport.go",
        package("blankimport", 'import _ "embed"\n\n// Name is exported.\nconst Name = "x"\n'),
        "lint",
        "(revive)",
    ),
    Seed(
        "GO-1",
        "indenterrorflow",
        "indenterrorflow.go",
        package(
            "indenterrorflow",
            "// Pick returns one of two numbers.\nfunc Pick(x bool) int {\n\tif x {\n\t\treturn 1\n\t} else {\n"
            "\t\treturn 2\n\t}\n}\n",
        ),
        "lint",
        "(revive)",
    ),
    Seed(
        "GO-1",
        "varnaming",
        "varnaming.go",
        package("varnaming", "// Foo_bar is exported with an underscore.\nvar Foo_bar = 1\n"),
        "lint",
        "(revive)",
    ),
    Seed(
        "GO-1",
        "stutter",
        "stutter.go",
        package("stutter", "// StutterThing is exported with its package's name.\ntype StutterThing struct{}\n"),
        "lint",
        "(revive)",
    ),
    Seed(
        "GO-1",
        "gci",
        "gci.go",
        package(
            "gci",
            'import (\n\t"fmt"\n\n\t"os"\n)\n\n// Show prints the arguments.\nfunc Show() {\n\tfmt.Println(os.Args)\n}\n',
        ),
        "lint",
        "(gci)",
    ),
)

SAME_ISSUE = Seed(
    "LANG-1",
    "sameissue",
    "sameissue.go",
    package(
        "sameissue",
        'import "os"\n\n'
        + "".join(
            f'// Remove{n} drops its error.\nfunc Remove{n}() {{\n\tdefer os.Remove("x")\n}}\n\n' for n in range(4)
        ).rstrip()
        + "\n",
    ),
    "lint",
    "(errcheck)",
)
PER_LINTER = Seed("LANG-1", "perlinter", "perlinter.go", package("perlinter", many_unused(51)), "lint", "(unused)")
SAME_LINE = Seed(
    "LANG-1",
    "sameline",
    "sameline.go",
    package(
        "sameline",
        'import "math/rand"\n\nvar unusedVar = rand.Intn(10)\n',
    ),
    "lint",
    "(unused)",
)

STALE_NOLINT = Seed(
    "LANG-11",
    "stalenolint",
    "stalenolint.go",
    package(
        "stalenolint",
        f"// Nothing does nothing.\nfunc Nothing() {{}} //nolint:errcheck // {REASON}\n",
    ),
    "lint",
    "(nolintlint)",
)
STALE_NOSEC = Seed(
    "LANG-11",
    "stalenosec",
    "stalenosec.go",
    package("stalenosec", f"// One returns one.\nfunc One() int {{\n\treturn 1 // #nosec G404 -- {REASON}\n}}\n"),
    "lint",
    "G404 suppresses no finding",
)
STALE_CODE = Seed(
    "LANG-11",
    "stalecode",
    "stalecode.go",
    package(
        "stalecode",
        'import "math/rand"\n\n// Pick picks a number.\nfunc Pick() int {\n'
        f"\treturn rand.Intn(10) // #nosec G404 G401 -- {REASON}\n}}\n",
    ),
    "lint",
    "G401 suppresses no finding",
)
TREE = (*SEEDS, SAME_ISSUE, PER_LINTER, SAME_LINE, STALE_NOLINT, STALE_NOSEC, STALE_CODE)
WORKFLOW = ".github/workflows/ci.yml"
UNDECODABLE = f"{GOSRC}/undecodable/undecodable.go"


def workflow(body: str) -> str:
    """Write an Actions workflow of one job whose steps or environment hold what a row needs.

    Args:
        body: The workflow's lines after its `on:` key, at the top level.

    Returns:
        The file's text.
    """
    return f"name: ci\non: push\n{body}"


SETUP_GO = workflow(
    "jobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/setup-go@v5\n"
    '        with:\n          go-version: "1.25.0"\n'
)
GOTOOLCHAIN_ENV = workflow(
    "env:\n  GOTOOLCHAIN: go1.26.0\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - run: echo hi\n"
)


def section_lines(run: Run, part: str) -> list[str]:
    """Read one part's lines.

    Args:
        run: The run.
        part: The part's name.

    Returns:
        The lines the part printed, none for a part that printed nothing or has no header.
    """
    return _testing.sections(run.output, CHECK).get(part, "").strip("\n").splitlines()


def lines_under(run: Run, part: str, path: str, marker: str) -> list[str]:
    """Find the lines of one part that begin with a file's path and hold a marker.

    Args:
        run: The run.
        part: The part's name.
        path: The file's repository path.
        marker: What the line holds.

    Returns:
        The matching lines.
    """
    return [line for line in section_lines(run, part) if line.startswith(f"{path}:") and marker in line]


class TestSeedTree:
    """One launch over the valid module and every seed package: each row reads its own file's lines."""

    @pytest.fixture(scope="class")
    def run(self, tmp_path_factory: pytest.TempPathFactory) -> Run:
        """Build the valid module beside every seed package, commit and launch `go` once.

        Args:
            tmp_path_factory: The session's temporary directory factory.

        Returns:
            The run.
        """
        repo = FixtureRepo(tmp_path_factory.mktemp("go-seed-tree") / "repo")
        fixtures.build_valid(repo)
        go_project.assert_toolchain()
        repo.seed({seed.path: seed.text for seed in TREE})
        repo.commit()
        return repo.launch(CHECK)

    def test_the_run_ends_failed_with_the_three_parts_in_order(self, run: Run) -> None:
        """Every seed fails, the run is `failed`, and the headers are the three parts' in order.

        Args:
            run: The run.
        """
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(_testing.sections(run.output, CHECK)) == list(PARTS), f"parts were {run.output!r}"

    def test_the_valid_modules_files_are_in_no_finding(self, run: Run) -> None:
        """No line of any part names a file of the valid module, so no shape it holds is loosened into a finding.

        Args:
            run: The run.
        """
        named = [line for line in run.output.splitlines() if line.startswith(f"{GOSRC}/clean/")]

        assert named == [], f"the valid module's files were reported: {named!r}"

    @pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: f"{seed.rule}-{seed.unit}")
    def test_a_seed_fails_with_its_marker_under_its_own_file_in_its_own_part_only(self, run: Run, seed: Seed) -> None:
        """The seed's file has a line holding its marker in its part, and no other part names the file.

        Args:
            run: The run.
            seed: The seed.
        """
        found = lines_under(run, seed.part, seed.path, seed.marker)
        elsewhere = [
            part
            for part, text in _testing.sections(run.output, CHECK).items()
            if part != seed.part and seed.path in text
        ]

        assert found, f"{seed.part} held no {seed.marker} line under {seed.path}:\n{run.output}"
        assert elsewhere == [], f"{seed.path} was also named in {elsewhere!r}"

    def test_four_identical_errcheck_findings_are_each_printed(self, run: Run) -> None:
        """`max-same-issues: 0`: four findings with one text give four lines, not the default three.

        Args:
            run: The run.
        """
        found = lines_under(run, "lint", SAME_ISSUE.path, SAME_ISSUE.marker)

        assert len(found) == 4, f"{len(found)} errcheck lines were printed: {found!r}"

    def test_fifty_one_findings_of_one_linter_are_each_printed(self, run: Run) -> None:
        """`max-issues-per-linter: 0`: 51 unused findings give 51 lines, not the default 50.

        Args:
            run: The run.
        """
        found = lines_under(run, "lint", PER_LINTER.path, PER_LINTER.marker)

        assert len(found) == 51, f"{len(found)} unused lines were printed"

    def test_two_linters_on_one_line_are_both_printed(self, run: Run) -> None:
        """`uniq-by-line: false`: gosec and unused both report the `unusedVar` line of `sameline.go`, and both are printed.

        Args:
            run: The run.
        """
        on_line = [
            line
            for line in section_lines(run, "lint")
            if line.startswith(f"{SAME_LINE.path}:{at(SAME_LINE.text, 'unusedVar')}:")
        ]

        assert [marker in " ".join(on_line) for marker in ("(gosec)", "(unused)")] == [True, True], (
            f"the unusedVar line of {SAME_LINE.path} was reported as {on_line!r}"
        )

    def test_a_nolint_that_suppresses_nothing_fails_lint(self, run: Run) -> None:
        """`allow-unused: false`: an `errcheck` directive on a line with no errcheck finding is a nolintlint finding.

        Args:
            run: The run.
        """
        found = lines_under(run, "lint", STALE_NOLINT.path, STALE_NOLINT.marker)

        assert found, f"lint held no nolintlint line under {STALE_NOLINT.path}:\n{run.output}"

    def test_a_nosec_over_a_line_with_no_finding_is_named_with_its_code_and_line(self, run: Run) -> None:
        """A `#nosec G404` over a line with no G404 finding prints `<path>:<line>: G404 suppresses no finding`, whole.

        Args:
            run: The run.
        """
        expected = f"{STALE_NOSEC.path}:{at(STALE_NOSEC.text, '#nosec')}: G404 suppresses no finding"

        assert expected in section_lines(run, "lint"), f"lint was:\n{run.output}"

    def test_a_nosec_naming_a_second_code_names_that_code_only(self, run: Run) -> None:
        """`#nosec G404 G401` over a live G404 prints only G401's line: the suppressed finding is live, so G404 is not stale.

        Args:
            run: The run.
        """
        lines = [
            line for line in section_lines(run, "lint") if "suppresses no finding" in line and STALE_CODE.path in line
        ]

        expected = [f"{STALE_CODE.path}:{at(STALE_CODE.text, '#nosec')}: G401 suppresses no finding"]
        assert lines == expected, f"stale lines were {lines!r}"


ERRCHECK_FILE = (
    'package errseed\n\nimport "os"\n\n// Remove drops its error.\nfunc Remove() {\n\tdefer os.Remove("x")\n}\n'
)
ERRCHECK_SEED = f"// Package errseed is a seed.\n{ERRCHECK_FILE}"
TAGGED_SEED = f"//go:build x\n\n{ERRCHECK_SEED}"
DEPENDENCY_MODULE = f"{MODULE_HEAD}1.26\n\nrequire example.com/dep v1.0.0\n"
VENDORED_CALL = (
    '// Package vend calls the dependency with the vendored copy\'s signature.\npackage vend\n\nimport "example.com/dep"\n\n'
    '// Say greets loudly.\nfunc Say() string {\n\treturn dep.Greet("x", true)\n}\n'
)
VENDORED_DEP = (
    "// Package dep is a vendored copy with another signature.\npackage dep\n\n// Greet greets a name, loudly or not.\n"
    'func Greet(name string, loud bool) string {\n\tif loud {\n\t\treturn name\n\t}\n\treturn "hello " + name\n}\n'
)
VENDOR_LISTING = "# example.com/dep v1.0.0\n## explicit; go 1.21\nexample.com/dep\n"
TOOLCHAIN_ROWS = [
    pytest.param(
        ".tool-versions",
        "go 1.25.0\n",
        ".tool-versions: go 1.25.0: a second pin",
        id="a-tool-versions-line",
    ),
    pytest.param("Dockerfile", "FROM golang:1.25\n", "Dockerfile: golang 1.25: a second pin", id="a-from-golang-line"),
    pytest.param(WORKFLOW, SETUP_GO, f"{WORKFLOW}: go-version 1.25.0: a second pin", id="an-actions-setup-go-step"),
    pytest.param(".go-version", "1.25.0\n", ".go-version: .go-version 1.25.0: a second pin", id="a-go-version-file"),
    pytest.param(
        WORKFLOW, GOTOOLCHAIN_ENV, f"{WORKFLOW}: GOTOOLCHAIN go1.26.0: a second pin", id="a-workflow-env-gotoolchain"
    ),
]


class TestOwnLaunches:
    """Rows that change the environment, a repository file or the tracked set: each its own launch."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid module, which each case then changes.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        go_project.assert_toolchain()
        self.repo.commit()

    def launch(self, files: dict[str, str | bytes | None], **env: str) -> Run:
        """Seed the files over the valid module, commit and launch `go`.

        Args:
            files: The files to write, or None to remove.
            **env: Variables set over the repository's environment.

        Returns:
            The run.
        """
        self.repo.seed(files)
        self.repo.commit()
        return self.repo.launch(CHECK, **env)

    def test_the_valid_module_passes_with_every_part_run(self) -> None:
        """The shared module: `passed`, the three parts in order, and no finding naming any of its files."""
        run = self.repo.launch(CHECK)

        named = [line for line in run.output.splitlines() if line.startswith(f"{GOSRC}/")]
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(_testing.sections(run.output, CHECK)) == list(PARTS), f"parts were {run.output!r}"
        assert named == [], f"a finding named the valid module's files: {named!r}"

    @pytest.mark.parametrize(("path", "text", "line"), TOOLCHAIN_ROWS)
    def test_a_second_go_pin_fails_toolchain_naming_the_file_the_name_and_the_value(
        self, path: str, text: str, line: str
    ) -> None:
        """Each reader of a second pin, through its one wiring row, prints the pin's line whole and nothing else.

        Args:
            path: The file that holds the second pin.
            text: Its text.
            line: The one line `toolchain` prints.
        """
        run = self.launch({path: text})

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "toolchain") == [line], f"toolchain was {section_lines(run, 'toolchain')!r}"

    def test_no_root_pin_fails_toolchain_naming_the_backend_it_looked_for(self) -> None:
        """With no root mise file `toolchain` prints the no-pin line, naming `core:go`."""
        self.repo.remove("mise.toml")

        run = self.repo.launch(CHECK)

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "toolchain") == ["no pin of core:go in a root mise file"], (
            f"toolchain was {section_lines(run, 'toolchain')!r}"
        )

    def test_a_pin_file_no_reader_can_read_is_not_judged_naming_it_and_the_other_parts_still_run(self) -> None:
        """A root `mise.toml` that is not TOML: `toolchain` prints the not-judged line, and `lint` and `utf-8` run."""
        invalid = "this is not toml = [\n"
        self.repo.write("mise.toml", invalid)
        assert (self.repo.root / "mise.toml").read_text(encoding="utf-8") == invalid, (
            "mise.toml was not the invalid text"
        )

        run = self.repo.launch(CHECK)

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "toolchain") == ["not judged: mise.toml: does not parse"], (
            f"toolchain was {section_lines(run, 'toolchain')!r}"
        )
        assert list(_testing.sections(run.output, CHECK)) == list(PARTS), f"parts were {run.output!r}"

    def test_a_go_file_under_no_module_fails_lint_naming_it(self) -> None:
        """A tracked `.go` with no `go.mod` above it is named under `lint`, whole."""
        run = self.launch({"loose/orphan.go": "// Package loose is a seed.\npackage loose\n"})

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert "loose/orphan.go: not in a Go module" in section_lines(run, "lint"), f"lint was:\n{run.output}"

    def test_a_finding_in_a_nested_module_is_reported_at_its_repository_path(self) -> None:
        """`gosrc/sub` is its own module, linted from its directory, and its finding's path is the repository's."""
        run = self.launch(
            {
                f"{GOSRC}/sub/go.mod": f"module {go_project.MODULE_PATH}/sub\n\ngo {go_project.pin(go_project.GO_PIN)}\n",
                f"{GOSRC}/sub/errseed.go": ERRCHECK_SEED,
            }
        )

        found = lines_under(run, "lint", f"{GOSRC}/sub/errseed.go", "(errcheck)")
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert found, f"lint held no errcheck line under {GOSRC}/sub/errseed.go:\n{run.output}"

    def test_a_repository_golangci_yml_disabling_errcheck_leaves_its_seed_reported(self) -> None:
        """The repository's own file governs nothing under `--config`: the errcheck finding is still reported."""
        run = self.launch(
            {
                f"{GOSRC}/errseed/errseed.go": ERRCHECK_SEED,
                f"{GOSRC}/.golangci.yml": 'version: "2"\nlinters:\n  disable:\n    - errcheck\n',
                ".golangci.yml": 'version: "2"\nlinters:\n  disable:\n    - errcheck\n',
            }
        )

        found = lines_under(run, "lint", f"{GOSRC}/errseed/errseed.go", "(errcheck)")
        assert found, f"lint held no errcheck line under the seed:\n{run.output}"

    def test_a_callers_goflags_tags_does_not_lint_a_seed_behind_that_build_tag(self) -> None:
        """`GOFLAGS=-tags=x` in the caller's environment is dropped, so the file behind `//go:build x` is not built."""
        run = self.launch(
            {
                f"{GOSRC}/tagged/tagged.go": TAGGED_SEED,
                f"{GOSRC}/tagged/doc.go": "// Package errseed is a seed.\npackage errseed\n",
            },
            GOFLAGS="-tags=x",
        )

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    def test_a_go_work_joining_two_modules_does_not_join_them(self) -> None:
        """A module importing its sibling with no `require` fails to load: `go.work` is off for every child."""
        run = self.launch(
            {
                "go.work": f"go {go_project.pin(go_project.GO_PIN)}\n\nuse (\n\t./{GOSRC}\n\t./other\n)\n",
                "other/go.mod": f"module example.com/other\n\ngo {go_project.pin(go_project.GO_PIN)}\n",
                "other/other.go": (
                    f'// Package other imports its sibling module.\npackage other\n\nimport "{go_project.MODULE_PATH}/clean"\n\n'
                    "// Sum adds through the sibling.\nfunc Sum() int {\n\treturn clean.Add(1, 2)\n}\n"
                ),
            }
        )

        found = lines_under(run, "lint", "other/other.go", "(typecheck)")
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert found, f"lint held no typecheck line under other/other.go:\n{run.output}"

    def test_a_go_line_above_the_pin_makes_lint_not_judged_naming_golangci_lint_and_its_status(self) -> None:
        """A `go.mod` newer than the pin makes golangci-lint exit 3: the not-judged line names the module and status."""
        run = self.launch({GO_MOD: f"module {go_project.MODULE_PATH}\n\ngo 1.99\n"})

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert f"not judged: {GO_MOD}: golangci-lint exited 3" in section_lines(run, "lint"), f"lint was:\n{run.output}"

    def test_a_vendored_copy_that_differs_from_go_sum_does_not_decide_what_lint_judges(self) -> None:
        """A call that matches only `vendor/`'s copy fails at the call: lint is judged from `go.mod` and `go.sum`."""
        run = self.launch(
            {
                f"{GOSRC}/vend/go.mod": DEPENDENCY_MODULE.replace(
                    go_project.MODULE_PATH, f"{go_project.MODULE_PATH}/vend"
                ),
                f"{GOSRC}/vend/go.sum": go_proxy.go_sum(go_proxy.DEPENDENCY),
                f"{GOSRC}/vend/vend.go": VENDORED_CALL,
                f"{GOSRC}/vend/vendor/modules.txt": VENDOR_LISTING,
                f"{GOSRC}/vend/vendor/example.com/dep/dep.go": VENDORED_DEP,
            },
            GOPROXY=go_proxy.URL,
        )

        found = [line for line in section_lines(run, "lint") if "dep.Greet" in line]
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert found, f"lint held no line naming the call to dep.Greet:\n{run.output}"

    def test_a_file_that_is_not_utf_8_fails_utf_8_naming_it(self) -> None:
        """A tracked `.go` whose bytes do not decode: `utf-8` prints its line whole, and no other part holds the marker."""
        run = self.launch(
            {UNDECODABLE: b"// Package undecodable has a byte that is not UTF-8: \xff\npackage undecodable\n"}
        )

        others = [
            part for part, text in _testing.sections(run.output, CHECK).items() if part != "utf-8" and "LANG-10" in text
        ]
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "utf-8") == [f"{UNDECODABLE}: not UTF-8 (LANG-10)"], f"utf-8 was:\n{run.output}"
        assert others == [], f"the not-UTF-8 line was also in {others!r}"


class TestStatusTable:
    """golangci-lint's error statuses are not judged, never a pass: the tool's answer is mocked, everything else real."""

    @pytest.mark.parametrize(
        ("rerun", "status", "line"),
        [
            pytest.param(False, 7, f"not judged: {GO_MOD}: golangci-lint exited 7", id="the-first-run-exits-7"),
            pytest.param(False, 2, f"not judged: {GO_MOD}: golangci-lint exited 2", id="the-first-run-exits-2"),
            pytest.param(
                True,
                7,
                f"not judged: {GO_MOD}: golangci-lint --enable-only gosec exited 7",
                id="the-gosec-rerun-exits-7",
            ),
            pytest.param(
                True,
                2,
                f"not judged: {GO_MOD}: golangci-lint --enable-only gosec exited 2",
                id="the-gosec-rerun-exits-2",
            ),
        ],
    )
    def test_a_golangci_lint_status_of_7_or_2_makes_lint_not_judged_naming_the_command_and_status(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        rerun: bool,
        status: int,
        line: str,
    ) -> None:
        """The first run or the gosec rerun exits 7 or 2 over the valid module: the check ends not judged.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor, since mise streams its installs to standard error.
            rerun: Whether the call that answers the status is the gosec rerun.
            status: The status golangci-lint answers.
            line: The one line `lint` prints for it.
        """
        repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(repo)
        go_project.assert_toolchain()
        repo.commit()
        monkeypatch.chdir(repo.root)
        _testing.set_environ(monkeypatch, repo.env)
        real = cast("Callable[..., subprocess.CompletedProcess[str]]", subprocess.run)

        def answer(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            """Answer the status for the one golangci-lint call under test; pass every other call through.

            Args:
                args: The command.
                **kwargs: The call's keyword arguments.

            Returns:
                The completed process.
            """
            is_rerun = any(word.startswith("--enable-only") for word in args)
            if Path(args[0]).name == "golangci-lint" and is_rerun == rerun:
                return subprocess.CompletedProcess(args, status, "", "")
            return real(args, **kwargs)

        monkeypatch.setattr(subprocess, "run", answer)

        verdict = check.main()

        printed = capfd.readouterr().out.splitlines()
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}; output:\n{printed}"
        assert line in printed, f"standard output was {printed}"
        assert not any("passed" in text for text in printed), f"a pass was printed: {printed}"


class TestWiring(wiring.GoModule, wiring.MiseWiring, wiring.NothingToJudge, wiring.ToolchainWiring):
    """The shapes every Go check carries, instantiated for `go`.

    Attributes:
        CHECK: The check's name.
        PARTS: The check's parts, in the order its output prints them.
        NOTHING_LINE: The line printed with nothing to judge, none for this check.
        build_valid: The check's builder of its valid repository.
    """

    CHECK = CHECK
    PARTS = PARTS
    NOTHING_LINE = None
    build_valid = staticmethod(fixtures.build_valid)
