"""Specifies `python_audit`: every uv project has a committed, current lock, and no lock holds an unrecorded advisory.

The parts run in the order `committed`, `current`, `advisories`, each under a `python_audit: <name>` header. A clean
part prints nothing. The valid repository is the shared Python project and its lock, which holds no package, so it is
judged with the network shut. A row that needs a package locks one at a fixed `exclude-newer`, so the lock is a
function of the revision, and pip-audit's service is the session's snapshot (`_testing/advisories/`). The projects
the rows lock are the audit's population shapes, written minimal; they are not the valid repository.
"""

import json
import threading
from collections.abc import Generator
from contextlib import contextmanager
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

from wise_ci import _testing
from wise_ci._testing import advisories, wiring
from wise_ci._testing.repo import Executable, FixtureRepo, Run
from wise_ci.python_audit import fixtures

CHECK = "python_audit"
PARTS = ("committed", "current", "advisories")
EXCLUDE_NEWER = "2024-01-01T00:00:00Z"
CLEAN_PIN = "idna==2.7"
SECOND_CLEAN_PIN = "chardet==3.0.4"
CONFIG_FILE = "wise-ci.toml"
REASON = "The redirect is never followed: every request goes to one trusted host."
NOT_REACHED = "pip-audit could not reach its service"
SERVICE_NOT_REACHED_FOR_LOCK = "pip-audit's service was not reached for this lock"
CUTOFF_TABLE = f'[tool.uv]\nexclude-newer = "{EXCLUDE_NEWER}"\n'
UV_CHECK_STATUS_OFFLINE = 2
UV_WORKSPACE_STATUS = 2
UV_LOCK_STATUS_UNPARSEABLE = 2
UV_EXPORT_STATUS_UNPARSEABLE = 2


class EmptyAnswer(BaseHTTPRequestHandler):
    """A vulnerability service that answers every request with an empty JSON object."""

    def _answer(self) -> None:
        """Answer the request with `{}`."""
        body = b"{}"
        self.send_response(200)
        self.send_header("Content-Type", "application/json")
        self.send_header("Content-Length", str(len(body)))
        self.end_headers()
        self.wfile.write(body)

    def do_GET(self) -> None:
        """Answer a GET."""
        self._answer()

    def do_POST(self) -> None:
        """Answer a POST."""
        self._answer()

    def log_message(self, format: str, *args: object) -> None:
        """Say nothing about the request.

        Args:
            format: The log format.
            *args: Its arguments.
        """


@contextmanager
def empty_service() -> Generator[str]:
    """Run a vulnerability service that answers every request with an empty object.

    Yields:
        str: The URL of its query endpoint.
    """
    server = ThreadingHTTPServer(("127.0.0.1", 0), EmptyAnswer)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    try:
        yield f"http://127.0.0.1:{server.server_address[1]}/v1/query"
    finally:
        server.shutdown()
        thread.join()
        server.server_close()


def section_lines(run: Run, part: str) -> list[str]:
    """Read one part's lines.

    Args:
        run: The run.
        part: The part's name.

    Returns:
        The lines the part printed, none for a part that printed nothing or no header.
    """
    return _testing.sections(run.output, CHECK).get(part, "").strip("\n").splitlines()


