"""The valid repository `python` judges `passed`; never shipped."""

import subprocess
import sys
import sysconfig
from pathlib import Path

import wise_ci
from wise_ci._testing import python_project
from wise_ci._testing.repo import FixtureRepo


def build_valid(repo: FixtureRepo) -> None:
    """Write the shared Python project and a `.venv` for ty to check against; a second call keeps the first `.venv`.

    The `.venv` can import `wise_ci`, as a repository running the `reqs` hook does, and whatever the running
    environment holds, `pytest` among it, as a repository testing with pytest does.

    Args:
        repo: The repository to write into.
    """
    python_project.build(repo)
    repo.run("uv", "venv", "-q", "--allow-existing", "--python", sys.executable, ".venv")
    venv_python = repo.root / ".venv" / "bin" / "python"
    purelib = subprocess.run(
        [venv_python, "-c", "import sysconfig; print(sysconfig.get_path('purelib'))"],
        capture_output=True,
        text=True,
        check=True,
    ).stdout.strip()
    running = sysconfig.get_path("purelib")
    (Path(purelib) / "wise_ci.pth").write_text(f"{Path(wise_ci.__file__).resolve().parents[1]}\n{running}\n")
