"""Specifies `typescript`: the Node toolchain is pinned once, one Prettier floor holds, and the shipped tools judge every project.

The parts run in the order `toolchain`, `floor`, `install`, `format`, `lint`, `types`, `svelte`, `line length`,
`utf-8` and `exports`, each under a `typescript: <name>` header. Every shipped tool runs once per project from the
project's directory under the shipped settings, so a tool's own finding is read by its marker (a rule ID, a diagnostic
code, a diff header) beside the file's path, and a line wise-ci prints is read whole. The seed tree holds every seed that
changes one file or one project, each in its own file or project, and is launched once; a row that changes the
environment, a repository file or the tracked set at the root has its own launch.
"""

import json
import re
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import cast

import pytest

from wise_ci import _testing
from wise_ci._runner import Verdict
from wise_ci._testing import typescript_project, wiring
from wise_ci._testing.repo import FixtureRepo, Run
from wise_ci.typescript import check, fixtures

CHECK = "typescript"
PARTS = ("toolchain", "floor", "install", "format", "lint", "types", "svelte", "line length", "utf-8", "exports")
SRC = typescript_project.DIRECTORY
WORKFLOW = ".github/workflows/ci.yml"
NO_PIN_LINE = "no pin of core:node in a root mise file"
BASE_TSCONFIG = {
    "compilerOptions": {
        "target": "ES2022",
        "module": "ESNext",
        "moduleResolution": "bundler",
        "lib": ["ES2022", "DOM"],
        "strict": True,
        "skipLibCheck": True,
        "noEmit": True,
    },
    "include": ["src"],
}


def project(directory: str, files: Mapping[str, str], tsconfig: Mapping[str, object] | None = None) -> dict[str, str]:
    """Write the files of one seed project: no dependency, an empty lock and a `tsconfig.json`.

    Args:
        directory: The project's directory under the repository root.
        files: The project's own files, by path under the directory.
        tsconfig: The project's `tsconfig.json` data, the shared one when None.

    Returns:
        Every file of the project by repository path.
    """
    name = directory.replace("/", "-")
    written = {
        f"{directory}/package.json": json.dumps({"name": name, "version": "0.0.0", "private": True}) + "\n",
        f"{directory}/package-lock.json": json.dumps(
            {
                "name": name,
                "version": "0.0.0",
                "lockfileVersion": 3,
                "requires": True,
                "packages": {"": {"name": name, "version": "0.0.0"}},
            }
        )
        + "\n",
        f"{directory}/tsconfig.json": json.dumps(tsconfig or BASE_TSCONFIG, indent=2) + "\n",
    }
    written.update({f"{directory}/{path}": text for path, text in files.items()})
    return written


def workflow(body: str) -> str:
    """Write an Actions workflow of one job whose steps hold what a row needs.

    Args:
        body: The workflow's lines after its `on:` key, at the top level.

    Returns:
        The file's text.
    """
    return f"name: ci\non: push\n{body}"


