"""Specifies which code `typescript` counts toward coverage, and that Vitest's and Playwright's tests both reach it.

Each case of the step runs the real tools over a temporary repository holding one small package. The package's lock is
committed in `wise_ci/_testing/typescript_package` and installed once per session, which needs the npm registry and
Playwright's browser download.
"""

import os
import re
import shutil
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

import pytest

from wise_ci import _npm
from wise_ci._testing.repo import FixtureRepo, Untracked
from wise_ci.typescript import product_coverage
from wise_ci.typescript.product_coverage import is_product


def vite_config(test: str, root: str = ".") -> str:
    """Write the package's Vite configuration.

    Args:
        test: The settings of its `test` key, which Vitest reads.
        root: Vite's root, from the configuration's directory.

    Returns:
        The configuration's text.
    """
    return f"""\
import {{ svelte }} from '@sveltejs/vite-plugin-svelte';
import istanbul from 'vite-plugin-istanbul';
import {{ defineConfig }} from 'vitest/config';

export default defineConfig({{
  root: '{root}',
  plugins: [svelte(), istanbul({{ extension: ['.ts', '.svelte'], requireEnv: true }})],
  test: {{ {test} }},
}});
"""


TESTS = "include: ['**/*.test.ts']"
# Asks Vitest to leave `other.ts` out, which the step does not let it do.
VITE_CONFIG = vite_config(f"{TESTS}, coverage: {{ include: ['index.ts'], exclude: ['other.ts'] }}")
TSCONFIG = """\
{
  "compilerOptions": {
    "target": "ES2022",
    "lib": ["ES2022", "DOM", "DOM.Iterable"],
    "module": "ESNext",
    "moduleResolution": "bundler",
    "strict": true,
    "noUncheckedIndexedAccess": true,
    "noPropertyAccessFromIndexSignature": true,
    "skipLibCheck": true,
    "noEmit": true,
    "types": ["node", "vite/client"]
  },
  "include": ["**/*.ts", "**/*.svelte"]
}
"""
DOUBLE = """\
/** Doubles a number. */
export function double(n: number): number {
  return n * 2;
}
"""
DOUBLE_TEST = """\
import { expect, test } from 'vitest';
import { double } from './index';

test('doubles', () => {
  expect(double(2)).toBe(4);
});
"""
NODE_TESTED = {
    "tsconfig.json": TSCONFIG,
    "vite.config.ts": VITE_CONFIG,
    "index.ts": DOUBLE,
    "index.test.ts": DOUBLE_TEST,
}