@pytest.mark.usefixtures("mise_tools")
class TestAudit:
    """`python_audit` over a repository of minimal uv projects, committed and launched through the runner's child."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build the repository, empty but for its git.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.tmp_path = tmp_path
        self.repo = FixtureRepo(tmp_path / "repo")

    def project(
        self,
        path: str,
        pins: tuple[str, ...] = (),
        lock: bool = True,
        workspace_members: tuple[str, ...] = (),
    ) -> None:
        """Write a uv project with a `[project]` table at a directory, and lock it.

        A lock holding no package is made offline. A project declaring a package, or members that may, states a fixed
        `exclude-newer` in its own `[tool.uv]`, so its lock is a function of the revision and `uv lock --check` reads
        the same cutoff.

        Args:
            path: The project's directory under the root; `.` for the root itself.
            pins: The `==`-pinned requirements the project declares.
            lock: Whether to lock the project and track its `uv.lock`.
            workspace_members: The workspace members, relative to the project, when it is a workspace root.
        """
        name = "project-" + (path.replace("/", "-") if path != "." else "root")
        text = f'[project]\nname = "{name}"\nversion = "0"\nrequires-python = ">=3.12"\n'
        text += f"dependencies = {json.dumps(list(pins))}\n"
        if pins or workspace_members:
            text += f"\n{CUTOFF_TABLE}"
        if workspace_members:
            text += f"\n[tool.uv.workspace]\nmembers = {json.dumps(list(workspace_members))}\n"
        prefix = "" if path == "." else f"{path}/"
        self.repo.write(f"{prefix}pyproject.toml", text)
        if lock:
            self.repo.run("uv", "lock", "--project", path, *([] if pins or workspace_members else ["--offline"]))
            self.repo.track(f"{prefix}uv.lock")

    def root_declaring(self, tail: str) -> None:
        """Write a root project holding no `dependencies` of its own, with more TOML after its tables, and lock it.

        Args:
            tail: The TOML appended to the project's text, which declares a package where the row says.
        """
        self.project(".", lock=False)
        self.repo.write("pyproject.toml", f"{(self.repo.root / 'pyproject.toml').read_text()}\n{tail}")
        self.repo.run("uv", "lock", "--project", ".")
        self.repo.track("uv.lock")

    def in_member(self, directory: str, pins: tuple[str, ...]) -> None:
        """Declare the pins in a workspace member, under a root that lists it, and lock the workspace.

        Args:
            directory: The member's directory.
            pins: The pins the member declares.
        """
        self.project(directory, pins=pins, lock=False)
        self.project(".", workspace_members=(directory,))

    def in_group(self, directory: str, pins: tuple[str, ...]) -> None:
        """Declare the pins only in the root's `lint` dependency group, which uv does not install by default, and lock.

        Args:
            directory: The root's directory, `.`.
            pins: The pins the group declares.
        """
        assert directory == ".", f"a dependency group is the root's, not {directory!r}"
        self.root_declaring(f"[dependency-groups]\nlint = {json.dumps(list(pins))}\n\n{CUTOFF_TABLE}")

    def in_extra(self, directory: str, pins: tuple[str, ...]) -> None:
        """Declare the pins only in the root's `web` optional extra, and lock.

        Args:
            directory: The root's directory, `.`.
            pins: The pins the extra declares.
        """
        assert directory == ".", f"an extra is the root's, not {directory!r}"
        self.root_declaring(f"[project.optional-dependencies]\nweb = {json.dumps(list(pins))}\n\n{CUTOFF_TABLE}")

    def vulnerable_project(self, path: str) -> advisories.Vulnerability:
        """Write a locked uv project pinning the package the snapshot holds an advisory for.

        Args:
            path: The project's directory under the root.

        Returns:
            The advisory.
        """
        return advisories.python_lock(self.project, path)

    def launch(self, **env: str) -> Run:
        """Launch the check.

        Args:
            **env: Variables set over the repository's environment.

        Returns:
            The run.
        """
        return self.repo.launch(CHECK, **env)

    def test_the_valid_repository_passes_offline_and_every_part_prints_nothing(self) -> None:
        """The shared project and its lock, which holds no package, are judged with the network shut."""
        fixtures.build_valid(self.repo)
        self.repo.commit()
        self.repo.offline()

        run = self.launch()

        found = _testing.sections(run.output, CHECK)
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(found) == list(PARTS), f"parts printed were {list(found)!r}"
        assert all(not text.strip() for text in found.values()), f"a part printed:\n{run.output}"

    def test_a_pin_with_an_advisory_fails_advisories_naming_the_lock_the_package_and_the_advisory(self) -> None:
        """An unrecorded advisory is a failure, printed as `<lock>: <package> <id>: not recorded`."""
        vulnerability = self.vulnerable_project(".")

        run = self.launch()

        line = f"uv.lock: {vulnerability.package} {vulnerability.id}: not recorded"
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "advisories") == [line], f"advisories was {section_lines(run, 'advisories')!r}"

    def test_a_record_naming_the_package_the_id_and_a_reason_passes_and_the_finding_is_printed_as_skipped(self) -> None:
        """The recorded finding is skipped with its reason, printed on every run."""
        vulnerability = self.vulnerable_project(".")
        self.repo.write(
            CONFIG_FILE,
            "[[audit.not-exploitable]]\n"
            'ecosystem = "PyPI"\n'
            f'id = "{vulnerability.id}"\n'
            f'package = "{vulnerability.package}"\n'
            f'reason = "{REASON}"\n',
        )

        run = self.launch()

        line = f"uv.lock: {vulnerability.package} {vulnerability.id}: recorded, skipped: {REASON}"
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "advisories") == [line], f"advisories was {section_lines(run, 'advisories')!r}"

    def test_a_go_record_of_the_same_advisory_does_not_record_the_finding_and_is_not_called_stale(self) -> None:
        """A record of another ecosystem is this check's neither: the finding stays `not recorded`, nothing else prints."""
        vulnerability = self.vulnerable_project(".")
        self.repo.write(
            CONFIG_FILE,
            "[[audit.not-exploitable]]\n"
            'ecosystem = "Go"\n'
            f'id = "{vulnerability.id}"\n'
            f'package = "{vulnerability.package}"\n'
            f'reason = "{REASON}"\n',
        )

        run = self.launch()

        line = f"uv.lock: {vulnerability.package} {vulnerability.id}: not recorded"
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "advisories") == [line], f"advisories was {section_lines(run, 'advisories')!r}"

    def test_a_pin_in_a_nested_independent_project_fails_naming_the_nested_lock(self) -> None:
        """A lock deep in the tree is audited as the root's is."""
        vulnerability = self.vulnerable_project("services/api")

        run = self.launch()

        line = f"services/api/uv.lock: {vulnerability.package} {vulnerability.id}: not recorded"
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "advisories") == [line], f"advisories was {section_lines(run, 'advisories')!r}"

    def test_a_lock_holding_a_package_is_not_judged_with_the_network_shut(self) -> None:
        """pip-audit cannot reach its service, so the advisories part is not judged and prints pip-audit's own text."""
        self.project(".", pins=(CLEAN_PIN,))
        self.repo.offline()

        run = self.launch()

        lines = section_lines(run, "advisories")
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines[0] == f"not judged: uv.lock: {NOT_REACHED}", f"advisories was {lines!r}"
        assert len(lines) >= 2, f"pip-audit's own text did not follow the line: {lines!r}"

    def test_a_lock_that_is_not_valid_toml_is_not_judged_naming_uv_and_pip_audit_does_not_run(self) -> None:
        """An unparseable lock is no network failure: `current` and `advisories` are not judged, `committed` clean."""
        self.project(".")
        self.repo.write("uv.lock", "this is not toml = [\n")

        run = self.launch()

        current, advisories = section_lines(run, "current"), section_lines(run, "advisories")
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "committed") == [], f"committed was {section_lines(run, 'committed')!r}"
        expected_current = (
            f"not judged: uv.lock: uv lock --check exited {UV_LOCK_STATUS_UNPARSEABLE} "
            f"and {SERVICE_NOT_REACHED_FOR_LOCK}"
        )
        assert current[0] == expected_current, f"current was {current!r}"
        assert len(current) >= 2, f"uv's own output did not follow the line: {current!r}"
        assert advisories[0] == f"not judged: uv.lock: uv export exited {UV_EXPORT_STATUS_UNPARSEABLE}", (
            f"advisories was {advisories!r}"
        )
        assert len(advisories) >= 2, f"uv's own text did not follow the line: {advisories!r}"

    def test_an_advisory_recorded_in_one_lock_passes_beside_a_clean_lock(self) -> None:
        """One `match` runs over every lock, so the record is used by the lock holding the finding and is not stale."""
        vulnerability = self.vulnerable_project("a")
        self.project("b", pins=(CLEAN_PIN,))
        self.repo.write(
            CONFIG_FILE,
            "[[audit.not-exploitable]]\n"
            'ecosystem = "PyPI"\n'
            f'id = "{vulnerability.id}"\n'
            f'package = "{vulnerability.package}"\n'
            f'reason = "{REASON}"\n',
        )

        run = self.launch()

        line = f"a/uv.lock: {vulnerability.package} {vulnerability.id}: recorded, skipped: {REASON}"
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "advisories") == [line], f"advisories was {section_lines(run, 'advisories')!r}"

    def test_pip_audit_environment_variables_in_the_callers_environment_do_not_select_another_service(self) -> None:
        """`PIP_AUDIT_VULNERABILITY_SERVICE=osv` at a service answering nothing still leaves the finding reported."""
        vulnerability = self.vulnerable_project(".")

        with empty_service() as url:
            run = self.launch(PIP_AUDIT_VULNERABILITY_SERVICE="osv", PIP_AUDIT_OSV_URL=url)

        line = f"uv.lock: {vulnerability.package} {vulnerability.id}: not recorded"
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "advisories") == [line], f"advisories was {section_lines(run, 'advisories')!r}"

    def test_a_project_with_no_lock_fails_committed_naming_the_project_and_the_lock_to_add(self) -> None:
        """A uv project whose workspace root has no tracked `uv.lock` fails `committed`."""
        self.project(".", lock=False)
        self.repo.offline()

        run = self.launch()

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "committed") == ["pyproject.toml: uv.lock is not tracked"], (
            f"committed was {section_lines(run, 'committed')!r}"
        )

    def test_a_tracked_lock_in_no_workspace_root_fails_committed_as_belonging_to_no_project(self) -> None:
        """A lock whose project is gone fails `committed`, whatever else the repository holds."""
        self.project("lonely")
        self.repo.remove("lonely/pyproject.toml")
        self.repo.offline()

        run = self.launch()

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "committed") == ["lonely/uv.lock: belongs to no uv project"], (
            f"committed was {section_lines(run, 'committed')!r}"
        )
        assert section_lines(run, "advisories") == [], f"advisories was {section_lines(run, 'advisories')!r}"

    def test_a_workspace_member_with_no_lock_of_its_own_is_held_by_the_roots_lock(self) -> None:
        """A member is locked by its workspace root, so it needs no `uv.lock` beside it."""
        self.project("member", lock=False)
        self.project(".", workspace_members=("member",))
        self.repo.offline()

        run = self.launch()

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "committed") == [], f"committed was {section_lines(run, 'committed')!r}"

    def test_an_independent_project_nested_under_a_workspace_root_with_no_lock_fails_naming_it(self) -> None:
        """A project the root's workspace does not list is not taken for a member."""
        self.project("member", lock=False)
        self.project(".", workspace_members=("member",))
        self.project("other", lock=False)
        self.repo.offline()

        run = self.launch()

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "committed") == ["other/pyproject.toml: other/uv.lock is not tracked"], (
            f"committed was {section_lines(run, 'committed')!r}"
        )

    def test_a_pyproject_with_no_project_table_and_no_lock_is_not_a_project(self) -> None:
        """A tool-configuration-only `pyproject.toml` has nothing to lock, so it needs no lock."""
        fixtures.build_valid(self.repo)
        self.repo.write("tools/pyproject.toml", "[tool.ruff]\nline-length = 100\n")
        self.repo.offline()

        run = self.launch()

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "committed") == [], f"committed was {section_lines(run, 'committed')!r}"

    def test_a_stale_lock_holding_a_package_fails_current_when_pip_audit_reaches_its_service(self) -> None:
        """A non-zero `uv lock --check` fails once pip-audit reached its service; uv's output follows the line."""
        self.project(".", pins=(CLEAN_PIN,))
        self.project(".", pins=(CLEAN_PIN, SECOND_CLEAN_PIN), lock=False)

        run = self.launch()

        lines = section_lines(run, "current")
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines[0] == "uv.lock: uv lock --check exited 1", f"current was {lines!r}"
        assert len(lines) >= 2, f"uv's own output did not follow the line: {lines!r}"

    def test_a_stale_lock_holding_a_package_is_not_judged_when_pip_audit_does_not_reach_its_service(self) -> None:
        """With the network shut the same stale lock is not judged, and nothing says it failed."""
        self.project(".", pins=(CLEAN_PIN,))
        self.project(".", pins=(CLEAN_PIN, SECOND_CLEAN_PIN), lock=False)
        self.repo.offline()

        run = self.launch(UV_CACHE_DIR=str(self.tmp_path / "cold-uv-cache"))

        lines = section_lines(run, "current")
        expected = (
            f"not judged: uv.lock: uv lock --check exited {UV_CHECK_STATUS_OFFLINE} and {SERVICE_NOT_REACHED_FOR_LOCK}"
        )
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines[0] == expected, f"current was {lines!r}"
        assert len(lines) >= 2, f"uv's own output did not follow the line: {lines!r}"
        failed_line = f"uv.lock: uv lock --check exited {UV_CHECK_STATUS_OFFLINE}"
        assert failed_line not in run.output.splitlines(), f"the output held the failed line:\n{run.output}"

    @pytest.mark.parametrize(
        ("declare", "directory"),
        [
            pytest.param("in_member", "member", id="only-a-workspace-member"),
            pytest.param("in_group", ".", id="only-a-dependency-group"),
            pytest.param("in_extra", ".", id="only-an-optional-extra"),
        ],
    )
    def test_a_pin_declared_only_where_the_export_must_be_told_to_look_fails_naming_the_root_lock(
        self, declare: str, directory: str
    ) -> None:
        """A member's pin, a group's and an extra's are in the root's lock, so each is audited and reported.

        Args:
            declare: The method that declares the pin at the place under test.
            directory: The directory the pin is declared in.
        """
        vulnerability = advisories.python_lock(getattr(self, declare), directory)

        run = self.launch()

        line = f"uv.lock: {vulnerability.package} {vulnerability.id}: not recorded"
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "advisories") == [line], f"advisories was {section_lines(run, 'advisories')!r}"

    def test_a_pyproject_that_is_not_valid_toml_is_not_judged_naming_uv(self) -> None:
        """`uv workspace dir` exits non-zero over it, so `committed` is not judged and prints uv's own text."""
        self.repo.write("pyproject.toml", "[project\nname = \n")
        self.repo.offline()

        run = self.launch()

        lines = section_lines(run, "committed")
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines[0] == f"not judged: pyproject.toml: uv workspace dir exited {UV_WORKSPACE_STATUS}", (
            f"committed was {lines!r}"
        )
        assert len(lines) >= 2, f"uv's own text did not follow the line: {lines!r}"

    def test_a_recipe_shfmt_cannot_parse_makes_committed_not_judged_and_every_part_still_prints(self) -> None:
        """A stray `fi` in a recipe leaves `committed` one not-judged line naming the recipe, and prints every part."""
        fixtures.build_valid(self.repo)
        self.repo.write("justfile", "build:\n    echo a\n    fi\n")
        self.repo.commit()

        run = self.launch()

        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(_testing.sections(run.output, CHECK)) == list(PARTS), f"output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "committed") == ["not judged: justfile:2: does not parse"], (
            f"committed was {section_lines(run, 'committed')!r}"
        )

    def test_a_lock_with_no_package_whose_project_then_declares_one_is_stale_and_fails_current(self) -> None:
        """The probe of pip-audit's reach is vacuous over an empty lock, and `failed` is still right."""
        self.project(".")
        self.project(".", pins=(CLEAN_PIN,), lock=False)
        self.repo.offline()

        run = self.launch(UV_CACHE_DIR=str(self.tmp_path / "cold-uv-cache"))

        lines = section_lines(run, "current")
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert lines[0] == f"uv.lock: uv lock --check exited {UV_CHECK_STATUS_OFFLINE}", f"current was {lines!r}"
        assert len(lines) >= 2, f"uv's own output did not follow the line: {lines!r}"


