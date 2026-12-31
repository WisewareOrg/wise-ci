"""Runs a language check's off-the-shelf tools over its tracked files; a tool's exit status is its verdict."""

import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Sequence
from pathlib import Path, PurePosixPath
from typing import NamedTuple

import wise_ci
from wise_ci import _npm, _toml
from wise_ci._runner import Verdict

PACKAGE = Path(wise_ci.__file__).resolve().parent
TOOLS = PACKAGE / "_tools"


class Step(NamedTuple):
    """One tool invocation.

    In `argv`, `{files}` becomes the matched files, `{file}` the one file of an `each` run, and `{pkg}` the check's
    shipped directory. `{wheel}` is the Node wheel's directory; in an npm check, `{npm}` is the install directory
    holding `node_modules`. `{toml:table.key}` becomes the strings the repository's `wise-ci.toml` states there; a step
    whose key is absent or empty is not judged. `{toml?:table.key}` is the same, except that an absent or empty key
    becomes no words. A program whose path starts with `node_modules/`, as the command's first word or as `needs`, is
    looked for in the step's directory, then in each directory above it up to the repository root and no higher; the
    first found is the one a command without `needs` runs. A word ending in `{counted}` becomes, for each tracked file of
    the check's language under the run's directory that `counted` accepts, the word's text before it followed by the
    file's path from that directory with its glob characters escaped.

    Attributes:
        label: The header printed above the tool's output.
        argv: The command.
        globs: Git pathspecs selecting the step's files; the check's own when empty. No file, no run.
        each: Whether to run once per matched file, in that file's directory, with `{file}` its name.
        needs: The program a wrapper command runs, when it is not the command's first word; no run, and not judged,
            when it is not found where the step runs.
        counted: Whether a tracked path, from the repository root, is one a `{counted}` word names.
    """

    label: str
    argv: tuple[str, ...]
    globs: tuple[str, ...] = ()
    each: bool = False
    needs: str = ""
    counted: Callable[[str], bool] = lambda _: True


# LANG-7, counted in code points: a line over 120 fails unless it ends in one item holding no space or tab with at most
# 120 before it. rg exits 0 on a match, 1 on none and 2 on its own error, so only 1 passes.
LINE_LENGTH = Step(
    "line length",
    (
        "bash",
        "-c",
        "rg -nHP '^(?!.{0,120}$)(?!.{0,120}[^ \\t]+$)' -- \"$@\"; [ $? -eq 1 ]",
        "_",
        "{files}",
    ),
)
# LANG-10: iconv, the system's own and not pinned (a host without it is not judged), decodes each file, and the loop
# names the files it rejects, which iconv does not.
_DECODE = (
    'status=0; for f; do iconv -f UTF-8 -t UTF-8 -o /dev/null "$f" || { echo "$f: not UTF-8"; status=1; }; done; '
    "exit $status"
)
UTF8 = Step("utf-8", ("bash", "-c", _DECODE, "_", "{files}"), needs="iconv")


def files(globs: Sequence[str]) -> list[str]:
    """List the tracked files matching git pathspecs.

    Args:
        globs: The pathspecs.

    Returns:
        The tracked paths.
    """
    listing = subprocess.run(["git", "ls-files", "-z", "--", *globs], capture_output=True, text=True, check=True)
    return [name for name in listing.stdout.split("\0") if name]


def _environment(tools: Sequence[str], npm: str | None) -> tuple[dict[str, str], str]:
    """Build the environment the tools run under: this interpreter's bin, the npm install's and mise's tools first.

    Args:
        tools: The keys of `_tools/mise.toml` the check uses, installed as the lock pins them.
        npm: The name of the check holding a `package.json` and lock, or None.

    Returns:
        The environment, and the npm install directory, empty when there is none.
    """
    dirs = [str(Path(sys.executable).parent)]
    installed = ""
    if npm:
        installed = str(_npm.install(PACKAGE / npm))
        dirs += [str(Path(installed) / "node_modules" / ".bin"), _npm.child_env()["PATH"]]
    if tools:
        env = {**os.environ, "MISE_CEILING_PATHS": str(PACKAGE), "MISE_YES": "1"}
        subprocess.run(["mise", "install", "--locked", *tools], cwd=TOOLS, env=env, stdout=sys.stderr, check=True)
        listed = subprocess.run(
            ["mise", "bin-paths", *tools], cwd=TOOLS, env=env, capture_output=True, text=True, check=True
        )
        dirs += listed.stdout.split()
    return {**os.environ, "PATH": os.pathsep.join([*dirs, os.environ["PATH"]])}, installed


def _counted(step: Step, held: Sequence[str], directory: PurePosixPath) -> list[str]:
    """List the files a `{counted}` word names, as paths from the run's directory with glob characters escaped.

    Args:
        step: The step.
        held: The tracked files of the check's language.
        directory: The run's directory from the repository root.

    Returns:
        The paths of the files under the directory that the step's `counted` accepts.
    """
    below = [PurePosixPath(name) for name in held if step.counted(name)]
    return [
        re.sub(r"([\\*?\[\](){}!+@|])", r"\\\1", str(path.relative_to(directory)))
        for path in below
        if path.is_relative_to(directory)
    ]


