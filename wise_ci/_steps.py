"""Runs a language check's off-the-shelf tools over the tracked files of that language; each tool's exit status is its verdict."""

import os
import subprocess
import sys
import tomllib
from collections.abc import Sequence
from pathlib import Path
from typing import NamedTuple

import wise_ci
from wise_ci import _npm
from wise_ci._runner import Verdict

PACKAGE = Path(wise_ci.__file__).resolve().parent
TOOLS = PACKAGE / "_tools"


class Step(NamedTuple):
    """One tool invocation.

    In `argv`, `{files}` becomes the matched files, `{file}` the one file of an `each` run, and `{pkg}` the check's
    shipped directory. In an npm check, `{npm}` is the install directory holding `node_modules`, and `{value}` is the
    `wise-ci.toml` setting `key` names.

    Attributes:
        label: The header printed above the tool's output.
        argv: The command.
        globs: Git pathspecs selecting the step's files; the check's own when empty. No file, no run.
        each: Whether to run once per matched file, in that file's directory, with `{file}` its name.
        key: A setting of the check's `wise-ci.toml` table; the step runs only where the repository states it.
    """

    label: str
    argv: tuple[str, ...]
    globs: tuple[str, ...] = ()
    each: bool = False
    key: str = ""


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
        listed = subprocess.run(["mise", "bin-paths", *tools], cwd=TOOLS, env=env, capture_output=True, text=True)
        dirs += listed.stdout.split()
    return {**os.environ, "PATH": os.pathsep.join([*dirs, os.environ["PATH"]])}, installed


def _argv(step: Step, selected: list[str], file: str | None, subs: dict[str, str]) -> list[str]:
    """Fill a step's command in.

    Args:
        step: The step.
        selected: The step's files.
        file: The file of an `each` run, or None.
        subs: Each placeholder and what it becomes.

    Returns:
        The command.
    """
    argv: list[str] = []
    for word in step.argv:
        if word == "{files}":
            argv += selected
        else:
            argv.append(word.replace("{file}", Path(file or "").name))
            for key, value in subs.items():
                argv[-1] = argv[-1].replace(key, value)
    return argv


def run(
    name: str, globs: Sequence[str], steps: Sequence[Step], tools: Sequence[str] = (), npm: bool = False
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

    Returns:
        NOTHING_TO_JUDGE when no tracked file matches, FAILED when any tool exits non-zero, else PASSED.
    """
    held = files(globs)
    if not held:
        print(f"{name}: nothing to judge, no tracked file matches {' '.join(globs)}")
        return Verdict.NOTHING_TO_JUDGE
    env, installed = _environment(tools, name if npm else None)
    subs = {"{pkg}": str(PACKAGE / name), "{npm}": installed, "{wheel}": str(_npm._wheel())}
    stated = tomllib.loads(Path("wise-ci.toml").read_text()).get(name, {}) if Path("wise-ci.toml").exists() else {}
    failed = False
    for step in steps:
        if step.key and step.key not in stated:
            continue
        subs["{value}"] = str(stated.get(step.key, ""))
        selected = files(step.globs) if step.globs else held
        print(f"{name}: {step.label}", flush=True)
        for file in selected if step.each else [None] * bool(selected):
            argv = _argv(step, selected, file, subs)
            cwd = Path(file).parent if file else None
            failed |= subprocess.run(argv, cwd=cwd, env=env, stderr=subprocess.STDOUT).returncode != 0
    return Verdict.FAILED if failed else Verdict.PASSED
