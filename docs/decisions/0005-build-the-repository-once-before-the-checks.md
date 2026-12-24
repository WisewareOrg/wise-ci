# 0005 — Build the repository once before the checks, from a command it states

**Status:** accepted
**Decided:** 2026-12-23 (the environment spike over two consuming repositories, wise-ci issue 158 enrolment; wise-ci
issue 169 design)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-23 — first written (wise-ci issue 169 add the language checks to the wise-ci entry).

## Question

How do files that only a repository's own build produces reach the checks? The need: a tool that resolves imports or
includes (the type checker, ruff's import sorting, the coverage run, the C and C++ checks) judges an unbuilt tree
differently from a built one, and some repositories build part of their code outside any Python build backend.

Constraints: the workflow text is the same in every repository, so no repository adds a step before the entry
(ADR 0003 rev 2); wise-ci cannot work out how a repository builds; a check's environment holds no token it does not
need.

Criteria, fixed before any option was evaluated:

1. **One build per run**, whatever number of checks read the built tree.
2. **The token kept from repository code**: the build runs with no `GITHUB_TOKEN`.
3. **A local run equal to CI**: the same command builds the same tree on a developer's machine and in the job.

## Options

- **A. The checks build nothing**: the checks read what `uv run --locked` syncs, and a repository tracks what its
  build would make.
- **B. Each check builds by its own key**: a check that needs the built tree runs a command the repository states for
  that check.
- **C. One stated command, run once by the entry** before the first check, from an argument list the repository
  states in its `wise-ci.toml`.

## Method

Testing: each consuming repository with code outside a Python build backend was enrolled on a scratch clone and run
through the entry, plain and after its own build, on 2026-12-23 with uv 0.14.0. Qualitative evaluation against the
criteria (NASA/SP-2016-6105 Rev 2 §6.8.1.2.3).

## Evidence

Measured 2026-12-23 on scratch clones of WiseDynamics at `05470a8` and WiseGncDesign at `b8dd7ff`, each enrolled on the
wise-ci entry at `960a0aa`:

- **WiseDynamics** builds its compiled module through its Python build backend (scikit-build-core), so `uv run
  --locked`'s sync builds it. Its plain run failed only on an extra its dependency groups did not select, which its
  own uv settings supply. It needs no build of its own.
- **WiseGncDesign** builds its F´ deployment, its extensions and their generated `.pyi` type stubs through a recipe of
  its own, outside any Python build backend. With its dependency groups selected, the plain run still failed the type
  check on 14 build products, and ruff's import sorting judged a built module differently when its stub was absent.
  After its own build the only remaining finding was unrelated to the build. uv's run did not undo the build.
- **A**: tracking the three built stubs in WiseGncDesign failed the check on the stubs themselves (54 ruff findings,
  three files to reformat, two type errors), and reverses that repository's own choice never to commit them. A
  cannot serve the coverage run, whose built-tree tests skip when the build is absent, and a skip fails it
  (ADR 0004 rev 1).
- **B**: every check that reads the tree would run the build again, so a run builds once per such check (criterion 1).
  A per-check declaration of which checks read the built tree is a second list kept by hand.
- **C**: the entry runs the command once, from the repository root, after uv's sync and before the first check, with
  the runner's environment minus `GITHUB_TOKEN` (criterion 2). The same command runs on a developer's machine, so the
  local tree is CI's (criterion 3). The command is an argument list, never parsed as shell.

## Decision

C. It is the one option that builds once, keeps the token from the build, and runs the same build locally and in CI.
A fails on the tree it would have to track, and B builds once per check.

Costs it accepts:

- The repository's own build runs in the job that runs the checks, beside every check's environment, so it shares the
  trust the checks already place in the repository's code.
- A repository with nothing to build pays nothing; one that states a build pays its duration on every run, a selection
  of checks included.
- In a run with a C and C++ or Go analysis leg, the analysis job runs the same stated command a second time, since that
  job holds no write grant and analyses the tree as the build leaves it (ADR 0010 rev 1).

## Reopen if

- A repository needs a build whose output differs by check, so one tree cannot serve every check.
- The build's second run in the analysis job costs more than the analysis it serves.
