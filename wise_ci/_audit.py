"""What the audit checks share: which findings a repository's records excuse, and which records are at fault."""

import re
from collections.abc import Sequence
from typing import NamedTuple

from wise_ci._config import Ecosystem, Record

EMPTY_REASON = "the reason is empty"
MALFORMED_ID = "the id is not a GHSA, PYSEC, GO, CVE or OSV advisory ID"
NO_FINDING = "matches no finding; remove the entry"
_ADVISORY_ID = re.compile(
    r"GHSA(-[0-9a-z]{4}){3}|PYSEC-\d{4}-\d+|GO-\d{4}-\d+|CVE-\d{4}-\d{4,}|OSV-\d{4}-\d+",
)


class Finding(NamedTuple):
    """One advisory against one package, as an audit check's adapter reads it from its tool's report.

    Attributes:
        where: The tracked lock's path, or the module's directory, the finding came from.
        package: The affected package.
        id: The advisory's ID.
        aliases: The advisory's other IDs.
    """

    where: str
    package: str
    id: str
    aliases: frozenset[str]


class Matched(NamedTuple):
    """What the records make of the findings.

    Attributes:
        unrecorded: The findings no good record excuses.
        recorded: Each excused finding with the record that excuses it.
        bad: Each record at fault with its cause, one entry per cause.
    """

    unrecorded: tuple[Finding, ...]
    recorded: tuple[tuple[Finding, Record], ...]
    bad: tuple[tuple[Record, str], ...]


def _faults(record: Record) -> list[str]:
    """List what is wrong with a record by its form.

    Args:
        record: The record.

    Returns:
        The causes, the reason's before the id's.
    """
    causes = []
    if record.reason == "":
        causes.append(EMPTY_REASON)
    if not _ADVISORY_ID.fullmatch(record.id):
        causes.append(MALFORMED_ID)
    return causes


def match(records: Sequence[Record], findings: Sequence[Finding], ecosystem: Ecosystem, *, complete: bool) -> Matched:
    """Match the findings of every lock or module of one check against the records of its ecosystem.

    A record names no location: it matches a finding wherever it occurs, when its package is the finding's and its id
    is the finding's ID or one of its aliases. A record bad by form records nothing and is not judged stale. When the
    findings are not complete, because a lock or module was not audited, no record is judged stale.

    Args:
        records: Every record of the repository.
        findings: The findings of every lock or module, collected first.
        ecosystem: The ecosystem of the calling check.
        complete: Whether every lock or module of the check was audited.

    Returns:
        The unrecorded and recorded findings, each keyed by its location, package and ID, and the records at fault.
    """
    bad: list[tuple[Record, str]] = []
    good: list[Record] = []
    for record in (entry for entry in records if entry.ecosystem == ecosystem):
        causes = _faults(record)
        bad.extend((record, cause) for cause in causes)
        if not causes:
            good.append(record)
    keyed: dict[tuple[str, str, str], Finding] = {}
    for finding in findings:
        keyed.setdefault((finding.where, finding.package, finding.id), finding)
    unrecorded: list[Finding] = []
    recorded: list[tuple[Finding, Record]] = []
    used: set[Record] = set()
    for finding in keyed.values():
        record = next(
            (
                entry
                for entry in good
                if entry.package == finding.package and entry.id in {finding.id, *finding.aliases}
            ),
            None,
        )
        if record is None:
            unrecorded.append(finding)
        else:
            recorded.append((finding, record))
            used.add(record)
    if complete:
        bad.extend((record, NO_FINDING) for record in good if record not in used)
    return Matched(tuple(unrecorded), tuple(recorded), tuple(bad))


def lines(matched: Matched) -> list[str]:
    """Print what `match` found, the one form for every audit check.

    Args:
        matched: The result of `match`.

    Returns:
        A line for each recorded finding, then each unrecorded one, then each record at fault.
    """
    return [
        *(
            f"{finding.where}: {finding.package} {finding.id}: recorded, skipped: {record.reason}"
            for finding, record in matched.recorded
        ),
        *(f"{finding.where}: {finding.package} {finding.id}: not recorded" for finding in matched.unrecorded),
        *(f"wise-ci.toml: {record.ecosystem} {record.package} {record.id}: {cause}" for record, cause in matched.bad),
    ]
