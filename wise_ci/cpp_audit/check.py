"""Judges that no git clone or vendored copy of a C or C++ dependency holds an unrecorded advisory.

One part, `advisories`, under a `cpp_audit: advisories` header. osv-scanner runs once from the root, over every nested
git clone and every vendored copy the vendored list names. The contract is README.md. The verdict is not judged if
osv-scanner could not judge, else failed if a finding is unrecorded or a record is at fault.
"""

import subprocess
import tempfile
from pathlib import Path

from wise_ci import _audit, _config, _mise
from wise_ci._config import Ecosystem
from wise_ci._runner import Verdict
from wise_ci.cpp.file_set import file_set
from wise_ci.cpp_audit import report

NAME = __name__.split(".")[1]


def _scan(osv_scanner: Path, root: Path) -> tuple[bytes | None, list[str]]:
    """Run osv-scanner over the repository.

    Args:
        osv_scanner: The pinned osv-scanner.
        root: The repository's root.

    Returns:
        The report's bytes, or None when osv-scanner could not judge, and the lines saying why: the status's line and
        osv-scanner's last standard-error line.
    """
    with tempfile.TemporaryDirectory() as scratch:
        output = Path(scratch) / "report.json"
        done = subprocess.run(
            [
                str(osv_scanner),
                "scan",
                "source",
                "-r",
                "--no-ignore",
                "--include-git-root",
                "--x-no-default-plugins",
                "--x-plugins",
                "vcs/gitrepo",
                "--x-plugins",
                "filesystem/vendored",
                "--format",
                "json",
                "--output",
                str(output),
                ".",
            ],
            cwd=root,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        written = output.read_bytes() if output.is_file() else b""
    errors = [line for line in done.stderr.splitlines() if line.strip()]
    last = errors[-1:]
    if done.returncode not in {0, 1}:
        return None, [f"not judged: osv-scanner exited {done.returncode}", *last]
    return written, last


def main() -> Verdict:
    """Run osv-scanner and match its findings against the repository's `GIT` records.

    Returns:
        NOTHING_TO_JUDGE for a repository tracking no C or C++ file and recording no `GIT` advisory, NOT_JUDGED when
        osv-scanner could not judge, FAILED when a finding is unrecorded or a record is at fault, else PASSED.
    """
    root = Path.cwd()
    config = _config.load(root, NAME)
    records = () if config is None else config.not_exploitable
    if not file_set(root) and not any(record.ecosystem == Ecosystem.GIT for record in records):
        return Verdict.NOTHING_TO_JUDGE
    osv_scanner = _mise.executable(NAME, tool="aqua:google/osv-scanner", binary="osv-scanner")
    print(f"{NAME}: advisories", flush=True)
    written, notes = _scan(osv_scanner, root)
    found = None if written is None else report.findings(written, root)
    if found is None:
        lines = notes if written is None else ["not judged: osv-scanner wrote no readable report", *notes]
        for line in lines:
            print(line, flush=True)
        return Verdict.NOT_JUDGED
    matched = _audit.match(records, found, Ecosystem.GIT, complete=True)
    for line in _audit.lines(matched):
        print(line, flush=True)
    return Verdict.FAILED if matched.unrecorded or matched.bad else Verdict.PASSED