def _argv(step: Step, selected: list[str], file: str | None, subs: dict[str, str], held: Sequence[str]) -> list[str]:
    """Fill a step's command in.

    Args:
        step: The step.
        selected: The step's files.
        file: The file of an `each` run, or None.
        subs: Each placeholder and what it becomes.
        held: The tracked files of the check's language.

    Returns:
        The command.
    """
    argv: list[str] = []
    for word in step.argv:
        if word == "{files}":
            argv += selected
            continue
        if word.endswith("{counted}"):
            directory = PurePosixPath(file).parent if file else PurePosixPath()
            argv += [word[:-9] + path for path in _counted(step, held, directory)]
            continue
        if word.startswith("{toml:"):
            argv += _toml.stated(word[6:-1])
            continue
        if word.startswith("{toml?:"):
            argv += _toml.stated(word[7:-1], optional=True)
            continue
        word = word.replace("{file}", Path(file or "").name)
        for placeholder, value in subs.items():
            word = word.replace(placeholder, value)
        argv.append(word)
    return argv


def _invocations(step: Step, selected: list[str]) -> list[str | None]:
    """List the runs of a step: one per file for an `each` step, else one when any file matched.

    Args:
        step: The step.
        selected: The step's files.

    Returns:
        The file of each run, None for a run of the whole selection.
    """
    if step.each:
        return list(selected)
    return [None] if selected else []


def _resolved(program: str, cwd: Path | None, path: str) -> str | None:
    """Find the program of a command.

    The search of a `node_modules/` path is the one `Step` states; the repository root is the working directory.

    Args:
        program: The command's first word.
        cwd: The run's directory, None for the working directory.
        path: The run's PATH.

    Returns:
        The program to run, or None when it is not found.
    """
    if program.startswith("node_modules/"):
        root = Path.cwd().resolve()
        start = (cwd or Path()).resolve()
        within = [d for d in (start, *start.parents) if d.is_relative_to(root)]
        for directory in within:
            if (directory / program).exists():
                return str(directory / program)
        return None
    if "/" in program:
        return program if (cwd or Path()).joinpath(program).exists() else None
    return shutil.which(program, path=path)


def _unreached(held: Sequence[str], anchor: str) -> list[str]:
    """List the files that lie in no directory tracking the anchor file, so no anchored step reached them.

    Args:
        held: The tracked files of the language.
        anchor: The file name the steps are anchored on.

    Returns:
        The unreached files.
    """
    homes = {PurePosixPath(name).parent for name in files((f":(glob)**/{anchor}",))}
    return [name for name in held if not homes & set(PurePosixPath(name).parents)]


def build(key: str, tools: Sequence[str]) -> int:
    """Run the command the repository states at a key, in the environment the check's steps run under.

    Args:
        key: The dotted `wise-ci.toml` key, such as `cpp.test`.
        tools: The keys of `_tools/mise.toml` the check uses.

    Returns:
        The command's exit status.
    """
    env, _ = _environment(tools, None)
    return subprocess.run(_toml.stated(key), env=env, check=False).returncode


def run(
    name: str,
    globs: Sequence[str],
    steps: Sequence[Step],
    tools: Sequence[str] = (),
    npm: bool = False,
    anchor: str = "",
) -> Verdict:
    """Run the steps over the tracked files of one language.

    A mise or npm install that fails, or a tool that is not found, ends the process with a traceback, which the
    runner reports as not judged.

    Args:
        name: The check's directory name.
        globs: Git pathspecs for the files of the check's language.
        steps: The tools, in order; every one runs.
        tools: The keys of `_tools/mise.toml` the steps use.
        npm: Whether the check's directory holds the Node packages the steps use.
        anchor: The file name that marks the directory the anchored steps run in, or empty when no step is anchored.

    Returns:
        NOTHING_TO_JUDGE when no tracked file matches, FAILED when any tool exits non-zero, NOT_JUDGED when a file lies
        under no anchor or a step's program is missing where it runs, else PASSED.
    """
    held = files(globs)
    if not held:
        print(f"{name}: nothing to judge, no tracked file matches {' '.join(globs)}")
        return Verdict.NOTHING_TO_JUDGE
    env, installed = _environment(tools, name if npm else None)
    subs = {"{pkg}": str(PACKAGE / name), "{npm}": installed, "{wheel}": str(_npm.wheel())}
    failed = missing = False
    # Two matched files can give one command in one directory (`vite.config.*` beside `vitest.config.*`): it runs once.
    done: set[tuple[tuple[str, ...], Path | None]] = set()
    for step in steps:
        selected = files(step.globs) if step.globs else held
        print(f"{name}: {step.label}", flush=True)
        for file in _invocations(step, selected):
            try:
                argv = _argv(step, selected, file, subs, held)
            except KeyError as absent:
                print(f"{name}: not judged, wise-ci.toml states no strings at {absent.args[0]} for {step.label}")
                missing = True
                continue
            cwd = Path(file).parent if file else None
            if (key := (tuple(argv), cwd)) in done:
                continue
            done.add(key)
            program = _resolved(step.needs or argv[0], cwd, env["PATH"])
            if program is None:
                print(f"{name}: not judged, {step.needs or argv[0]} is not found in {cwd or Path()}")
                missing = True
            else:
                if not step.needs:
                    argv[0] = program
                failed |= subprocess.run(argv, cwd=cwd, env=env, stderr=subprocess.STDOUT).returncode != 0
    unreached = _unreached(held, anchor) if anchor else []
    for file in unreached:
        print(f"{name}: not judged, no {anchor} at or above {file}")
    if failed:
        return Verdict.FAILED
    return Verdict.NOT_JUDGED if missing or unreached else Verdict.PASSED
