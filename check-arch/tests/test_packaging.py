"""Specifies that the check-arch wheel carries the files the runner installs LikeC4 from.

`uv build` fetches its build backend from the package index (docs/TESTING.md, Running tests locally).
"""

import subprocess
import zipfile
from pathlib import Path

CHECK_ARCH = Path(__file__).resolve().parents[1]


def test_the_wheel_carries_the_package_json_and_its_lock(tmp_path: Path):
    result = subprocess.run(
        ["uv", "build", "--wheel", "--out-dir", str(tmp_path), str(CHECK_ARCH)],
        capture_output=True,
        text=True,
    )

    assert result.returncode == 0, result.stderr
    (wheel,) = tmp_path.glob("*.whl")
    names = zipfile.ZipFile(wheel).namelist()
    assert "check_arch/package.json" in names, f"wheel members {names} lack package.json"
    assert "check_arch/package-lock.json" in names, f"wheel members {names} lack package-lock.json"
