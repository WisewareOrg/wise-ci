"""Specifies the built wheel as a repository installs it, running the composed clean fixture."""

import subprocess
import sys
from pathlib import Path

import pytest

from wise_ci._testing import env
from wise_ci._testing.repo import compose

ROOT = Path(__file__).resolve().parent.parent
NOT_SHIPPED_NAMES = ("conftest.py", "fixtures.py")
NOT_SHIPPED_SUFFIX = "_test.py"
NOT_SHIPPED_DIRECTORIES = ("_testing", "__pycache__")


def uv(*argv: str, cwd: Path) -> subprocess.CompletedProcess[str]:
    """Run uv outside any active virtual environment.

    Args:
        *argv: The arguments after `uv`.
        cwd: The directory to run in.

    Returns:
        The completed run.
    """
    environment = {name: value for name, value in env().items() if name != "VIRTUAL_ENV"}
    return subprocess.run(["uv", *argv], cwd=cwd, env=environment, capture_output=True, text=True, check=False)


def constraints() -> list[str]:
    """Export wise-ci's own locked closure as requirement lines.

    Returns:
        One pinned requirement per line, the project itself left out.
    """
    exported = uv("export", "--locked", "--no-hashes", "--no-emit-project", "--no-dev", cwd=ROOT)
    assert exported.returncode == 0, f"uv export exited {exported.returncode}: {exported.stderr}"
    lines = [line.strip() for line in exported.stdout.splitlines()]
    return [line for line in lines if line and not line.startswith("#")]


def shipped(files: list[str]) -> set[str]:
    """Drop what the wheel must not carry from tracked paths.

    Restates the `wheel-exclude` rules on purpose: an independent oracle, so an edit to them shows as a difference.

    Args:
        files: Paths relative to the repository root, under `wise_ci/`.

    Returns:
        The paths a wheel carries.
    """
    return {
        path
        for path in files
        if not path.endswith(NOT_SHIPPED_SUFFIX)
        and Path(path).name not in NOT_SHIPPED_NAMES
        and not set(Path(path).parts) & set(NOT_SHIPPED_DIRECTORIES)
    }


@pytest.mark.usefixtures("npm_cache")
def test_the_installed_wheel_runs_the_composed_fixture_and_ships_what_is_tracked(tmp_path: Path) -> None:
    """The wheel, installed over wise-ci's own lock, passes every check and ships exactly the tracked product files.

    Args:
        tmp_path: The case's temporary directory.
    """
    repo = compose(tmp_path)
    install = tmp_path / "install"
    install.mkdir()
    pins = ",\n".join(f'    "{pin}"' for pin in constraints())
    (install / "pyproject.toml").write_text(
        '[project]\nname = "install-project"\nversion = "0"\n'
        f'requires-python = ">={sys.version_info.major}.{sys.version_info.minor}"\n'
        'dependencies = ["wise-ci"]\n\n'
        f"[tool.uv]\nconstraint-dependencies = [\n{pins},\n]\n\n"
        f'[tool.uv.sources]\nwise-ci = {{ path = "{ROOT}", editable = false }}\n'
    )

    locked = uv("lock", cwd=install)
    synced = uv("sync", "--locked", cwd=install)
    assert locked.returncode == 0, f"locking the install project exited {locked.returncode}: {locked.stderr}"
    assert synced.returncode == 0, f"syncing the install project exited {synced.returncode}: {synced.stderr}"

    ran = uv("run", "--locked", "--project", str(install), "wise-ci", cwd=repo.root)

    package = next((install / ".venv" / "lib").glob("python*/site-packages")) / "wise_ci"
    installed = {str(path.relative_to(package.parent)) for path in package.rglob("*") if path.is_file()}
    installed = {path for path in installed if "__pycache__" not in Path(path).parts}
    tracked = subprocess.run(
        ["git", "ls-files", "wise_ci"], cwd=ROOT, env=env(), capture_output=True, text=True, check=True
    ).stdout.split()
    expected = shipped(tracked)
    assert ran.returncode == 0, f"wise-ci exited {ran.returncode} on the composed fixture:\n{ran.stdout}\n{ran.stderr}"
    assert installed == expected, (
        f"tracked and not installed: {sorted(expected - installed)}; installed and not tracked: "
        f"{sorted(installed - expected)}"
    )
