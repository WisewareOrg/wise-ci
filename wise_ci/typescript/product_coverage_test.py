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
from wise_ci.typescript.product_coverage import is_product, unrun_specs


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
CARD_HANDLER_LINE = CARD[: CARD.index("greeting = 'Hello'")].count("\n") + 1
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
CARD_SPEC_FOCUSED = CARD_SPEC.replace("test('shows the card after", "test.only('shows the card after")
CARD_SPEC_BEFORE_ALONE = CARD_SPEC[: CARD_SPEC.index("\ntest('shows the card after")]
# What a spec needs to visit a component's page.
PLAYWRIGHT = {
    "playwright.config.ts": PLAYWRIGHT_CONFIG,
    "test-site.ts": TEST_SITE,
    "test-page.ts": TEST_PAGE,
    "index.html": TEST_PAGE_HTML,
}
PLAYWRIGHT_TESTED = {**PLAYWRIGHT, "Card.svelte": CARD, "card.spec.ts": CARD_SPEC}

SIDE_EFFECT = "console.info('loaded');\n"
# Stops a tool that loads it as a test.
THROWING = "throw new Error('ran as a test');\n"
TYPES_ALONE = "/** A thing with a name. */\nexport interface Named {\n  name: string;\n}\n"
HALF_TESTED = DOUBLE + "\n/** Triples a number. */\nexport function triple(n: number): number {\n  return n * 3;\n}\n"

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
MOCK_SPEC = """\
import { expect, test } from './test-site';

test('loads the mock', async ({ page, visit }) => {
  await visit('');
  expect(await page.evaluate(async () => (await import('/read-mock.ts')).double(1))).toBe(2);
});
"""
# The package's code and test in `src`, which the configuration makes the root Vitest works from.
UNDER_SRC = {"index.ts": None, "index.test.ts": None, "src/index.ts": DOUBLE, "src/index.test.ts": DOUBLE_TEST}
VITE_ROOT = vite_config(TESTS, root="src")
VITEST_ROOT = vite_config(f"{TESTS}, root: 'src'")
# A package under the first, with its own configuration and tests.
NESTED = {"site/vite.config.ts": VITE_CONFIG, "site/index.ts": DOUBLE, "site/index.test.ts": DOUBLE_TEST}
# A spec in a directory that holds both tools' configurations.
NESTED_SPEC = {
    "site/vite.config.ts": VITE_CONFIG,
    "site/playwright.config.ts": PLAYWRIGHT_CONFIG,
    "site/sum.spec.ts": FAILING_SPEC,
}
FAILING_SYSTEM_TEST = "import { expect, test } from 'vitest';\n\ntest('fails', () => {\n  expect(1).toBe(2);\n});\n"


def loading(module: str) -> str:
    """Write the package's own test file with a module loaded in Node besides.

    Args:
        module: The module's path from the package's directory.

    Returns:
        The test file's text.
    """
    return f"import './{module}';\n{DOUBLE_TEST}"


def stating(key: str, entry: str) -> dict[str, str]:
    """State one entry of a `[tests]` list.

    Args:
        key: The list's key.
        entry: The entry.

    Returns:
        The `wise-ci.toml` holding it.
    """
    return {"wise-ci.toml": f'[tests]\n{key} = ["{entry}"]\n'}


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


@pytest.mark.parametrize(
    ("files", "unrun"),
    [
        pytest.param({"web/vite.config.ts": "", "web/playwright.config.ts": ""}, [], id="both-configurations"),
        pytest.param({"web/vite.config.ts": ""}, ["web/src/a.spec.ts"], id="vite-alone"),
        pytest.param({"web/playwright.config.ts": ""}, ["web/src/a.spec.ts"], id="playwright-alone"),
        pytest.param(stating("system", "web/src"), [], id="neither-for-a-system-spec"),
    ],
)
def test_a_spec_with_no_directory_holding_both_configurations_above_it_is_unrun(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, files: dict[str, str], unrun: list[str]
) -> None:
    """A measured spec is listed unless one directory at or above it tracks a Vite and a Playwright configuration.

    Args:
        tmp_path: The case's temporary directory.
        monkeypatch: The case's patcher.
        files: The configurations tracked beside the spec.
        unrun: The specs listed.
    """
    repo = FixtureRepo(tmp_path / "repo")
    repo.seed({"web/src/a.spec.ts": "", **files})
    monkeypatch.chdir(repo.root)

    listed = unrun_specs()

    assert listed == unrun, f"specs listed as unrun {listed}, expected {unrun}"


