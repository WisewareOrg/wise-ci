# 0008 — Build Go for CodeQL with no repository build tooling beside the upload token

**Status:** accepted
**Decided:** 2026-12-23 (wise-ci issue 169 design and planning)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-23 — first written (wise-ci issue 169 add the language checks to the wise-ci entry).

## Question

How does the CodeQL analysis of a repository's Go get the build it needs? CodeQL extracts Go only by tracing a build,
so the leg must run one, and a build is the point at which repository or dependency code can run.

Constraints: the workflow text is the same in every repository and the entry selects what runs (ADR 0003 rev 2); the
repository pins its Go once (LANG-3); a repository's Go may need its own generation step before it compiles.

Criteria, fixed before any option was evaluated:

1. **Token separation** (OSPS Baseline OSPS-AC-04.02): no repository-authored or dependency code runs in the job that
   holds `security-events: write`.
2. **One Go pin**: the leg builds with the repository's own pinned Go, never a second version (LANG-3).
3. **The alert history kept**: the leg's analysis key and its context are unchanged across the change.
4. **The analysis sees what the repository's own build makes**, generated files included.

## Options

- **A. `autobuild`.**
- **B. A build through the entry in the job holding the write grant.**
- **C. `actions/setup-go`**, then a plain build.
- **D. `manual`, beside the write grant**: a safe-mode mise step installing Go alone, then `go build` per tracked
  module, with no generation step.
- **E. `manual`, in the analysis job that holds no write grant** (ADR 0010 rev 1): the repository's mise environment
  and its stated build (ADR 0005 rev 1), then `go build` per tracked module with cgo off, the build not deciding the
  leg, and every result outside a tracked file dropped before the upload.

## Method

Testing (CodeQL CLI 2.27.7 and Go 1.26.12, in a container capped in threads and memory), a reading of GitHub's CodeQL
build documentation and of github/codeql-action at its pinned commit, and qualitative evaluation against the criteria
(NASA/SP-2016-6105 Rev 2 §6.8.1.2.3).

## Evidence

Measured or read 2026-12-23:

- CodeQL refuses `build-mode: none` for Go ("Go does not support the none build mode", exit 2), so every option traces
  a build.
- **A**: `autobuild` runs a repository's `make`, `ninja`, `./build` or `./build.sh` when present (GitHub's CodeQL build
  documentation), which is repository code (criterion 1).
- **B**: the entry's sync builds the repository's project and its source distributions, which is dependency code, and
  installs every check's tools, all beside the write grant (criterion 1).
- **C**: `setup-go`'s version is a second Go pin (criterion 2).
- **D**: `go build` runs the compiler and verifies modules against `go.sum`; it runs no `Makefile`, no `go generate`
  and no dependency code, by the Go command's security model, whose cgo-flag history (CVE-2023-29404 among others) is
  the residual. With `CGO_ENABLED=0` the `go` command calls no C compiler, so no `#cgo` directive reaches one; a cgo
  file then drops out of the build with exit 0, listed under `IgnoredGoFiles`, so it is not analysed while the leg
  stays green. WiseKiosk, the one Go repository then, held no cgo, and its Go did not build from a checkout: a
  gitignored file its `go generate` writes is absent, so the extraction was partial with a green leg (its
  `autobuild` leg's log read the same). D fails criterion 4 for that repository. D's earlier rejection of a
  generation step rested on dependency code beside the write token.
- **The split**: D's earlier rejection of splitting the analysis from the upload claimed it would change the
  analysis identity. Read at the action's source, the upload job keeps the job id, so the analysis key and each leg's
  environment are unchanged (criterion 3); ADR 0010 rev 1 makes the split for every leg.
- **E**: in the job with no write grant, the repository's own build may run its generation step, so the leg analyses
  what the build makes (criterion 4), and criterion 1 holds by the job's grants rather than by the leg's own steps. The
  build traces only when `go` is named on `PATH`, where the tracer's wrapper sits (an absolute `go` extracted nothing),
  and only from the module's own directory (the extractor skipped `go -C <dir> build` as a non-build command). A
  `go build` started from Python under the entry was extracted. Whether the code builds is already judged by the Go
  checks in the job that runs the checks, after the same stated build, so failing the leg on its build would report
  the same defect twice, with a less legible cause.
- A prepared tree can hold untracked generated `.go` files, whose results no repository could fix, so E drops them.

## Decision

E. It is the one option that runs no repository or dependency code beside the write grant, builds with the
repository's one Go pin, keeps the analysis key, and analyses the tree as the repository's own build leaves it. A and
B run repository or dependency code beside the grant; C adds a second pin; D misses generated code.

Costs it accepts:

- Extraction covers what compiles after the repository's build; the loss is stated where the workflow is documented.
- The repository's mise environment and its build run in the analysis job, which therefore trusts the repository's
  code as the checks' job already does; that code can shape its own leg's results.

## Reopen if

- Go's leg needs a C compiler, because a repository's analysed code needs cgo.
- The analysis must move back beside the write grant.
