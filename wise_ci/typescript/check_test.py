"""Specifies `typescript` over a package in its own folder with its own lock and over a root npm workspace.

Each case launches the check as the runner does, in a temporary repository whose Node packages install offline: the
repository's `vitest` is a mock, a tracked package of one script that prints the directory it ran in.
"""

import json
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

import pytest

from wise_ci._testing.repo import FixtureRepo

MOCK_VITEST_PACKAGE = '{"name": "vitest", "version": "0.0.0", "bin": {"vitest": "cli.js"}}\n'
MOCK_VITEST_SCRIPT = '#!/usr/bin/env node\nconsole.log("mock-vitest ran in " + process.cwd());\n'
# Fails as the real one does when it alone judges code that only Playwright tests.
MOCK_VITEST_BELOW_THRESHOLD = "#!/usr/bin/env node\nprocess.exit(1);\n"
DECOY_VITEST_SCRIPT = '#!/bin/sh\necho "decoy-vitest ran"\n'
TSCONFIG = (
    '{"compilerOptions": {"target": "ES2022", "module": "ESNext", "moduleResolution": "bundler", "noEmit": true},'
    ' "include": ["*.ts"]}\n'
)
INDEX = "import { double } from './lib';\n\n/** Runs the package. */\nexport function run(): number {\n  return double(1);\n}\n"
USED = "/** Doubles a number. */\nexport function double(n: number): number {\n  return n * 2;\n}\n"
UNUSED = "\n/** Triples a number. */\nexport function triple(n: number): number {\n  return n * 3;\n}\n"
VITEST_CONFIG = "export default {};\n"
VITEST_MISSING = "typescript: not judged, node_modules/.bin/vitest is not found in pkg"
PLAYWRIGHT_CONFIG = "export default {};\n"
PLAYWRIGHT_MISSING = "typescript: not judged, node_modules/.bin/playwright is not found in pkg"
SPEC = "console.info('page');\n"


def dump(value: object) -> str:
    """Render JSON the way npm writes it.

    Args:
        value: The JSON value.

    Returns:
        Two-space-indented text ending in a newline.
    """
    return json.dumps(value, indent=2) + "\n"


class Layout(NamedTuple):
    """Where a repository keeps its package, its `package.json` files and its locks.

    Attributes:
        package: The package's directory under the root.
        files: Every tracked file of the package's manifest, locks and mock `vitest`, with its text.
    """

    package: str
    files: dict[str, str]


def own_lock(with_vitest: bool = True) -> Layout:
    """Describe a package in its own folder with its own lock, and no `package.json` at the root.

    Args:
        with_vitest: Whether the package depends on `vitest`, linked from a folder of the package.

    Returns:
        The layout.
    """
    manifest = {"name": "own", "version": "0.0.0", "private": True, "type": "module"}
    packages: dict[str, object] = {"": manifest}
    files = {"pkg/package.json": dump(manifest)}
    if with_vitest:
        depending = {**manifest, "devDependencies": {"vitest": "file:vendor/vitest"}}
        packages = {
            "": depending,
            "node_modules/vitest": {"resolved": "vendor/vitest", "link": True},
            "vendor/vitest": {"version": "0.0.0", "dev": True, "bin": {"vitest": "cli.js"}},
        }
        files = {
            "pkg/package.json": dump(depending),
            "pkg/vendor/vitest/package.json": MOCK_VITEST_PACKAGE,
            "pkg/vendor/vitest/cli.js": MOCK_VITEST_SCRIPT,
        }
    lock = {"name": "own", "version": "0.0.0", "lockfileVersion": 3, "requires": True, "packages": packages}
    return Layout("pkg", {**files, "pkg/package-lock.json": dump(lock)})


def root_workspace() -> Layout:
    """Describe a root npm workspace holding the package and the mock `vitest`, with one lock at the root.

    Returns:
        The layout; `vitest` is installed once, in the root's `node_modules`.
    """
    members = ["pkg", "tools/vitest"]
    root = {"name": "root", "version": "0.0.0", "private": True, "workspaces": members}
    lock = {
        "name": "root",
        "version": "0.0.0",
        "lockfileVersion": 3,
        "requires": True,
        "packages": {
            "": {"name": "root", "version": "0.0.0", "workspaces": members},
            "node_modules/pkg": {"resolved": "pkg", "link": True},
            "node_modules/vitest": {"resolved": "tools/vitest", "link": True},
            "pkg": {"version": "0.0.0"},
            "tools/vitest": {"version": "0.0.0", "bin": {"vitest": "cli.js"}},
        },
    }
    return Layout(
        "pkg",
        {
            "package.json": dump(root),
            "package-lock.json": dump(lock),
            "pkg/package.json": dump({"name": "pkg", "version": "0.0.0", "private": True, "type": "module"}),
            "tools/vitest/package.json": MOCK_VITEST_PACKAGE,
            "tools/vitest/cli.js": MOCK_VITEST_SCRIPT,
        },
    )


LAYOUTS = [
    pytest.param(own_lock, id="package-with-its-own-lock"),
    pytest.param(root_workspace, id="root-npm-workspace"),
]


