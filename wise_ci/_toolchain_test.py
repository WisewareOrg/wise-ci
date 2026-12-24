"""Specifies the pin readers of LANG-3: mise's files, `.tool-versions`, mise's own names and the root file."""

from collections.abc import Mapping
from pathlib import Path

import pytest

import wise_ci
from wise_ci import _mise, _testing, _toolchain
from wise_ci._testing.repo import FixtureRepo, Untracked
from wise_ci._toolchain import Pin, Unreadable

VERSION = "3.13.2"
PYTHON = frozenset({"core:python"})
DOES_NOT_PARSE = "does not parse"

# What mise's registry says each key names, written from mise's documentation (mise 2026.12.5); a key it does not
# know names itself. The unit rows run `backend` as this mapping; `TestBackend` asks the real mise the same keys.
BACKENDS = {
    "nodejs": "core:node",
    "core:nodejs": "core:node",
    "node": "core:node",
    "golang": "core:go",
    "go": "core:go",
    "core:go": "core:go",
    "python": "core:python",
    "bash": "bash",
    "nobody": "nobody",
}

PYTHON_TOOL = f'[tools]\npython = "{VERSION}"\n'
MISE_LOCATIONS = [
    *("mise.local.toml", "mise.toml", "mise/config.toml", "mise/conf.d/a/mise.toml", "mise/conf.d/a.toml"),
    *(".mise/config.toml", ".mise/conf.d/a/mise.toml", ".mise/conf.d/a.toml", ".config/mise.toml"),
    *(".config/mise/mise.toml", ".config/mise/config.toml", ".config/mise/conf.d/a/mise.toml"),
    ".config/mise/conf.d/a.toml",
    *(".mise.toml", ".mise.local.toml"),
    *("mise/config.local.toml", ".mise/config.local.toml", ".config/mise/config.local.toml"),
    *(".config/mise.local.toml", ".config/mise/mise.local.toml", "mise/conf.d/a/mise.local.toml"),
    *("mise.dev.toml", "mise.dev.local.toml", "mise/config.dev.toml", "mise/config.dev.local.toml"),
    *(".mise/config.dev.toml", ".config/mise.dev.toml", "mise/conf.d/tools.development.toml"),
    *(".mise.dev.toml", ".config/mise/config.dev.toml", "mise/conf.d/a/mise.dev.toml"),
    "mise.linux.toml",
    *("app/mise.toml", "app/.config/mise/conf.d/a.toml"),
]
NOT_MISE_FILES = ["mise/conf.d/.a.toml", "config.toml", ".config/config.toml", "mise/conf.d/a/b.toml"]
VARIABLES = [
    "MISE_OVERRIDE_CONFIG_FILENAMES",
    "MISE_DEFAULT_CONFIG_FILENAME",
    "MISE_DEFAULT_TOOL_VERSIONS_FILENAME",
    "MISE_CONFIG_FILE",
]