PLAYWRIGHT_CONFIG = """\
import { defineConfig } from '@playwright/test';

export default defineConfig({ reporter: 'line', workers: 1 });
"""
# Serves the package on a free port, so cases run in parallel, and saves what the page a test visited counted.
TEST_SITE = """\
import { randomUUID } from 'node:crypto';
import { writeFileSync } from 'node:fs';
import { join } from 'node:path';
import {
  test as base,
  type PlaywrightTestArgs,
  type PlaywrightTestOptions,
  type PlaywrightWorkerArgs,
  type PlaywrightWorkerOptions,
  type TestType,
} from '@playwright/test';
import { createServer } from 'vite';

export { expect } from '@playwright/test';

interface Visits {
  visit: (component: string) => Promise<void>;
}

interface Site {
  site: string;
}

/** Serves the package, opens a component's page, and saves the coverage the page counted. */
export const test: TestType<
  PlaywrightTestArgs & PlaywrightTestOptions & Visits,
  PlaywrightWorkerArgs & PlaywrightWorkerOptions & Site
> = base.extend<Visits, Site>({
  site: [
    // eslint-disable-next-line no-empty-pattern -- Playwright reads a fixture's needs from this pattern.
    async ({}, use) => {
      const server = await createServer({ server: { port: 0 } });
      await server.listen();
      await use(server.resolvedUrls?.local[0] ?? '');
      await server.close();
    },
    { scope: 'worker' },
  ],
  visit: async ({ page, site }, use) => {
    await use(async (component) => {
      await page.goto(`${site}?${component}`);
    });
    const counted = await page.evaluate(() => JSON.stringify(Reflect.get(globalThis, '__coverage__') ?? {}));
    const folder = process.env['ISTANBUL_TEMP_DIR'];
    if (folder) writeFileSync(join(folder, `${randomUUID()}.json`), counted);
  },
});
"""
TEST_PAGE_HTML = '<!doctype html>\n<title>test</title>\n<script type="module" src="/test-page.ts"></script>\n'
TEST_PAGE = """\
import { mount, type Component } from 'svelte';

const components = import.meta.glob<{ default: Component<{ name: string }> }>('./*.svelte');
const load = components[`./${location.search.slice(1)}.svelte`];
if (load) mount((await load()).default, { target: document.body, props: { name: 'Ada' } });
"""
CARD = """\
<!-- @component Greets once its button is pressed. -->
<script lang="ts">
  let greeting = $state('');

  function greet(): void {
    greeting = 'Hello';
  }
</script>

<button type="button" onclick={greet}>Greet</button>
<p>{greeting}</p>
"""
CARD_HANDLER_LINE = 6
CARD_SPEC = """\
import { expect, test } from './test-site';

test('shows the card before its button is pressed', async ({ page, visit }) => {
  await visit('Card');
  await expect(page.getByRole('button')).toBeVisible();
  await expect(page.getByText('Hello')).toHaveCount(0);
});

test('shows the card after its button is pressed', async ({ page, visit }) => {
  await visit('Card');
  await page.getByRole('button').click();
  await expect(page.getByText('Hello')).toBeVisible();
});
"""
CARD_SPEC_BEFORE_ALONE = CARD_SPEC[: CARD_SPEC.index("\ntest('shows the card after")]
# What a spec needs to visit a component's page.
PLAYWRIGHT = {
    "playwright.config.ts": PLAYWRIGHT_CONFIG,
    "test-site.ts": TEST_SITE,
    "test-page.ts": TEST_PAGE,
    "index.html": TEST_PAGE_HTML,
}
PLAYWRIGHT_TESTED = {**PLAYWRIGHT, "Card.svelte": CARD, "card.spec.ts": CARD_SPEC}

# The package's code and test in `src`, which the configuration makes the root Vitest works from.
UNDER_SRC = {"index.ts": None, "index.test.ts": None, "src/index.ts": DOUBLE, "src/index.test.ts": DOUBLE_TEST}
VITE_ROOT = vite_config(TESTS, root="src")
VITEST_ROOT = vite_config(f"{TESTS}, root: 'src'")
# A package under the first, with its own configuration and tests.
NESTED = {"site/vite.config.ts": VITE_CONFIG, "site/index.ts": DOUBLE, "site/index.test.ts": DOUBLE_TEST}

SIDE_EFFECT = "console.info('loaded');\n"
TYPES_ALONE = "/** A thing with a name. */\nexport interface Named {\n  name: string;\n}\n"
HALF_TESTED = DOUBLE + "\n/** Triples a number. */\nexport function triple(n: number): number {\n  return n * 3;\n}\n"
SYSTEM_TEST_RAN = "the system test ran"

# Its only code is a handler, so the form compiled for a server holds no line at all.
BUTTON = """\
<!-- @component Logs a press. -->
<button type="button" onclick={() => { console.info('pressed'); }}>Press</button>
"""
# Rendering it reaches every line of the form compiled for a server, which leaves the handler out.
COUNTING_BUTTON = """\
<!-- @component Counts its presses. -->
<script lang="ts">
  let presses = $state(0);
</script>

<button type="button" onclick={() => { presses += 1; }}>{presses}</button>
"""
BUTTON_RENDERED_IN_NODE = """\
import { render } from 'svelte/server';
import { expect, test } from 'vitest';
import Button from './Button.svelte';

test('renders', () => {
  expect(render(Button).body).toContain('0');
});
"""

