"""Specifies `typescript_coverage`: every statement and branch of product code is reached by a passing, unskipped test.

The parts run in the order `locations`, `install`, `tests`, `skips`, `system tier`, `reach`, each under a
`typescript_coverage: <name>` header. A clean part prints nothing but npm's own text under `install`. The measured run
is the project's own Vitest with istanbul imposed, over every tracked `*.test.ts` file outside the stated system
locations, and test code is told by name, so a file a path word names test code is outside the population. Each
launch holds one family of seeds, each in its own file and each named under its own part: a reach tree, a skips tree
and a tests tree.
"""

import json
import re
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import cast

import pytest

from wise_ci import _testing
from wise_ci._runner import Verdict
from wise_ci._testing import typescript_project, wiring
from wise_ci._testing.repo import FixtureRepo, Run
from wise_ci.typescript_coverage import check, fixtures

CHECK = "typescript_coverage"
PARTS = ("locations", "install", "tests", "skips", "system tier", "reach")
SRC = typescript_project.DIRECTORY
ABSENT = "absent from the coverage report (not built or not loaded in the measured run)"
RUNNER_ENVIRONMENT = {"GITHUB_TOKEN": "the-runners-value"}
COMPONENT = "<!-- @component A seed component. -->"
CONFIG = """import { svelte } from '@sveltejs/vite-plugin-svelte';
import { defineConfig } from 'vitest/config';

export default defineConfig({
  plugins: [svelte()],
  resolve: { conditions: ['browser'] },
  test: { environment: 'jsdom' },
});
"""
CONFIG_WITH_UNUSED_FUNCTION = """import { svelte } from '@sveltejs/vite-plugin-svelte';
import { defineConfig } from 'vitest/config';

function unusedHelper(): number {
  return 1;
}

export default defineConfig({
  plugins: [svelte()],
  resolve: { conditions: ['browser'] },
  test: { environment: 'jsdom' },
});
"""


def at(text: str, needle: str) -> int:
    """Find the 1-based number of the first line of a text that holds a needle.

    Args:
        text: The text.
        needle: What the line holds.

    Returns:
        The line number.
    """
    for number, line in enumerate(text.splitlines(), start=1):
        if needle in line:
            return number
    raise AssertionError(f"no line of the text holds {needle!r}")


def src(*lines: str) -> str:
    """Join lines into a file's text.

    Args:
        *lines: The lines.

    Returns:
        The lines, each ending in a line feed.
    """
    return "\n".join(lines) + "\n"


def section_lines(run: Run, part: str) -> list[str]:
    """Read one part's lines.

    Args:
        run: The run.
        part: The part's name.

    Returns:
        The lines the part printed, none for a part that printed nothing or has no header.
    """
    return _testing.sections(run.output, CHECK).get(part, "").strip("\n").splitlines()


def vitest_project(directory: str, files: dict[str, str], config: str = CONFIG) -> dict[str, str | bytes | None]:
    """Write the files of one seed project: the shared project's `package.json` and lock, a `tsconfig.json`, a config.

    Args:
        directory: The project's directory under the repository root.
        files: The project's own files, by path under the directory.
        config: The text of its `vitest.config.mts`.

    Returns:
        Every file of the project by repository path.
    """
    lock = typescript_project.LOCK_DIRECTORY
    tsconfig = {
        "compilerOptions": {"strict": True, "target": "ES2022", "moduleResolution": "bundler", "module": "ESNext"}
    }
    written: dict[str, str | bytes | None] = {
        f"{directory}/package.json": (lock / "package.json").read_text(encoding="utf-8"),
        f"{directory}/package-lock.json": (lock / "package-lock.json").read_text(encoding="utf-8"),
        f"{directory}/tsconfig.json": json.dumps(tsconfig) + "\n",
        f"{directory}/vitest.config.mts": config,
        f"{directory}/.gitignore": "node_modules/\n",
    }
    written.update({f"{directory}/{path}": text for path, text in files.items()})
    return written


def passing_test(module: str, name: str, call: str) -> str:
    """Write a test file whose one test calls a function of the module beside it, and passes.

    Args:
        module: The module's stem, imported as `./<module>`.
        name: The imported function.
        call: The expression the test evaluates and expects to be defined.

    Returns:
        The file's text.
    """
    return src(
        "import { expect, it } from 'vitest';",
        f"import {{ {name} }} from './{module}';",
        "",
        f"it('runs {name}', () => {{",
        f"  expect({call}).toBeDefined();",
        "});",
    )


