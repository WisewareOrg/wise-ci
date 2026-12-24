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


DIGEST = "sha256:" + "ab" * 32
IMAGE_PLACES = {
    "from": ["Dockerfile"],
    "copy-from": ["copy/Dockerfile"],
    "compose": ["compose.yaml", "docker-compose.override.yml"],
    "container": [".github/workflows/container-string.yml", ".github/workflows/container-mapping.yml"],
    "services": [".github/workflows/services.yml"],
    "devcontainer": [".devcontainer/devcontainer.json"],
}


def image_files(reference: str) -> dict[str, str]:
    """Write one tracked file per place of the image rows, each naming one image reference.

    Args:
        reference: The image reference every file names.

    Returns:
        The files' text by path: a `FROM`, a `COPY --from`, two compose files, a workflow `container` as a string and as
        a mapping, a workflow service and a devcontainer.
    """
    workflow = "on: push\njobs:\n  a:\n"
    return {
        "Dockerfile": f"FROM {reference}\n",
        "copy/Dockerfile": f"FROM scratch\nCOPY --from={reference} /x /x\n",
        "compose.yaml": f"services:\n  a:\n    image: {reference}\n",
        "docker-compose.override.yml": f"services:\n  a:\n    image: {reference}\n",
        ".github/workflows/container-string.yml": f"{workflow}    container: {reference}\n",
        ".github/workflows/container-mapping.yml": f"{workflow}    container:\n      image: {reference}\n",
        ".github/workflows/services.yml": f"{workflow}    services:\n      db:\n        image: {reference}\n",
        ".devcontainer/devcontainer.json": f'{{"image": "{reference}"}}\n',
    }


