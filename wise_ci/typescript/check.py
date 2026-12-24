"""Runs the org TypeScript and Svelte gate against the repository at the working directory.

The parts and their order are in the check's README; every part runs every time but those after a failing `install`,
which ends the check. A `typescript: <name>` header precedes each part's lines, and a tool's own text is printed as it
wrote it, its standard error merged into its standard output. Each shipped tool runs once per project from the project's
directory, as `<wheel node> <entry file of its package in the shipped install> ...`. The verdict is not judged if any
part was not judged, else failed if any part failed.
"""

import json
import os
import re
import shutil
import subprocess
import tempfile
from collections.abc import Sequence
from pathlib import Path, PurePosixPath
from typing import Any, NamedTuple

from wise_ci import _npm, _text, _toolchain
from wise_ci._runner import Verdict
from wise_ci.typescript import floor, projects, toolchain

NAME = __name__.split(".")[1]
CODEQL = {"language": "javascript-typescript", "build-mode": "none"}
PACKAGE_DIR = Path(__file__).resolve().parent
ESLINT_CONFIG = PACKAGE_DIR / "eslint.config.mjs"
ESLINT_RULES = PACKAGE_DIR / "eslint-rules"
KNIP_CONFIG = PACKAGE_DIR / "knip.json"
NODE_PINS = frozenset({"core:node"})
TYPE_OPTIONS: dict[str, object] = {
    "strict": True,
    "strictNullChecks": True,
    "noImplicitAny": True,
    "strictFunctionTypes": True,
    "strictBindCallApply": True,
    "strictPropertyInitialization": True,
    "noImplicitThis": True,
    "useUnknownInCatchVariables": True,
    "alwaysStrict": True,
    "strictBuiltinIteratorReturn": True,
    "noUncheckedIndexedAccess": True,
    "exactOptionalPropertyTypes": True,
    "noImplicitReturns": True,
    "noFallthroughCasesInSwitch": True,
    "noImplicitOverride": True,
    "noPropertyAccessFromIndexSignature": True,
    "noUnusedLocals": True,
    "noUnusedParameters": True,
    "allowUnreachableCode": False,
    "allowUnusedLabels": False,
    "declaration": True,
    "isolatedDeclarations": True,
    "noEmit": True,
}
_CONFIG_FILE = re.compile(r".+\.config\.(ts|mts|cts)")
_DIAGNOSTIC = re.compile(r"(?P<path>[^()\s][^()]*)\(\d+,\d+\): error TS(?P<code>\d+):")
_SVELTE_FINDING = re.compile(r"\d+ (?P<body>\{.*\})")
_SVELTE_COMPLETED = re.compile(r"\d+ COMPLETED ")
_EXPORTED_API_CODES = range(9000, 10000)


class Part(NamedTuple):
    """What one part found.

    Attributes:
        lines: The lines it prints under its header.
        verdict: Its verdict.
    """

    lines: tuple[str, ...]
    verdict: Verdict


def file_set(root: Path) -> tuple[str, ...]:
    """List the repository's tracked TypeScript and Svelte files, which the CodeQL analysis reads.

    Args:
        root: The repository's root.

    Returns:
        The tracked `*.ts`, `*.mts`, `*.cts` and `*.svelte` paths.
    """
    return projects.layout(root).files


def _join(project: projects.Project, path: str) -> str:
    """Name a file of a project by its repository path.

    Args:
        project: The project.
        path: The path under the project's directory.

    Returns:
        The repository-relative path.
    """
    return path if project.directory == "." else f"{project.directory}/{path}"


def _local(project: projects.Project) -> list[str]:
    """List a project's files by their paths under its directory.

    Args:
        project: The project.

    Returns:
        The paths.
    """
    if project.directory == ".":
        return list(project.files)
    return [str(PurePosixPath(file).relative_to(project.directory)) for file in project.files]


def _entry(install: Path, package: str, binary: str) -> Path:
    """Find the file a package's executable runs.

    Args:
        install: The shipped install directory.
        package: The package.
        binary: The executable's name in the package's `bin`.

    Returns:
        The entry file under the package's directory.
    """
    directory = install / "node_modules" / package
    declared = json.loads((directory / "package.json").read_text(encoding="utf-8"))["bin"]
    relative = declared if isinstance(declared, str) else declared[binary]
    return Path(os.path.normpath(directory / relative))