def mount_test(component: str, directory: str = ".") -> str:
    """Write a test file whose one test mounts a seed component with `n` set to 1.

    Args:
        component: The component's stem, imported as `<directory>/<stem>.svelte`.
        directory: The directory of the component, relative to the test file.

    Returns:
        The file's text.
    """
    return src(
        "import { mount, unmount } from 'svelte';",
        "import { expect, it } from 'vitest';",
        f"import {component} from '{directory}/{component}.svelte';",
        "",
        f"it('mounts {component}', () => {{",
        "  const target = document.createElement('div');",
        f"  const mounted = mount({component}, {{ target, props: {{ n: 1 }} }});",
        "  expect(target.textContent).not.toBe('');",
        "  void unmount(mounted);",
        "});",
    )


REACH = "seeds/reach"
STMT = src("export function stmt(flag: boolean): number {", "  if (flag) {", "    return 1;", "  }", "  return 2;", "}")
BRANCH = src("export function branch(value: number): string {", "  return value > 0 ? 'positive' : 'other';", "}")
UNIMPORTED = src("export function never(): number {", "  return 1;", "}")
DECLARATION = src("export declare function declared(): number;")
IGNORED_FILE = src("/* istanbul ignore file */", "export function ignored(): number {", "  return 1;", "}")
HINTED = src(
    "export function hinted(flag: boolean): number {",
    "  if (flag) {",
    "    return 1;",
    "  }",
    "  /*",
    "   * istanbul ignore next",
    "   */",
    "  return 2;",
    "}",
)
TEMPLATE_COMPONENT = src(
    COMPONENT,
    '<script lang="ts">',
    "  const { n }: { n: number } = $props();",
    "</script>",
    "",
    "<p>{/* istanbul ignore next */ n > 0 ? 'big' : 'small'}</p>",
)
HTML_COMPONENT = src(
    COMPONENT,
    '<script lang="ts">',
    "  const { n }: { n: number } = $props();",
    "</script>",
    "",
    "<!-- istanbul ignore next -->",
    "{#if n > 0}<b>yes</b>{:else}<i>no</i>{/if}",
)
SYSTEM_REACHED = src("export function sys(): number {", "  return 3;", "}")
SYSTEM_SPEC = src(
    "import { expect, it } from 'vitest';",
    "import { sys } from '../src/sysreach';",
    "",
    "it('reaches the code the unit tests do not', () => {",
    "  expect(sys()).toBe(3);",
    "});",
)
SPEC_TARGET = src("export function only(): number {", "  return 4;", "}")
SPEC_FILE = src(
    "import { expect, it } from 'vitest';",
    "import { only } from './x';",
    "",
    "function fallback(flag: boolean): number {",
    "  return flag ? 1 : 2;",
    "}",
    "",
    "it('fails if it runs', () => {",
    "  expect(only()).toBe(5);",
    "  expect(fallback(true)).toBe(1);",
    "});",
)
UNREACHED_BODY = src("export function unreached(): number {", "  return 5;", "}")
MOCK_COMPONENT = src(COMPONENT, '<script lang="ts">', "  const label = 'x';", "</script>", "", "<p>{label}</p>")
MOCK_PRODUCT = src(
    COMPONENT,
    '<script lang="ts">',
    "  const { n }: { n: number } = $props();",
    "",
    "  function unused(): number {",
    "    return 9;",
    "  }",
    "</script>",
    "",
    "<p>{n}</p>",
)
HELPERS = src(
    "export function help(flag: boolean): number {", "  if (flag) {", "    return 1;", "  }", "  return 2;", "}"
)
CONFIGURATION_FILE = src("function unused(): number {", "  return 1;", "}", "", "export default { name: 'seed' };")
REACH_FILES: dict[str, str] = {
    "src/stmt.ts": STMT,
    "src/stmt.test.ts": passing_test("stmt", "stmt", "stmt(true)"),
    "src/branch.ts": BRANCH,
    "src/branch.test.ts": passing_test("branch", "branch", "branch(1)"),
    "src/unimported.ts": UNIMPORTED,
    "src/types.d.ts": DECLARATION,
    "src/ignorefile.ts": IGNORED_FILE,
    "src/ignorefile.test.ts": passing_test("ignorefile", "ignored", "ignored()"),
    "src/hinted.ts": HINTED,
    "src/hinted.test.ts": passing_test("hinted", "hinted", "hinted(true)"),
    "src/Template.svelte": TEMPLATE_COMPONENT,
    "src/Template.test.ts": mount_test("Template"),
    "src/Html.svelte": HTML_COMPONENT,
    "src/Html.test.ts": mount_test("Html"),
    "src/sysreach.ts": SYSTEM_REACHED,
    "e2e/sysreach.spec.ts": SYSTEM_SPEC,
    "src/x.ts": SPEC_TARGET,
    "src/x.spec.ts": SPEC_FILE,
    "src/Card.mock.svelte": MOCK_COMPONENT,
    "src/mocks/Card.svelte": MOCK_COMPONENT,
    "src/read-mock.ts": UNREACHED_BODY,
    "src/helpers.ts": HELPERS,
    "src/helpers.test.ts": passing_test("helpers", "help", "help(true)"),
    "playwright.config.ts": CONFIGURATION_FILE,
}
REACH_ROWS = [
    pytest.param("src/stmt.ts", STMT, "return 2", id="an-unreached-statement"),
    pytest.param("src/unimported.ts", UNIMPORTED, "return 1", id="an-unimported-file-at-zero"),
    pytest.param("src/hinted.ts", HINTED, "return 2", id="a-star-led-hint-above-an-unreached-line"),
    pytest.param("src/sysreach.ts", SYSTEM_REACHED, "return 3", id="reached-only-by-a-system-test"),
    pytest.param("src/x.ts", SPEC_TARGET, "return 4", id="reached-only-by-a-spec-file-that-does-not-run"),
    pytest.param("src/helpers.ts", HELPERS, "return 2", id="a-helper-only-a-test-imports"),
]
BRANCH_ROWS = [
    pytest.param("src/branch.ts", BRANCH, "return value", "2:1", id="an-unreached-branch"),
    pytest.param(
        "src/Template.svelte", TEMPLATE_COMPONENT, "<p>", "6:1", id="a-template-expression-hint-above-a-branch"
    ),
    pytest.param("src/Html.svelte", HTML_COMPONENT, "{#if", "7:1", id="an-html-comment-hint-above-a-branch"),
]
NAMED_NOWHERE = [
    pytest.param("src/types.d.ts", id="a-declaration-file"),
    pytest.param("src/x.spec.ts", id="an-untaken-branch-in-a-spec-file"),
    pytest.param("src/Card.mock.svelte", id="a-mock-component"),
    pytest.param("src/mocks/Card.svelte", id="a-component-under-a-mocks-directory"),
    pytest.param("src/read-mock.ts", id="a-file-named-mock"),
    pytest.param("playwright.config.ts", id="a-playwright-configuration"),
    pytest.param("vitest.config.mts", id="a-vitest-configuration"),
]