class TestMisePins:
    """`mise_pins` over a committed fixture repository, with `backend` answering from `BACKENDS`."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Build the committed fixture repository and answer `backend` from the mapping.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.commit()
        monkeypatch.setattr(_toolchain, "backend", lambda key: BACKENDS.get(key, key))

    def pins(self, files: Mapping[str, str | bytes], names: frozenset[str] = PYTHON) -> tuple[Pin, ...]:
        """Track the files and read their pins.

        Args:
            files: Each file's path and content.
            names: The backends the pins must name.

        Returns:
            What `mise_pins` returned.
        """
        self.repo.seed(files)
        return _toolchain.mise_pins(self.repo.root, names)

    @pytest.mark.parametrize("path", MISE_LOCATIONS)
    def test_a_tool_pinned_at_a_mise_location_is_a_pin_naming_the_file(self, path: str) -> None:
        """Every location mise reads yields the pin, at the file's own path.

        Args:
            path: A location mise documents or reads in its source.
        """
        found = self.pins({path: PYTHON_TOOL})

        assert found == (Pin(path, "python", VERSION),), f"mise_pins returned {found}"

    @pytest.mark.parametrize("path", NOT_MISE_FILES)
    def test_a_toml_file_mise_does_not_read_is_no_pin(self, path: str) -> None:
        """A TOML file outside mise's locations is not read, so the matcher is not "any TOML file".

        Args:
            path: A path mise does not treat as configuration.
        """
        found = self.pins({path: PYTHON_TOOL})

        assert found == (), f"mise_pins returned {found}"

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param("python 3.12.1\n", [("python", "3.12.1")], id="a-line"),
            pytest.param("core:python 3.12.1\n", [("core:python", "3.12.1")], id="a-backend-name"),
            pytest.param("python 3.12.1 3.11.9\n", [("python", "3.12.1"), ("python", "3.11.9")], id="two-versions"),
            pytest.param("  python 3.12.1\n", [("python", "3.12.1")], id="indented"),
            pytest.param("python: 3.12.1\n", [("python", "3.12.1")], id="a-trailing-colon"),
            pytest.param("﻿python 3.12.1\n", [("python", "3.12.1")], id="a-leading-byte-order-mark"),
            pytest.param("nodejs 22.0.0\n", [], id="another-tool"),
            pytest.param("# python 3.12.1\n", [], id="a-comment-line"),
            pytest.param("nodejs 22.0.0 # python 3.12.1\n", [], id="a-trailing-comment"),
            pytest.param("pythonx 3.12.1\n", [], id="a-longer-name"),
        ],
    )
    def test_a_tool_versions_line_is_a_pin_per_version(self, text: str, expected: list[tuple[str, str]]) -> None:
        """A `.tool-versions` line gives one pin per version, as mise reads it.

        Args:
            text: The file's content.
            expected: Each pin's name and value.
        """
        found = self.pins({".tool-versions": text})

        assert found == tuple(Pin(".tool-versions", name, value) for name, value in expected), f"mise_pins: {found}"

    def test_wise_cis_own_checkout_names_no_variable_that_moves_mise_files(self) -> None:
        """The search leaves out the running package's own directory, so reading wise-ci's checkout is not refused."""
        checkout = Path(wise_ci.__file__).resolve().parents[1]

        found = _toolchain.mise_pins(checkout, frozenset({"core:nothing"}))

        assert found == (), f"mise_pins returned {found}"

    def test_a_nested_tool_versions_file_is_named_by_its_path(self) -> None:
        """A nested `.tool-versions` yields a pin naming its own path."""
        found = self.pins({"app/.tool-versions": "python 3.12.1\n"})

        assert found == (Pin("app/.tool-versions", "python", "3.12.1"),), f"mise_pins returned {found}"

    @pytest.mark.parametrize(
        ("path", "content"),
        [
            pytest.param("mise.toml", "[tools\n", id="a-mise-file-that-is-not-toml"),
            pytest.param("mise.toml", 'tools = "x"\n', id="a-tools-key-that-is-not-a-table"),
            pytest.param(".tool-versions", b"\xff", id="a-tool-versions-file-that-is-not-utf-8"),
        ],
    )
    def test_a_file_that_cannot_be_read_is_unreadable_naming_it(self, path: str, content: str | bytes) -> None:
        """A mise file that is not TOML and a `.tool-versions` that is not UTF-8 raise `Unreadable` for that file.

        Args:
            path: The file's path.
            content: The file's content.
        """
        with pytest.raises(Unreadable) as unreadable:
            self.pins({path: content})

        assert (unreadable.value.path, unreadable.value.why) == (path, DOES_NOT_PARSE), f"raised {unreadable.value!r}"

    @pytest.mark.parametrize(
        ("text", "names", "expected"),
        [
            pytest.param(
                '[tools]\ngo = ["1.26.12", "1.25.9"]\n',
                frozenset({"core:go"}),
                [("go", "1.26.12"), ("go", "1.25.9")],
                id="a-list-is-a-pin-per-element",
            ),
            pytest.param(
                '[tools]\ngo = { version = "1.26.12", os = ["linux"] }\n',
                frozenset({"core:go"}),
                [("go", "1.26.12")],
                id="a-table-is-its-version",
            ),
            pytest.param("[tools]\ngo = 126\n", frozenset({"core:go"}), [("go", "126")], id="an-integer-is-its-text"),
            pytest.param(
                '[tools]\nnodejs = "24.19.0"\n',
                frozenset({"core:node"}),
                [("nodejs", "24.19.0")],
                id="an-alias-is-the-tool-it-names",
            ),
        ],
    )
    def test_an_entrys_value_forms_are_pins(
        self, text: str, names: frozenset[str], expected: list[tuple[str, str]]
    ) -> None:
        """A list, a table, an integer and an alias key each give the pins the entry holds.

        Args:
            text: The mise file's content.
            names: The backends the pins must name.
            expected: Each pin's name and value.
        """
        found = self.pins({"mise.toml": text}, names)

        assert found == tuple(Pin("mise.toml", name, value) for name, value in expected), f"mise_pins returned {found}"

    @pytest.mark.parametrize("variable", VARIABLES)
    def test_a_tracked_file_naming_a_mise_file_name_variable_makes_the_pins_unreadable(self, variable: str) -> None:
        """A tracked text file naming a variable that moves mise's files makes the read not judged, naming the file.

        Args:
            variable: One of the four variables.
        """
        with pytest.raises(Unreadable) as unreadable:
            self.pins({"mise.toml": PYTHON_TOOL, "docs/setup.md": f"export {variable}=other.toml\n"})

        why = f"names {variable}, so mise may read a pin from a file no reader sees"
        assert (unreadable.value.path, unreadable.value.why) == ("docs/setup.md", why), f"raised {unreadable.value!r}"

    @pytest.mark.parametrize(
        ("files", "left_untracked"),
        [
            pytest.param({"docs/setup.md": "export MISE_ENV=ci\n"}, {}, id="a-tracked-file-naming-mise-env"),
            pytest.param(
                {}, {"docs/setup.md": "export MISE_CONFIG_FILE=x\n"}, id="an-untracked-file-naming-a-variable"
            ),
        ],
    )
    def test_other_files_are_judged_as_before(self, files: dict[str, str], left_untracked: dict[str, str]) -> None:
        """A file naming `MISE_ENV`, and an untracked file naming a variable, leave the pins read as before.

        Args:
            files: Tracked files beside the mise file.
            left_untracked: Files written without tracking them.
        """
        for path, text in left_untracked.items():
            (self.repo.root / path).parent.mkdir(parents=True, exist_ok=True)
            (self.repo.root / path).write_text(text)

        found = self.pins({"mise.toml": PYTHON_TOOL, **files})

        assert found == (Pin("mise.toml", "python", VERSION),), f"mise_pins returned {found}"


class TestUnreadable:
    """`Unreadable` printed as the not-judged line a part shows."""

    @pytest.mark.parametrize(
        ("path", "why", "line"),
        [
            pytest.param("a.toml", "does not parse", "not judged: a.toml: does not parse", id="a-file"),
            pytest.param(None, "mise is not on PATH", "not judged: mise is not on PATH", id="no-file"),
        ],
    )
    def test_an_unreadable_prints_as_a_not_judged_line(self, path: str | None, why: str, line: str) -> None:
        """A file's path leads the cause; with no file the cause stands alone.

        Args:
            path: The file's path, or None.
            why: The cause.
            line: The line it prints as.
        """
        assert str(Unreadable(path, why)) == line, f"{Unreadable(path, why)!s} was not {line!r}"


class TestIsRoot:
    """`is_root` over paths alone."""

    @pytest.mark.parametrize(
        ("path", "root"),
        [
            *((path, True) for path in ("mise.toml", ".mise.toml", "mise.local.toml", "mise/config.toml")),
            *((path, True) for path in (".config/mise/conf.d/a.toml", ".config/mise.toml")),
            *((path, False) for path in ("app/mise.toml", ".tool-versions", "app/.config/mise.toml")),
        ],
    )
    def test_a_mise_toml_file_at_the_repository_root_is_a_root_file(self, path: str, root: bool) -> None:
        """A mise TOML path at the root is a root file; a nested path and `.tool-versions` are not.

        Args:
            path: The tracked path.
            root: Whether it is a root file.
        """
        assert _toolchain.is_root(path) is root, f"is_root({path!r}) was not {root}"


class TestBackend:
    """`backend` against the real mise."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
        """Keep the case's files in its temporary directory and start there.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
        """
        self.tmp_path = tmp_path
        self.monkeypatch = monkeypatch
        monkeypatch.chdir(tmp_path)

    @pytest.mark.parametrize(("key", "backend"), BACKENDS.items())
    def test_a_key_resolves_to_the_backend_mise_gives_it(self, key: str, backend: str) -> None:
        """Each key of the shared mapping resolves as the mapping says, a key mise does not know naming itself.

        Args:
            key: A `[tools]` key.
            backend: The backend it names.
        """
        found = _toolchain.backend(key)

        assert found == backend, f"backend({key!r}) was {found!r}, expected {backend!r}"

    def test_without_mise_on_the_path_the_read_is_unreadable(self) -> None:
        """With no `mise` on `PATH` the read raises `Unreadable` with no file and the cause."""
        self.monkeypatch.setenv("PATH", _testing.isolated_path(self.tmp_path / "bin", ["git"]))

        with pytest.raises(Unreadable) as unreadable:
            _toolchain.backend("python")

        assert (unreadable.value.path, unreadable.value.why) == (None, "mise is not on PATH"), (
            f"raised {unreadable.value!r}"
        )

    def test_a_mise_exiting_with_an_unexpected_status_is_unreadable_naming_it(self) -> None:
        """A mock mise exiting 3 with text that is no registry answer raises `Unreadable` naming the status."""
        mise = self.tmp_path / "bin" / "mise"
        mise.parent.mkdir()
        mise.write_text("#!/bin/sh\necho 'something else broke' >&2\nexit 3\n")
        mise.chmod(0o755)
        self.monkeypatch.setenv("PATH", str(mise.parent))

        with pytest.raises(Unreadable) as unreadable:
            _toolchain.backend("x")

        assert (unreadable.value.path, unreadable.value.why) == (None, "mise tool x --backend exited 3"), (
            f"raised {unreadable.value!r}"
        )

    def test_the_callers_directory_is_not_read(self) -> None:
        """A `mise.toml` in the caller's directory whose `[env]` runs a command leaves no marker."""
        marker = self.tmp_path / "marker"
        (self.tmp_path / "mise.toml").write_text(f"[env]\nX = \"{{{{ exec(command='touch {marker}') }}}}\"\n")

        _toolchain.backend("python")

        assert not marker.exists(), "mise read the caller's mise.toml"

    def test_mise_runs_under_the_allowlisted_environment_from_a_directory_apart(self) -> None:
        """The call's environment is `_mise.environment()` and its directory is not the caller's."""
        children = _testing.record_children(self.monkeypatch)

        _toolchain.backend("python")

        assert [child.env for child in children] == [_mise.environment()], f"children were {children}"
        assert children[0].cwd is not None, "the call named no working directory"
        assert not children[0].cwd.resolve().is_relative_to(self.tmp_path.resolve()), f"cwd was {children[0].cwd}"


