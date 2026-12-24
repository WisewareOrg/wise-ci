"""The fixture repository every check's tests run against; never shipped."""

import importlib
import json
import shutil
import subprocess
from collections.abc import Generator, Mapping
from contextlib import contextmanager
from copy import copy as shallow_copy
from pathlib import Path
from typing import NamedTuple

from wise_ci import _runner, _testing
from wise_ci._testing import proxy


class Run(NamedTuple):
    """What a launched check did.

    Attributes:
        verdict: The runner's own words for the child's exit status, such as `passed`.
        output: The child's standard output.
        stderr: The child's standard error.
    """

    verdict: str
    output: str
    stderr: str


class Link(NamedTuple):
    """A tracked symlink, for `FixtureRepo.seed`.

    Attributes:
        target: What the link points at.
    """

    target: str | Path


class Untracked(NamedTuple):
    """A file left untracked, for `FixtureRepo.seed`.

    Attributes:
        text: The file's text.
    """

    text: str


class Executable(NamedTuple):
    """A tracked file with the executable bit set, for `FixtureRepo.seed`.

    Attributes:
        text: The file's text.
    """

    text: str


Files = dict[str, str | bytes | Link | Untracked | Executable | None]


def render_toml(tables: Mapping[str, Mapping[str, str | list[str]]]) -> str:
    """Render tables of string and string-list keys as TOML.

    Args:
        tables: Each table's name and its keys.

    Returns:
        The TOML text.
    """
    return "\n".join(
        f"[{table}]\n" + "".join(f"{key} = {json.dumps(value)}\n" for key, value in keys.items())
        for table, keys in tables.items()
    )


