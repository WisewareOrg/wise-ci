"""The advisory snapshot and the writers of the vulnerable projects its answers describe; never shipped.

`<host>/<path>` files in this directory are the live services' answers, captured once and trimmed to the advisories
a row names; the session's proxy serves them (`addon.py`). Each language has one function that writes its vulnerable
project and reads the advisory's ID and aliases from the snapshot, so a row never retypes them.
"""

import json
import shutil
import subprocess
from collections.abc import Callable
from pathlib import Path
from typing import NamedTuple

from wise_ci._testing import go_project, go_proxy, osv
from wise_ci._testing.repo import FixtureRepo

SNAPSHOT = Path(__file__).resolve().parent
PYTHON_PACKAGE = "requests"
PYTHON_VERSION = "2.19.1"
GO_PACKAGE, GO_VERSION = go_proxy.VULNERABLE
GO_ADVISORY = "GO-2022-1059"
NPM_PACKAGE = "minimist"
NPM_VERSION = "1.2.5"
NPM_INTEGRITY = "sha512-FM9nNUYrRBAELZQT3xeZQ7fmMOBg6nWNmJKTcgsJeaLstP/UODVpGsr5OhXhhXg6f+qtJ8uiZ+PUxkDWcgIXLw=="


class Vulnerability(NamedTuple):
    """One advisory against one pinned package, as the snapshot holds it.

    Attributes:
        package: The package's name.
        version: The pinned version.
        id: The advisory's ID, as the audit tool reports it.
        aliases: The advisory's other IDs.
    """

    package: str
    version: str
    id: str
    aliases: frozenset[str]


def python_lock(project: Callable[..., None], directory: str) -> Vulnerability:
    """Write a uv project pinning the package the snapshot holds an advisory for.

    Args:
        project: The writer of a uv project at a directory, called with the directory and `pins=`; it decides where
            the pin is declared and whether it locks.
        directory: The project's directory under the repository's root.

    Returns:
        The advisory the pinned package carries, read from the snapshot.
    """
    project(directory, pins=(f"{PYTHON_PACKAGE}=={PYTHON_VERSION}",))
    answer = SNAPSHOT / "pypi.org" / "pypi" / PYTHON_PACKAGE / PYTHON_VERSION / "json"
    first = json.loads(answer.read_text(encoding="utf-8"))["vulnerabilities"][0]
    return Vulnerability(PYTHON_PACKAGE, PYTHON_VERSION, first["id"], frozenset(first["aliases"]))


def go_module(repo: FixtureRepo, directory: str) -> Vulnerability:
    """Write a Go module calling the vulnerable function of the module the snapshot holds an advisory for.

    The module is the proxy directory's `golang.org/x/text` at the version the advisory names, with its `go.sum`, so a
    launch needs `GOPROXY=go_proxy.URL`.

    Args:
        repo: The repository to write into.
        directory: The module's directory under the repository's root.

    Returns:
        The advisory the required module carries, read from the snapshot.
    """
    prefix = f"{directory}/"
    repo.write(
        f"{prefix}go.mod",
        f"module example.com/{directory.replace('/', '-')}\n\ngo {go_project.pin(go_project.GO_PIN)}\n\n"
        f"require {GO_PACKAGE} {GO_VERSION}\n",
    )
    repo.write(f"{prefix}go.sum", go_proxy.go_sum(go_proxy.VULNERABLE))
    repo.write(
        f"{prefix}main.go",
        '// Package main calls the vulnerable function.\npackage main\n\nimport (\n\t"fmt"\n\n\t"golang.org/x/text/language"\n)\n\n'
        '// main parses an Accept-Language header.\nfunc main() {\n\ttags, _, err := language.ParseAcceptLanguage("en")\n'
        "\tfmt.Println(tags, err)\n}\n",
    )
    record = json.loads((SNAPSHOT / "vuln.go.dev" / "ID" / f"{GO_ADVISORY}.json").read_text(encoding="utf-8"))
    return Vulnerability(GO_PACKAGE, GO_VERSION, record["id"], frozenset(record["aliases"]))


def npm_lock(repo: FixtureRepo, directory: str) -> Vulnerability:
    """Write an npm project holding the package the snapshot holds an advisory for, as a development dependency.

    Args:
        repo: The repository to write into.
        directory: The project's directory under the repository's root; `.` for the root.

    Returns:
        The advisory the locked package carries, read from the snapshot.
    """
    prefix = "" if directory == "." else f"{directory}/"
    name = "vulnerable" if directory == "." else directory.replace("/", "-")
    repo.write(
        f"{prefix}package.json",
        json.dumps(
            {"name": name, "version": "0.0.0", "private": True, "devDependencies": {NPM_PACKAGE: NPM_VERSION}}, indent=2
        )
        + "\n",
    )
    root = {"name": name, "version": "0.0.0", "devDependencies": {NPM_PACKAGE: NPM_VERSION}}
    entry = {
        "version": NPM_VERSION,
        "resolved": f"https://registry.npmjs.org/{NPM_PACKAGE}/-/{NPM_PACKAGE}-{NPM_VERSION}.tgz",
        "integrity": NPM_INTEGRITY,
        "dev": True,
        "license": "MIT",
    }
    lock = {
        "name": name,
        "version": "0.0.0",
        "lockfileVersion": 3,
        "requires": True,
        "packages": {"": root, f"node_modules/{NPM_PACKAGE}": entry},
    }
    repo.write(f"{prefix}package-lock.json", json.dumps(lock, indent=2) + "\n")
    answer = SNAPSHOT / "registry.npmjs.org" / "-" / "npm" / "v1" / "security" / "advisories" / "bulk"
    first = json.loads(answer.read_text(encoding="utf-8"))[NPM_PACKAGE][0]
    return Vulnerability(NPM_PACKAGE, NPM_VERSION, first["url"].rsplit("/", 1)[1], frozenset())


def zlib_at(repo: FixtureRepo, directory: str, *, git: bool) -> tuple[Vulnerability, ...]:
    """Write zlib v1.2.11, the commit the snapshot holds six advisories for, into a directory.

    The tree is a clone of the tracked bundle at the tag. With `git` it keeps its `.git`, so its commit is a nested
    clone's and is left untracked, for the caller to ignore. Without, it is the same files with no `.git`, tracked.

    Args:
        repo: The repository to write into.
        directory: The directory under the repository's root.
        git: Whether the directory keeps its `.git`.

    Returns:
        The advisories zlib's commit carries, read from the snapshot, each naming the directory as its package.
    """
    target = repo.root / directory
    target.parent.mkdir(parents=True, exist_ok=True)
    for argv in (
        ["git", "clone", "--quiet", str(osv.BUNDLE), str(target)],
        ["git", "-C", str(target), "checkout", "--quiet", osv.TAG],
    ):
        subprocess.run(argv, env=repo.env, capture_output=True, text=True, check=True)
    if not git:
        shutil.rmtree(target / ".git")
        repo.track(directory)
    answer = SNAPSHOT / "api.osv.dev" / "v1" / "querybatch" / "commit" / f"{osv.COMMIT}.json"
    found = []
    for entry in json.loads(answer.read_text(encoding="utf-8"))["vulns"]:
        record = json.loads((SNAPSHOT / "api.osv.dev" / "v1" / "vulns" / entry["id"]).read_text(encoding="utf-8"))
        found.append(Vulnerability(directory, osv.TAG, record["id"], frozenset(record.get("aliases", ()))))
    return tuple(found)
