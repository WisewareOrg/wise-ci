"""Runs each TypeScript project's own Vitest measured and judges that it reaches all of the project's product code.

The parts run in the order `locations`, `install`, `tests`, `skips`, `system tier`, `reach`, each under a
`typescript_coverage: <name>` header; `locations` stops the check when the repository's statement is unusable, and
`install` stops it when a project cannot be installed. Each project is judged from its own directory, and a part prints
the lines of every project in turn. The contract is README.md. The verdict is not judged if any part could not judge,
else failed if any part failed.
"""

import json
import re
import shutil
import subprocess
import tempfile
from collections.abc import Collection, Sequence
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple

from wise_ci import _config, _coverage
from wise_ci._runner import Verdict
from wise_ci.typescript import projects
from wise_ci.typescript_coverage import report

NAME = __name__.split(".")[1]
COVERAGE_PACKAGE = "@vitest/coverage-istanbul"
VITEST = "node_modules/vitest/vitest.mjs"
_GLOB_SPECIAL = re.compile(r"([\\*?\[\]{}()!+@|])")
_SKIPPED = frozenset({"skipped", "pending", "todo"})


class Judged(NamedTuple):
    """What one project's run found, part by part.

    Attributes:
        tests: The lines of the `tests` part.
        skips: The lines of the `skips` part.
        system: The lines of the `system tier` part.
        reach: The lines of the `reach` part.
        verdicts: The verdicts the project's parts reached.
    """

    tests: list[str]
    skips: list[str]
    system: list[str]
    reach: list[str]
    verdicts: list[Verdict]


def _glob(path: str) -> str:
    """Write a path as a glob that matches only itself.

    Args:
        path: The path.

    Returns:
        The path with every glob character escaped.
    """
    return _GLOB_SPECIAL.sub(r"\\\1", path)


def _local(project: projects.Project, path: str) -> str:
    """Name a file of a project by its path under the project's directory.

    Args:
        project: The project.
        path: The file's repository-relative path.

    Returns:
        The path under the project's directory.
    """
    return path if project.directory == "." else str(PurePosixPath(path).relative_to(project.directory))


def _under(project: projects.Project, path: str) -> bool:
    """Tell whether a path lies under a project's directory.

    Args:
        project: The project.
        path: A repository-relative path.

    Returns:
        True when the path is the project's or inside it.
    """
    return project.directory == "." or path.startswith(f"{project.directory}/")


def _read_json(path: Path) -> Any:  # noqa: ANN401 -- a JSON document of any shape
    """Read a JSON file.

    Args:
        path: The file.

    Returns:
        The parsed document, or None when the file is missing or does not parse.
    """
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None


def _results(root: Path, document: Any) -> tuple[list[str], list[str]] | None:  # noqa: ANN401 -- a JSON document
    """Read Vitest's JSON report into its failing and skipped tests.

    Args:
        root: The repository's root.
        document: The parsed report.

    Returns:
        The `tests` lines and the `skips` lines, or None when the report is not Vitest's.
    """
    resolved = root.resolve()
    tests: list[str] = []
    skips: list[str] = []
    try:
        for result in document["testResults"]:
            name = Path(result["name"])
            file = name.relative_to(resolved).as_posix() if name.is_relative_to(resolved) else name.as_posix()
            failed = [each for each in result["assertionResults"] if each["status"] == "failed"]
            tests.extend(f"{file}: {each['fullName']}: failed" for each in failed)
            if result["status"] == "failed" and not failed:
                tests.append(f"{file}: failed")
            skips.extend(
                f"{file}: {each['fullName']}: {each['status']}"
                for each in result["assertionResults"]
                if each["status"] in _SKIPPED
            )
    except (KeyError, TypeError, ValueError):
        return None
    return tests, skips