class FixtureRepo:
    """A real git repository in a temporary directory, with an `origin` remote once committed.

    `root` is the working tree; `env` is the environment every git command and launched check runs under.
    """

    def __init__(self, root: Path) -> None:
        """Create the repository.

        Args:
            root: Where the working tree goes; its parent holds the bare `origin.git`.
        """
        self.root = root
        self.env = _testing.env()
        self._origin = root.parent / "origin.git"
        self._writers: dict[str, tuple[str, str]] = {}
        self._builder: str | None = None
        self._keys: dict[str, dict[str, str | list[str]]] = {}
        self._system: list[str] = []
        self._pins: dict[str, str] = {}
        root.mkdir(parents=True)
        self.run("git", "init", "-q", "-b", "main")

    def write(self, path: str, text: str, tracked: bool = True, executable: bool = False) -> None:
        """Write a file, and track it unless told not to.

        Inside `builder()`, a write that differs from another builder's content at the same path is refused.

        Args:
            path: The file's path under the root.
            text: The file's content.
            tracked: Whether to `git add` it.
            executable: Whether the file is made executable (mode 0o755) before it is tracked, so the index and the
                working tree agree.

        Raises:
            ValueError: When a builder's write conflicts with another builder's content.
        """
        if self._builder is not None:
            previous = self._writers.get(path)
            if previous is not None and previous[0] != self._builder and previous[1] != text:
                raise ValueError(
                    f"{path}: written by builder {previous[0]} and builder {self._builder} with different text"
                )
            self._writers[path] = (self._builder, text)
        target = self.root / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text)
        if executable:
            target.chmod(0o755)
        if tracked:
            self.track(path)

    def seed(self, files: Mapping[str, str | bytes | Link | Untracked | Executable | None]) -> None:
        """Write files over the repository: tracked text or bytes, links, untracked files, or removals.

        Args:
            files: Each path and what it becomes: text or bytes (tracked), a `Link` (tracked), an `Untracked` (left
                untracked), an `Executable` (tracked, mode 0o755), or None to remove the path.
        """
        for path, content in files.items():
            target = self.root / path
            if content is None:
                self.remove(path)
            elif isinstance(content, Link):
                target.parent.mkdir(parents=True, exist_ok=True)
                target.symlink_to(content.target)
                self.track(path)
            elif isinstance(content, bytes):
                target.parent.mkdir(parents=True, exist_ok=True)
                target.write_bytes(content)
                self.track(path)
            elif isinstance(content, Untracked):
                self.write(path, content.text, tracked=False)
            elif isinstance(content, Executable):
                self.write(path, content.text, executable=True)
            else:
                self.write(path, content)

    def exit_status(self, *argv: str) -> int:
        """Run a command at the root under the repository's environment and read its exit status.

        Args:
            *argv: The command and its arguments.

        Returns:
            The exit status.
        """
        return subprocess.run(argv, cwd=self.root, env=self.env, capture_output=True, check=False).returncode

    def leave_git(self) -> None:
        """Make the working tree no repository: `.git` removed, and git's upward search stopped above it.

        A checkout enclosing the temporary directory would otherwise be found instead.
        """
        shutil.rmtree(self.root / ".git")
        self.env = {**self.env, "GIT_CEILING_DIRECTORIES": str(self.root.parent)}
        assert self.exit_status("git", "ls-files") != 0, "git still finds a repository above the working tree"

    def track(self, path: str) -> None:
        """Add a file to the index.

        Args:
            path: The file's path under the root.
        """
        self.run("git", "add", "--", path)

    def remove(self, path: str) -> None:
        """Delete a file from the working tree and the index.

        Args:
            path: The file's path under the root.
        """
        self.run("git", "rm", "-q", "-f", "--ignore-unmatch", "--", path)
        (self.root / path).unlink(missing_ok=True)

    def run(self, *argv: str) -> str:
        """Run a command at the root, failing loud.

        Args:
            *argv: The command and its arguments.

        Returns:
            The command's standard output.
        """
        done = subprocess.run(argv, cwd=self.root, env=self.env, capture_output=True, text=True, check=False)
        assert done.returncode == 0, f"{' '.join(argv)} exited {done.returncode}: {done.stderr}"
        return done.stdout

    def declare_key(self, table: str, key: str, value: str | list[str]) -> None:
        """Declare a `wise-ci.toml` key, which `commit()` writes.

        Args:
            table: The table the key belongs to.
            key: The key.
            value: The key's string or list of strings.
        """
        self._keys.setdefault(table, {})[key] = value

    def declare_system(self, *locations: str) -> None:
        """Declare system-tier locations, which `commit()` writes as `[tests] system`.

        Locations are a union in declaration order, a repeated one dropped.

        Args:
            *locations: Repository paths, files or directories.
        """
        self._system.extend(location for location in locations if location not in self._system)

    def declare_pin(self, tool: str, version: str) -> None:
        """Declare a toolchain pin, which `commit()` writes as an entry of the root `mise.toml`'s `[tools]` table.

        A tool declared twice keeps the last version; no builder declares a pin another builder declares differently.

        Args:
            tool: The tool's key as `mise.toml` spells it, such as `go` or `conda:gxx`.
            version: The pinned version.
        """
        self._pins[tool] = version

    def _write_declarations(self) -> None:
        """Write and stage `wise-ci.toml` and the root `mise.toml` from what is declared, when anything is."""
        if self._pins:
            self.write(
                "mise.toml",
                "[tools]\n"
                + "".join(f"{json.dumps(tool)} = {json.dumps(version)}\n" for tool, version in self._pins.items()),
            )
        declared = {table: dict(keys) for table, keys in self._keys.items()}
        if self._system:
            declared.setdefault("tests", {})["system"] = list(self._system)
        if not declared:
            return
        self.write("wise-ci.toml", render_toml(declared))

    def commit(self) -> None:
        """Write the declared `wise-ci.toml` and `mise.toml`, commit everything indexed and push it to `origin`.

        `origin` is created on the first call.
        """
        self._write_declarations()
        if not self._origin.exists():
            subprocess.run(
                ["git", "init", "-q", "--bare", "-b", "main", str(self._origin)],
                env=self.env,
                capture_output=True,
                check=True,
            )
            self.run("git", "remote", "add", "origin", str(self._origin))
        self.run("git", "commit", "-q", "--allow-empty", "-m", "fixture")
        self.run("git", "push", "-q", "origin", "main")

    def offline(self) -> None:
        """Point both spellings of `HTTPS_PROXY` at a local port nothing listens on, for every later call."""
        closed = f"http://127.0.0.1:{proxy.closed_port()}"
        self.env["HTTPS_PROXY"] = closed
        self.env["https_proxy"] = closed

    def launch(self, check: str, **env: str) -> Run:
        """Run one check as the runner does, from the root.

        Args:
            check: The check's name.
            **env: Variables set over the repository's environment.

        Returns:
            The verdict words, standard output and standard error.
        """
        done = subprocess.run(
            _runner.child_argv(_runner.PACKAGE, check),
            cwd=self.root,
            env={**self.env, **env},
            capture_output=True,
            text=True,
            check=False,
        )
        return Run(_runner.words(done.returncode), done.stdout, done.stderr)

    def copy(self, base: Path) -> "FixtureRepo":
        """Copy the repository, with its symlinks and its own `origin`, so the copy shares nothing with it.

        Args:
            base: The directory that will hold the copy's `repo` and `origin.git`.

        Returns:
            The copy, at `base / "repo"`.
        """
        copied = shallow_copy(self)
        copied.root = base / "repo"
        copied._origin = base / "origin.git"
        copied._writers = dict(self._writers)
        copied.env = dict(self.env)
        copied._builder = None
        copied._keys = {table: dict(keys) for table, keys in self._keys.items()}
        copied._system = list(self._system)
        copied._pins = dict(self._pins)
        shutil.copytree(self.root, copied.root, symlinks=True)
        if self._origin.exists():
            shutil.copytree(self._origin, copied._origin, symlinks=True)
            copied.run("git", "remote", "set-url", "origin", str(copied._origin))
        return copied

    @contextmanager
    def builder(self, name: str) -> Generator[None]:
        """Attribute every write inside the block to one builder.

        Args:
            name: The builder's name.

        Yields:
            None: Nothing; writes inside the block are checked against other builders' content.
        """
        self._builder = name
        try:
            yield
        finally:
            self._builder = None


def compose(base: Path) -> FixtureRepo:
    """Build one valid repository holding every check's valid content, committed.

    Each check's `fixtures.build_valid` runs twice, in name order, each call inside `builder`, so a builder whose
    content derives from the whole tree sees every other builder's files on the second pass.

    Args:
        base: The directory that will hold the repository's `repo` and `origin.git`.

    Returns:
        The committed repository, at `base / "repo"`.
    """
    repo = FixtureRepo(base / "repo")
    builders = []
    for check in _runner.discover(_runner.PACKAGE).checks:
        if (check.path / "fixtures.py").exists():
            module = importlib.import_module(f"{_runner.PACKAGE}.{check.name}.fixtures")
            builders.append((check.name, module.build_valid))
    for _ in range(2):
        for name, build_valid in builders:
            with repo.builder(name):
                build_valid(repo)
    repo.commit()
    return repo