GO = frozenset({"core:go", "go"})
EXACT = "1.26.12"
NO_PIN = "no pin of core:go, go in a root mise file"


class TestOnePin:
    """`one_pin` over constructed pins: one exact pin in a root mise file, every other pin a second pin."""

    @pytest.mark.parametrize(
        ("pins", "others", "expected"),
        [
            pytest.param([Pin("mise.toml", "go", EXACT)], [], [], id="one-root-exact-pin"),
            pytest.param([], [], [NO_PIN], id="no-pins"),
            pytest.param([Pin("mise.toml", "go", "1.26")], [], ["mise.toml: go 1.26: not an exact X.Y.Z"], id="1.26"),
            pytest.param(
                [Pin("mise.toml", "go", "v1.26.12")], [], ["mise.toml: go v1.26.12: not an exact X.Y.Z"], id="v-prefix"
            ),
            pytest.param(
                [Pin("mise.toml", "go", "1.26.12.1")],
                [],
                ["mise.toml: go 1.26.12.1: not an exact X.Y.Z"],
                id="four-parts",
            ),
            pytest.param(
                [Pin("mise.toml", "go", "latest")], [], ["mise.toml: go latest: not an exact X.Y.Z"], id="latest"
            ),
            pytest.param(
                [Pin("mise.toml", "go", EXACT), Pin("app/mise.toml", "go", EXACT)],
                [],
                [f"app/mise.toml: go {EXACT}: a second pin"],
                id="a-nested-mise-pin",
            ),
            pytest.param(
                [Pin("mise.toml", "go", EXACT), Pin(".mise.toml", "go", EXACT)],
                [],
                [f"mise.toml: go {EXACT}: a second pin"],
                id="two-root-files-the-first-in-path-order-is-the-pin",
            ),
            pytest.param(
                [Pin("mise.toml", "go", EXACT), Pin(".tool-versions", "go", EXACT)],
                [],
                [f".tool-versions: go {EXACT}: a second pin"],
                id="a-tool-versions-pin",
            ),
            pytest.param(
                [Pin("app/mise.toml", "go", EXACT)],
                [],
                [NO_PIN, f"app/mise.toml: go {EXACT}: a second pin"],
                id="only-a-nested-pin",
            ),
            pytest.param(
                [Pin("mise.toml", "go", EXACT)],
                [Pin("Dockerfile", "golang", "1.26")],
                ["Dockerfile: golang 1.26: a second pin"],
                id="an-image-pin",
            ),
            pytest.param(
                [Pin("mise.toml", "go", EXACT), Pin("mise.toml", "go", "1.25.9")],
                [],
                ["mise.toml: go 1.25.9: a second pin"],
                id="two-versions-of-one-entry",
            ),
        ],
    )
    def test_each_failure_is_one_whole_line(self, pins: list[Pin], others: list[Pin], expected: list[str]) -> None:
        """The lines are the failures of the pins, whatever their order.

        Args:
            pins: What `mise_pins` returned.
            others: Every other reader's pins.
            expected: The lines `one_pin` returns.
        """
        found = _toolchain.one_pin(pins, others, GO)

        assert sorted(found) == sorted(expected), f"one_pin was {found}, expected {expected}"

    def test_two_spellings_of_one_tool_in_one_root_file_are_a_second_pin(self, tmp_path: Path) -> None:
        """`node` and `nodejs` in one root file, through `mise_pins`: the key as written names the second.

        Args:
            tmp_path: The case's temporary directory.
        """
        repo = FixtureRepo(tmp_path / "repo")
        repo.commit()
        repo.seed({"mise.toml": '[tools]\nnode = "24.22.3"\nnodejs = "24.22.3"\n'})
        names = frozenset({"core:node"})

        found = _toolchain.one_pin(_toolchain.mise_pins(repo.root, names), [], names)

        assert found == ("mise.toml: nodejs 24.22.3: a second pin",), f"one_pin was {found}"

    def test_an_environment_pin_beside_a_tools_pin_is_a_second_pin(self, tmp_path: Path) -> None:
        """A root `mise.toml` pinning `go` and naming `GOTOOLCHAIN` in `[env]`: only the `[env]` entry fails.

        Args:
            tmp_path: The case's temporary directory.
        """
        repo = FixtureRepo(tmp_path / "repo")
        repo.commit()
        repo.seed({"mise.toml": f'[tools]\ngo = "{EXACT}"\n[env]\nGOTOOLCHAIN = "go1.26.0"\n'})

        found = _toolchain.one_pin(_toolchain.mise_pins(repo.root, GO), _toolchain.managers(repo.root, "go"), GO)

        assert found == ("mise.toml: GOTOOLCHAIN go1.26.0: a second pin",), f"one_pin was {found}"