class TestReachTree:
    """One launch over the valid project and one project of every reach seed: each row reads its own file's lines."""

    @pytest.fixture(scope="class")
    def run(self, tmp_path_factory: pytest.TempPathFactory) -> Run:
        """Build the valid project beside the reach project, commit and launch `typescript_coverage` once.

        Args:
            tmp_path_factory: The session's temporary directory factory.

        Returns:
            The run.
        """
        repo = FixtureRepo(tmp_path_factory.mktemp("typescript-reach-tree") / "repo")
        fixtures.build_valid(repo)
        typescript_project.assert_toolchain()
        repo.seed(vitest_project(REACH, REACH_FILES, CONFIG_WITH_UNUSED_FUNCTION))
        repo.declare_system(f"{REACH}/e2e")
        repo.commit()
        return repo.launch(CHECK)

    def test_the_run_fails_with_the_six_parts_in_order_and_only_reach_has_findings(self, run: Run) -> None:
        """Every test passes and none is skipped, so only `reach` prints beside npm's text, and the parts are in order.

        Args:
            run: The run.
        """
        found = _testing.sections(run.output, CHECK)
        printed = [part for part, text in found.items() if text.strip() and part != "install"]
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(found) == list(PARTS), f"parts were {list(found)!r}"
        assert printed == ["reach"], f"parts that printed: {printed!r}"

    @pytest.mark.parametrize(("path", "text", "needle"), REACH_ROWS)
    def test_a_statement_no_measured_test_reaches_fails_reach_naming_the_file_and_the_line(
        self, run: Run, path: str, text: str, needle: str
    ) -> None:
        """The statement's line, whole, is in the `reach` section.

        Args:
            run: The run.
            path: The file's path in the reach project.
            text: The file's text.
            needle: What the line holds.
        """
        expected = f"{REACH}/{path}:{at(text, needle)}: line not reached"

        assert expected in section_lines(run, "reach"), f"reach was:\n{run.output}"

    @pytest.mark.parametrize(("path", "text", "needle", "label"), BRANCH_ROWS)
    def test_a_branch_no_measured_test_takes_fails_reach_naming_the_file_and_the_branch(
        self, run: Run, path: str, text: str, needle: str, label: str
    ) -> None:
        """The branch's label, whole, is in the `reach` section: the start line and the running index on that line.

        Args:
            run: The run.
            path: The file's path in the reach project.
            text: The file's text.
            needle: What the line the branch starts on holds.
            label: The branch's label, `<line>:<index>`.
        """
        assert label.startswith(f"{at(text, needle)}:"), f"the seed's line is not the label's: {label}"
        expected = f"{REACH}/{path}: branch {label} not taken"

        assert expected in section_lines(run, "reach"), f"reach was:\n{run.output}"

    def test_a_file_that_drops_itself_with_an_ignore_file_hint_fails_reach_as_absent(self, run: Run) -> None:
        """`istanbul ignore file` removes the file from the report, so it fails whole as absent.

        Args:
            run: The run.
        """
        expected = f"{REACH}/src/ignorefile.ts: {ABSENT}"

        assert expected in section_lines(run, "reach"), f"reach was:\n{run.output}"

    @pytest.mark.parametrize("path", NAMED_NOWHERE)
    def test_a_file_outside_the_population_is_named_in_no_part(self, run: Run, path: str) -> None:
        """A declaration file, a spec file, test code by name and a runner's configuration file are not product code.

        Args:
            run: The run.
            path: The file's path in the reach project.
        """
        named = [line for line in run.output.splitlines() if f"{REACH}/{path}" in line]

        assert named == [], f"the file was named: {named!r}"

    def test_a_failing_spec_file_does_not_run_and_tests_names_none_of_its_cases(self, run: Run) -> None:
        """A `*.spec.ts` file is not a measured test, whatever Vitest's default include says: `tests` holds no line.

        Args:
            run: The run.
        """
        named = [line for line in section_lines(run, "tests") if "x.spec.ts" in line]

        assert named == [], f"tests named the spec file: {named!r}"