class TestTypescriptLayouts:
    """`typescript` launched over one package, in each layout, with and without an unused export."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, npm_cache: None) -> None:
        """Make an empty repository under the session's warm install of the shipped tools.

        Args:
            tmp_path: The case's temporary directory.
            npm_cache: Installs the shipped tools once per session.
        """
        self.tmp_path = tmp_path
        self.repo = FixtureRepo(tmp_path / "repo")

    def commit_package(self, layout: Layout, unused: bool) -> None:
        """Write and commit the layout, with its package's sources.

        Args:
            layout: Where the package, its manifests and its locks go.
            unused: Whether the package exports a function nothing imports.
        """
        sources = {
            "index.ts": INDEX,
            "lib.ts": USED + (UNUSED if unused else ""),
            "tsconfig.json": TSCONFIG,
            "vitest.config.ts": VITEST_CONFIG,
        }
        self.repo.seed(layout.files)
        self.repo.seed({f"{layout.package}/{name}": text for name, text in sources.items()})
        self.repo.commit()

    @pytest.mark.parametrize("make_layout", LAYOUTS)
    def test_unused_export_fails(self, make_layout: Callable[[], Layout]) -> None:
        """An unused export in the package fails the check and is named, in either layout.

        Args:
            make_layout: Builds the layout.
        """
        layout = make_layout()
        self.commit_package(layout, unused=True)

        run = self.repo.launch("typescript")

        assert run.verdict == "failed", f"verdict was {run.verdict!r}, expected 'failed'"
        assert "triple" in run.output, f"standard output {run.output!r} does not name the unused export triple"

    @pytest.mark.parametrize("make_layout", LAYOUTS)
    def test_package_without_unused_export_passes(self, make_layout: Callable[[], Layout]) -> None:
        """The same package without the unused export passes, in either layout.

        Args:
            make_layout: Builds the layout.
        """
        layout = make_layout()
        self.commit_package(layout, unused=False)

        run = self.repo.launch("typescript")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed': {run.output!r}"

    @pytest.mark.parametrize("make_layout", LAYOUTS)
    def test_coverage_runs_the_installed_vitest_in_the_package(self, make_layout: Callable[[], Layout]) -> None:
        """The coverage step runs the `vitest` the lock installed, from the package's directory, in either layout.

        Args:
            make_layout: Builds the layout.
        """
        layout = make_layout()
        self.commit_package(layout, unused=False)
        package_dir = self.repo.root / layout.package

        run = self.repo.launch("typescript")

        expected = f"mock-vitest ran in {package_dir.resolve()}"
        assert expected in run.output, f"standard output {run.output!r} lacks {expected!r}"

    def test_missing_vitest_is_not_judged_whatever_lies_above_the_repository(self) -> None:
        """Where no lock installs `vitest`, the step is not judged, though one stands above the repository root."""
        self.commit_package(own_lock(with_vitest=False), unused=False)
        decoy = self.tmp_path / "node_modules" / ".bin" / "vitest"
        decoy.parent.mkdir(parents=True)
        decoy.write_text(DECOY_VITEST_SCRIPT)
        decoy.chmod(0o755)

        run = self.repo.launch("typescript")

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}, expected 'not judged'"
        assert "decoy-vitest" not in run.output, f"a vitest above the repository root ran: {run.output!r}"
        assert VITEST_MISSING in run.output, f"output {run.output!r} lacks {VITEST_MISSING!r}"

    @pytest.mark.parametrize(
        ("unused", "verdict"),
        [pytest.param(False, "not judged", id="alone"), pytest.param(True, "failed", id="beside-a-failure")],
    )
    def test_spec_with_no_playwright_configuration_is_not_judged(self, unused: bool, verdict: str) -> None:
        """A spec beside a Vitest configuration and no Playwright one is named, not judged; a failure stays one.

        Args:
            unused: Whether the package also exports a function nothing imports, which fails the check.
            verdict: The check's verdict.
        """
        self.repo.seed({"pkg/page.spec.ts": SPEC})
        self.commit_package(own_lock(), unused=unused)

        run = self.repo.launch("typescript")

        assert run.verdict == verdict, f"verdict was {run.verdict!r}, expected {verdict!r}: {run.output!r}"
        assert "pkg/page.spec.ts" in run.output, f"output {run.output!r} does not name the spec nothing runs"

    def test_system_spec_with_no_playwright_configuration_passes(self) -> None:
        """A spec stated under `[tests] system` is the repository's own to run, so no Playwright configuration passes."""
        self.repo.seed({"wise-ci.toml": '[tests]\nsystem = ["pkg/page.spec.ts"]\n', "pkg/page.spec.ts": SPEC})
        self.commit_package(own_lock(), unused=False)

        run = self.repo.launch("typescript")

        assert run.verdict == "passed", f"verdict was {run.verdict!r}, expected 'passed': {run.output!r}"

    def test_missing_playwright_is_not_judged(self) -> None:
        """Where a Playwright configuration is tracked and no lock installs `playwright`, the check is not judged."""
        self.repo.seed({"pkg/playwright.config.ts": PLAYWRIGHT_CONFIG})
        self.commit_package(own_lock(), unused=False)

        run = self.repo.launch("typescript")

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}, expected 'not judged': {run.output!r}"
        assert PLAYWRIGHT_MISSING in run.output, f"output {run.output!r} lacks {PLAYWRIGHT_MISSING!r}"

    def test_missing_playwright_with_a_spec_to_run_is_not_judged_rather_than_failed(self) -> None:
        """Where the missing `playwright` has a spec to run, Vitest does not judge the coverage without it."""
        layout = own_lock()
        layout.files["pkg/vendor/vitest/cli.js"] = MOCK_VITEST_BELOW_THRESHOLD
        self.repo.seed({"pkg/playwright.config.ts": PLAYWRIGHT_CONFIG, "pkg/page.spec.ts": SPEC})
        self.commit_package(layout, unused=False)

        run = self.repo.launch("typescript")

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}, expected 'not judged': {run.output!r}"
        assert PLAYWRIGHT_MISSING in run.output, f"output {run.output!r} lacks {PLAYWRIGHT_MISSING!r}"