def setup_step(action: str, **inputs: object) -> str:
    """Write a workflow with one step using an action.

    Args:
        action: The step's `uses`.
        **inputs: The step's `with` mapping.

    Returns:
        The workflow's YAML text.
    """
    lines = ["on: push", "jobs:", "  a:", "    steps:", f"      - uses: {action}"]
    if inputs:
        lines.append("        with:")
        lines.extend(f"          {key}: {value}" for key, value in inputs.items())
    return "\n".join(lines) + "\n"


class TestSetupPins:
    """`setup_pins` over the files `_workflows.step_files` lists."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Create the fixture repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.commit()

    @pytest.mark.parametrize(
        ("path", "text", "expected"),
        [
            pytest.param(
                ".github/workflows/a.yml",
                setup_step("actions/setup-go@v5", **{"go-version": "1.26.12"}),
                Pin(".github/workflows/a.yml", "go-version", "1.26.12"),
                id="a-literal",
            ),
            pytest.param(
                ".github/workflows/a.yml",
                setup_step("actions/setup-go@v5", **{"go-version": 1.26}),
                Pin(".github/workflows/a.yml", "go-version", "1.26"),
                id="a-yaml-number",
            ),
            pytest.param(
                ".github/workflows/a.yml",
                setup_step("actions/setup-go@v5", **{"go-version-file": "go.mod"}),
                Pin(".github/workflows/a.yml", "go-version-file", "go.mod"),
                id="a-version-file",
            ),
            pytest.param(
                ".github/workflows/a.yml",
                setup_step("actions/setup-go@v5", **{"go-version": "${{ matrix.go }}"}),
                Pin(".github/workflows/a.yml", "go-version", "${{ matrix.go }}"),
                id="an-expression",
            ),
            pytest.param(
                "action.yml",
                "runs:\n  using: composite\n  steps:\n    - uses: actions/setup-go@v5\n      with:\n"
                "        go-version: 1.26.12\n",
                Pin("action.yml", "go-version", "1.26.12"),
                id="a-composite-action",
            ),
            pytest.param(
                "workflow-templates/x.yml",
                setup_step("actions/setup-go@v5", **{"go-version": "1.26.12"}),
                Pin("workflow-templates/x.yml", "go-version", "1.26.12"),
                id="a-workflow-template",
            ),
            pytest.param(
                "a/action.yaml",
                "runs:\n  using: composite\n  steps:\n    - uses: actions/setup-go@v5\n      with:\n"
                "        go-version: 1.26.12\n",
                Pin("a/action.yaml", "go-version", "1.26.12"),
                id="a-nested-action",
            ),
        ],
    )
    def test_a_step_using_the_action_with_a_key_is_a_pin(self, path: str, text: str, expected: Pin) -> None:
        """Each file kind the step files list yields the step's input as a pin, whatever its value.

        Args:
            path: The file's path.
            text: The file's text.
            expected: The one pin.
        """
        self.repo.seed({path: text})

        found = _toolchain.setup_pins(self.repo.root, "actions/setup-go", {"go-version", "go-version-file"})

        assert found == (expected,), f"setup_pins was {found}"

    @pytest.mark.parametrize(
        ("path", "text", "tracked"),
        [
            pytest.param(".github/workflows/a.yml", setup_step("actions/setup-go@v5"), True, id="neither-key"),
            pytest.param(
                ".github/workflows/a.yml",
                setup_step("actions/setup-golang@v1", **{"go-version": "1.26.12"}),
                True,
                id="another-action",
            ),
            pytest.param(
                ".github/workflows/a.yml",
                setup_step("actions/setup-go@v5", **{"go-version": "1.26.12"}),
                False,
                id="untracked",
            ),
        ],
    )
    def test_a_step_that_is_not_the_action_with_a_key_is_no_pin(self, path: str, text: str, tracked: bool) -> None:
        """A setup step with neither key, another action and an untracked workflow yield none.

        Args:
            path: The file's path.
            text: The file's text.
            tracked: Whether the file is tracked.
        """
        self.repo.seed({path: text if tracked else Untracked(text)})

        found = _toolchain.setup_pins(self.repo.root, "actions/setup-go", {"go-version", "go-version-file"})

        assert found == (), f"setup_pins was {found}"

    def test_a_step_file_that_does_not_load_is_unreadable_naming_it(self) -> None:
        """A tracked workflow that is not YAML makes the read raise `Unreadable` for it."""
        self.repo.seed({".github/workflows/a.yml": "a: [unclosed\n"})

        with pytest.raises(Unreadable) as raised:
            _toolchain.setup_pins(self.repo.root, "actions/setup-go", {"go-version"})

        assert (raised.value.path, raised.value.why) == (".github/workflows/a.yml", DOES_NOT_PARSE), (
            f"raised {raised.value!r}"
        )


class TestJsonc:
    """`jsonc`: JSON with comments and trailing commas, as the devcontainer specification reads it."""

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param('{"a": 1} // trailing\n', {"a": 1}, id="a-line-comment"),
            pytest.param('{/* inline */ "a": 1}', {"a": 1}, id="a-block-comment"),
            pytest.param('{"a": [1, 2,],}', {"a": [1, 2]}, id="trailing-commas"),
            pytest.param('{"a": "http://x/*y*/"}', {"a": "http://x/*y*/"}, id="comment-markers-inside-a-string"),
        ],
    )
    def test_comments_and_trailing_commas_are_removed_outside_strings(self, text: str, expected: object) -> None:
        """What is read is the JSON the text means; a marker inside a string stays.

        Args:
            text: The JSON-with-comments text.
            expected: The parsed value.
        """
        found = _toolchain.jsonc(text)

        assert found == expected, f"jsonc was {found}, expected {expected}"