SKIPS = "seeds/skips"
SKIP_FILES: dict[str, str] = {
    "src/skip.test.ts": src(
        "import { expect, it } from 'vitest';",
        "",
        "it.skip('a skipped test', () => {",
        "  expect(1).toBe(1);",
        "});",
        "",
        "it('passes', () => {",
        "  expect(1).toBe(1);",
        "});",
    ),
    "src/todo.test.ts": src(
        "import { expect, it } from 'vitest';",
        "",
        "it.todo('a todo test');",
        "",
        "it('passes', () => {",
        "  expect(1).toBe(1);",
        "});",
    ),
    "src/group.test.ts": src(
        "import { describe, expect, it } from 'vitest';",
        "",
        "describe.skip('a skipped group', () => {",
        "  it('inside', () => {",
        "    expect(1).toBe(1);",
        "  });",
        "});",
        "",
        "it('passes', () => {",
        "  expect(1).toBe(1);",
        "});",
    ),
}
SKIP_ROWS = [
    pytest.param("src/skip.test.ts", "a skipped test: skipped", id="it-skip"),
    pytest.param("src/todo.test.ts", "a todo test: todo", id="it-todo"),
    pytest.param("src/group.test.ts", "a skipped group inside: skipped", id="describe-skip"),
]
TESTS = "seeds/tests"
TEST_FILES: dict[str, str] = {
    "src/fail.test.ts": src(
        "import { describe, expect, it } from 'vitest';",
        "",
        "describe('math', () => {",
        "  it('adds', () => {",
        "    expect(1 + 1).toBe(3);",
        "  });",
        "});",
    ),
    "src/noload.test.ts": src(
        "import { expect, it } from 'vitest';",
        "import { nothing } from './absent';",
        "",
        "it('never runs', () => {",
        "  expect(nothing).toBe(1);",
        "});",
    ),
}