def _vitest(
    root: Path,
    project: projects.Project,
    node: str,
    scratch: Path,
    include: Sequence[str],
    excluded: Sequence[str],
    filters: Sequence[str],
) -> subprocess.CompletedProcess[str]:
    """Run a project's own Vitest with istanbul coverage imposed by flags.

    Args:
        root: The repository's root.
        project: The project.
        node: The repository's own Node.
        scratch: A directory the run may write its reports in.
        include: The project's files whose coverage is reported, as paths under the project.
        excluded: The system-tier files, as paths under the project, that must not run.
        filters: The project's test files to run, as paths under the project.

    Returns:
        The finished command, its standard output and standard error apart.
    """
    return subprocess.run(
        [
            node,
            VITEST,
            "run",
            "--coverage.enabled",
            "--coverage.provider=istanbul",
            *(f"--coverage.include={_glob(path)}" for path in include),
            "--coverage.reporter=json",
            f"--coverage.reportsDirectory={scratch / 'coverage'}",
            f"--coverage.exclude={scratch / 'coverage'}",
            "--coverage.skipFull=false",
            "--coverage.reportOnFailure",
            "--reporter=json",
            f"--outputFile={scratch / 'tests.json'}",
            *(f"--exclude={_glob(path)}" for path in excluded),
            *filters,
        ],
        cwd=root / project.directory,
        env=projects.child_env(),
        capture_output=True,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _judge(
    root: Path, project: projects.Project, node: str, system: _coverage.Locations, product: _coverage.Locations
) -> Judged:
    """Run one project's tests measured and read what they reached.

    Args:
        root: The repository's root.
        project: The project.
        node: The repository's own Node.
        system: The files under the stated system locations.
        product: The files under the stated product-code locations.

    Returns:
        What the project's run found.
    """
    directory = project.directory
    ran = [path for path in project.files if path not in system.files]
    test_code = _coverage.test_code(ran, projects.TEST_NAMES, product.files)
    population = [path for path in ran if path not in test_code and not path.endswith(".d.ts")]
    stated = [path for path in project.files if path in system.files]
    tests = [path for path in ran if path.endswith(".test.ts")]
    if not tests:
        absent = [_coverage.describe(item) for item in _coverage.unreached({}, population, ())]
        return Judged(
            ["no *.test.ts file"], [], [], absent, [Verdict.FAILED, Verdict.PASSED, Verdict.PASSED, _verdict(absent)]
        )
    with tempfile.TemporaryDirectory() as work:
        scratch = Path(work)
        done = _vitest(
            root,
            project,
            node,
            scratch,
            [_local(project, path) for path in (*population, *stated)],
            [_local(project, path) for path in stated],
            [_local(project, path) for path in tests],
        )
        results = _results(root, _read_json(scratch / "tests.json"))
        measured = report.read(scratch / "coverage" / "coverage-final.json", root)
    if done.returncode not in {0, 1}:
        line = f"not judged: {directory}: vitest exited {done.returncode}"
        return Judged([*done.stderr.splitlines(), line], [], [], [], [Verdict.NOT_JUDGED])
    if results is None:
        line = f"not judged: {directory}: vitest wrote no JSON report"
        return Judged([*done.stderr.splitlines(), line], [], [], [], [Verdict.NOT_JUDGED])
    failing, skipped = results
    verdicts = [Verdict.FAILED if done.returncode == 1 or failing else Verdict.PASSED]
    verdicts.append(Verdict.FAILED if skipped else Verdict.PASSED)
    if measured is None:
        line = f"not judged: {directory}: vitest wrote no readable coverage report"
        return Judged(failing, skipped, [line], [], [*verdicts, Verdict.NOT_JUDGED])
    items = _coverage.unreached(measured, population, stated)
    ran_system = [_coverage.describe(item) for item in items if item.kind == "system"]
    missed = [_coverage.describe(item) for item in items if item.kind != "system"]
    verdicts += [_verdict(ran_system), _verdict(missed)]
    return Judged(failing, skipped, ran_system, missed, verdicts)


def _verdict(lines: Collection[str]) -> Verdict:
    """Give the verdict of a part from its lines.

    Args:
        lines: The part's lines.

    Returns:
        FAILED when it printed a line, else PASSED.
    """
    return Verdict.FAILED if lines else Verdict.PASSED


def _part(name: str, lines: Collection[str]) -> None:
    """Print a part's header and its lines.

    Args:
        name: The part's name.
        lines: The lines.
    """
    print(f"{NAME}: {name}", flush=True)
    for line in lines:
        print(line, flush=True)


def _installed(root: Path, layout: projects.Layout) -> bool:
    """Print the `install` part: each project's own `npm ci`, then whether it declares istanbul's provider.

    Args:
        root: The repository's root.
        layout: The repository's TypeScript files and projects.

    Returns:
        False when a project could not be installed or lacks the provider, which ends the check.
    """
    print(f"{NAME}: install", flush=True)
    for project in layout.projects:
        if not projects.install(root, project):
            return False
        if not (root / project.directory / "node_modules" / COVERAGE_PACKAGE).is_dir():
            print(f"not judged: {project.directory}: {COVERAGE_PACKAGE} is not installed in the project", flush=True)
            return False
    return True


def main() -> Verdict:
    """Run every project's tests measured, each part under its own header.

    Returns:
        NOTHING_TO_JUDGE for a repository tracking no TypeScript or Svelte file, NOT_JUDGED when a part could not
        judge, FAILED if a part failed, else PASSED.
    """
    root = Path.cwd()
    layout = projects.layout(root)
    if not layout.files:
        return Verdict.NOTHING_TO_JUDGE
    config = _config.load(root, NAME)
    print(f"{NAME}: locations", flush=True)
    if config is None or config.system is None:
        print(_config.NO_SYSTEM, flush=True)
        return Verdict.NOT_JUDGED
    system = _coverage.locations(root, config.system)
    product = _coverage.locations(root, config.product_code)
    for line in (*system.failed, *product.failed, *system.not_judged, *product.not_judged):
        print(line, flush=True)
    if system.not_judged or product.not_judged:
        return Verdict.NOT_JUDGED
    if system.failed or product.failed:
        return Verdict.FAILED
    if not _installed(root, layout):
        return Verdict.NOT_JUDGED
    node = shutil.which("node")
    if node is None:
        _part("tests", ["not judged: node is not on PATH"])
        return Verdict.NOT_JUDGED
    found = [_judge(root, project, node, system, product) for project in layout.projects]
    for name, lines in (
        ("tests", [line for each in found for line in each.tests]),
        ("skips", [line for each in found for line in each.skips]),
        ("system tier", [line for each in found for line in each.system]),
        ("reach", [line for each in found for line in each.reach]),
    ):
        _part(name, lines)
    verdicts = [verdict for each in found for verdict in each.verdicts]
    if Verdict.NOT_JUDGED in verdicts:
        return Verdict.NOT_JUDGED
    return Verdict.FAILED if Verdict.FAILED in verdicts else Verdict.PASSED
