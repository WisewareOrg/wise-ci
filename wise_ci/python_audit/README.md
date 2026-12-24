# python_audit

Judges that every uv project of the repository has a committed lock that is current, and that no lock holds an
advisory the repository has not recorded. A run is three parts under a `python_audit: <name>` header, in this order:
`committed`, `current`, `advisories`; a clean part prints nothing. The verdict is not judged if any part could not
judge, else failed if any part failed. A repository with no uv project, no tracked `uv.lock` and no record of the
PyPI ecosystem has nothing to judge.

A **uv project** is a tracked `pyproject.toml` with a `[project]` table (uv refuses a file without one, so a
tool-configuration file has nothing to lock), or one that is not valid TOML, which uv then judges.

## The parts

- **`committed`** (PY-6), offline: `uv workspace dir --offline --project <dir>` names each project's workspace root. The
  root's `uv.lock` must be tracked, or the project fails: `<project>: <lock> is not tracked`. A tracked `uv.lock` in no
  project's workspace root fails: `<lock>: belongs to no uv project`, and is not audited. A non-zero exit from uv is
  `not judged: <project>: uv workspace dir exited <N>`, followed by uv's own text.
- **`current`**: `uv lock --check --project <root>` for each workspace root with a tracked lock. A run against a
  committed lock that is current uses it unchanged, so this is the part of PY-6 a check can decide. uv's status does not
  tell a stale lock from a network failure (1 for a stale or missing lock; 2 through a closed proxy; 1 for an
  unfetchable git source; 2 for a member's failed build), so a non-zero exit prints `<lock>: uv lock --check exited <N>`
  and fails when pip-audit reached its service for that lock, and prints `not judged: <lock>: uv lock --check exited <N>
  and pip-audit's service was not reached for this lock` when it did not; uv's output follows either line. A lock that
  holds no package needs no network anywhere, so there a non-zero exit is stale and fails.
- **`advisories`** (PY-5): pip-audit, `==`-pinned in this package, over every workspace root's tracked lock.
  `uv export --frozen --all-packages --all-groups --all-extras --no-emit-workspace --project <root>` writes the
  requirements, and `pip-audit -r <file> --no-deps --disable-pip -s pypi -f json -o <report>` reads them, in an
  environment without any name beginning `PIP_AUDIT_`, so nothing in the caller's environment selects who answers. The
  service was reached when pip-audit exited 0 or 1 and its report parses, never from message text. A failed export is
  `not judged: <lock>: uv export exited <N>`, and a service not reached is `not judged: <lock>: pip-audit could not
  reach its service`, each followed by the tool's text. The check matches pip-audit's findings against the repository's
  records itself and does not use `--ignore-vuln`, which is keyed on the ID alone.

The repository's lock includes `wise-ci`'s own dependency tree, so an advisory against a check's own dependency turns
every repository red until wise-ci moves it, or until the repository records it.

## The record (SEC-2, LANG-2)

A repository records an advisory in its own `wise-ci.toml`, beside the lock it occurs in:

```toml
[[audit.not-exploitable]]
ecosystem = "PyPI"
id = "GHSA-xxxx-xxxx-xxxx"
package = "example"
reason = "The vulnerable parser is reached only with trusted input from the build."
```

An entry matches a finding in any tracked lock when `package` is the finding's package, spelled as the lock spells it,
and `id` is the advisory's ID or one of its aliases. A matched finding is printed on every run as
`<lock>: <package> <id>: recorded, skipped: <reason>`; an unmatched one as `<lock>: <package> <id>: not recorded`, which
fails. A record at fault fails, one line per cause, `wise-ci.toml: PyPI <package> <id>: <cause>`: `the reason is empty`;
`the id is not a GHSA, PYSEC, GO, CVE or OSV advisory ID`; or, for a record good by form that matches no finding in any
lock, `matches no finding; remove the entry`, since a stale entry would lie in wait for the same ID to come back. A
record bad by form records nothing, so its finding stays `not recorded`.

Whether the reason is adequate is held by review. A reason says why the vulnerable code path is not reachable;
pip-audit does no reachability analysis.

## What this does not catch

- A lock naming another host (a git source, a private index) that is down while pip-audit's service is up reads
  `failed`, with uv's message naming the connection error: a false failure, never a false pass.
- The adequacy of a record's reason.
- Anything pip-audit's PyPI service does not know.

## Run locally

Sync the repository, then run it from the repository root:

```sh
uv run --locked wise-ci python_audit
```

No arguments. A lock holding a package needs the network for `current` and `advisories`.