class TestImagePins:
    """`image_pins` over tracked files naming images: the `FROM` reader, its places and the reference's names."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Create the fixture repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.commit()

    def pins(self, language: _toolchain.Language, files: Mapping[str, str | bytes | Untracked]) -> list[Pin]:
        """Seed the files and read the pins of one language's images.

        Args:
            language: The language.
            files: The files to seed, by path.

        Returns:
            The pins, in the order `image_pins` gives them.
        """
        self.repo.seed(dict(files))
        return list(_toolchain.image_pins(self.repo.root, language))

    @pytest.mark.parametrize(
        ("dockerfile", "name", "value"),
        [
            pytest.param("FROM golang:1.26 AS build\n", "golang", "1.26", id="a-tag-and-a-stage-name"),
            pytest.param(
                f"FROM --platform=$BUILDPLATFORM docker.io/library/golang@{DIGEST}\n",
                "docker.io/library/golang",
                DIGEST,
                id="a-platform-flag-and-a-digest",
            ),
            pytest.param("FROM golang:${GO_VERSION}\n", "golang", "${GO_VERSION}", id="a-tag-that-is-a-variable"),
            pytest.param("from golang:1.26\n", "golang", "1.26", id="lower-case"),
            pytest.param(
                "FROM scratch\n\nFROM golang:1.26\n", "golang", "1.26", id="a-blank-line-between-instructions"
            ),
            pytest.param("FROM golang:1.26 \\\n", "golang", "1.26", id="a-last-line-ending-in-a-backslash"),
            pytest.param("FROM \\\n    golang:1.26\n", "golang", "1.26", id="split-over-a-backslash-line"),
            pytest.param("FROM library/golang:1.26\n", "library/golang", "1.26", id="the-library-namespace"),
            pytest.param("ARG BASE=golang:1.26\nFROM ${BASE}\n", "golang", "1.26", id="an-arg-with-a-default"),
        ],
    )
    def test_a_from_naming_golang_is_a_pin(self, dockerfile: str, name: str, value: str) -> None:
        """The reference as the file writes it, less its tag and digest, is the pin's name; the tag is its value.

        Args:
            dockerfile: The Dockerfile's text.
            name: The pin's expected name.
            value: The pin's expected value.
        """
        found = self.pins("go", {"Dockerfile": dockerfile})

        assert found == [Pin("Dockerfile", name, value)], f"image_pins was {found}"

    @pytest.mark.parametrize("path", ["Dockerfile", "build.Dockerfile", "Containerfile", "app/Dockerfile"])
    def test_a_dockerfile_under_each_name_is_read(self, path: str) -> None:
        """`Dockerfile`, `build.Dockerfile`, `Containerfile` and `app/Dockerfile` are read.

        Args:
            path: The file's path.
        """
        found = self.pins("go", {path: "FROM golang:1.26\n"})

        assert found == [Pin(path, "golang", "1.26")], f"image_pins was {found}"

    @pytest.mark.parametrize(
        "dockerfile",
        [
            pytest.param("# FROM golang:1.26\n", id="a-comment"),
            pytest.param("FROM scratch\nRUN echo FROM golang:1.26\n", id="inside-a-run"),
            pytest.param("FROM node:24\n", id="another-image"),
            pytest.param("FROM --platform=linux/amd64\n", id="a-from-holding-only-a-flag"),
            pytest.param("FROM golangci/golangci-lint:v2\n", id="another-image-that-starts-with-golang"),
            pytest.param("ARG BASE=node:24\nFROM ${BASE}\n", id="an-arg-naming-another-image"),
        ],
    )
    def test_a_from_that_does_not_name_golang_is_no_pin(self, dockerfile: str) -> None:
        """A comment, a `RUN` text, another image and an `ARG` naming another image give none.

        Args:
            dockerfile: The Dockerfile's text.
        """
        found = self.pins("go", {"Dockerfile": dockerfile})

        assert found == [], f"image_pins was {found}"

    def test_a_job_that_is_not_a_mapping_names_no_image(self) -> None:
        """A workflow whose job is null holds no container and no service: no pin."""
        found = self.pins("go", {".github/workflows/a.yml": "on: push\njobs:\n  a:\n"})

        assert found == [], f"image_pins was {found}"

    def test_a_dockerfile_dev_and_an_untracked_dockerfile_are_not_read(self) -> None:
        """`Dockerfile.dev` is no Dockerfile name, and an untracked `Dockerfile` is not read."""
        found = self.pins("go", {"Dockerfile.dev": "FROM golang:1.26\n", "Dockerfile": Untracked("FROM golang:1.26\n")})

        assert found == [], f"image_pins was {found}"

    def test_an_arg_with_no_default_before_a_from_that_names_it_is_unreadable(self) -> None:
        """`ARG BASE` then `FROM ${BASE}` raises, naming the Dockerfile and the cause whole."""
        with pytest.raises(Unreadable) as raised:
            self.pins("go", {"Dockerfile": "ARG BASE\nFROM ${BASE}\n"})

        assert (raised.value.path, raised.value.why) == ("Dockerfile", "FROM names ${BASE}, which has no default"), (
            f"raised {raised.value!r}"
        )

    def test_a_dockerfile_that_does_not_decode_is_unreadable(self) -> None:
        """Bytes that are not UTF-8 raise `Unreadable` naming the file."""
        with pytest.raises(Unreadable) as raised:
            self.pins("go", {"Dockerfile": b"FROM golang:1.26\n\xff\xfe"})

        assert (raised.value.path, raised.value.why) == ("Dockerfile", DOES_NOT_PARSE), f"raised {raised.value!r}"

    @pytest.mark.parametrize(
        ("language", "image", "places"),
        [
            pytest.param("go", "golang:1.26", ["from", "copy-from", "compose", "container", "devcontainer"], id="go"),
            pytest.param(
                "python",
                "python:3.13",
                ["from", "copy-from", "compose", "container", "services", "devcontainer"],
                id="python",
            ),
            pytest.param("bash", "bash:5.2", ["from", "compose", "container", "devcontainer"], id="bash"),
            pytest.param("cpp", "gcc:15", ["from", "compose", "container", "devcontainer"], id="cpp-gcc"),
            pytest.param(
                "cpp",
                "mcr.microsoft.com/devcontainers/cpp:1",
                ["compose", "container", "devcontainer"],
                id="cpp-devcontainers-cpp",
            ),
            pytest.param("node", "node:24", ["from", "copy-from", "compose", "container", "devcontainer"], id="node"),
        ],
    )
    def test_a_language_reads_its_image_in_each_of_its_places(
        self, language: _toolchain.Language, image: str, places: list[str]
    ) -> None:
        """One tracked file per place names the image; the language's places each give a pin, the others none.

        Args:
            language: The language.
            image: The language's image reference.
            places: The places the language reads.
        """
        found = self.pins(language, image_files(image))

        expected = sorted(path for place in places for path in IMAGE_PLACES[place])
        assert sorted(pin.path for pin in found) == expected, f"image_pins was {found}"
        name, _, tag = image.partition(":")
        assert {(pin.name, pin.value) for pin in found} == {(name, tag)}, f"image_pins was {found}"

    @pytest.mark.parametrize(
        "dockerfile",
        [
            pytest.param("FROM golang:1.26 AS build\nCOPY --from=build /x /x\n", id="a-stage-declared-earlier"),
            pytest.param("FROM golang:1.26\nFROM scratch\nCOPY --from=0 /x /x\n", id="a-stage-number"),
        ],
    )
    def test_a_copy_from_a_stage_is_no_second_pin(self, dockerfile: str) -> None:
        """`COPY --from=build` and `COPY --from=0` name no image: the `FROM` is the file's one pin.

        Args:
            dockerfile: The Dockerfile's text.
        """
        found = self.pins("go", {"Dockerfile": dockerfile})

        assert found == [Pin("Dockerfile", "golang", "1.26")], f"image_pins was {found}"

    @pytest.mark.parametrize(
        ("language", "reference", "pinned"),
        [
            pytest.param("go", "docker.io/library/golang:1.26", True, id="a-registry-host-and-library"),
            pytest.param("go", "localhost:5000/golang:1.26", True, id="localhost-with-a-port"),
            pytest.param("python", "mcr.microsoft.com/devcontainers/python:3.13", True, id="a-devcontainers-python"),
            pytest.param("python", "ghcr.io/astral-sh/uv:python3.13-bookworm", True, id="a-python-part-in-the-tag"),
            pytest.param("python", "ghcr.io/astral-sh/uv:0.9", False, id="a-tag-with-no-python-part"),
        ],
    )
    def test_a_reference_is_matched_by_its_normalised_name(
        self, language: _toolchain.Language, reference: str, pinned: bool
    ) -> None:
        """A registry host and `library/` are dropped before the name is matched; a tag may name python.

        Args:
            language: The language.
            reference: The `FROM` reference.
            pinned: Whether the reference is a pin of the language.
        """
        found = self.pins(language, {"Dockerfile": f"FROM {reference}\n"})

        assert [pin.path for pin in found] == (["Dockerfile"] if pinned else []), f"image_pins was {found}"

    @pytest.mark.parametrize(
        ("dockerfile", "name", "value"),
        [
            pytest.param("FROM golang:1.26\n", "golang", "1.26", id="a-tag"),
            pytest.param(
                f"FROM docker.io/library/golang@{DIGEST}\n", "docker.io/library/golang", DIGEST, id="a-digest"
            ),
            pytest.param(f"FROM golang:1.26@{DIGEST}\n", "golang", "1.26", id="a-tag-before-a-digest"),
            pytest.param("FROM localhost:5000/golang\n", "localhost:5000/golang", "", id="a-port-is-not-a-tag"),
            pytest.param("ARG BASE=golang:1.26\nFROM ${BASE}\n", "golang", "1.26", id="the-resolved-text"),
        ],
    )
    def test_a_pin_names_the_reference_less_its_tag_and_holds_the_tag_or_digest(
        self, dockerfile: str, name: str, value: str
    ) -> None:
        """`name` is the reference as written without tag and digest; `value` the tag, else the digest, else empty.

        Args:
            dockerfile: The Dockerfile's text.
            name: The pin's expected name.
            value: The pin's expected value.
        """
        found = self.pins("go", {"Dockerfile": dockerfile})

        assert [(pin.name, pin.value) for pin in found] == [(name, value)], f"image_pins was {found}"

    @pytest.mark.parametrize(
        "path", [".devcontainer.json", ".devcontainer/devcontainer.json", ".devcontainer/x/devcontainer.json"]
    )
    def test_a_devcontainer_image_is_read_from_each_of_the_three_file_names(self, path: str) -> None:
        """The `image` of a devcontainer file is a pin, under each of the specification's three locations.

        Args:
            path: The devcontainer file's path.
        """
        found = self.pins("go", {path: '// the image\n{"image": "golang:1.26",}\n'})

        assert found == [Pin(path, "golang", "1.26")], f"image_pins was {found}"

    @pytest.mark.parametrize(
        ("path", "text", "why"),
        [
            pytest.param(
                ".github/workflows/a.yml",
                "on: push\njobs:\n  a:\n    container: ${{ matrix.image }}\n",
                "names an image through an expression",
                id="an-expression",
            ),
            pytest.param(
                "compose.yaml", "services: [unclosed\n", DOES_NOT_PARSE, id="a-compose-file-that-does-not-parse"
            ),
            pytest.param(".devcontainer.json", '{"image": ', DOES_NOT_PARSE, id="a-devcontainer-that-does-not-parse"),
        ],
    )
    def test_an_image_field_that_cannot_be_read_is_unreadable(self, path: str, text: str, why: str) -> None:
        """An expression for an image, and a compose or devcontainer file that does not parse, raise `Unreadable`.

        Args:
            path: The file's path.
            text: The file's text.
            why: The expected cause.
        """
        with pytest.raises(Unreadable) as raised:
            self.pins("go", {path: text})

        assert (raised.value.path, raised.value.why) == (path, why), f"raised {raised.value!r}"


def recipe(line: str) -> dict[str, str]:
    """Write a justfile whose one recipe holds one line.

    Args:
        line: The recipe's line.

    Returns:
        The justfile as a path-to-text mapping.
    """
    return {"justfile": f"build:\n    {line}\n"}


def step(run: str, *, env: str = "") -> dict[str, str]:
    """Write a workflow whose one step runs one command.

    Args:
        run: The step's `run:` text.
        env: Lines placed at the workflow's top level, before `jobs:`.

    Returns:
        The workflow as a path-to-text mapping.
    """
    return {".github/workflows/a.yml": f"on: push\n{env}jobs:\n  a:\n    steps:\n      - run: {run}\n"}


WORKFLOW_PATH = ".github/workflows/a.yml"
UV_PIN = Pin("justfile", "--python", "3.12")
SHORT_PIN = Pin("justfile", "-p", "3.12")


class TestManagers:
    """`managers`: every pin of another manager's file, environment variable or command, sorted, for one language."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Create the fixture repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.commit()

    def managers(self, language: _toolchain.Language, files: Mapping[str, str | bytes | Untracked]) -> tuple[Pin, ...]:
        """Seed the files and read the other managers' pins of one language.

        Args:
            language: The language.
            files: The files to seed, by path.

        Returns:
            The pins `managers` gives.
        """
        self.repo.seed(dict(files))
        return _toolchain.managers(self.repo.root, language)

    @pytest.mark.parametrize(
        ("files", "expected"),
        [
            pytest.param(
                {"Pipfile": '[requires]\npython_version = "3.12"\n'},
                Pin("Pipfile", "python_version", "3.12"),
                id="pipfile-python-version",
            ),
            pytest.param(
                {"Pipfile": '[requires]\npython_full_version = "3.12.1"\n'},
                Pin("Pipfile", "python_full_version", "3.12.1"),
                id="pipfile-python-full-version",
            ),
            pytest.param(
                {"runtime.txt": "python-3.12.1\n"}, Pin("runtime.txt", "runtime.txt", "python-3.12.1"), id="runtime-txt"
            ),
            pytest.param(
                {"environment.yml": "dependencies:\n  - python=3.12\n  - pip\n"},
                Pin("environment.yml", "python", "=3.12"),
                id="environment-yml-equals",
            ),
            pytest.param(
                {"environment.yaml": "dependencies:\n  - python>=3.12\n"},
                Pin("environment.yaml", "python", ">=3.12"),
                id="environment-yaml-at-least",
            ),
            pytest.param(
                {"environment.yml": "dependencies:\n  - python\n"},
                Pin("environment.yml", "python", ""),
                id="environment-yml-with-no-version",
            ),
            pytest.param(
                {"environment.yml": "dependencies:\n  - python=3.12\n  - pip:\n      - requests\n"},
                Pin("environment.yml", "python", "=3.12"),
                id="environment-yml-with-a-pip-mapping-entry",
            ),
            pytest.param(
                {"pyproject.toml": '[tool.poetry.dependencies]\npython = "^3.12"\n'},
                Pin("pyproject.toml", "python", "^3.12"),
                id="poetry",
            ),
            pytest.param(
                {"pyproject.toml": '[tool.pixi.dependencies]\npython = "3.12.*"\n'},
                Pin("pyproject.toml", "python", "3.12.*"),
                id="pixi",
            ),
            pytest.param({".prototools": 'python = "3.12"\n'}, Pin(".prototools", "python", "3.12"), id="prototools"),
            pytest.param(
                {
                    ".devcontainer.json": '{"features": {"ghcr.io/devcontainers/features/python:1": '
                    '{"version": "3.12"}}}\n'
                },
                Pin(".devcontainer.json", "ghcr.io/devcontainers/features/python:1", "3.12"),
                id="devcontainer-python-feature",
            ),
            pytest.param(
                {"mise.toml": '[env]\nUV_PYTHON = "3.12"\n'}, Pin("mise.toml", "UV_PYTHON", "3.12"), id="uv-python"
            ),
            pytest.param(
                {"mise.toml": '[env]\nUV_PYTHON = ""\n'}, Pin("mise.toml", "UV_PYTHON", ""), id="empty-uv-python"
            ),
        ],
    )
    def test_a_python_pin_in_another_managers_file_is_a_pin(self, files: dict[str, str], expected: Pin) -> None:
        """Each of python's files, and `UV_PYTHON` in a mise file's `[env]`, gives its one pin.

        Args:
            files: The files to seed.
            expected: The pin.
        """
        found = self.managers("python", files)

        assert found == (expected,), f"managers was {found}"

    @pytest.mark.parametrize(
        ("files", "expected"),
        [
            pytest.param(recipe("uv sync --python 3.12"), UV_PIN, id="python-flag-and-a-word"),
            pytest.param(recipe("uv sync --python=3.12"), UV_PIN, id="python-flag-with-an-equals"),
            pytest.param(recipe("uv run -p 3.12 pytest"), SHORT_PIN, id="short-flag-and-a-word"),
            pytest.param(recipe("uv run -p=3.12 pytest"), SHORT_PIN, id="short-flag-with-an-equals"),
            pytest.param(recipe("uv run -p3.12 pytest"), SHORT_PIN, id="short-flag-attached"),
            pytest.param(recipe("uvx -p 3.12 ruff"), SHORT_PIN, id="uvx"),
            pytest.param(recipe("uvx -p 3.12"), SHORT_PIN, id="uvx-with-nothing-after-the-flag"),
            pytest.param(recipe("uv tool run --python 3.12 x"), UV_PIN, id="uv-tool-run"),
            pytest.param(
                step("uv sync --python 3.12"), Pin(WORKFLOW_PATH, "--python", "3.12"), id="in-a-workflow-step"
            ),
            pytest.param(
                {"Dockerfile": "FROM scratch\nRUN uv sync --python 3.12\n"},
                Pin("Dockerfile", "--python", "3.12"),
                id="in-a-dockerfile-run",
            ),
        ],
    )
    def test_a_python_flag_of_uv_is_a_pin(self, files: dict[str, str], expected: Pin) -> None:
        """A `--python` or `-p` among uv's own options, in a recipe, a step or a `RUN`, is a pin: flag and version.

        Args:
            files: The files to seed.
            expected: The pin.
        """
        found = self.managers("python", files)

        assert found == (expected,), f"managers was {found}"

    @pytest.mark.parametrize(
        "files",
        [
            pytest.param(recipe("uv run --with x pytest -p xdist"), id="the-flag-belongs-to-pytest"),
            pytest.param(recipe("uvx ruff -p 3"), id="the-flag-belongs-to-the-tool-uvx-runs"),
            pytest.param(recipe("uv tool run pytest -p xdist"), id="the-flag-belongs-to-the-tool-uv-tool-run-runs"),
            pytest.param(recipe("uv run -- python -p 3"), id="the-flag-is-after-the-double-dash"),
            pytest.param(
                recipe("uv --directory x run pytest -p xdist"), id="the-flag-belongs-to-pytest-after-a-global-option"
            ),
            pytest.param(
                {"pyproject.toml": '[project]\nname = "x"\nrequires-python = ">=3.12"\n'},
                id="requires-python-is-a-floor",
            ),
            pytest.param({"Pipfile": Untracked('[requires]\npython_version = "3.12"\n')}, id="an-untracked-pipfile"),
            pytest.param({"build.sh": "#!/usr/bin/env bash\nuv sync -p 3.12\n"}, id="a-shell-file-is-not-read"),
            pytest.param(recipe("uv sync $FLAG"), id="a-word-that-is-not-a-literal"),
            pytest.param(
                {"environment.yml": "dependencies:\n  - python-dateutil=2.9\n"}, id="another-package-named-python-x"
            ),
        ],
    )
    def test_what_is_not_another_managers_python_pin_gives_none(self, files: dict[str, str | Untracked]) -> None:
        """A flag that is not uv's, a floor, an untracked file, a script and a non-literal word give no pin.

        Args:
            files: The files to seed.
        """
        found = self.managers("python", files)

        assert found == (), f"managers was {found}"

    @pytest.mark.parametrize(
        ("language", "files", "expected"),
        [
            pytest.param(
                "python",
                {"Pipfile": "[requires\n"},
                Unreadable("Pipfile", DOES_NOT_PARSE),
                id="a-pipfile-that-does-not-parse",
            ),
            pytest.param(
                "python",
                {"environment.yml": "a: [unclosed\n"},
                Unreadable("environment.yml", DOES_NOT_PARSE),
                id="an-environment-file-that-does-not-parse",
            ),
            pytest.param(
                "python",
                {"justfile": "build:\n    echo a\n    fi\n"},
                Unreadable("justfile:2", DOES_NOT_PARSE),
                id="a-recipe-shfmt-cannot-parse-names-its-first-line",
            ),
            pytest.param(
                "python",
                {WORKFLOW_PATH: "on: [unclosed\n"},
                Unreadable(WORKFLOW_PATH, DOES_NOT_PARSE),
                id="a-tracked-workflow-that-does-not-parse",
            ),
            pytest.param(
                "python",
                {".devcontainer.json": '{"features": '},
                Unreadable(".devcontainer.json", DOES_NOT_PARSE),
                id="a-devcontainer-file-that-does-not-parse",
            ),
            pytest.param(
                "node",
                {"package.json": "{"},
                Unreadable("package.json", DOES_NOT_PARSE),
                id="a-package-json-that-does-not-parse",
            ),
            pytest.param(
                "cpp",
                {"CMakeLists.txt": b"set(CMAKE_CXX_COMPILER g++)\n# \xff\n"},
                Unreadable("CMakeLists.txt", DOES_NOT_PARSE),
                id="a-cmake-file-that-does-not-decode",
            ),
            pytest.param(
                "cpp",
                {"native.ini": "c = gcc\n[binaries]\ncpp = g++\n"},
                Unreadable("native.ini", DOES_NOT_PARSE),
                id="a-meson-file-with-an-entry-before-its-section",
            ),
        ],
    )
    def test_a_file_that_does_not_parse_is_unreadable(
        self, language: _toolchain.Language, files: dict[str, str | bytes], expected: Unreadable
    ) -> None:
        """A manager's file or recipe that does not parse or decode raises `Unreadable`, naming the file.

        Args:
            language: The language read.
            files: The files to seed.
            expected: The `Unreadable` the call raises.
        """
        with pytest.raises(Unreadable) as raised:
            self.managers(language, files)

        assert (raised.value.path, raised.value.why, str(raised.value)) == (
            expected.path,
            expected.why,
            str(expected),
        ), f"raised {raised.value!r}"

    @pytest.mark.parametrize(
        ("files", "expected"),
        [
            pytest.param(
                recipe("GOTOOLCHAIN=go1.26.0 go build ./..."),
                (Pin("justfile", "GOTOOLCHAIN", "go1.26.0"),),
                id="gotoolchain-a-version",
            ),
            pytest.param(
                recipe("GOTOOLCHAIN=$V go build ./..."),
                (Pin("justfile", "GOTOOLCHAIN", ""),),
                id="gotoolchain-not-a-literal",
            ),
            pytest.param(recipe("GOTOOLCHAIN=local go build ./..."), (), id="gotoolchain-local-is-none"),
            pytest.param(recipe("GOROOT=/x go build ./..."), (Pin("justfile", "GOROOT", "/x"),), id="goroot-any-value"),
            pytest.param(
                {"Dockerfile": "FROM scratch\nENV GOTOOLCHAIN=go1.26.0\n"}, (), id="a-dockerfile-env-is-not-read"
            ),
        ],
    )
    def test_gos_environment_forms_are_pins_except_the_literal_local(
        self, files: dict[str, str], expected: tuple[Pin, ...]
    ) -> None:
        """`GOTOOLCHAIN` of any value but `local` and `GOROOT` of any value are pins; a Dockerfile `ENV` is not read.

        Args:
            files: The files to seed.
            expected: The pins.
        """
        found = self.managers("go", files)

        assert found == expected, f"managers was {found}"

    @pytest.mark.parametrize(
        ("line", "name"),
        [
            pytest.param("go1.26.12 download", "go1.26.12", id="a-versioned-wrapper"),
            pytest.param("go1.27rc1 download", "go1.27rc1", id="a-release-candidate-wrapper"),
            pytest.param("go1.26 download", "go1.26", id="a-wrapper-with-no-patch"),
            pytest.param(
                "go install golang.org/dl/go1.26.12@latest",
                "golang.org/dl/go1.26.12@latest",
                id="go-install-of-the-wrapper",
            ),
            pytest.param(
                "go run golang.org/dl/go1.26.12@latest download",
                "golang.org/dl/go1.26.12@latest",
                id="go-run-of-the-wrapper",
            ),
            pytest.param("go get golang.org/dl/go1.26.12", "golang.org/dl/go1.26.12", id="go-get-of-the-wrapper"),
        ],
    )
    def test_a_golang_org_dl_wrapper_is_a_pin_named_by_the_word_that_names_it(self, line: str, name: str) -> None:
        """A first word `go1.26.12` and the like, or a `golang.org/dl/` word of `go install`, `run` or `get`, is a pin.

        Args:
            line: The recipe line.
            name: The pin's expected name, the word as written.
        """
        found = self.managers("go", recipe(line))

        assert found == (Pin("justfile", name, ""),), f"managers was {found}"

    @pytest.mark.parametrize(
        ("files", "expected"),
        [
            pytest.param(
                {"web/package.json": '{"name": "web", "volta": {"node": "24.0.0"}}\n'},
                Pin("web/package.json", "volta.node", "24.0.0"),
                id="volta-node-in-a-nested-package",
            ),
            pytest.param(
                {"web/package.json": '{"name": "web", "volta": {"extends": "../package.json"}}\n'},
                Pin("web/package.json", "volta.extends", "../package.json"),
                id="volta-extends-in-a-nested-package",
            ),
            pytest.param({".prototools": 'node = "24"\n'}, Pin(".prototools", "node", "24"), id="prototools"),
            pytest.param(
                {".prototools": 'node = { version = "24.19.0" }\n'},
                Pin(".prototools", "node", "24.19.0"),
                id="prototools-table-form",
            ),
            pytest.param(
                {".devcontainer.json": '{"features": {"ghcr.io/devcontainers/features/node:1": {"version": "24"}}}\n'},
                Pin(".devcontainer.json", "ghcr.io/devcontainers/features/node:1", "24"),
                id="devcontainer-node-feature",
            ),
        ],
    )
    def test_a_node_pin_in_another_managers_file_is_a_pin(self, files: dict[str, str], expected: Pin) -> None:
        """Volta's `node` and `extends`, a `.prototools` naming `node` and a devcontainer `node` feature are pins.

        Args:
            files: The files to seed.
            expected: The one pin `managers` gives.
        """
        found = self.managers("node", files)

        assert found == (expected,), f"managers was {found}"

    @pytest.mark.parametrize(
        "line",
        [
            pytest.param("go build ./...", id="go-build"),
            pytest.param("go install ./cmd/x", id="go-install-of-a-local-package"),
        ],
    )
    def test_a_go_command_naming_no_wrapper_is_no_pin(self, line: str) -> None:
        """A `go build ./...` and a `go install` of a local package name no `golang.org/dl/` wrapper.

        Args:
            line: The recipe's line.
        """
        found = self.managers("go", recipe(line))

        assert found == (), f"managers was {found}"

    def test_a_devcontainer_go_feature_is_a_pin_named_by_its_key(self) -> None:
        """The `go` feature's key is the pin's name; its value is empty when the feature has no version."""
        files = {".devcontainer.json": '{"features": {"ghcr.io/devcontainers/features/go:1": {}}}\n'}

        found = self.managers("go", files)

        assert found == (Pin(".devcontainer.json", "ghcr.io/devcontainers/features/go:1", ""),), f"managers was {found}"

    @pytest.mark.parametrize(
        ("shell", "expected"),
        [
            pytest.param('["/bin/bash", "-c"]', (Pin("justfile", "set shell", ""),), id="an-absolute-path-to-bash"),
            pytest.param('["bash", "-c"]', (), id="a-bare-bash-is-none"),
            pytest.param('["/usr/bin/env", "bash"]', (), id="env-bash-is-none"),
            pytest.param('["/bin/zsh", "-c"]', (), id="a-path-to-another-shell-is-none"),
        ],
    )
    def test_a_justfiles_set_shell_naming_bash_by_a_path_is_a_pin(self, shell: str, expected: tuple[Pin, ...]) -> None:
        """A tracked justfile's `set shell` whose command holds a `/` and whose basename is `bash` is a pin.

        Args:
            shell: The `set shell` list as just writes it.
            expected: The pins.
        """
        found = self.managers("bash", {"justfile": f"set shell := {shell}\n\nbuild:\n    true\n"})

        assert found == expected, f"managers was {found}"

    @pytest.mark.parametrize(
        ("files", "expected"),
        [
            pytest.param(
                {"mise.toml": '[env]\nUV_PYTHON = "3.12"\n'}, (Pin("mise.toml", "UV_PYTHON", "3.12"),), id="mise-env"
            ),
            pytest.param({"mise.toml": '[env]\n_.file = ".env"\n'}, (), id="a-directive-key-is-skipped"),
            pytest.param(
                step("echo", env="env:\n  UV_PYTHON: 3.12\n"),
                (Pin(WORKFLOW_PATH, "UV_PYTHON", "3.12"),),
                id="workflow-env",
            ),
            pytest.param(
                {
                    WORKFLOW_PATH: "on: push\njobs:\n  a:\n    env:\n      UV_PYTHON: 3.12\n    steps:\n      - run: echo\n"
                },
                (Pin(WORKFLOW_PATH, "UV_PYTHON", "3.12"),),
                id="job-env",
            ),
            pytest.param(
                {
                    WORKFLOW_PATH: (
                        "on: push\njobs:\n  a:\n    steps:\n      - run: echo\n        env:\n          UV_PYTHON: 3.12\n"
                    )
                },
                (Pin(WORKFLOW_PATH, "UV_PYTHON", "3.12"),),
                id="step-env",
            ),
            pytest.param(
                {
                    "action.yml": (
                        "runs:\n  using: composite\n  steps:\n    - run: echo\n      shell: bash\n      env:\n"
                        "        UV_PYTHON: 3.12\n"
                    )
                },
                (Pin("action.yml", "UV_PYTHON", "3.12"),),
                id="composite-action-step-env",
            ),
            pytest.param(
                recipe("UV_PYTHON=3.12 uv sync"),
                (Pin("justfile", "UV_PYTHON", "3.12"),),
                id="a-recipes-prefix-assignment",
            ),
            pytest.param(
                step("UV_PYTHON=3.12 uv sync"),
                (Pin(WORKFLOW_PATH, "UV_PYTHON", "3.12"),),
                id="a-steps-prefix-assignment",
            ),
            pytest.param(
                recipe("export UV_PYTHON=3.12"), (Pin("justfile", "UV_PYTHON", "3.12"),), id="an-export-clause"
            ),
            pytest.param({"Dockerfile": "FROM scratch\nENV UV_PYTHON=3.12\n"}, (), id="a-dockerfile-env-is-not-read"),
        ],
    )
    def test_uv_python_is_read_in_each_place_an_environment_variable_is_set(
        self, files: dict[str, str], expected: tuple[Pin, ...]
    ) -> None:
        """A mise `[env]` key, a workflow, job or step `env:`, a prefix assignment and an `export` clause give a pin.

        Args:
            files: The files to seed.
            expected: The pins.
        """
        found = self.managers("python", files)

        assert found == expected, f"managers was {found}"

    @pytest.mark.parametrize(
        ("files", "expected"),
        [
            *[
                pytest.param(
                    {"environment.yml": f"dependencies:\n  - {package}\n  - pip\n"},
                    Pin("environment.yml", package, ""),
                    id=f"environment-yml-{package}",
                )
                for package in ("gcc", "gxx", "clang", "clangxx", "gcc_linux-64")
            ],
            pytest.param(
                {
                    "CMakePresets.json": (
                        '{"version": 3, "configurePresets": '
                        '[{"name": "d", "cacheVariables": {"CMAKE_CXX_COMPILER": "g++"}}]}\n'
                    )
                },
                Pin("CMakePresets.json", "CMAKE_CXX_COMPILER", "g++"),
                id="preset-cache-variable",
            ),
            pytest.param(
                {
                    "CMakePresets.json": '{"version": 3, "configurePresets": [{"name": "d", "cacheVariables": '
                    '{"CMAKE_CXX_COMPILER": {"type": "FILEPATH", "value": "g++"}}}]}\n'
                },
                Pin("CMakePresets.json", "CMAKE_CXX_COMPILER", "g++"),
                id="preset-cache-variable-with-a-type",
            ),
            pytest.param(
                {
                    "CMakePresets.json": '{"version": 3, "configurePresets": [{"name": "d", "toolchainFile": "x.cmake"}]}\n'
                },
                Pin("CMakePresets.json", "toolchainFile", "x.cmake"),
                id="preset-toolchain-file",
            ),
            pytest.param(
                {
                    "CMakeUserPresets.json": '{"version": 3, "configurePresets": [{"name": "d", "cacheVariables": '
                    '{"CMAKE_C_COMPILER": "gcc"}}]}\n'
                },
                Pin("CMakeUserPresets.json", "CMAKE_C_COMPILER", "gcc"),
                id="user-preset-cache-variable",
            ),
            pytest.param(
                {"CMakeLists.txt": "set(CMAKE_CXX_COMPILER g++)\n"},
                Pin("CMakeLists.txt", "CMAKE_CXX_COMPILER", "g++"),
                id="set-in-cmakelists",
            ),
            pytest.param(
                {"CMakeLists.txt": "SET ( CMAKE_C_COMPILER gcc)\n"},
                Pin("CMakeLists.txt", "CMAKE_C_COMPILER", "gcc"),
                id="set-upper-case-with-spaces",
            ),
            pytest.param(
                {"cmake/tools.cmake": "set(CMAKE_CXX_COMPILER g++)\n"},
                Pin("cmake/tools.cmake", "CMAKE_CXX_COMPILER", "g++"),
                id="set-in-a-cmake-file",
            ),
            pytest.param(
                {"CMakeLists.txt": 'set(CMAKE_CXX_COMPILER "g++")\n'},
                Pin("CMakeLists.txt", "CMAKE_CXX_COMPILER", '"g++"'),
                id="set-with-a-quoted-value-keeps-its-quotes",
            ),
            pytest.param(
                {"CMakeLists.txt": 'set(CMAKE_CXX_COMPILER g++ CACHE STRING "")\n'},
                Pin("CMakeLists.txt", "CMAKE_CXX_COMPILER", "g++"),
                id="set-with-a-cache-clause",
            ),
            pytest.param(
                {"CMakeLists.txt": "set(CMAKE_CXX_COMPILER)\n"},
                Pin("CMakeLists.txt", "CMAKE_CXX_COMPILER", ""),
                id="set-with-no-value",
            ),
        ],
    )
    def test_a_compiler_in_another_managers_file_is_a_cpp_pin(self, files: dict[str, str], expected: Pin) -> None:
        """A compiler package, a preset's compiler variable or toolchain file and a `set` of one each give one pin.

        Args:
            files: The files to seed.
            expected: The pin.
        """
        found = self.managers("cpp", files)

        assert found == (expected,), f"managers was {found}"

    @pytest.mark.parametrize(
        "files",
        [
            pytest.param({"CMakeLists.txt": "# set(CMAKE_CXX_COMPILER g++)\n"}, id="a-commented-set"),
            pytest.param({"CMakeLists.txt": "set(CMAKE_BUILD_TYPE Release)\n"}, id="a-set-of-another-variable"),
            pytest.param({"CMakeLists.txt": Untracked("set(CMAKE_CXX_COMPILER g++)\n")}, id="an-untracked-file"),
        ],
    )
    def test_what_is_not_a_compiler_pin_in_a_cmake_file_gives_none(self, files: dict[str, str | Untracked]) -> None:
        """A `#` line, a `set` of another variable and an untracked file name no compiler.

        Args:
            files: The files to seed.
        """
        found = self.managers("cpp", files)

        assert found == (), f"managers was {found}"

    def test_a_cmake_preset_file_that_does_not_parse_is_unreadable(self) -> None:
        """A `CMakePresets.json` that is not JSON raises `Unreadable` naming it."""
        with pytest.raises(Unreadable) as raised:
            self.managers("cpp", {"CMakePresets.json": "{not json"})

        assert (raised.value.path, raised.value.why) == ("CMakePresets.json", DOES_NOT_PARSE), (
            f"raised {raised.value!r}"
        )

    @pytest.mark.parametrize(
        ("files", "expected"),
        [
            pytest.param({"mise.toml": '[env]\nCC = "gcc"\n'}, Pin("mise.toml", "CC", "gcc"), id="cc-in-a-mise-env"),
            pytest.param({"mise.toml": '[env]\nCXX = "g++"\n'}, Pin("mise.toml", "CXX", "g++"), id="cxx-in-a-mise-env"),
            pytest.param(
                {"mise.toml": '[env]\nCMAKE_CXX_COMPILER = "g++"\n'},
                Pin("mise.toml", "CMAKE_CXX_COMPILER", "g++"),
                id="cmake-compiler-in-a-mise-env",
            ),
            pytest.param(
                {"Dockerfile": "FROM scratch\nENV CC=gcc\n"},
                Pin("Dockerfile", "CC", "gcc"),
                id="a-dockerfile-env-equals",
            ),
            pytest.param(
                {"Dockerfile": "FROM scratch\nENV CXX g++\n"},
                Pin("Dockerfile", "CXX", "g++"),
                id="a-dockerfile-legacy-env",
            ),
        ],
    )
    def test_a_compiler_variable_is_a_cpp_pin_in_each_place_it_is_set(
        self, files: dict[str, str], expected: Pin
    ) -> None:
        """`CC`, `CXX` and `CMAKE_<LANG>_COMPILER` of any value are pins, a Dockerfile `ENV` included.

        Args:
            files: The files to seed.
            expected: The pin.
        """
        found = self.managers("cpp", files)

        assert found == (expected,), f"managers was {found}"

    @pytest.mark.parametrize(
        ("line", "name", "value"),
        [
            pytest.param("cmake -S . -B b -DCMAKE_CXX_COMPILER=g++", "-DCMAKE_CXX_COMPILER", "g++", id="d-compiler"),
            pytest.param(
                "cmake -S . -B b -DCMAKE_C_COMPILER:FILEPATH=gcc",
                "-DCMAKE_C_COMPILER:FILEPATH",
                "gcc",
                id="d-compiler-with-a-type",
            ),
            pytest.param(
                "cmake -S . -B b -D CMAKE_TOOLCHAIN_FILE=x", "CMAKE_TOOLCHAIN_FILE", "x", id="d-as-a-separate-word"
            ),
            pytest.param("cmake -S . -B b --toolchain x", "--toolchain", "x", id="toolchain-with-a-word"),
            pytest.param("cmake -S . -B b --toolchain=x", "--toolchain", "x", id="toolchain-with-an-equals"),
        ],
    )
    def test_a_cmake_compiler_or_toolchain_flag_on_a_command_is_a_pin_named_to_its_equals(
        self, line: str, name: str, value: str
    ) -> None:
        """A `-DCMAKE_<LANG>_COMPILER=`, `-DCMAKE_TOOLCHAIN_FILE=` or `--toolchain` word on a recipe line is a pin.

        Args:
            line: The recipe line.
            name: The pin's expected name.
            value: The pin's expected value.
        """
        found = self.managers("cpp", recipe(line))

        assert found == (Pin("justfile", name, value),), f"managers was {found}"

    def test_a_cmake_flag_that_names_no_compiler_is_no_pin(self) -> None:
        """`-DCMAKE_BUILD_TYPE=Release` is not a compiler."""
        found = self.managers("cpp", recipe("cmake -S . -B b -DCMAKE_BUILD_TYPE=Release"))

        assert found == (), f"managers was {found}"

    @pytest.mark.parametrize(
        ("files", "expected"),
        [
            pytest.param({"Makefile": "CC = gcc\n"}, Pin("Makefile", "CC", "gcc"), id="makefile-cc"),
            pytest.param({"Makefile": "override CXX := g++\n"}, Pin("Makefile", "CXX", "g++"), id="makefile-override"),
            pytest.param({"Makefile": "export CC ?= x\n"}, Pin("Makefile", "CC", "x"), id="makefile-export"),
            pytest.param({"x.mk": "CXX += -g\n"}, Pin("x.mk", "CXX", "-g"), id="mk-file-append"),
            pytest.param(
                {"native.ini": "[binaries]\nc = 'gcc'\n"}, Pin("native.ini", "c", "'gcc'"), id="meson-binaries"
            ),
            pytest.param(
                {"profiles/default": "[settings]\ncompiler=gcc\n"},
                Pin("profiles/default", "compiler", "gcc"),
                id="conan-compiler",
            ),
            pytest.param(
                {"profiles/default": "[settings]\ncompiler.version=16\n"},
                Pin("profiles/default", "compiler.version", "16"),
                id="conan-compiler-version",
            ),
            pytest.param(
                {".bazelrc": "build --action_env=CC=gcc\n"}, Pin(".bazelrc", "CC", "gcc"), id="bazelrc-action-env"
            ),
            pytest.param(
                {"ci/x.bazelrc": "build --action_env=CC=gcc\n"},
                Pin("ci/x.bazelrc", "CC", "gcc"),
                id="a-named-bazelrc-action-env",
            ),
        ],
    )
    def test_a_compiler_in_a_build_system_file_is_a_cpp_pin(self, files: dict[str, str], expected: Pin) -> None:
        """A Makefile's `CC` or `CXX`, a Meson `[binaries]` entry, a Conan compiler setting and a `.bazelrc` action env.

        Args:
            files: The files to seed.
            expected: The pin.
        """
        found = self.managers("cpp", files)

        assert found == (expected,), f"managers was {found}"

    @pytest.mark.parametrize(
        ("files", "expected"),
        [
            pytest.param(
                {
                    "runtime.txt": "python-3.12.1\n",
                    "Pipfile": '[requires]\npython_version = "3.12"\npython_full_version = "3.12.1"\n',
                },
                (
                    Pin("Pipfile", "python_full_version", "3.12.1"),
                    Pin("Pipfile", "python_version", "3.12"),
                    Pin("runtime.txt", "runtime.txt", "python-3.12.1"),
                ),
                id="in-path-then-name-order-not-the-order-found",
            ),
            pytest.param(
                {
                    WORKFLOW_PATH: 'on: push\njobs:\n  a:\n    env:\n      UV_PYTHON: "3.12"\n    steps:\n'
                    '      - run: echo\n        env:\n          UV_PYTHON: "3.12"\n'
                },
                (Pin(WORKFLOW_PATH, "UV_PYTHON", "3.12"), Pin(WORKFLOW_PATH, "UV_PYTHON", "3.12")),
                id="equal-pins-are-both-kept",
            ),
        ],
    )
    def test_the_pins_come_sorted_with_duplicates_kept(self, files: dict[str, str], expected: tuple[Pin, ...]) -> None:
        """`managers` gives `tuple(sorted(pins))` by `Pin`'s fields, and drops no equal pin.

        Args:
            files: The files to seed.
            expected: The pins, written in sorted order.
        """
        found = self.managers("python", files)

        assert found == expected, f"managers was {found}"


class TestSecondPin:
    """`second_pin`: the one line every part prints for a pin that is not the one."""

    @pytest.mark.parametrize(
        ("pin", "line"),
        [
            pytest.param(Pin("Dockerfile", "golang", "1.26"), "Dockerfile: golang 1.26: a second pin", id="a-value"),
            pytest.param(Pin("Dockerfile", "golang", ""), "Dockerfile: golang: a second pin", id="no-value"),
        ],
    )
    def test_the_line_names_the_file_the_name_and_the_value_when_there_is_one(self, pin: Pin, line: str) -> None:
        """An empty value drops the value and its space.

        Args:
            pin: The pin.
            line: The expected line.
        """
        found = _toolchain.second_pin(pin)

        assert found == line, f"second_pin was {found!r}"
