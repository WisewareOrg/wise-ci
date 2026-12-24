"""The repository's tracked TypeScript files: each project with the files it holds, the orphans, and a project's install."""

import os
import shutil
import subprocess
import sys
from pathlib import Path, PurePosixPath
from typing import NamedTuple

SUFFIXES = (".ts", ".mts", ".cts", ".svelte")
TEST_NAMES = ("*.test.ts", "*.spec.ts", "vitest.config.*", "playwright.config.*")
_PACKAGE = "package.json"
_TSCONFIG = "tsconfig.json"
_REMOVED = frozenset({"GITHUB_TOKEN"})


class Project(NamedTuple):
    """One TypeScript project.

    Attributes:
        directory: The directory of its `package.json`, repository-relative, `.` for the root.
        files: The files of the set it holds, sorted.
    """

    directory: str
    files: tuple[str, ...]


class Layout(NamedTuple):
    """The TypeScript files of a repository and how its projects hold them.

    Attributes:
        files: Every tracked file of the set, sorted.
        projects: One project per directory holding files of the set, in directory order.
        orphans: The files under no project, sorted.
    """

    files: tuple[str, ...]
    projects: tuple[Project, ...]
    orphans: tuple[str, ...]


def layout(root: Path) -> Layout:
    """Read the repository's TypeScript files and projects.

    A file's project is the directory of the nearest tracked `package.json` above it, when that directory holds a
    tracked `tsconfig.json`; the search ends at that `package.json`, so a file whose nearest one has no `tsconfig.json`
    is an orphan.

    Args:
        root: The repository's root.

    Returns:
        The tracked files of the set, each project with its files, and the orphans.
    """
    listing = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=True, stdout=subprocess.PIPE).stdout
    names = sorted(os.fsdecode(name) for name in listing.split(b"\0") if name)
    tracked = frozenset(names)
    files = tuple(name for name in names if name.endswith(SUFFIXES))
    held: dict[str, list[str]] = {}
    orphans: list[str] = []
    for file in files:
        owner = next(
            (directory for directory in map(str, PurePosixPath(file).parents) if _join(directory, _PACKAGE) in tracked),
            None,
        )
        if owner is not None and _join(owner, _TSCONFIG) in tracked:
            held.setdefault(owner, []).append(file)
        else:
            orphans.append(file)
    return Layout(
        files, tuple(Project(directory, tuple(held[directory])) for directory in sorted(held)), tuple(orphans)
    )


def _join(directory: str, name: str) -> str:
    """Name a file of a directory.

    Args:
        directory: The directory, `.` for the root.
        name: The file's name.

    Returns:
        The repository-relative path.
    """
    return name if directory == "." else f"{directory}/{name}"


def child_env() -> dict[str, str]:
    """Build the environment a project's own tools run under.

    Returns:
        The caller's environment without `GITHUB_TOKEN`.
    """
    return {name: value for name, value in os.environ.items() if name not in _REMOVED}


def install(root: Path, project: Project) -> bool:
    """Run a project's own `npm ci` from its directory, printing npm's output.

    The repository's own npm, found on `PATH`, runs under the caller's environment without `GITHUB_TOKEN`, with install
    scripts on. A failure prints its not-judged line below npm's output.

    Args:
        root: The repository's root.
        project: The project.

    Returns:
        True when `npm ci` exited 0; False, after printing why, when `npm` is not on `PATH` or `npm ci` failed.
    """
    npm = shutil.which("npm")
    if npm is None:
        print("not judged: npm is not on PATH", flush=True)
        return False
    sys.stdout.flush()
    done = subprocess.run(
        [npm, "ci"], cwd=root / project.directory, env=child_env(), stderr=subprocess.STDOUT, check=False
    )
    if done.returncode != 0:
        print(f"not judged: npm ci exited {done.returncode}", flush=True)
        return False
    return True
