"""The fixtures and the environment check-arch's tests and workflow jobs run under.

`Workspace(root)` writes the inputs of both stages under one root and runs git there: the model, the
document and its artifacts, the requirements tree, symlinks and directories, commits and seeded
defects. It keeps no state beyond `root`.

`make_repo(directory, seeds=())` builds the clean fixture repository at `directory`: `git init`,
write and commit the sources, run the model stage once (the pinned LikeC4 writes the Mermaid and the
document's region, so a LikeC4 bump moves the baseline with it), commit that, then apply each named
seed. The workflow's jobs call it.

`SEEDS` maps a defect's name to a function over a `Workspace` of a built repository; each seed
commits its defect, so the stage's own rewrite of `generated/` and the document cannot undo it, and
raises when its defect did not land.

`GIT_ENV` shuts the machine's own git configuration out and fixes an identity (docs/TESTING.md "Real
dependencies where possible").

`Sandbox` is the environment the real LikeC4 runs under: a per-worker `HOME` (so npm's `~/.npm` and
LikeC4's own config stay out of the developer's real home), the shared XDG cache LikeC4 is installed
into once per pytest session, and a `PATH` of the real `node` directory (a version-manager shim fails
under a redirected `HOME`), the real `git` directory and the directory of `bash`. `env(**overrides)`
is `os.environ` minus `GIT_*`, `XDG_*` and `NO_COLOR`, overlaid with the sandbox, so the `COVERAGE_*`
variables survive and the coverage `patch` setting still collects; an override of `None` removes the
key.
"""

import json
import os
import re
import shutil
import subprocess
import sys
from collections.abc import Callable, Iterable
from dataclasses import dataclass
from pathlib import Path
from unittest import mock

from check_arch import check_arch_model

GIT_ENV = {
    "GIT_CONFIG_GLOBAL": "/dev/null",
    "GIT_CONFIG_NOSYSTEM": "1",
    "GIT_AUTHOR_NAME": "check-arch tests",
    "GIT_AUTHOR_EMAIL": "check-arch-tests@wise-ci.invalid",
    "GIT_COMMITTER_NAME": "check-arch tests",
    "GIT_COMMITTER_EMAIL": "check-arch-tests@wise-ci.invalid",
    # Background maintenance after a commit races with copying the repository.
    "GIT_CONFIG_COUNT": "2",
    "GIT_CONFIG_KEY_0": "maintenance.auto",
    "GIT_CONFIG_VALUE_0": "false",
    "GIT_CONFIG_KEY_1": "gc.auto",
    "GIT_CONFIG_VALUE_1": "0",
}

MODEL_FILE = "docs/architecture/model/model.likec4"
GENERATED = "docs/architecture/generated"
ARTIFACT = f"{GENERATED}/index.mmd"
DOCUMENT = "docs/ARCHITECTURE.md"
REQUIREMENTS = "docs/requirements"

# Two elements, one relationship and one view `index`; SYS001 on the first element and SRS001 on the
# relationship, both items of `Workspace.tree`. The first element links a directory inside the model
# directory, a file outside it and an `https://` URL.
MINIMAL_MODEL = """\
specification {
  element system
  tag SYS001
  tag SRS001
}
model {
  a = system 'A' {
    #SYS001
    link ./notes
    link ../../ARCHITECTURE.md
    link https://example.com/a
  }
  b = system 'B'
  a -> b 'uses' {
    #SRS001
  }
}
views {
  view index {
    include *
  }
}
"""

ARCHITECTURE = """\
# Architecture

<!-- arch-export:begin generated/index.mmd -->
<!-- arch-export:end generated/index.mmd -->
"""


class Workspace:
    """The inputs of both stages under `root`, and git there."""

    def __init__(self, root: Path):
        self.root = root

    def write(self, relative: str, text: str) -> Path:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def read(self, relative: str) -> str:
        return (self.root / relative).read_text(encoding="utf-8")

    def model(self, text: str = MINIMAL_MODEL) -> Path:
        return self.write(MODEL_FILE, text)

    def document(self, text: str = ARCHITECTURE) -> Path:
        return self.write(DOCUMENT, text)

    def artifact(self, name: str, body: str) -> Path:
        return self.write(f"docs/architecture/{name}", body)

    def symlink(self, relative: str, target: Path) -> None:
        path = self.root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(target)

    def directory(self, relative: str) -> Path:
        path = self.root / relative
        path.mkdir(parents=True, exist_ok=True)
        return path

    def item(
        self, tier: str, uid: str, status: str = "accepted", active: bool = True, **extra: object
    ) -> Path:
        """Write `docs/requirements/<tier>/<uid>.yml`; `tier` is the directory name. Values are
        written as JSON, which is valid YAML."""
        fields = {"active": active, "status": status, **extra}
        return self.write(
            f"{REQUIREMENTS}/{tier}/{uid}.yml",
            "".join(f"{key}: {json.dumps(value)}\n" for key, value in fields.items()),
        )

    def tree(self) -> None:
        """SYS001 and SRS001 (tagged in `MINIMAL_MODEL`) and TST001 (outside the population), all
        accepted and active."""
        self.item("sys", "SYS001", header="The system")
        self.item("srs", "SRS001", header="The relationship")
        self.item("tst", "TST001", header="The test")

    def git(self, *args: str) -> str:
        """Run git at `root` under `GIT_ENV` and return its stdout; a failure raises."""
        result = subprocess.run(
            ["git", *args],
            cwd=self.root,
            env={**os.environ, **GIT_ENV},
            capture_output=True,
            text=True,
            check=True,
        )
        return result.stdout

    def commit(self, message: str) -> None:
        self.git("add", "-A", "--", "docs")
        self.git("commit", "-q", "-m", message)

    def seed(self, name: str) -> None:
        SEEDS[name](self)