@pytest.fixture(scope="class")
def commands_tree(tmp_path_factory: pytest.TempPathFactory, mise_tools: None) -> Run:
    """Build and commit the valid repository holding one offending command in each place `committed` reads.

    Args:
        tmp_path_factory: The session's temporary directory factory.
        mise_tools: Installs the shipped tools into the session cache first.

    Returns:
        The one launch.
    """
    repo = FixtureRepo(tmp_path_factory.mktemp("commands-tree") / "repo")
    fixtures.build_valid(repo)
    repo.seed(
        {
            "justfile": "build:\n    @uv lock\n",
            "Dockerfile": "FROM scratch\nRUN pip install .\nRUN uv sync --locked\nRUN pip install $T\nRUN uv sync --upgrade\n",
            "bin/setup": Executable("#!/usr/bin/env bash\npip install .\n"),
            "tools/setup.py": 'import subprocess\n\nsubprocess.run(["pip", "install", "."])\n',
        }
    )
    repo.commit()
    return repo.launch(CHECK)


class TestCommandsTree:
    """One tree holding a command that changes the lock or installs the project in each place a command is written.

    Attributes:
        BYPASS: The finding text for a pip install that bypasses the lock.
        LOCK: The finding text for a command that changes the lock.
        DEV: The finding text for a command that installs development dependencies.
        LINES: The finding lines the tree is expected to print.
    """

    BYPASS = "installs the project with pip, bypassing its lock (PY-6)"
    LOCK = "changes the lock (PY-6)"
    DEV = "installs development dependencies (PY-10)"
    LINES = (
        f"Dockerfile:2: pip install .: {BYPASS}",
        f"Dockerfile:3: uv sync --locked: {DEV}",
        f"Dockerfile:4: pip install <not literal>: {BYPASS}",
        f"Dockerfile:5: uv sync --upgrade: {LOCK}",
        f"Dockerfile:5: uv sync --upgrade: {DEV}",
        f"bin/setup:2: pip install .: {BYPASS}",
        f"justfile:2: uv lock: {LOCK}",
        f"tools/setup.py:3: pip install .: {BYPASS}",
    )

    @pytest.mark.parametrize(
        "line",
        [
            pytest.param(LINES[6], id="a-prefixed-recipe-line"),
            pytest.param(LINES[0], id="a-run-line-installing-the-project"),
            pytest.param(LINES[1], id="a-run-line-syncing-the-development-group"),
            pytest.param(LINES[2], id="a-run-line-whose-target-is-not-a-literal"),
            pytest.param(LINES[3], id="a-run-line-changing-the-lock-and-installing-the-development-group-first-line"),
            pytest.param(LINES[4], id="a-run-line-changing-the-lock-and-installing-the-development-group-second-line"),
            pytest.param(LINES[5], id="a-suffixless-script-found-by-its-shebang"),
            pytest.param(LINES[7], id="a-python-script-through-spawns"),
        ],
    )
    def test_each_offending_command_fails_committed_naming_its_file_line_command_and_cause(
        self, commands_tree: Run, line: str
    ) -> None:
        """The command's line is printed whole under `committed`, and the run fails.

        Args:
            commands_tree: The one launch.
            line: The line `committed` prints.
        """
        found = section_lines(commands_tree, "committed")

        assert commands_tree.verdict == "failed", (
            f"verdict was {commands_tree.verdict!r}; output:\n{commands_tree.output}"
        )
        assert line in found, f"committed's section was {found}"

    def test_committed_prints_exactly_those_lines_in_path_then_line_order(self, commands_tree: Run) -> None:
        """No other line is printed, and the lines are sorted by path then line, a command's causes lock first.

        Args:
            commands_tree: The one launch.
        """
        found = section_lines(commands_tree, "committed")

        assert found == list(self.LINES), f"committed's section was {found}"


class TestWiring(wiring.ConfigWiring, wiring.NothingToJudge, wiring.AuditRecordWiring, wiring.IncompleteAuditWiring):
    """The shapes every audit check carries, instantiated for `python_audit`.

    Attributes:
        CHECK: The check's name.
        NOTHING_LINE: The line printed with nothing to judge; the check prints none.
        ECOSYSTEM: The ecosystem as `wise-ci.toml` spells it.
        build_valid: The check's builder of its valid repository.
    """

    CHECK = CHECK
    NOTHING_LINE = None
    ECOSYSTEM = "PyPI"
    build_valid = staticmethod(fixtures.build_valid)

    def unaudited(self, repo: FixtureRepo) -> None:
        """Arrange the valid root project and a second root whose lock is not valid TOML, so `uv export` fails over it.

        Args:
            repo: The repository to arrange.
        """
        fixtures.build_valid(repo)
        repo.write("other/pyproject.toml", '[project]\nname = "other"\nversion = "0"\nrequires-python = ">=3.12"\n')
        repo.write("other/uv.lock", "this is not toml = [\n")