# The form compiled for a server holds a line more than the one a browser runs.
PLAIN = """\
<!-- @component Shows a name. -->
<script lang="ts">
  const { name }: { name: string } = $props();
</script>

<p>{name}</p>
"""
PLAIN_LOADED_IN_NODE = """\
import { expect, test } from 'vitest';
import Plain from './Plain.svelte';

test('loads', () => {
  expect(Plain).toBeTypeOf('function');
});
"""
PLAIN_SPEC = """\
import { expect, test } from './test-site';

test('shows the name', async ({ page, visit }) => {
  await visit('Plain');
  await expect(page.getByText('Ada')).toBeVisible();
});
"""
TOGGLE = """\
/** A switch that says its state. */
export class Toggle {
  on = $state(false);

  /** Says the state. */
  label(): string {
    return this.on ? 'on' : 'off';
  }
}
"""
TOGGLE_OFF_IN_JSDOM = """\
// @vitest-environment jsdom
import { expect, test } from 'vitest';
import { Toggle } from './toggle.svelte';

test('is off', () => {
  expect(new Toggle().label()).toBe('off');
});
"""
TOGGLE_ON_SPEC = """\
import { expect, test } from './test-site';

test('is on', async ({ page, visit }) => {
  await visit('');
  const label = await page.evaluate(async () => {
    const { Toggle } = await import('/toggle.svelte.ts');
    const toggle = new Toggle();
    toggle.on = true;
    return toggle.label();
  });
  expect(label).toBe('on');
});
"""
# The form compiled for a server holds a line more, the derived value's own, than the one a browser runs.
SIZE = """\
/** A size with a name. */
export class Size {
  metres = $state(1);

  name = $derived.by(() => {
    if (this.metres > 1) return 'large';
    return 'small';
  });
}
"""
SIZE_LOADED_IN_NODE = """\
import { expect, test } from 'vitest';
import { Size } from './size.svelte';

test('loads', () => {
  expect(Size).toBeTypeOf('function');
});
"""
SIZE_SPEC = """\
import { expect, test } from './test-site';

test('names both sizes', async ({ page, visit }) => {
  await visit('');
  const names = await page.evaluate(async () => {
    const { Size } = await import('/size.svelte.ts');
    const size = new Size();
    const small = size.name;
    size.metres = 2;
    return [small, size.name];
  });
  expect(names).toEqual(['small', 'large']);
});
"""
PICK = """\
/** Names a choice. */
export function pick(first: boolean): string {
  return first ? 'first' : 'second';
}
"""
PICK_FIRST_TEST = """\
import { expect, test } from 'vitest';
import { pick } from './pick';

test('names the first', () => {
  expect(pick(true)).toBe('first');
});
"""
PICK_SECOND_SPEC = """\
import { expect, test } from './test-site';

test('names the second', async ({ page, visit }) => {
  await visit('');
  expect(await page.evaluate(async () => (await import('/pick.ts')).pick(false))).toBe('second');
});
"""

SPEC_LEAVING_NO_FILE = "import { test } from '@playwright/test';\n\ntest('saves nothing', () => {});\n"
SPEC_LEAVING_AN_EMPTY_RECORD = """\
import { writeFileSync } from 'node:fs';
import { test } from '@playwright/test';

test('saves an empty record', () => {
  writeFileSync(`${process.env.ISTANBUL_TEMP_DIR}/page.json`, '{}');
});
"""
FAILING_SPEC = """\
import { expect, test } from '@playwright/test';

test('adds wrongly', () => {
  expect(1 + 1).toBe(3);
});
"""
# A spec in a directory that holds both tools' configurations.
NESTED_SPEC = {
    "site/vite.config.ts": VITE_CONFIG,
    "site/playwright.config.ts": PLAYWRIGHT_CONFIG,
    "site/sum.spec.ts": FAILING_SPEC,
}

STATED_PRODUCT_CODE = ("src/fixtures", "app.config.ts", "app.spec.ts")
STATED_TEST_CODE = ("camping.board.ts",)