# A committed generated/index.mmd edited away from what the model generates.
def _stale_artifact(workspace: Workspace) -> None:
    workspace.write(ARTIFACT, workspace.read(ARTIFACT) + "%% hand edit\n")
    workspace.commit("stale artifact")
    assert "hand edit" in workspace.git("show", f"HEAD:{ARTIFACT}"), "stale-artifact did not land"


# generated/index.mmd left in the worktree and removed from HEAD.
def _uncommitted_artifact(workspace: Workspace) -> None:
    workspace.git("rm", "-q", "--cached", ARTIFACT)
    workspace.git("commit", "-q", "-m", "artifact never committed")
    assert (workspace.root / ARTIFACT).exists(), "uncommitted-artifact removed the worktree file"
    assert ARTIFACT not in workspace.git("ls-files").splitlines(), "uncommitted-artifact did not land"


# A committed generated/stale.mmd that no view generates.
def _orphan(workspace: Workspace) -> None:
    workspace.write(f"{GENERATED}/stale.mmd", "graph TB\n")
    workspace.commit("orphan artifact")
    assert f"{GENERATED}/stale.mmd" in workspace.git("ls-files").splitlines(), "orphan did not land"


# A committed hand edit inside the document's marker region.
def _stale_doc(workspace: Workspace) -> None:
    text = workspace.read(DOCUMENT)
    edited = text.replace("```mermaid\n", "```mermaid\n%% hand edit\n", 1)
    assert edited != text, "stale-doc found no mermaid fence to edit"
    workspace.write(DOCUMENT, edited)
    workspace.commit("stale document")


# A committed tag, SYS999, declared and applied, that names no item in the requirements tree.
def _trace(workspace: Workspace) -> None:
    text = workspace.read(MODEL_FILE)
    edited = text.replace("  tag SRS001\n", "  tag SRS001\n  tag SYS999\n").replace(
        "b = system 'B'\n", "b = system 'B' {\n    #SYS999\n  }\n"
    )
    assert edited.count("SYS999") == 2, "trace found nowhere to put the tag"
    workspace.model(edited)
    workspace.commit("tag naming no item")
    assert "#SYS999" in workspace.git("show", f"HEAD:{MODEL_FILE}"), "trace did not land"


# A committed link, on the first element, to a path that does not exist.
def _link(workspace: Workspace) -> None:
    text = workspace.read(MODEL_FILE)
    edited = text.replace("    #SYS001\n", "    #SYS001\n    link ./missing\n", 1)
    assert edited != text, "link found nowhere to put the link"
    workspace.model(edited)
    workspace.commit("link to a missing path")
    assert "link ./missing" in workspace.git("show", f"HEAD:{MODEL_FILE}"), "link did not land"
    assert not (workspace.root / "docs/architecture/model/missing").exists(), "link target exists"


SEEDS: dict[str, Callable[[Workspace], None]] = {
    "stale-artifact": _stale_artifact,
    "uncommitted-artifact": _uncommitted_artifact,
    "orphan": _orphan,
    "stale-doc": _stale_doc,
    "trace": _trace,
    "link": _link,
}


def make_repo(directory: Path, seeds: Iterable[str] = ()) -> None:
    """Build the clean fixture repository at `directory`, then apply `seeds` in order."""
    workspace = Workspace(directory)
    workspace.model()
    workspace.write("docs/architecture/model/notes/README.md", "Notes the model links to.\n")
    workspace.document()
    workspace.tree()
    workspace.git("init", "-q", "-b", "main")
    workspace.commit("sources")
    with mock.patch.dict(os.environ, GIT_ENV):
        check_arch_model.main(directory)
    workspace.commit("generated")
    for seed in seeds:
        workspace.seed(seed)


SCRIPT = Path(sys.executable).with_name("likec4")
CHECK_ARCH_SCRIPT = Path(sys.executable).with_name("check-arch")

_ANSI = re.compile(r"\x1b\[[0-9;?]*[ -/]*[@-~]")


def plain(text: str) -> str:
    """Strip ANSI colour, which LikeC4 writes even when piped."""
    return _ANSI.sub("", text)


def sandbox_path() -> str:
    """The real `node` directory, the real `git` directory, then the directory of `bash` when
    found: npm may be a `#!/usr/bin/env bash` script (a mise-installed npm on NixOS is)."""
    node = subprocess.run(
        ["node", "-p", "process.execPath"], capture_output=True, text=True, check=True
    )
    git = shutil.which("git")
    assert git, "git must be on the real PATH"
    candidates = [Path(node.stdout.strip()).resolve().parent, Path(git).resolve().parent]
    bash = shutil.which("bash")
    if bash:
        candidates.append(Path(bash).parent)
    directories = list(dict.fromkeys(candidates))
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
        """Run the installed `likec4` console script."""
        return subprocess.run(
            [str(SCRIPT), *args],
            cwd=cwd,
            env=self.env(**overrides),
            capture_output=True,
            text=True,
        )

    def run_check_arch(self, cwd: Path) -> subprocess.CompletedProcess:
        """Run the installed `check-arch` console script in `cwd`, under `GIT_ENV`."""
        return subprocess.run(
            [str(CHECK_ARCH_SCRIPT)],
            cwd=cwd,
            env=self.env(**GIT_ENV),
            capture_output=True,
            text=True,
        )
