"""The environment check-arch's tests run the real LikeC4 under.

A `Sandbox` carries a per-worker `HOME` (so npm's `~/.npm` and LikeC4's own config file stay out
of the developer's real home), the shared XDG cache the passthrough installs LikeC4 into once per
pytest session, and a `PATH` of the real `node` directory (a version-manager shim fails under a
redirected `HOME`), the real `git` directory resolved the same way, and the directory of `bash`.

`env(**overrides)` returns a subprocess environment: `os.environ` minus `GIT_*`, `XDG_*` and
`NO_COLOR`, overlaid with the sandbox, so the `COVERAGE_*` variables survive and
the coverage `patch` setting still collects. An override of `None` removes the key.

`run_likec4(*args, cwd=None, **overrides)` runs the installed `likec4` console script, and
`run_check_arch(cwd, **overrides)` runs the installed `check-arch` console script in `cwd`.

`plain(text)` strips ANSI colour, which LikeC4 writes even when piped.
"""

import os
import re
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

SCRIPT = Path(sys.executable).with_name("likec4")
CHECK_ARCH_SCRIPT = Path(sys.executable).with_name("check-arch")

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def plain(text: str) -> str:
    return _ANSI.sub("", text)


def real_node_dir() -> Path:
    result = subprocess.run(
        ["node", "-p", "process.execPath"], capture_output=True, text=True, check=True
    )
    return Path(result.stdout.strip()).resolve().parent


def real_git_dir() -> Path:
    git = shutil.which("git")
    assert git, "git must be on the real PATH"
    return Path(git).resolve().parent


def sandbox_path() -> str:
    """The real `node` directory, the real `git` directory, then the directory of `bash` when
    found: npm may be a `#!/usr/bin/env bash` script (a mise-installed npm on NixOS is)."""
    directories = [real_node_dir()]
    candidates = [real_git_dir()]
    bash = shutil.which("bash")
    if bash:
        candidates.append(Path(bash).parent)
    for directory in candidates:
        if directory not in directories:
            directories.append(directory)
    return ":".join(str(directory) for directory in directories)


@dataclass(frozen=True)
class Sandbox:
    home: Path
    cache: Path
    path: str

    def env(self, **overrides: str | None) -> dict[str, str]:
        base = {
            key: value
            for key, value in os.environ.items()
            if not key.startswith(("GIT_", "XDG_")) and key != "NO_COLOR"
        }
        base.update(HOME=str(self.home), PATH=self.path, XDG_CACHE_HOME=str(self.cache))
        for key, value in overrides.items():
            if value is None:
                base.pop(key, None)
            else:
                base[key] = value
        return base

    def run_likec4(
        self, *args: str, cwd: Path | None = None, **overrides: str | None
    ) -> subprocess.CompletedProcess:
        return subprocess.run(
            [str(SCRIPT), *args],
            cwd=cwd,
            env=self.env(**overrides),
            capture_output=True,
            text=True,
        )

    def run_check_arch(self, cwd: Path, **overrides: str | None) -> subprocess.CompletedProcess:
        return subprocess.run(
            [str(CHECK_ARCH_SCRIPT)],
            cwd=cwd,
            env=self.env(**overrides),
            capture_output=True,
            text=True,
        )