@pytest.mark.parametrize("path", ["index.ts", "Card.svelte", "live.svelte.ts", "routes/[job]/page.ts"])
def test_a_file_no_rule_names_is_product_code(path: str) -> None:
    """A file with no test word, configuration, spec or declaration suffix is product code.

    Args:
        path: The tracked path.
    """
    assert is_product(path, (), ()), f"{path} is not counted, but nothing makes it other than product code"


@pytest.mark.parametrize(
    "path",
    [
        "read-mock.ts",
        "mocks/Card.svelte",
        "read.test.ts",
        *(f"read.spec.{suffix}" for suffix in ("ts", "mts", "cts")),
        *(f"build.config.{suffix}" for suffix in ("ts", "mts", "cts")),
        *(f"types.d.{suffix}" for suffix in ("ts", "mts", "cts")),
        "camping.board.ts",
    ],
)
def test_a_file_that_ships_nothing_is_not_product_code(path: str) -> None:
    """Test code by LANG-17's words or the repository's statement, a spec, a configuration and a declaration are not.

    Args:
        path: The tracked path.
    """
    assert not is_product(path, (), STATED_TEST_CODE), f"{path} is counted, but it is not product code"


@pytest.mark.parametrize("path", ["src/fixtures/board.ts", "app.config.ts", "app.spec.ts"])
def test_a_file_the_repository_states_as_product_code_is_product_code_whatever_its_name(path: str) -> None:
    """LANG-17: a file under `[tests] product-code` is counted, a test word or a config or spec suffix included.

    Args:
        path: The tracked path.
    """
    assert is_product(path, STATED_PRODUCT_CODE, ()), f"{path} is not counted, but the repository states it"


class StepRun(NamedTuple):
    """What the coverage step did.

    Attributes:
        status: The step's exit status.
        output: What the step and the tools it ran printed.
        unreached: The files reported under 100% of lines or branches, sorted.
    """

    status: int
    output: str
    unreached: list[str]