def _run(entry: Path, directory: Path, *arguments: str, merge: bool = True) -> subprocess.CompletedProcess[str]:
    """Run a shipped tool under the wheel's Node from a directory.

    Args:
        entry: The tool's entry file.
        directory: The working directory.
        *arguments: The tool's options and operands.
        merge: Whether its standard error is merged into its standard output.

    Returns:
        The completed process.
    """
    return subprocess.run(
        [str(_npm.node()), str(entry), *arguments],
        cwd=directory,
        env=_npm.child_env(),
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT if merge else subprocess.PIPE,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _verdict(parts: Sequence[Part]) -> Part:
    """Combine the parts of one tool run into one part.

    Args:
        parts: What each project's run found.

    Returns:
        Their lines in order, not judged if any was, else failed if any failed.
    """
    lines = tuple(line for part in parts for line in part.lines)
    verdicts = {part.verdict for part in parts}
    if Verdict.NOT_JUDGED in verdicts:
        return Part(lines, Verdict.NOT_JUDGED)
    return Part(lines, Verdict.FAILED if Verdict.FAILED in verdicts else Verdict.PASSED)


def _toolchain_part(root: Path) -> Part:
    """Judge that Node is pinned once, to an exact version, in a root mise file.

    Args:
        root: The repository's root.

    Returns:
        The part.
    """
    try:
        others = (
            *toolchain.own_pins(root),
            *_toolchain.image_pins(root, "node"),
            *_toolchain.setup_pins(root, "actions/setup-node", {"node-version", "node-version-file"}),
            *_toolchain.managers(root, "node"),
        )
        found = _toolchain.one_pin(_toolchain.mise_pins(root, NODE_PINS), others, NODE_PINS)
    except _toolchain.Unreadable as unreadable:
        return Part((str(unreadable),), Verdict.NOT_JUDGED)
    return Part(found, Verdict.FAILED if found else Verdict.PASSED)


def _floor_part(root: Path) -> Part:
    """Judge that the one Prettier configuration is the shipped floor.

    Args:
        root: The repository's root.

    Returns:
        The part.
    """
    lines = floor.failures(root)
    return Part(lines, Verdict.FAILED if lines else Verdict.PASSED)


def _format_project(install: Path, root: Path, project: projects.Project, scratch: Path) -> Part:
    """Run Prettier's check over one project's files under the floor's settings.

    Args:
        install: The shipped install directory.
        root: The repository's root.
        project: The project.
        scratch: A directory the run may write in.

    Returns:
        The part.
    """
    settings = json.loads(floor.SHIPPED.read_text(encoding="utf-8"))
    plugins = []
    for plugin in settings["plugins"]:
        directory = install / "node_modules" / plugin
        main = json.loads((directory / "package.json").read_text(encoding="utf-8"))["main"]
        plugins.append(os.path.normpath(directory / main))
    configuration = scratch / "prettier.json"
    configuration.write_text(json.dumps({**settings, "plugins": plugins}), encoding="utf-8")
    ignore = scratch / "prettier-ignore"
    ignore.write_text("", encoding="utf-8")
    done = _run(
        _entry(install, "prettier", "prettier"),
        root / project.directory,
        "--check",
        "--config",
        str(configuration),
        "--no-editorconfig",
        "--ignore-path",
        str(ignore),
        *_local(project),
    )
    text = tuple(done.stdout.splitlines())
    unreadable = any(line.startswith(f"[error] {file}: ") for line in text for file in _local(project))
    if done.returncode == 2 and unreadable:
        return Part(text, Verdict.FAILED)
    if done.returncode not in {0, 1}:
        return Part((*text, f"not judged: {project.directory}: prettier exited {done.returncode}"), Verdict.NOT_JUDGED)
    return Part(text, Verdict.FAILED if done.returncode == 1 else Verdict.PASSED)


def _format_part(install: Path, root: Path, layout: projects.Layout) -> Part:
    """Judge every project's files against Prettier.

    Args:
        install: The shipped install directory.
        root: The repository's root.
        layout: The repository's TypeScript files and projects.

    Returns:
        The part.
    """
    with tempfile.TemporaryDirectory() as scratch:
        return _verdict([_format_project(install, root, project, Path(scratch)) for project in layout.projects])


def _eslint_config(scratch: Path, install: Path) -> Path:
    """Lay out the shipped ESLint configuration beside the install's packages.

    A configuration resolves its packages from where it lies, and the shipped one lies where none are installed, so a
    copy of it and of its rules sits beside a link to the install's `node_modules`.

    Args:
        scratch: A directory the run may write in.
        install: The shipped install directory.

    Returns:
        The copy of the configuration.
    """
    (scratch / "node_modules").symlink_to(install / "node_modules")
    shutil.copytree(ESLINT_RULES, scratch / ESLINT_RULES.name)
    return Path(shutil.copy(ESLINT_CONFIG, scratch / ESLINT_CONFIG.name))


def _lint_project(install: Path, root: Path, project: projects.Project, config: Path) -> Part:
    """Run ESLint over one project's files under the shipped configuration.

    Args:
        install: The shipped install directory.
        root: The repository's root.
        project: The project.
        config: The shipped configuration, laid out beside the install's packages.

    Returns:
        The part.
    """
    done = _run(
        _entry(install, "eslint", "eslint"),
        root / project.directory,
        "--no-config-lookup",
        "-c",
        str(config),
        "--max-warnings",
        "0",
        *_local(project),
    )
    text = tuple(done.stdout.splitlines())
    if done.returncode not in {0, 1}:
        return Part((*text, f"not judged: {project.directory}: eslint exited {done.returncode}"), Verdict.NOT_JUDGED)
    return Part(text, Verdict.FAILED if done.returncode == 1 else Verdict.PASSED)


def _lint_part(install: Path, root: Path, layout: projects.Layout) -> Part:
    """Judge every project with ESLint, and name each file under no project.

    Args:
        install: The shipped install directory.
        root: The repository's root.
        layout: The repository's TypeScript files and projects.

    Returns:
        The part.
    """
    orphans = Part(
        tuple(f"{path}: not in a TypeScript project" for path in layout.orphans),
        Verdict.FAILED if layout.orphans else Verdict.PASSED,
    )
    with tempfile.TemporaryDirectory() as scratch:
        config = _eslint_config(Path(scratch), install)
        return _verdict([orphans, *(_lint_project(install, root, project, config) for project in layout.projects)])


def _tsconfig(scratch: Path, root: Path, project: projects.Project) -> Path:
    """Write the temporary `tsconfig.json` that extends a project's with every TS-3 option.

    Args:
        scratch: A directory the run may write in.
        root: The repository's root.
        project: The project.

    Returns:
        The file, outside the project.
    """
    directory = (root / project.directory).resolve()
    options = {**TYPE_OPTIONS, "typeRoots": [str(directory / "node_modules" / "@types")]}
    path = scratch / f"tsconfig.{project.directory.replace('/', '-')}.json"
    path.write_text(
        json.dumps({"extends": str(directory / "tsconfig.json"), "compilerOptions": options}), encoding="utf-8"
    )
    return path


def _discarded(path: str, code: int) -> bool:
    """Tell whether a diagnostic is the exported-API finding TS-1 excepts: a TS9xxx one in a configuration file.

    Args:
        path: The file the diagnostic names.
        code: Its code.

    Returns:
        True for a TS9xxx diagnostic in a `*.config.ts`, `*.config.mts` or `*.config.cts` file.
    """
    return code in _EXPORTED_API_CODES and _CONFIG_FILE.fullmatch(PurePosixPath(path).name) is not None


def _kept_diagnostics(lines: Sequence[str]) -> tuple[list[str], bool]:
    """Drop the discarded diagnostics of the compiler's output, with the lines that continue them.

    Args:
        lines: The compiler's output.

    Returns:
        The lines kept, and whether a diagnostic remains among them.
    """
    kept: list[str] = []
    dropping = False
    remaining = False
    for line in lines:
        found = _DIAGNOSTIC.match(line)
        if found:
            dropping = _discarded(found.group("path"), int(found.group("code")))
            remaining = remaining or not dropping
        elif not line.startswith((" ", "\t")):
            dropping = False
        if not dropping:
            kept.append(line)
    return kept, remaining


def _types_project(install: Path, root: Path, project: projects.Project, scratch: Path) -> Part:
    """Run the compiler over one project under every TS-3 option.

    Args:
        install: The shipped install directory.
        root: The repository's root.
        project: The project.
        scratch: A directory the run may write in.

    Returns:
        The part.
    """
    done = _run(
        _entry(install, "@typescript/native", "tsc"),
        root / project.directory,
        "--noEmit",
        "-p",
        str(_tsconfig(scratch, root, project)),
    )
    if done.returncode not in {0, 2}:
        text = tuple(done.stdout.splitlines())
        return Part((*text, f"not judged: {project.directory}: tsc exited {done.returncode}"), Verdict.NOT_JUDGED)
    kept, remaining = _kept_diagnostics(done.stdout.splitlines())
    return Part(tuple(kept), Verdict.FAILED if done.returncode == 2 and remaining else Verdict.PASSED)


def _types_part(install: Path, root: Path, layout: projects.Layout) -> Part:
    """Judge every project's types with the compiler.

    Args:
        install: The shipped install directory.
        root: The repository's root.
        layout: The repository's TypeScript files and projects.

    Returns:
        The part.
    """
    with tempfile.TemporaryDirectory() as scratch:
        return _verdict([_types_project(install, root, project, Path(scratch)) for project in layout.projects])


def _svelte_finding(line: str) -> bool:
    """Tell whether a line of svelte-check's output is a finding that counts.

    Args:
        line: One line of its `machine-verbose` output.

    Returns:
        True for an error or a warning that is not a discarded diagnostic.
    """
    found = _SVELTE_FINDING.fullmatch(line)
    if found is None:
        return False
    try:
        finding = json.loads(found.group("body"))
        code = finding["code"]
        return not (isinstance(code, int) and _discarded(finding["filename"], code))
    except (ValueError, KeyError, TypeError):
        return True


def _svelte_project(install: Path, root: Path, project: projects.Project, scratch: Path) -> Part:
    """Run svelte-check over one project under every TS-3 option.

    Args:
        install: The shipped install directory.
        root: The repository's root.
        project: The project.
        scratch: A directory the run may write in.

    Returns:
        The part.
    """
    done = _run(
        _entry(install, "svelte-check", "svelte-check"),
        root / project.directory,
        "--tsconfig",
        str(_tsconfig(scratch, root, project)),
        "--fail-on-warnings",
        "--output",
        "machine-verbose",
    )
    lines = done.stdout.splitlines()
    if not any(_SVELTE_COMPLETED.match(line) for line in lines):
        return Part((f"not judged: {project.directory}: svelte-check printed no COMPLETED line",), Verdict.NOT_JUDGED)
    found = tuple(line for line in lines if _svelte_finding(line))
    return Part(found, Verdict.FAILED if found else Verdict.PASSED)


def _svelte_part(install: Path, root: Path, layout: projects.Layout) -> Part:
    """Judge every project holding a Svelte component with svelte-check.

    Args:
        install: The shipped install directory.
        root: The repository's root.
        layout: The repository's TypeScript files and projects.

    Returns:
        The part.
    """
    with tempfile.TemporaryDirectory() as scratch:
        return _verdict(
            [
                _svelte_project(install, root, project, Path(scratch))
                for project in layout.projects
                if any(file.endswith(".svelte") for file in project.files)
            ]
        )


def _line_length_part(root: Path, layout: projects.Layout) -> Part:
    """Judge that no file has a line over the limit.

    Args:
        root: The repository's root.
        layout: The repository's TypeScript files and projects.

    Returns:
        The part.
    """
    lines = tuple(
        _text.long_line(path, number)
        for path in layout.files
        for number in _text.long_lines(_text.decode(root / path) or "")
    )
    return Part(lines, Verdict.FAILED if lines else Verdict.PASSED)


def _utf8_part(root: Path, layout: projects.Layout) -> Part:
    """Judge that every file decodes as UTF-8.

    Args:
        root: The repository's root.
        layout: The repository's TypeScript files and projects.

    Returns:
        The part.
    """
    lines = tuple(_text.not_utf8(path) for path in layout.files if _text.decode(root / path) is None)
    return Part(lines, Verdict.FAILED if lines else Verdict.PASSED)


def _unused(report: bytes, project: projects.Project, tracked: frozenset[str]) -> list[str] | None:
    """Read the unused exports and types of a knip report that lie in tracked files.

    Args:
        report: knip's JSON report.
        project: The project knip ran over.
        tracked: Every tracked path.

    Returns:
        One line for each, in file and line order, or None when the report does not parse.
    """
    try:
        issues: list[dict[str, Any]] = json.loads(report)["issues"]
        found = [
            (_join(project, issue["file"]), entry["line"], entry["name"])
            for issue in issues
            for entry in (*issue.get("exports", ()), *issue.get("types", ()))
        ]
    except (ValueError, KeyError, TypeError):
        return None
    return [
        f"{path}:{line}: {name} is exported and no other module uses it"
        for path, line, name in sorted(found)
        if path in tracked
    ]


def _exports_project(install: Path, root: Path, project: projects.Project, tracked: frozenset[str]) -> Part:
    """Run knip over one project and read what it reports as unused.

    Args:
        install: The shipped install directory.
        root: The repository's root.
        project: The project.
        tracked: Every tracked path.

    Returns:
        The part.
    """
    directory = root / project.directory
    done = _run(
        _entry(install, "knip", "knip"),
        directory,
        "--directory",
        str(directory),
        "--config",
        str(KNIP_CONFIG),
        "--include",
        "exports,nsExports,types,nsTypes",
        "--reporter",
        "json",
        "--no-progress",
        merge=False,
    )
    if done.returncode not in {0, 1}:
        text = tuple((done.stderr or "").splitlines())
        return Part((*text, f"not judged: {project.directory}: knip exited {done.returncode}"), Verdict.NOT_JUDGED)
    lines = _unused(done.stdout.encode("utf-8"), project, tracked)
    if lines is None:
        text = tuple((done.stderr or "").splitlines())
        line = f"not judged: {project.directory}: knip printed a report that does not parse"
        return Part((*text, line), Verdict.NOT_JUDGED)
    return Part(tuple(lines), Verdict.FAILED if lines else Verdict.PASSED)


def _exports_part(install: Path, root: Path, layout: projects.Layout) -> Part:
    """Judge that every export of a project is used by another module.

    Args:
        install: The shipped install directory.
        root: The repository's root.
        layout: The repository's TypeScript files and projects.

    Returns:
        The part.
    """
    tracked = frozenset(_toolchain.tracked(root))
    return _verdict([_exports_project(install, root, project, tracked) for project in layout.projects])


def _print(name: str, part: Part) -> Verdict:
    """Print a part under its header.

    Args:
        name: The part's name.
        part: The part.

    Returns:
        The part's verdict.
    """
    print(f"{NAME}: {name}", flush=True)
    for line in part.lines:
        print(line, flush=True)
    return part.verdict


def _install_part(root: Path, layout: projects.Layout) -> bool:
    """Print the `install` part: each project's own `npm ci`, which prints its own text.

    Args:
        root: The repository's root.
        layout: The repository's TypeScript files and projects.

    Returns:
        False when an install was not judged, which ends the check.
    """
    print(f"{NAME}: install", flush=True)
    return all(projects.install(root, project) for project in layout.projects)


def main() -> Verdict:
    """Run every part, each under its header.

    Returns:
        NOTHING_TO_JUDGE for a repository tracking no TypeScript or Svelte file, NOT_JUDGED when a part could not
        judge, FAILED if a part failed, else PASSED.
    """
    root = Path.cwd()
    layout = projects.layout(root)
    if not layout.files:
        return Verdict.NOTHING_TO_JUDGE
    verdicts = [_print("toolchain", _toolchain_part(root)), _print("floor", _floor_part(root))]
    if not _install_part(root, layout):
        return Verdict.NOT_JUDGED
    install = _npm.install(PACKAGE_DIR)
    verdicts += [
        _print("format", _format_part(install, root, layout)),
        _print("lint", _lint_part(install, root, layout)),
        _print("types", _types_part(install, root, layout)),
        _print("svelte", _svelte_part(install, root, layout)),
        _print("line length", _line_length_part(root, layout)),
        _print("utf-8", _utf8_part(root, layout)),
        _print("exports", _exports_part(install, root, layout)),
    ]
    if Verdict.NOT_JUDGED in verdicts:
        return Verdict.NOT_JUDGED
    return Verdict.FAILED if Verdict.FAILED in verdicts else Verdict.PASSED