class TestSkipsTree:
    """One launch over the valid project and one project of every skip form, each in its own test file."""

    @pytest.fixture(scope="class")
    def run(self, tmp_path_factory: pytest.TempPathFactory) -> Run:
        """Build the valid project beside the skips project, commit and launch `typescript_coverage` once.

        Args:
            tmp_path_factory: The session's temporary directory factory.

        Returns:
            The run.
        """
        repo = FixtureRepo(tmp_path_factory.mktemp("typescript-skips-tree") / "repo")
        fixtures.build_valid(repo)
        typescript_project.assert_toolchain()
        repo.seed(vitest_project(SKIPS, SKIP_FILES))
        repo.commit()
        return repo.launch(CHECK)

    @pytest.mark.parametrize(("path", "name"), SKIP_ROWS)
    def test_a_skipped_test_fails_skips_naming_the_file_the_test_and_the_status(
        self, run: Run, path: str, name: str
    ) -> None:
        """Each skip form prints one whole line under `skips`: the file, the full name and Vitest's status word.

        Args:
            run: The run.
            path: The test file in the skips project.
            name: The full name and the status, as the line holds them.
        """
        expected = f"{SKIPS}/{path}: {name}"

        assert expected in section_lines(run, "skips"), f"skips was:\n{run.output}"

    def test_no_test_that_passes_is_named_under_skips_or_tests(self, run: Run) -> None:
        """The three files each hold a passing test beside their skip: `tests` is empty and `skips` holds three lines.

        Args:
            run: The run.
        """
        assert section_lines(run, "tests") == [], f"tests was:\n{run.output}"
        assert len(section_lines(run, "skips")) == len(SKIP_ROWS), f"skips was:\n{run.output}"


class TestTestsTree:
    """One launch over the valid project and one project of each failing form, each in its own test file."""

    @pytest.fixture(scope="class")
    def run(self, tmp_path_factory: pytest.TempPathFactory) -> Run:
        """Build the valid project beside the failing project, commit and launch `typescript_coverage` once.

        Args:
            tmp_path_factory: The session's temporary directory factory.

        Returns:
            The run.
        """
        repo = FixtureRepo(tmp_path_factory.mktemp("typescript-tests-tree") / "repo")
        fixtures.build_valid(repo)
        typescript_project.assert_toolchain()
        repo.seed(vitest_project(TESTS, TEST_FILES))
        repo.commit()
        return repo.launch(CHECK)

    def test_a_failed_assertion_fails_tests_naming_the_file_and_the_full_name(self, run: Run) -> None:
        """The failing test prints `<file>: <describe> <test>: failed`, whole.

        Args:
            run: The run.
        """
        expected = f"{TESTS}/src/fail.test.ts: math adds: failed"

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert expected in section_lines(run, "tests"), f"tests was:\n{run.output}"
        assert "vitest wrote no readable coverage report" not in run.output, f"output was:\n{run.output}"

    def test_a_test_file_that_does_not_load_fails_tests_naming_the_file_alone(self, run: Run) -> None:
        """A file whose import fails has no failed assertion, so its line is `<file>: failed`, whole.

        Args:
            run: The run.
        """
        expected = f"{TESTS}/src/noload.test.ts: failed"

        assert expected in section_lines(run, "tests"), f"tests was:\n{run.output}"


EXTRA = src("export function extra(): number {", "  return 6;", "}")
TIER = src("export function tier(): number {", "  return 7;", "}")
TIER_TEST = src(
    "import { expect, it } from 'vitest';",
    "import { tier } from '../e2e/tier';",
    "",
    "it('runs a system-tier module', () => {",
    "  expect(tier()).toBe(7);",
    "});",
)
TOKEN_TEST = src(
    "import { expect, it } from 'vitest';",
    "",
    "it('has no GITHUB_TOKEN', () => {",
    "  expect(process.env['GITHUB_TOKEN']).toBeUndefined();",
    "});",
)
BRACKET_SYSTEM = src(
    "import { expect, it } from 'vitest';",
    "",
    "it('is a system test that must not run', () => {",
    "  expect(1).toBe(2);",
    "});",
)
BRACKET_TARGET = src("export function one(): number {", "  return 1;", "}")