SETUP_NODE = workflow(
    "jobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/setup-node@v4\n"
    '        with:\n          node-version: "24.0.0"\n'
)
TOOLCHAIN_ROWS = [
    pytest.param(".nvmrc", "24.0.0\n", ".nvmrc: .nvmrc 24.0.0: a second pin", id="a-nvmrc"),
    pytest.param(".node-version", "24.0.0\n", ".node-version: .node-version 24.0.0: a second pin", id="a-node-version"),
    pytest.param(".tool-versions", "node 24.0.0\n", ".tool-versions: node 24.0.0: a second pin", id="a-tool-versions"),
    pytest.param("Dockerfile", "FROM node:24\n", "Dockerfile: node 24: a second pin", id="a-from-node-line"),
    pytest.param(WORKFLOW, SETUP_NODE, f"{WORKFLOW}: node-version 24.0.0: a second pin", id="an-actions-setup-node"),
    pytest.param(
        "web/package.json",
        '{"name": "web", "volta": {"node": "24.0.0"}}\n',
        "web/package.json: volta.node 24.0.0: a second pin",
        id="a-volta-node-key",
    ),
]
HUNDRED = f"{SRC}/src/hundred.ts"
HUNDRED_TEXT = (
    "const hundred = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26];\n"
)
EXPORTS_SEED_DIRECTORY = "seeds/unused"
EXPORTS_SEED = f"{EXPORTS_SEED_DIRECTORY}/src/unused.ts"
EXPORTS_SEED_TEXT = (
    "/** An exported constant nothing imports. */\nexport const UNUSED = 1;\n\n"
    "/** An exported type nothing imports. */\nexport type Unused = string;\n"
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


def at(text: str, needle: str) -> int:
    """Find the line of a text that holds a needle.

    Args:
        text: The file's text.
        needle: What the line holds.

    Returns:
        The line's 1-based number.
    """
    return next(number for number, line in enumerate(text.splitlines(), start=1) if needle in line)


class TestOwnLaunches:
    """Rows that change the environment, a repository file or the tracked set: each its own launch."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid project, which each case then changes.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        typescript_project.assert_toolchain()
        self.repo.commit()

    def launch(self, files: dict[str, str | bytes | None], **env: str) -> Run:
        """Seed the files over the valid project, commit and launch `typescript`.

        Args:
            files: The files to write, or None to remove.
            **env: Variables set over the repository's environment.

        Returns:
            The run.
        """
        self.repo.seed(files)
        self.repo.commit()
        return self.repo.launch(CHECK, **env)

    def test_the_valid_project_passes_with_every_part_run_and_no_finding_naming_its_files(self) -> None:
        """The shared project: `passed`, the ten parts in order, and no line naming any of its files."""
        run = self.repo.launch(CHECK)

        named = [line for line in run.output.splitlines() if SRC in line]
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(_testing.sections(run.output, CHECK)) == list(PARTS), f"parts were {run.output!r}"
        assert named == [], f"a line named the valid project's files: {named!r}"

    @pytest.mark.parametrize(("path", "text", "line"), TOOLCHAIN_ROWS)
    def test_a_second_node_pin_fails_toolchain_naming_the_file_the_name_and_the_value(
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
        """With no root mise file `toolchain` prints the no-pin line, naming `core:node`."""
        self.repo.remove("mise.toml")

        run = self.repo.launch(CHECK)

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "toolchain") == [NO_PIN_LINE], f"toolchain was {section_lines(run, 'toolchain')!r}"

    def test_a_root_prettier_configuration_of_another_width_fails_floor_while_format_passes_a_longer_line(self) -> None:
        """`floor` fails the root file, and `format` judges by the shipped floor: a 100-character line passes it."""
        root = json.loads((self.repo.root / ".prettierrc.json").read_text(encoding="utf-8"))

        run = self.launch({".prettierrc.json": json.dumps({**root, "printWidth": 80}), HUNDRED: HUNDRED_TEXT})

        formatted = [line for line in section_lines(run, "format") if "hundred" in line]
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "floor") == [".prettierrc.json: differs from the shipped Prettier floor"], (
            f"floor was {section_lines(run, 'floor')!r}"
        )
        assert formatted == [], f"format named the 100-character line: {formatted!r}"

    def test_a_lock_out_of_step_with_package_json_is_not_judged_and_no_later_part_prints(self) -> None:
        """`npm ci` of a `package.json` the lock does not match fails: `install` ends the check, with npm's status."""
        package = json.loads((self.repo.root / typescript_project.PACKAGE_JSON).read_text(encoding="utf-8"))
        package["devDependencies"]["left-pad"] = "1.3.0"

        run = self.launch({typescript_project.PACKAGE_JSON: json.dumps(package, indent=2) + "\n"})

        last = section_lines(run, "install")[-1:]
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert [bool(re.fullmatch(r"not judged: npm ci exited [1-9][0-9]*", line)) for line in last] == [True], (
            f"the last install line was {last!r}"
        )
        assert list(_testing.sections(run.output, CHECK)) == ["toolchain", "floor", "install"], (
            f"parts were {run.output!r}"
        )

    def test_an_editorconfig_with_another_indent_changes_nothing(self) -> None:
        """`--no-editorconfig`: a root `.editorconfig` asking for four-space indents leaves the two-space project passing."""
        run = self.launch({".editorconfig": "root = true\n\n[*]\nindent_style = space\nindent_size = 4\n"})

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    def test_a_repository_eslint_config_disabling_a_rule_leaves_its_seed_reported(self) -> None:
        """The repository's own `eslint.config.js` governs nothing under `--no-config-lookup -c`: the finding stays."""
        off = "export default [{ rules: { '@typescript-eslint/array-type': 'off' } }];\n"
        seed = f"{SRC}/src/arraytype.ts"

        run = self.launch(
            {
                seed: "const names: Array<string> = [];\nvoid names;\n",
                "eslint.config.js": off,
                f"{SRC}/eslint.config.js": off,
            }
        )

        found = [line for line in section_lines(run, "lint") if "@typescript-eslint/array-type" in line]
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert found, f"lint held no array-type finding:\n{run.output}"

    def test_a_project_knip_json_ignoring_a_file_leaves_both_its_findings_reported(self) -> None:
        """`--config` the shipped file: a project `knip.json` ignoring the seed's file hides neither export finding."""
        files = project(EXPORTS_SEED_DIRECTORY, {"src/unused.ts": EXPORTS_SEED_TEXT})
        files[f"{EXPORTS_SEED_DIRECTORY}/knip.json"] = json.dumps({"ignore": ["src/unused.ts"]})

        run = self.launch(files)

        expected = [
            f"{EXPORTS_SEED}:{at(EXPORTS_SEED_TEXT, 'UNUSED')}: UNUSED is exported and no other module uses it",
            f"{EXPORTS_SEED}:{at(EXPORTS_SEED_TEXT, 'Unused')}: Unused is exported and no other module uses it",
        ]
        reported = [line for line in section_lines(run, "exports") if line in expected]
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert reported == expected, f"exports was {section_lines(run, 'exports')!r}"


class TestStatusTable:
    """A tool's error status is not judged, never a pass: the tool's answer is mocked, everything else real."""

    @pytest.mark.parametrize(
        ("package", "status", "stdout", "line"),
        [
            pytest.param("eslint", 2, "", f"not judged: {SRC}: eslint exited 2", id="eslint-exits-2"),
            pytest.param("@typescript/native", 1, "", f"not judged: {SRC}: tsc exited 1", id="tsc-exits-1"),
            pytest.param("prettier", 2, "", f"not judged: {SRC}: prettier exited 2", id="prettier-exits-2"),
            pytest.param(
                "svelte-check",
                1,
                "1 START\n",
                f"not judged: {SRC}: svelte-check printed no COMPLETED line",
                id="svelte-check-prints-no-completed-line",
            ),
            pytest.param("knip", 2, "", f"not judged: {SRC}: knip exited 2", id="knip-exits-2"),
            pytest.param(
                "knip",
                1,
                "this is not a report",
                f"not judged: {SRC}: knip printed a report that does not parse",
                id="knip-exits-1-with-a-report-that-does-not-parse",
            ),
        ],
    )
    def test_a_tool_status_that_is_no_verdict_of_the_tool_makes_the_check_not_judged_naming_it(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        package: str,
        status: int,
        stdout: str,
        line: str,
    ) -> None:
        """One tool's call over the valid project answers a status: the check ends not judged with the tool's line.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor, since npm streams its output.
            package: The npm package that holds the tool's entry file.
            status: The status the tool answers.
            stdout: What the tool prints.
            line: The one line the part prints for it.
        """
        repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(repo)
        typescript_project.assert_toolchain()
        repo.commit()
        monkeypatch.chdir(repo.root)
        _testing.set_environ(monkeypatch, repo.env)
        real = cast("Callable[..., subprocess.CompletedProcess[str]]", subprocess.run)

        def answer(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            """Answer the status for the one tool under test; pass every other call through.

            Args:
                args: The command.
                **kwargs: The call's keyword arguments.

            Returns:
                The completed process.
            """
            if len(args) > 1 and f"node_modules/{package}/" in str(args[1]):
                return subprocess.CompletedProcess(args, status, stdout, "")
            return real(args, **kwargs)

        monkeypatch.setattr(subprocess, "run", answer)

        verdict = check.main()

        printed = capfd.readouterr().out.splitlines()
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}; output:\n{printed}"
        assert line in printed, f"standard output was {printed}"


class TestWiring(wiring.NothingToJudge):
    """The shapes every TypeScript check carries, instantiated for `typescript`.

    Attributes:
        CHECK: The check's name.
        NOTHING_LINE: The line printed with nothing to judge, none for this check.
        build_valid: The check's builder of its valid repository.
    """

    CHECK = CHECK
    NOTHING_LINE = None
    build_valid = staticmethod(fixtures.build_valid)
