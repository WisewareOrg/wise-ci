"""Specifies which files `typescript` counts toward coverage, run by the real `vitest` over a temporary repository.

The repository's lock is made on the fly by npm and installed by the check's own `npm ci`, so both need the registry.
"""

import json
import subprocess
from pathlib import Path

import pytest

from wise_ci import _npm
from wise_ci._testing.repo import FixtureRepo, Untracked

MANIFEST = {
    "name": "covered",
    "version": "0.0.0",
    "private": True,
    "type": "module",
    "devDependencies": {
        "vitest": "^4.0.0",
        "@vitest/coverage-istanbul": "^4.0.0",
        "svelte": "5.63.0",
        "@sveltejs/vite-plugin-svelte": "^6.0.0",
    },
}
VITEST_CONFIG = (
    "import { svelte } from '@sveltejs/vite-plugin-svelte';\n\n"
    "export default {\n  plugins: [svelte()],\n  test: { include: ['**/*.test.ts'] },\n"
    "  coverage: { include: ['index.ts'] },\n};\n"
)
SIDE_EFFECT = "console.info('loaded');\n"
DOUBLE = "/** Doubles a number. */\nexport function double(n: number): number {\n  return n * 2;\n}\n"
INDEX_TEST = (
    "import { expect, test } from 'vitest';\nimport { double } from './index';\n\n"
    "test('doubles', () => {\n  expect(double(2)).toBe(4);\n});\n"
)
REACHING_TEST = "import './other';\n" + INDEX_TEST
TSCONFIG = (
    '{"compilerOptions": {"target": "ES2022", "module": "ESNext", "moduleResolution": "bundler", "noEmit": true},'
    ' "include": ["**/*.ts", "**/*.mts", "**/*.cts", "**/*.svelte"]}\n'
)
CARD = (
    "<!-- @component Shows a name. -->\n"
    '<script lang="ts">\n  const { name }: { name: string } = $props();\n</script>\n\n<p>{name}</p>\n'
)
RENDERING_TEST = (
    "import { render } from 'svelte/server';\nimport { expect, test } from 'vitest';\n"
    "import Card from './Card.svelte';\n\n"
    "test('renders', () => {\n  expect(render(Card, { props: { name: 'a' } }).body).toContain('a');\n});\n"
)
THRESHOLD = "does not meet global threshold"


@pytest.fixture(scope="session")
def lock(tmp_path_factory: pytest.TempPathFactory) -> str:
    """Resolve the manifest's real `vitest` and coverage provider into a lock, once per session.

    Args:
        tmp_path_factory: The session's temporary directory factory.

    Returns:
        The text of the `package-lock.json`.
    """
    folder = tmp_path_factory.mktemp("lock")
    (folder / "package.json").write_text(json.dumps(MANIFEST))
    npm = ["node", str(_npm.wheel() / "lib/node_modules/npm/bin/npm-cli.js")]
    subprocess.run([*npm, "install", "--package-lock-only", "--ignore-scripts"], cwd=folder, check=True)
    return (folder / "package-lock.json").read_text()


class TestTypescriptCoverage:
    """`typescript` over a package whose test imports one file, with other files in and out of the count."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, npm_cache: None, lock: str) -> None:
        """Commit the package whose test reaches `index.ts` alone, under the real `vitest`.

        Args:
            tmp_path: The case's temporary directory.
            npm_cache: Installs the shipped tools once per session.
            lock: The package's lock.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.seed(
            {
                "package.json": json.dumps(MANIFEST, indent=2) + "\n",
                "package-lock.json": lock,
                "tsconfig.json": TSCONFIG,
                "vitest.config.js": VITEST_CONFIG,
                "index.ts": DOUBLE,
                "index.test.ts": INDEX_TEST,
            }
        )

    def launch(self) -> tuple[str, str]:
        """Commit and run the check.

        Returns:
            The verdict and the standard output.
        """
        self.repo.commit()
        run = self.repo.launch("typescript")
        return run.verdict, run.output

    def test_tracked_file_no_test_imports_fails(self) -> None:
        """A tracked file no test imports fails the check, though the configuration counts `index.ts` alone."""
        self.repo.seed({"other.ts": SIDE_EFFECT})

        verdict, output = self.launch()

        assert verdict == "failed", f"verdict was {verdict!r}, expected 'failed': {output!r}"
        assert THRESHOLD in output, f"output {output!r} has no coverage threshold failure"

    def test_same_file_imported_by_a_test_passes(self) -> None:
        """The same package, its test importing the file, passes."""
        self.repo.seed({"other.ts": SIDE_EFFECT, "index.test.ts": REACHING_TEST})

        verdict, output = self.launch()

        assert verdict == "passed", f"verdict was {verdict!r}, expected 'passed': {output!r}"

    def test_file_in_a_folder_named_with_glob_characters_is_counted(self) -> None:
        """A tracked file under a folder such as SvelteKit's `[job]` that no test imports fails the check."""
        self.repo.seed({"routes/[job]/page.ts": SIDE_EFFECT})

        verdict, output = self.launch()

        assert verdict == "failed", f"verdict was {verdict!r}, expected 'failed': {output!r}"
        assert THRESHOLD in output, f"output {output!r} has no coverage threshold failure"

    @pytest.mark.parametrize(
        "path, content",
        [
            pytest.param("read-mock.ts", SIDE_EFFECT, id="test-code-by-its-name"),
            pytest.param("types.d.ts", "declare const unit: number;\n", id="type-declaration"),
            pytest.param("scratch.ts", Untracked(SIDE_EFFECT), id="untracked-file"),
            pytest.param("build.config.ts", SIDE_EFFECT, id="config-file-ts"),
            pytest.param("build.config.mts", SIDE_EFFECT, id="config-file-mts"),
            pytest.param("build.config.cts", SIDE_EFFECT, id="config-file-cts"),
            pytest.param("read.spec.ts", SIDE_EFFECT, id="spec-file-ts"),
            pytest.param("read.spec.mts", SIDE_EFFECT, id="spec-file-mts"),
            pytest.param("read.spec.cts", SIDE_EFFECT, id="spec-file-cts"),
        ],
    )
    def test_file_that_is_not_product_code_is_not_counted(self, path: str, content: str | Untracked) -> None:
        """A file no test imports passes when it is not product code, by its name, kind or tracking.

        Args:
            path: The file's path.
            content: The file's text, or its text as untracked.
        """
        self.repo.seed({path: content})

        verdict, output = self.launch()

        assert verdict == "passed", f"verdict was {verdict!r}, expected 'passed': {output!r}"

    def test_svelte_component_no_test_imports_fails(self) -> None:
        """A tracked `.svelte` file no test imports fails the check."""
        self.repo.seed({"Card.svelte": CARD})

        verdict, output = self.launch()

        assert verdict == "failed", f"verdict was {verdict!r}, expected 'failed': {output!r}"
        assert THRESHOLD in output, f"output {output!r} has no coverage threshold failure"

    def test_svelte_component_a_test_renders_passes(self) -> None:
        """The same component, rendered by a test, passes."""
        self.repo.seed({"Card.svelte": CARD, "card.test.ts": RENDERING_TEST})

        verdict, output = self.launch()

        assert verdict == "passed", f"verdict was {verdict!r}, expected 'passed': {output!r}"