def including(node: tuple[str, ...] = (), dom: tuple[str, ...] = ()) -> str:
    """Write the shared project's Vitest configuration with more test-file globs in its two projects.

    The shared configuration names only its two test files, so a seed test file it does not name would run no test
    and prove nothing.

    Args:
        node: Globs to add to the `node` project's `include`, as paths under the project.
        dom: Globs to add to the `dom` project's `include`.

    Returns:
        The configuration's text.
    """
    text = typescript_project.VITEST_CONFIG_TEXT
    for named, added in (("'src/clean.test.ts'", node), ("'src/Card.test.ts'", dom)):
        assert text.count(named) == 1, f"the shared configuration no longer names {named} once"
        text = text.replace(named, ", ".join([named, *(f"'{glob}'" for glob in added)]))
    return text


class TestOwnLaunches:
    """Rows that change the environment, a repository file, `wise-ci.toml` or the tracked set: each its own launch."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid project, which each case then changes.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.tmp_path = tmp_path
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        typescript_project.assert_toolchain()
        self.repo.commit()

    def launch(self, files: dict[str, str | bytes | None], **env: str) -> Run:
        """Seed the files over the valid project, commit and launch `typescript_coverage`.

        Args:
            files: The files to write, or None to remove.
            **env: Variables set over the repository's environment.

        Returns:
            The run.
        """
        self.repo.seed(files)
        self.repo.commit()
        return self.repo.launch(CHECK, **env)

    def test_the_valid_project_passes_with_every_part_run_and_nothing_printed_beside_npms_text(self) -> None:
        """Two Vitest projects, one run measuring both: every statement and branch is reached and nothing is skipped."""
        run = self.repo.launch(CHECK)

        found = _testing.sections(run.output, CHECK)
        printed = [part for part, text in found.items() if text.strip() and part != "install"]
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(found) == list(PARTS), f"parts were {list(found)!r}"
        assert printed == [], f"parts that printed: {printed!r}"

    def test_a_projects_own_coverage_configuration_governs_nothing(self) -> None:
        """A `provider: 'v8'`, an `exclude` of a file and `skipFull` in the project's configuration govern nothing.

        The excluded file is still measured, and the fully reached files are still reported, so `reach` holds
        exactly the one unreached line.
        """
        config = typescript_project.VITEST_CONFIG_TEXT.replace(
            "  test: {\n",
            "  test: {\n    coverage: { provider: 'v8', exclude: ['src/extra.ts'], skipFull: true },\n",
            1,
        )
        assert "provider: 'v8'" in config, "the configuration was not changed"

        run = self.launch({f"{SRC}/vitest.config.ts": config, f"{SRC}/src/extra.ts": EXTRA})

        expected = f"{SRC}/src/extra.ts:{at(EXTRA, 'return 6')}: line not reached"
        assert section_lines(run, "reach") == [expected], f"reach was:\n{run.output}"

    def test_a_project_that_does_not_declare_coverage_istanbul_is_not_judged_naming_the_package(self) -> None:
        """No `@vitest/coverage-istanbul` in the project: the check is not judged and no later part prints."""
        directory = typescript_project.LOCK_DIRECTORY
        package = json.loads((directory / "package.json").read_text(encoding="utf-8"))
        lock = json.loads((directory / "package-lock.json").read_text(encoding="utf-8"))
        del package["devDependencies"]["@vitest/coverage-istanbul"]
        del lock["packages"][""]["devDependencies"]["@vitest/coverage-istanbul"]
        del lock["packages"]["node_modules/@vitest/coverage-istanbul"]

        run = self.launch(
            {
                typescript_project.PACKAGE_JSON: json.dumps(package, indent=2) + "\n",
                typescript_project.PACKAGE_LOCK: json.dumps(lock, indent=2) + "\n",
            }
        )

        expected = f"not judged: {SRC}: @vitest/coverage-istanbul is not installed in the project"
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert expected in run.output.splitlines(), f"output was:\n{run.output}"

    def test_a_stated_location_file_a_measured_test_runs_fails_the_system_tier(self) -> None:
        """A module under `tssrc/e2e/` that a measured test imports and calls ran in the measured run."""
        run = self.launch(
            {
                f"{SRC}/vitest.config.ts": including(node=("src/tier.test.ts",)),
                f"{SRC}/e2e/tier.ts": TIER,
                f"{SRC}/src/tier.test.ts": TIER_TEST,
            }
        )

        expected = f"{SRC}/e2e/tier.ts: a system-tier file ran in the measured run"
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert expected in section_lines(run, "system tier"), f"system tier was:\n{run.output}"

    def test_a_lock_out_of_step_with_package_json_stops_the_check_at_install(self) -> None:
        """`npm ci` fails: the check is not judged, `install` ends it, and no later part prints."""
        package = json.loads((self.repo.root / typescript_project.PACKAGE_JSON).read_text(encoding="utf-8"))
        package["devDependencies"]["left-pad"] = "1.3.0"

        run = self.launch({typescript_project.PACKAGE_JSON: json.dumps(package, indent=2) + "\n"})

        last = section_lines(run, "install")[-1:]
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert [bool(re.fullmatch(r"not judged: npm ci exited [1-9][0-9]*", line)) for line in last] == [True], (
            f"the last install line was {last!r}"
        )
        assert list(_testing.sections(run.output, CHECK)) == ["locations", "install"], f"parts were {run.output!r}"

    def test_a_run_changes_nothing_but_what_npm_ci_installs(self) -> None:
        """`git status --porcelain --ignored` after the check equals it after `npm ci` alone, in a copy."""
        copy = self.repo.copy(self.tmp_path / "copy")
        installed = subprocess.run(
            ["npm", "ci", "--ignore-scripts"], cwd=copy.root / SRC, env=copy.env, capture_output=True, text=True
        )
        assert installed.returncode == 0, f"npm ci exited {installed.returncode}: {installed.stderr}"
        expected = copy.run("git", "status", "--porcelain", "--ignored")

        run = self.repo.launch(CHECK)

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert self.repo.run("git", "status", "--porcelain", "--ignored") == expected, "the run changed the tree"

    def test_github_token_is_absent_from_a_test_while_the_runner_holds_one(self) -> None:
        """The runner's `GITHUB_TOKEN` is dropped from every child, so a test that fails on it passes."""
        run = self.launch(
            {f"{SRC}/vitest.config.ts": including(node=("src/token.test.ts",)), f"{SRC}/src/token.test.ts": TOKEN_TEST},
            **RUNNER_ENVIRONMENT,
        )

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "tests") == [], f"tests was:\n{run.output}"

    def test_a_stated_location_whose_name_holds_a_bracket_excludes_exactly_itself(self) -> None:
        """`a[1].test.ts` is a system test that must not run, and the measured `a1.test.ts` beside it must."""
        system = f"{SRC}/src/a[1].test.ts"
        self.repo.declare_system(system)

        run = self.launch(
            {
                f"{SRC}/vitest.config.ts": including(node=("src/a*.test.ts",)),
                system: BRACKET_SYSTEM,
                f"{SRC}/src/a1.ts": BRACKET_TARGET,
                f"{SRC}/src/a1.test.ts": passing_test("a1", "one", "one()"),
            }
        )

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "tests") == [], f"tests was:\n{run.output}"

    def test_a_project_with_no_test_file_runs_no_vitest_and_every_product_file_is_absent(self) -> None:
        """No tracked `*.test.ts`: `tests` prints its one line, and each file of the population fails as absent."""
        run = self.launch({f"{SRC}/src/clean.test.ts": None, f"{SRC}/src/Card.test.ts": None})

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "tests") == ["no *.test.ts file"], f"tests was {section_lines(run, 'tests')!r}"
        assert section_lines(run, "reach") == [f"{SRC}/src/Card.svelte: {ABSENT}", f"{SRC}/src/clean.ts: {ABSENT}"], (
            f"reach was {section_lines(run, 'reach')!r}"
        )

    def test_a_product_code_location_makes_a_file_under_it_product_code(self) -> None:
        """`[tests] product-code = ["tssrc/mocks"]`: the mocks component's unreached statement fails `reach`."""
        self.repo.declare_key("tests", "product-code", [f"{SRC}/mocks"])

        run = self.launch(
            {
                f"{SRC}/vitest.config.ts": including(dom=("src/mocks.test.ts",)),
                f"{SRC}/mocks/Card.svelte": MOCK_PRODUCT,
                f"{SRC}/src/mocks.test.ts": mount_test("Card", "../mocks"),
            }
        )

        expected = f"{SRC}/mocks/Card.svelte:{at(MOCK_PRODUCT, 'return 9')}: line not reached"
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert expected in section_lines(run, "reach"), f"reach was:\n{run.output}"


