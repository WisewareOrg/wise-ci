# 0006 — Install the checks' binary tools from pins wise-ci ships, through mise

**Status:** accepted
**Decided:** 2026-12-23 (wise-ci issue 169 design)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-23 — first written (wise-ci issue 169 add the language checks to the wise-ci entry).

## Question

Where do the checks' tools that are neither Python packages nor Node packages come from (shellcheck, shfmt,
actionlint, golangci-lint, govulncheck, clang-format, Doxygen, gitleaks, cppcheck, osv-scanner, just), and how is each
installed? Python tools ride wise-ci's own pin and Node tools a check's npm lock; this decision covers every other
binary a check runs.

Constraints: the organization's language standards pin each repository's toolchains in its root mise file (the LANG-3
rows of go.md, typescript.md, shell.md and cpp.md), so mise is on every job's `PATH` and on every developer's machine;
the checks run from an installed, possibly read-only, wise-ci package; a repository's mise file is repository code,
and its `[env]` and hooks run when mise reads it.

Criteria, fixed before any option was evaluated:

1. **Exact pins, verified downloads** (LANG-4, PROCESS.md COD-4): each tool at one version, its bytes checked against
   a committed record on every install.
2. **No repository setting reaches a tool** (LANG-2): nothing a repository holds changes which tool, version or
   configuration a check runs.
3. **Renovate moves every pin**, through a manager it already has.
4. **One mechanism** for every binary tool.
5. **A broken tool fails only the checks that run it.**

## Options

- **A. PyPI wheels** of the binary tools, on wise-ci's pin.
- **B. A shipped Go modfile** run with `go tool`, for the Go tools.
- **C. `mise exec <tool>@<version>`** from the repository.
- **D. The repository's mise file** naming the checks' tools.
- **E. A shipped `mise.toml` and `mise.lock` per check.**
- **F. One shipped `mise.toml` and `mise.lock` for every check's tools**, each tool installed by name with
  `--locked`, under an allowlisted environment and a configuration ceiling that keep every other mise file out.
- **G. A version kept in wise-ci's Python code**, downloaded by the check.

## Method

Testing: each option's install measured with mise 2026.12.5, and the one-file premise with mise 2026.12.15, on scratch
data directories, together with a reading of jdx/mise-action at `409a785` and Renovate 45.49.8's `mise` manager.
Qualitative evaluation against the criteria (NASA/SP-2016-6105 Rev 2 §6.8.1.2.3).

## Evidence

Measured 2026-12-23 unless stated:

- **A**: the shellcheck, shfmt and clang-format wheels are third-party repackages, not their projects' releases;
  `shellcheck-py` 0.12.0.1 has no Linux aarch64 wheel, and `shfmt-py`'s version does not follow shfmt's. Criterion 1
  holds only to the repackager's trust, and criterion 4 fails for the tools no wheel carries.
- **B**: one route for the Go tools alone (criterion 4), and its build needs a Go every repository would hold.
- **C**: run in a repository, `mise exec` applied the repository's `[env]` templates, ran its `postinstall` hook,
  installed the repository's own other pins, and consulted no lock (criteria 1 and 2).
- **D**: a copy of the checks' configuration in every repository, which the repository can edit (criterion 2).
- **E** and **F**: a shipped file holding only `[tools]` installs under `--locked` from an installed package; a file
  with `[settings]` is refused as untrusted. A zeroed checksum failed "Checksum mismatch". `--locked` held against
  `MISE_LOCKFILE=0` and `MISE_LOCKED=0`. With the ceiling at the shipped file's parent, a repository `mise.toml` above
  it (an `[env]` `exec()` writing a marker, a pin at another version, `[settings]` turning attestations off) was not
  read and wrote no marker; with the ceiling unset both markers were written. A user file at the global path ran its
  `exec()` unless the global file variable named a missing path. An inherited `MISE_DATA_DIR` holding a planted
  binary made mise report it installed and return it, so the environment is an allowlist, not the runner's minus the
  token. `MISE_SAFE=1` makes every conda install fail under `--locked`, and `MISE_PARANOID=1` leaves the environment
  channel open. Renovate's `mise` manager matches `**/mise{,.*}.toml` and relocks in safe mode, keeping URLs,
  checksums and the platform set.
- **F against E** (mise 2026.12.15): from one file naming shellcheck, gitleaks, conda Doxygen and a `go:` govulncheck,
  with no `go` on `PATH`, `mise install --locked aqua:koalaman/shellcheck` installed shellcheck alone; it still did
  with every other tool's checksums zeroed, and failed with its own zeroed; the unnamed install failed on govulncheck's
  missing `go`. So naming the tool gives E's isolation from one file (criterion 5). A one-tool bump relocks only that
  tool's entries. `mise which` searched every tool of the file and `--tool` did not scope it, while `mise bin-paths
  <tool>` lists only the named tool's directories. E repeats the file, its platform lock and its first-Renovate proof
  per check, and a tool two checks run (shellcheck) would have two pins or one check reaching into another's files.
- **G**: no Renovate manager reads a version in Python code (criterion 3).
- What each lock entry trusts differs by tool: attestations and the publisher's checksum file (golangci-lint,
  actionlint), GitHub's stored release digest (shellcheck, shfmt, gitleaks), conda-forge's repodata sha256 (Doxygen,
  clang-format), and Go's checksum database at build for govulncheck, whose lock entry holds a version and no checksum.

## Decision

F. It meets exact verified pins, keeps every repository file and variable away from the install, is moved by
Renovate's own manager, is one mechanism for every binary tool, and fails only the checks whose tool is broken, from
one file. A and G fail the pins or Renovate; B covers Go alone; C and D let the repository reach the tool; E gives
F's isolation at the cost of a file, a lock and a proof per check and a second pin for a shared tool.

Costs it accepts:

- A first install per tool needs the network, and a machine with no mise cannot run a check with a binary tool, which
  is "not judged".
- The lock's trust is each tool's anchor, frozen at lock time: a hash recorded on first download for some tools, the
  same trust `uv.lock` gives PyPI hashes. A changed artifact fails closed in every repository until the lock is
  renewed.
- govulncheck is built by the `go` the caller's `PATH` names, which is the repository's pinned Go, so its verifier is
  the repository's toolchain.
- No setting may be needed for a tool to install as a binary, since the shipped file holds `[tools]` only and a
  safe-mode relock ignores settings and per-tool options.

## Reopen if

- A named `mise install --locked <tool>` stops installing or verifying the named tool alone.
- mise reads a configuration that the ceiling and the global and system file variables exclude.
- A pinned tool loses every verified route.