Files = Mapping[str, str | Untracked | None]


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
        """Track the package in a repository with its dependencies installed.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capfd: The captured output, that of child processes included.
            installed_package: The installed package.
        """
        self.capfd = capfd
        self.monkeypatch = monkeypatch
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
        monkeypatch.setenv("PATH", _npm.child_env()["PATH"])
        monkeypatch.setenv("NO_COLOR", "1")
        # The caller's own, which the step must not read: a folder with no coverage in it fails.
        monkeypatch.setenv("ISTANBUL_TEMP_DIR", str(tmp_path / "caller"))
        (tmp_path / "caller").mkdir()

    def run_step(self, files: Files, directory: str = ".") -> StepRun:
        """Commit the case's files over the package and run the coverage step.

        Args:
            files: Each path and its text, its text as untracked, or None to remove it.
            directory: The directory the step runs in, from the repository root.

        Returns:
            What the step did.
        """
        self.repo.seed(files)
        self.repo.commit()
        self.monkeypatch.chdir(self.repo.root / directory)
        status = product_coverage.main()
        output = "".join(self.capfd.readouterr())
        unreached = re.findall(r"^ERROR: Coverage for \w+ .* does not meet .* for (.+)$", output, re.MULTILINE)
        return StepRun(status, output, sorted(set(unreached)))

    @pytest.mark.parametrize(
        ("files", "directory"),
        [
            pytest.param({"other.ts": SIDE_EFFECT, "index.test.ts": loading("other")}, ".", id="file-a-test-loads"),
            pytest.param({"scratch.ts": Untracked(SIDE_EFFECT)}, ".", id="untracked-file"),
            pytest.param({"named.ts": TYPES_ALONE}, ".", id="file-of-types-alone"),
            pytest.param({"index.ts": HALF_TESTED, **stating("test-code", "index.ts")}, ".", id="no-file-counts"),
            pytest.param(
                {**NESTED, "site/helper.ts": SIDE_EFFECT, **stating("test-code", "site/helper.ts")},
                "site",
                id="test-code-stated-at-the-repository-root",
            ),
            pytest.param({**UNDER_SRC, "vite.config.ts": VITE_ROOT}, ".", id="root-set-for-vite"),
            pytest.param({**UNDER_SRC, "vite.config.ts": VITEST_ROOT}, ".", id="root-set-for-vitest"),
            pytest.param(
                {"system/fails.test.ts": FAILING_SYSTEM_TEST, **stating("system", "system")},
                ".",
                id="failing-vitest-system-test",
            ),
            pytest.param(
                {
                    **UNDER_SRC,
                    "vite.config.ts": VITE_ROOT,
                    "src/system/fails.test.ts": FAILING_SYSTEM_TEST,
                    **stating("system", "src/system"),
                },
                ".",
                id="failing-vitest-system-test-under-a-set-root",
            ),
            pytest.param(
                {**NESTED, "site/index.ts": HALF_TESTED, "site/other.ts": SIDE_EFFECT},
                ".",
                id="unreached-files-of-a-nested-package",
            ),
            pytest.param(
                {"playwright.config.ts": PLAYWRIGHT_CONFIG, **NESTED_SPEC}, ".", id="failing-spec-of-a-nested-package"
            ),
            pytest.param(PLAYWRIGHT_TESTED, ".", id="component-playwright-alone-tests"),
            pytest.param(
                {**PLAYWRIGHT_TESTED, "index.ts": None, "index.test.ts": None}, ".", id="package-with-no-vitest-test"
            ),
            pytest.param(
                {
                    **PLAYWRIGHT_TESTED,
                    "index.ts": None,
                    "index.test.ts": None,
                    "system/fails.test.ts": FAILING_SYSTEM_TEST,
                    **stating("system", "system"),
                },
                ".",
                id="package-whose-only-vitest-test-is-a-system-test",
            ),
            pytest.param(
                {
                    **PLAYWRIGHT,
                    "Card.svelte": CARD,
                    "routes/[job]/card.spec.ts": CARD_SPEC.replace("./test-site", "../../test-site"),
                },
                ".",
                id="spec-in-a-folder-named-as-a-glob",
            ),
            pytest.param(
                {**PLAYWRIGHT, "read-mock.ts": HALF_TESTED, "read.spec.ts": MOCK_SPEC},
                ".",
                id="half-reached-mock-a-browser-loads",
            ),
            pytest.param(
                {
                    **PLAYWRIGHT,
                    "Plain.svelte": PLAIN,
                    "index.test.ts": loading("Plain.svelte"),
                    "plain.spec.ts": PLAIN_SPEC,
                },
                ".",
                id="component-a-node-test-loads-too",
            ),
            pytest.param(
                {
                    **PLAYWRIGHT,
                    "size.svelte.ts": SIZE,
                    "index.test.ts": loading("size.svelte"),
                    "size.spec.ts": SIZE_SPEC,
                },
                ".",
                id="svelte-module-a-node-test-loads-too",
            ),
            pytest.param(
                {**PLAYWRIGHT, "pick.ts": PICK, "pick.test.ts": PICK_FIRST_TEST, "pick.spec.ts": PICK_SECOND_SPEC},
                ".",
                id="branches-reached-in-node-and-by-playwright",
            ),
            pytest.param(
                {
                    **PLAYWRIGHT,
                    "toggle.svelte.ts": TOGGLE,
                    "toggle.test.ts": TOGGLE_OFF_IN_JSDOM,
                    "toggle.spec.ts": TOGGLE_ON_SPEC,
                },
                ".",
                id="branches-reached-in-jsdom-and-by-playwright",
            ),
        ],
    )
    def test_a_package_whose_own_product_code_is_all_reached_passes(self, files: Files, directory: str) -> None:
        """LANG-5, CHK-2: code either tool reaches passes, and nothing uncounted, or another's to run, fails the step.

        Args:
            files: The case's files over the package.
            directory: The directory the step runs in.
        """
        run = self.run_step(files, directory)

        assert run.status == 0, f"exit status {run.status}, expected 0: {run.output}"

    @pytest.mark.parametrize(
        ("files", "directory", "unreached"),
        [
            pytest.param({"other.ts": SIDE_EFFECT}, ".", "other.ts", id="file-no-test-loads"),
            pytest.param({"other.mts": SIDE_EFFECT}, ".", "other.mts", id="mts-file-no-test-loads"),
            pytest.param(
                {"routes/[job]/page.ts": SIDE_EFFECT},
                ".",
                "routes/[job]/page.ts",
                id="file-in-a-folder-named-as-a-glob",
            ),
            pytest.param({"pick.ts": PICK, "pick.test.ts": PICK_FIRST_TEST}, ".", "pick.ts", id="branch-alone"),
            pytest.param(
                {**UNDER_SRC, "vite.config.ts": VITE_ROOT, "src/other.ts": SIDE_EFFECT},
                ".",
                "src/other.ts",
                id="root-set-for-vite",
            ),
            pytest.param(
                {**UNDER_SRC, "vite.config.ts": VITEST_ROOT, "src/other.ts": SIDE_EFFECT},
                ".",
                "src/other.ts",
                id="root-set-for-vitest",
            ),
            pytest.param(
                {"vite.config.ts": vite_config(f"{TESTS}, coverage: {{ changed: 'HEAD' }}"), "other.ts": SIDE_EFFECT},
                ".",
                "other.ts",
                id="coverage-set-to-changed-files",
            ),
            pytest.param(
                {"vite.config.ts": vite_config(f"{TESTS}, setupFiles: ['prepare.ts']"), "prepare.ts": HALF_TESTED},
                ".",
                "prepare.ts",
                id="half-reached-setup-file",
            ),
            pytest.param(
                {**PLAYWRIGHT_TESTED, "vite.config.ts": vite_config("include: ['index.ts']"), "index.test.ts": None},
                ".",
                "index.ts",
                id="file-set-as-the-only-vitest-test",
            ),
            pytest.param(
                {**PLAYWRIGHT_TESTED, "app.spec.ts": THROWING, **stating("product-code", "app.spec.ts")},
                ".",
                "app.spec.ts",
                id="stated-product-code-named-as-a-spec",
            ),
            pytest.param({**NESTED, "site/other.ts": SIDE_EFFECT}, "site", "other.ts", id="nested-package"),
            pytest.param({"Button.svelte": BUTTON}, ".", "Button.svelte", id="handler-no-test-loads"),
            pytest.param(
                {"Button.svelte": COUNTING_BUTTON, "button.test.ts": BUTTON_RENDERED_IN_NODE},
                ".",
                "Button.svelte",
                id="handler-of-a-component-node-renders",
            ),
            pytest.param(
                {**PLAYWRIGHT_TESTED, "card.spec.ts": None}, ".", "Card.svelte", id="component-no-test-reaches"
            ),
            pytest.param(
                {
                    **PLAYWRIGHT_TESTED,
                    "Plain.svelte": PLAIN,
                    "card.spec.ts": PLAIN_SPEC,
                    "system/card.spec.ts": CARD_SPEC.replace("./test-site", "../test-site"),
                    **stating("system", "system"),
                },
                ".",
                "Card.svelte",
                id="component-a-system-spec-of-the-same-name-reaches",
            ),
        ],
    )
    def test_product_code_not_all_reached_fails_naming_its_file(
        self, files: Files, directory: str, unreached: str
    ) -> None:
        """LANG-5, CHK-2: a counted file with a line or branch no measured test reaches fails, and it alone is named.

        Args:
            files: The case's files over the package.
            directory: The directory the step runs in.
            unreached: The file named.
        """
        run = self.run_step(files, directory)

        assert run.status == 1, f"exit status {run.status}, expected 1: {run.output}"
        assert run.unreached == [unreached], f"files reported unreached {run.unreached}, expected {[unreached]}"

    @pytest.mark.parametrize(
        ("files", "directory", "message"),
        [
            pytest.param(
                {"index.test.ts": "import { double } from './index';\n\ndouble(2);\n"},
                ".",
                r"No test suite found in file .*/index\.test\.ts",
                id="test-file-holding-no-test",
            ),
            pytest.param(
                {"vite.config.ts": vite_config("include: ['**/*.ts']"), "index.ts": HALF_TESTED},
                ".",
                r"No test suite found in file .*/index\.ts",
                id="every-file-set-as-a-vitest-test",
            ),
            pytest.param(
                {
                    "vite.config.ts": vite_config(""),
                    "app.spec.ts": SIDE_EFFECT,
                    **stating("product-code", "app.spec.ts"),
                },
                ".",
                r"No test suite found in file .*/app\.spec\.ts",
                id="stated-product-code-vitest-takes-for-a-test",
            ),
            pytest.param(
                {"playwright.config.ts": PLAYWRIGHT_CONFIG, "empty.spec.ts": SPEC_LEAVING_NO_FILE},
                ".",
                "left no coverage",
                id="playwright-leaving-no-file",
            ),
            pytest.param(
                {"playwright.config.ts": PLAYWRIGHT_CONFIG, "empty.spec.ts": SPEC_LEAVING_AN_EMPTY_RECORD},
                ".",
                "left no coverage",
                id="playwright-leaving-an-empty-record",
            ),
            pytest.param({**PLAYWRIGHT_TESTED, "sum.spec.ts": FAILING_SPEC}, ".", "adds wrongly", id="failing-spec"),
            pytest.param(
                {**PLAYWRIGHT_TESTED, "card.spec.ts": CARD_SPEC_FOCUSED}, ".", "--forbid-only", id="focused-spec"
            ),
            pytest.param(
                {"playwright.config.ts": PLAYWRIGHT_CONFIG, **NESTED_SPEC},
                "site",
                "adds wrongly",
                id="failing-spec-of-the-nested-package-itself",
            ),
            pytest.param(
                {"playwright.config.ts": PLAYWRIGHT_CONFIG, **NESTED_SPEC, "site/playwright.config.ts": None},
                ".",
                "adds wrongly",
                id="failing-spec-below-a-vite-configuration-alone",
            ),
            pytest.param(
                {"playwright.config.ts": PLAYWRIGHT_CONFIG, **NESTED_SPEC, "site/vite.config.ts": None},
                ".",
                "adds wrongly",
                id="failing-spec-below-a-playwright-configuration-alone",
            ),
        ],
    )
    def test_a_test_run_that_proves_nothing_fails_saying_why(self, files: Files, directory: str, message: str) -> None:
        """A failing, focused or absent test, or one that leaves no coverage, fails with no file reported unreached.

        Args:
            files: The case's files over the package.
            directory: The directory the step runs in.
            message: A pattern the output holds.
        """
        run = self.run_step(files, directory)

        assert run.status == 1, f"exit status {run.status}, expected 1: {run.output}"
        assert re.search(message, run.output), f"the output does not hold {message!r}: {run.output}"
        assert run.unreached == [], f"files reported unreached {run.unreached}, expected none"

    def test_a_component_with_an_untested_state_fails_naming_its_line(self) -> None:
        """CHK-2: a component Playwright tests in one of its two states fails, naming the file and the line."""
        run = self.run_step({**PLAYWRIGHT_TESTED, "card.spec.ts": CARD_SPEC_BEFORE_ALONE})

        assert run.status == 1, f"exit status {run.status}, expected 1: {run.output}"
        assert run.unreached == ["Card.svelte"], f"files reported unreached {run.unreached}, expected Card.svelte"
        row = rf"^\s*Card\.svelte\s*\|.*\|\s*{CARD_HANDLER_LINE}\s*$"
        assert re.search(row, run.output, re.MULTILINE), f"no row gives line {CARD_HANDLER_LINE}: {run.output}"

    def test_the_whole_check_passes_a_package_both_tools_test(self, npm_cache: None) -> None:
        """The package with a Node test and a component Playwright tests passes `wise-ci typescript`.

        Args:
            npm_cache: Installs the shipped tools once per session.
        """
        self.repo.seed(PLAYWRIGHT_TESTED)
        self.repo.commit()

        run = self.repo.launch("typescript")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed': {run.output}"