class TestStatusTable:
    """A Vitest that leaves no JSON report is not judged, never a pass: its answer is mocked, everything else real."""

    def test_a_vitest_that_exits_zero_and_writes_no_json_report_makes_the_check_not_judged_naming_the_project(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> None:
        """The one Vitest call over the valid project answers 0 and writes nothing: the line names the project.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor, since npm streams its output.
        """
        repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(repo)
        typescript_project.assert_toolchain()
        repo.commit()
        monkeypatch.chdir(repo.root)
        _testing.set_environ(monkeypatch, repo.env)
        real = cast("Callable[..., subprocess.CompletedProcess[str]]", subprocess.run)

        def answer(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            """Answer 0 with no report for the one Vitest call; pass every other call through.

            Args:
                args: The command.
                **kwargs: The call's keyword arguments.

            Returns:
                The completed process.
            """
            if len(args) > 1 and "node_modules/vitest/vitest.mjs" in str(args[1]):
                return subprocess.CompletedProcess(args, 0, "", "")
            return real(args, **kwargs)

        monkeypatch.setattr(subprocess, "run", answer)

        verdict = check.main()

        printed = capfd.readouterr().out.splitlines()
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}; output:\n{printed}"
        assert f"not judged: {SRC}: vitest wrote no JSON report" in printed, f"standard output was {printed}"

    def test_no_node_on_the_path_after_the_install_makes_tests_not_judged_naming_it(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> None:
        """Only the lookup of `node` answers none, after the install ran: `tests` holds the one line, whole.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor, since npm streams its output.
        """
        repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(repo)
        typescript_project.assert_toolchain()
        repo.commit()
        monkeypatch.chdir(repo.root)
        _testing.set_environ(monkeypatch, repo.env)
        real = cast("Callable[..., str | None]", shutil.which)

        def lookup(name: str, *args: object, **kwargs: object) -> str | None:
            """Answer none for `node` and pass every other lookup through.

            Args:
                name: The program.
                *args: The lookup's other arguments.
                **kwargs: The lookup's keyword arguments.

            Returns:
                The program's path, none for `node`.
            """
            return None if name == "node" else real(name, *args, **kwargs)

        monkeypatch.setattr(shutil, "which", lookup)

        verdict = check.main()

        found = _testing.sections(capfd.readouterr().out, CHECK)
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}; sections were {found!r}"
        assert found["tests"].strip("\n").splitlines() == ["not judged: node is not on PATH"], (
            f"tests' section was {found.get('tests')!r}"
        )

    def test_a_vitest_that_exits_2_with_no_failing_test_fails_tests_naming_the_project_and_the_status(
        self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> None:
        """The one Vitest call runs for real and is reported as exiting 2: `tests` holds the one line, and the run fails.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor, since npm streams its output.
        """
        repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(repo)
        typescript_project.assert_toolchain()
        repo.commit()
        monkeypatch.chdir(repo.root)
        _testing.set_environ(monkeypatch, repo.env)
        real = cast("Callable[..., subprocess.CompletedProcess[str]]", subprocess.run)

        def answer(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            """Run the one Vitest call and report its status as 2; pass every other call through.

            Args:
                args: The command.
                **kwargs: The call's keyword arguments.

            Returns:
                The completed process.
            """
            done = real(args, **kwargs)
            if len(args) > 1 and "node_modules/vitest/vitest.mjs" in str(args[1]):
                return subprocess.CompletedProcess(args, 2, done.stdout, done.stderr)
            return done

        monkeypatch.setattr(subprocess, "run", answer)

        verdict = check.main()

        found = _testing.sections(capfd.readouterr().out, CHECK)
        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}; sections were {found!r}"
        assert found["tests"].strip("\n").splitlines() == [f"{SRC}: vitest exited 2"], (
            f"tests' section was {found['tests']!r}"
        )


class TestWiring(wiring.ConfigWiring, wiring.NothingToJudge, wiring.AbsentLocation, wiring.CoverageKeys):
    """The shapes every coverage check carries, instantiated for `typescript_coverage`.

    Attributes:
        CHECK: The check's name.
        NOTHING_LINE: The line printed with nothing to judge, none for this check.
        build_valid: The check's builder of its valid repository.
    """

    CHECK = CHECK
    NOTHING_LINE = None
    build_valid = staticmethod(fixtures.build_valid)
