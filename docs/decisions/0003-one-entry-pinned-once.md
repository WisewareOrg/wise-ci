# 0003 — Run every check through one entry, pinned once

**Status:** accepted
**Decided:** 2026-12-23 (wise-ci issue 158 planning, on the design study for WisewareOrg/.github issue 23)
**Rev:** 2

## Revisions

- **rev 2** — 2026-12-23 — the premise that no change to the workflow file was expected is corrected: the
  file changed in wise-ci pull request 171 and changes again in issue 169's pull request, and each repository copies
  it as it stands at that merge, in one acceptance round; the decision is unchanged and nothing is built for the copy
  (wise-ci issue 169 add the language checks to the wise-ci entry).
- **rev 1** — 2026-12-23 — first written (wise-ci issue 158 make wise-ci one entry that a repository pins once and
  runs once).

## Question

How does a repository run every wise-ci check that applies to it, in CI and locally? The need: a repository pins
wise-ci once, states no check, and receives a check added in wise-ci through its normal version update. This decision
replaces how a check is consumed, which ADR 0001 rev 2 and ADR 0002 rev 3 record as superseded in their
*Revisions*; what those two choose for their own checks stands.

Constraints: the checks run on GitHub Actions and on a developer's machine; Renovate already moves a repository's
wise-ci pin.

Criteria, fixed before any option was evaluated:

1. **One pin**: a repository names wise-ci's version in one place.
2. **One command**: CI and a local run use the same command over the same pinned closure.
3. **No check named**: nothing a repository holds names a check, so a new check needs no edit there.
4. **Nothing derivable kept by hand**: a repository holds no text it could have taken from wise-ci.
5. **Least privilege**: the job that runs a repository's code is granted only what the checks need.

## Options

- **A. Per-check composite actions, each with a per-check dev dependency** (how checks are consumed at c3e4dcf).
- **B. One composite action for CI, plus a local recipe** that runs the same checks.
- **C. One called reusable workflow in wise-ci** for CI, plus a dev dependency for the local run.
- **D. One dev-dependency entry run by `uv run --locked`**, the same command in a workflow and on a machine; the entry
  finds the checks that apply.
- **E. For the local half, `uvx --from git+...`** against wise-ci, beside any of A to C in CI.

## Method

Qualitative evaluation against the five criteria (engineering judgement, NASA/SP-2016-6105 Rev 2 §6.8.1.2.3), from
GitHub's and uv's documentation and wise-ci's source as read, and one measurement of E.

## Evidence

- **A, at c3e4dcf** (read at
  [`README.md` lines 7 to 40, c3e4dcf](https://github.com/WisewareOrg/wise-ci/blob/c3e4dcf0268bd31e828f6b3f75042af5a49f8e49/README.md#L7-L40)):
  a repository writes one `uses:` line per check and one dev-dependency entry per check with a local form, so it names
  every check and holds wise-ci's commit twice, which Renovate moves together. A new check needs an edit in every
  repository. CI resolves against wise-ci's lock; a local run resolves the git dependency in the repository's own
  resolution, so the two closures can differ. Criteria 1 to 4 fail.
- **B**: the action's `uses:` pin and the recipe's dependency are two pins of one version, and the CI step and the
  recipe are two commands. Criteria 1 and 2 fail; 3 holds only if the action and the recipe each find the checks.
- **C**: a reusable workflow can check out its own code at its own commit through the `job.workflow_sha` context,
  read 2026-12-23 in GitHub's contexts reference, introduced in GitHub's changelog of 2026-09-03. Its grant is wise-ci's
  text, which a caller's grant can only cap. The caller still holds a short workflow by hand with a `uses:` pin, and the
  local run needs a second pin. Criterion 1 fails, and with two pins that can disagree, criterion 2 fails; criterion 5
  is held in wise-ci's text.
- **D**: the version is the dev dependency's `rev` and the repository's lock, the one pin Renovate already moves. The
  workflow runs the same command a developer runs, over the closure the repository's lock fixes. The workflow names no
  check: the entry finds what applies. The workflow itself is not derivable from the pin: a repository copies it whole,
  so criterion 4 fails for that one file. Criterion 5 rests on the grant in that copy, which is the repository's own
  text.
- **E**: `uvx --from git+...` reads no lock. Measured 2026-12-23 on uv 0.13.13 against wise-ci c3e4dcf's `check-python`:
  under `--resolution lowest` it tried to build `py` 0.9.1, where wise-ci's lock at that commit pins `py` 1.11.0. Each
  run resolves the closure afresh, so a local run and CI need not run the same tools. Criterion 2 fails.
- **The workflow file after D was first chosen**, read 2026-12-23: wise-ci's file changed in pull request 171
  (8dfe5b9), which added its tool setup, and issue 169's pull request changes it again. wise-renovate,
  WiseBenchManager and WiseDynamics hold 8dfe5b9's text on their default branches; the other enrolling repositories
  hold no copy. The file had changed while repositories were still enrolling, not after they had.

## Decision

D, the dev-dependency entry. It is the one option that meets one pin, one command and no check named together; the
others each fail one pin, and A also names every check. Against C, which keeps the grant and nearly all workflow text in
wise-ci, D trades that for one pin and one command.

Costs it accepts:

- Every repository installs every check's tools, whether or not it holds their language.
- Every repository becomes a uv project, a tooling-only one where it holds no Python.
- The checks' tools share the repository's resolution, so a conflict fails `uv lock`, closed. The closure a repository
  runs can differ from the one wise-ci tested, since a git dependency's own lock is not read.
- **The one artifact outside the pin is the workflow file.** A repository copies it by hand once, when it enrols, and
  nothing holds the copy to wise-ci's afterwards. Criterion 4 is weighed against this by name: the copy is derivable
  from wise-ci's file and is kept by hand. It is accepted because enrolment is a one-time edit of about half a dozen
  repositories: each copies the file as it stands at issue 169's merge, in one acceptance round, the three holding an
  earlier copy among them. A later change would be a hand edit in each enrolled repository. The grant in that copy is
  the repository's own text, held by its own review.

Renovate's part is the pin bump it already makes; nothing is added to it. The entry, not the workflow, selects what
runs.

## Reopen if

- The workflow file must change across enrolled repositories often enough that the hand edits cost more than holding
  the copies would.
- A repository's own dependencies cannot resolve beside the checks' pins.