class TestCoverageStep:
    """The coverage step over one package, its `index.ts` tested by Vitest in Node, with each case's own files."""

    @pytest.fixture(autouse=True)
    def setup(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        installed_package: Path,
    ) -> None:
        """Track the package in a repository with its dependencies installed, and make it the working directory.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capfd: The captured output, that of child processes included.
            installed_package: The installed package.
        """
        self.capfd = capfd
        self.repo = FixtureRepo(tmp_path / "repo")
        for name in ("package.json", "package-lock.json"):
            self.repo.write(name, (installed_package / name).read_text())
        self.repo.seed(NODE_TESTED)
        shutil.copytree(
            installed_package / "node_modules",
            self.repo.root / "node_modules",
            symlinks=True,
            copy_function=os.link,
        )
        monkeypatch.chdir(self.repo.root)
        monkeypatch.setenv("PATH", _npm.child_env()["PATH"])
        monkeypatch.setenv("NO_COLOR", "1")

    def run_step(self, files: Mapping[str, str | Untracked | None]) -> StepRun:
        """Write the case's files over the package and run the coverage step.

        Args:
            files: Each path and its text, its text as untracked, or None to remove it.

        Returns:
            What the step did.
        """
        self.repo.seed(files)
        status = product_coverage.main()
        output = "".join(self.capfd.readouterr())
        unreached = re.findall(r"^ERROR: Coverage for \w+ .* does not meet .* for (.+)$", output, re.MULTILINE)
        return StepRun(status, output, sorted(set(unreached)))

    @pytest.mark.parametrize("path", ["other.ts", "routes/[job]/page.ts"])
    def test_a_tracked_file_no_test_loads_fails(self, path: str) -> None:
        """A tracked file no test loads fails by name, though the configuration includes `index.ts` alone.

        Args:
            path: The file's path, one of them in a folder named with glob characters.
        """
        run = self.run_step({path: SIDE_EFFECT})

        assert run.status == 1, f"exit status {run.status}, expected 1: {run.output}"
        assert run.unreached == [path], f"files reported unreached {run.unreached}, expected {[path]}"

    @pytest.mark.parametrize("config", [pytest.param(VITE_ROOT, id="vite"), pytest.param(VITEST_ROOT, id="vitest")])
    def test_a_file_no_test_loads_under_a_configured_root_fails(self, config: str) -> None:
        """A tracked file no test loads fails by name where the configuration sets another root for Vitest.

        Args:
            config: The configuration, its root set for Vite or for Vitest alone.
        """
        run = self.run_step({**UNDER_SRC, "vite.config.ts": config, "src/other.ts": SIDE_EFFECT})

        assert run.status == 1, f"exit status {run.status}, expected 1: {run.output}"
        assert run.unreached == ["src/other.ts"], f"files reported unreached {run.unreached}, expected src/other.ts"

    @pytest.mark.parametrize("config", [pytest.param(VITE_ROOT, id="vite"), pytest.param(VITEST_ROOT, id="vitest")])
    def test_a_tested_package_under_a_configured_root_passes(self, config: str) -> None:
        """A fully tested package passes where the configuration sets another root for Vitest.

        Args:
            config: The configuration, its root set for Vite or for Vitest alone.
        """
        run = self.run_step({**UNDER_SRC, "vite.config.ts": config})

        assert run.status == 0, f"exit status {run.status}, expected 0: {run.output}"

    @pytest.mark.parametrize(
        ("path", "files"),
        [
            pytest.param(
                "other.ts",
                {"vite.config.ts": vite_config(f"{TESTS}, coverage: {{ changed: 'HEAD' }}"), "other.ts": SIDE_EFFECT},
                id="changed-files-alone",
            ),
            pytest.param(
                "app.spec.ts",
                {
                    "wise-ci.toml": '[tests]\nproduct-code = ["app.spec.ts"]\n',
                    "vite.config.ts": vite_config(""),
                    "app.spec.ts": SIDE_EFFECT,
                },
                id="stated-product-code-named-as-a-test",
            ),
            pytest.param(
                "prepare.ts",
                {"vite.config.ts": vite_config(f"{TESTS}, setupFiles: ['prepare.ts']"), "prepare.ts": HALF_TESTED},
                id="setup-file",
            ),
            pytest.param(
                "index.ts",
                {"vite.config.ts": vite_config("include: ['**/*.ts']"), "index.ts": HALF_TESTED},
                id="every-file-a-test",
            ),
            pytest.param(
                "index.ts",
                {
                    **PLAYWRIGHT_TESTED,
                    "vite.config.ts": vite_config("include: ['index.ts']"),
                    "index.test.ts": None,
                },
                id="a-file-a-test-beside-playwright-tests-alone",
            ),
        ],
    )
    def test_an_untested_file_vitest_is_set_to_leave_out_fails(self, path: str, files: dict[str, str | None]) -> None:
        """Untested product code fails in an error naming it, though a Vitest setting takes it out of the coverage.

        Args:
            path: The untested file's path.
            files: The file, and the configuration that takes it out.
        """
        self.repo.seed(files)
        self.repo.commit()

        run = self.run_step({})

        assert run.status == 1, f"exit status {run.status}, expected 1: {run.output}"
        error = rf"\berror\b.*(?<![\w.]){re.escape(path)}"
        assert re.search(error, run.output, re.IGNORECASE), f"no error names {path}: {run.output}"

    def test_a_test_file_holding_no_test_fails(self) -> None:
        """A Vitest test file that calls the code and holds no test fails, though every line is reached."""
        run = self.run_step({"index.test.ts": "import { double } from './index';\n\ndouble(2);\n"})

        assert run.status == 1, f"exit status {run.status}, expected 1: {run.output}"
        assert "No test suite found" in run.output, f"the output does not say no test was found: {run.output}"

    def test_a_file_of_a_nested_package_is_not_counted_by_the_outer_one(self) -> None:
        """Files a nested package's Vite configuration is nearest to, one unloaded and one half tested, pass outside it."""
        run = self.run_step({**NESTED, "site/index.ts": HALF_TESTED, "site/other.ts": SIDE_EFFECT})

        assert run.status == 0, f"exit status {run.status}, expected 0: {run.output}"

    def test_a_file_of_a_nested_package_is_counted_by_that_package(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """An untested file whose nearest Vite configuration is a nested package's fails that package's run by name.

        Args:
            monkeypatch: The case's patcher, which makes the nested package the working directory.
        """
        self.repo.seed({**NESTED, "site/other.ts": SIDE_EFFECT})
        monkeypatch.chdir(self.repo.root / "site")

        run = self.run_step({})

        assert run.status == 1, f"exit status {run.status}, expected 1: {run.output}"
        assert run.unreached == ["other.ts"], f"files reported unreached {run.unreached}, expected other.ts"

    def test_the_same_file_loaded_by_a_test_passes(self) -> None:
        """The same file, loaded by a test, passes."""
        run = self.run_step({"other.ts": SIDE_EFFECT, "index.test.ts": "import './other';\n" + DOUBLE_TEST})

        assert run.status == 0, f"exit status {run.status}, expected 0: {run.output}"

    @pytest.mark.parametrize(
        "files",
        [
            pytest.param({"scratch.ts": Untracked(SIDE_EFFECT)}, id="untracked-file"),
            pytest.param({"named.ts": TYPES_ALONE}, id="file-of-types-alone"),
        ],
    )
    def test_a_file_with_nothing_to_count_passes(self, files: dict[str, str | Untracked]) -> None:
        """A file no test loads passes when it is untracked, or holds only types and so no line to reach.

        Args:
            files: The file.
        """
        run = self.run_step(files)

        assert run.status == 0, f"exit status {run.status}, expected 0: {run.output}"

    def test_a_directory_where_no_file_counts_passes_whatever_its_tests_reach(self) -> None:
        """A test reaching half of the only file, which the repository states as test code, passes."""
        run = self.run_step({"wise-ci.toml": '[tests]\ntest-code = ["index.ts"]\n', "index.ts": HALF_TESTED})

        assert run.status == 0, f"exit status {run.status}, expected 0: {run.output}"

    @pytest.mark.parametrize(
        ("location", "files"),
        [
            pytest.param("system", {}, id="beside-the-configuration"),
            pytest.param("src/system", {**UNDER_SRC, "vite.config.ts": VITE_ROOT}, id="under-a-configured-root"),
        ],
    )
    def test_a_vitest_test_under_a_stated_system_location_is_not_run(
        self, location: str, files: dict[str, str | None]
    ) -> None:
        """A failing Vitest test under a `[tests] system` location is left out, and the step passes.

        Args:
            location: The system location.
            files: The package's layout, where it is not the usual one.
        """
        system_test = DOUBLE_TEST.replace("./index", "../index").replace("toBe(4)", "toBe(5)")
        stated = {"wise-ci.toml": f'[tests]\nsystem = ["{location}"]\n', f"{location}/double.test.ts": system_test}

        run = self.run_step({**files, **stated})

        assert run.status == 0, f"exit status {run.status}, expected 0: {run.output}"

    @pytest.mark.parametrize(
        "files",
        [
            pytest.param({"Button.svelte": BUTTON}, id="no-test-loads-it"),
            pytest.param(
                {"Button.svelte": COUNTING_BUTTON, "button.test.ts": BUTTON_RENDERED_IN_NODE},
                id="a-node-test-renders-it",
            ),
        ],
    )
    def test_a_component_whose_handler_never_ran_fails(self, files: dict[str, str]) -> None:
        """A component counts in the form a browser runs, so its unpressed button fails, rendered in Node or not.

        Args:
            files: The component, and its Vitest test if any.
        """
        run = self.run_step(files)

        assert run.status == 1, f"exit status {run.status}, expected 1: {run.output}"
        assert run.unreached == ["Button.svelte"], f"files reported unreached {run.unreached}, not Button.svelte"

    @pytest.mark.parametrize(
        "files",
        [
            pytest.param({}, id="beside-a-vitest-test"),
            pytest.param({"index.ts": None, "index.test.ts": None}, id="with-no-vitest-test"),
        ],
    )
    def test_a_component_only_playwright_tests_passes(self, files: dict[str, str | None]) -> None:
        """CHK-2: a component whose every state Playwright alone tests passes.

        Args:
            files: The changes to the package's Vitest side.
        """
        run = self.run_step({**PLAYWRIGHT_TESTED, **files})

        assert run.status == 0, f"exit status {run.status}, expected 0: {run.output}"

    def test_a_component_with_an_untested_state_fails_naming_its_line(self) -> None:
        """CHK-2: a component Playwright tests in one of its two states fails, naming the file and the line."""
        run = self.run_step({**PLAYWRIGHT_TESTED, "card.spec.ts": CARD_SPEC_BEFORE_ALONE})

        assert run.status == 1, f"exit status {run.status}, expected 1: {run.output}"
        assert run.unreached == ["Card.svelte"], f"files reported unreached {run.unreached}, expected Card.svelte"
        row = rf"^\s*Card\.svelte\s*\|.*\|\s*{CARD_HANDLER_LINE}\s*$"
        assert re.search(row, run.output, re.MULTILINE), f"no row gives line {CARD_HANDLER_LINE}: {run.output}"

    def test_a_component_no_test_reaches_fails(self) -> None:
        """CHK-2: a component neither tool's tests reach fails by name, in a repository with no measured spec."""
        run = self.run_step({**PLAYWRIGHT_TESTED, "card.spec.ts": None})

        assert run.status == 1, f"exit status {run.status}, expected 1: {run.output}"
        assert run.unreached == ["Card.svelte"], f"files reported unreached {run.unreached}, expected Card.svelte"

    def test_a_component_only_a_system_spec_reaches_fails_and_that_spec_does_not_run(self) -> None:
        """CHK-2: a stated system spec is not run, though a measured spec in another folder has its file name."""
        system_spec = CARD_SPEC.replace("./test-site", "../test-site") + f"\nconsole.info('{SYSTEM_TEST_RAN}');\n"

        run = self.run_step(
            {
                **PLAYWRIGHT_TESTED,
                "wise-ci.toml": '[tests]\nsystem = ["system"]\n',
                "Plain.svelte": PLAIN,
                "card.spec.ts": PLAIN_SPEC,
                "system/card.spec.ts": system_spec,
            }
        )

        assert run.status == 1, f"exit status {run.status}, expected 1: {run.output}"
        assert run.unreached == ["Card.svelte"], f"files reported unreached {run.unreached}, expected Card.svelte"
        assert SYSTEM_TEST_RAN not in run.output, f"the system spec ran: {run.output}"

    @pytest.mark.parametrize(
        "files",
        [
            pytest.param(
                {"Plain.svelte": PLAIN, "plain.test.ts": PLAIN_LOADED_IN_NODE, "plain.spec.ts": PLAIN_SPEC},
                id="component-with-no-branch",
            ),
            pytest.param(
                {"size.svelte.ts": SIZE, "size.test.ts": SIZE_LOADED_IN_NODE, "size.spec.ts": SIZE_SPEC},
                id="svelte-module",
            ),
        ],
    )
    def test_a_svelte_file_playwright_covers_passes_though_a_node_test_loads_it(self, files: dict[str, str]) -> None:
        """The server form a Node test loads adds nothing to reach to a Svelte file Playwright covers.

        Args:
            files: The Svelte file, its Node test and its spec.
        """
        run = self.run_step({**PLAYWRIGHT_TESTED, **files})

        assert run.status == 0, f"exit status {run.status}, expected 0: {run.output}"

    @pytest.mark.parametrize(
        "files",
        [
            pytest.param(
                {"pick.ts": PICK, "pick.test.ts": PICK_FIRST_TEST, "pick.spec.ts": PICK_SECOND_SPEC},
                id="typescript-file-tested-in-node",
            ),
            pytest.param(
                {"toggle.svelte.ts": TOGGLE, "toggle.test.ts": TOGGLE_OFF_IN_JSDOM, "toggle.spec.ts": TOGGLE_ON_SPEC},
                id="svelte-module-tested-in-jsdom",
            ),
        ],
    )
    def test_two_branches_each_reached_by_one_tool_pass(self, files: dict[str, str]) -> None:
        """A file with two branches, one reached by Vitest and the other by Playwright, passes.

        Args:
            files: The file, its Vitest test and its spec.
        """
        run = self.run_step({**PLAYWRIGHT_TESTED, **files})

        assert run.status == 0, f"exit status {run.status}, expected 0: {run.output}"

    @pytest.mark.parametrize(
        "spec",
        [
            pytest.param(SPEC_LEAVING_NO_FILE, id="no-file"),
            pytest.param(SPEC_LEAVING_AN_EMPTY_RECORD, id="empty-record"),
        ],
    )
    def test_playwright_tests_that_leave_no_coverage_fail(self, spec: str) -> None:
        """Playwright tests that pass and leave nothing counted fail, though Vitest reaches every file.

        Args:
            spec: The spec.
        """
        run = self.run_step({"playwright.config.ts": PLAYWRIGHT_CONFIG, "empty.spec.ts": spec})

        assert run.status == 1, f"exit status {run.status}, expected 1: {run.output}"
        assert "left no coverage" in run.output, f"the output does not say no coverage was left: {run.output}"

    def test_a_failing_playwright_test_fails_though_everything_is_reached(self) -> None:
        """A failing Playwright test fails the step by itself, every line and branch being reached."""
        run = self.run_step({**PLAYWRIGHT_TESTED, "sum.spec.ts": FAILING_SPEC})

        assert run.status == 1, f"exit status {run.status}, expected 1: {run.output}"
        assert "adds wrongly" in run.output, f"the output does not name the failing test: {run.output}"
        assert run.unreached == [], f"files reported unreached {run.unreached}, expected none"

    def test_a_spec_of_a_nested_package_is_not_run_by_the_outer_one(self) -> None:
        """A failing spec is left out of the outer package's run when a nested one holds both configurations."""
        run = self.run_step({"playwright.config.ts": PLAYWRIGHT_CONFIG, **NESTED_SPEC})

        assert run.status == 0, f"exit status {run.status}, expected 0: {run.output}"

    @pytest.mark.parametrize(
        ("directory", "files"),
        [
            pytest.param("site", {}, id="the-nested-package"),
            pytest.param(".", {"site/playwright.config.ts": None}, id="the-outer-one-past-a-vite-configuration"),
            pytest.param(".", {"site/vite.config.ts": None}, id="the-outer-one-past-a-playwright-configuration"),
        ],
    )
    def test_a_spec_is_run_by_the_nearest_directory_holding_both_configurations(
        self, monkeypatch: pytest.MonkeyPatch, directory: str, files: dict[str, None]
    ) -> None:
        """A failing spec fails the run of the nearest directory tracking a Vite and a Playwright configuration.

        Args:
            monkeypatch: The case's patcher, which makes that directory the working directory.
            directory: That directory.
            files: The nested configuration that is absent, if any.
        """
        self.repo.seed({"playwright.config.ts": PLAYWRIGHT_CONFIG, **NESTED_SPEC, **files})
        monkeypatch.chdir(self.repo.root / directory)

        run = self.run_step({})

        assert run.status == 1, f"exit status {run.status}, expected 1: {run.output}"
        assert "adds wrongly" in run.output, f"the output does not name the failing spec: {run.output}"

    def test_the_whole_check_passes_a_package_both_tools_test(self, npm_cache: None) -> None:
        """The package with a Node test and a component Playwright tests passes `wise-ci typescript`.

        Args:
            npm_cache: Installs the shipped tools once per session.
        """
        self.repo.seed(PLAYWRIGHT_TESTED)
        self.repo.commit()

        run = self.repo.launch("typescript")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed': {run.output}"
