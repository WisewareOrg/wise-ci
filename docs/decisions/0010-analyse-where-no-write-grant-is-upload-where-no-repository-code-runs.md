# 0010 — Analyse where no write grant is; upload where no repository code runs

**Status:** accepted
**Decided:** 2026-12-23 (wise-ci issue 169 design)
**Rev:** 1

## Revisions

- **rev 1** — 2026-12-23 — first written (wise-ci issue 169 add the language checks to the wise-ci entry).

## Question

Where does each CodeQL leg run its analysis, and where is the result uploaded? The C and C++ leg must analyse the
tree the repository's stated build leaves (ADR 0009 rev 1), and the Go leg the tree its build makes (ADR 0008 rev 1),
so repository code runs in the leg; uploading to code scanning needs `security-events: write`.

Constraints: the workflow text is the same in every repository (ADR 0003 rev 2); the `wise-ci` job reads each leg's
analysis after the legs finish.

Criteria, fixed before any option was evaluated:

1. **Token separation** (OSPS Baseline OSPS-AC-04.02): nothing the repository controls runs in the job that holds
   `security-events: write`.
2. **Nothing repository code wrote is extracted or executed in the write job.**
3. **The analysis key unchanged**: the analysis key and each leg's environment stay as they are, so every alert
   history and the code-scanning check's reads carry over.
4. **The size of the copied text.**

## Options

- **A. Split the job**: a matrix job with read grants only runs the repository's mise environment and stated build on
  the legs that need them, then the analysis with no upload, and passes one SARIF file per leg as an artifact; a job
  that keeps the existing job id and name, holds the write grant, checks nothing out and runs no command of its own,
  downloads it and uploads it.
- **B. Prepare in a read-only job, pass the tree** as an artifact, and analyse and upload in the write job.
- **C. A second workflow on `workflow_run`** holding the write grant.
- **D. One job**, the build and the upload together.

## Method

A reading of github/codeql-action at its pinned commit `536ab0c` (v4.39.7), of `actions/upload-artifact` v7.0.2 and
`actions/download-artifact` v8.0.2, and of GitHub's documentation; zizmor 1.33.1 and actionlint 1.7.12 run over the
resulting workflow text; the extractor's behaviour taken from the CodeQL CLI 2.27.7 runs of ADR 0009 rev 1.
Qualitative evaluation against the criteria (NASA/SP-2016-6105 Rev 2 §6.8.1.2.3).

## Evidence

Read or measured 2026-12-23:

- **A**: `analyze` builds an analysis key even with `upload: never`, through the run's workflow path
  ([`api-client.ts`](https://github.com/github/codeql-action/blob/536ab0cf61cdc964bbc218ac93b5274e7c297b2c/src/api-client.ts#L295-L343)),
  so the analysing job keeps the reads the existing job has. With no checkout, `upload-sarif` falls back to
  `GITHUB_SHA` and `GITHUB_REF`
  ([`git-utils.ts`](https://github.com/github/codeql-action/blob/536ab0cf61cdc964bbc218ac93b5274e7c297b2c/src/git-utils.ts#L104-L127)),
  so the analysis is stored under the run's ref and commit, and the upload job's id gives the key, so the key and
  environment are unchanged (criterion 3). Every result already carries the CLI's fingerprints, which the action does
  not recompute, and the action keeps an existing automation id
  ([`upload-lib.ts`](https://github.com/github/codeql-action/blob/536ab0cf61cdc964bbc218ac93b5274e7c297b2c/src/upload-lib.ts#L195-L215)),
  so alert tracking across commits is unchanged. The write job runs only GitHub's actions over one JSON file
  (criteria 1 and 2). With no write grant, the action's status report is answered 403 and logged as a warning, never
  a failure
  ([`status-report.ts`](https://github.com/github/codeql-action/blob/536ab0cf61cdc964bbc218ac93b5274e7c297b2c/src/status-report.ts#L563-L587)).
  zizmor's pedantic persona reported nothing on the split; actionlint reported nothing.
- **B**: the write job would extract and parse files that repository code wrote, and the action runs `git` in that
  workspace; the extractor's own autobuilder runs with the tree as its working directory. Output of an unprivileged
  job used as input to a privileged one is the shape GitHub Security Lab warns against ("Keeping your GitHub Actions
  and workflows secure Part 1: Preventing pwn requests", 2021). Its safety rests on a claim no test can close, and the
  artifact is the whole tree (11447 files for WiseGncDesign's built tree) against one SARIF file (criterion 2).
- **C**: a second file in every copy; it changes the workflow path, so the analysis key and every alert history change
  (criterion 3); it runs from the default branch's text, so a pull request's change to it is not exercised; and the
  `wise-ci` job cannot wait on a job in another workflow.
- **D**: the repository's mise hooks, development environment and build run beside the write grant (criterion 1).
- A adds two jobs' worth of copied text against D (criterion 4); the reading found no smaller shape meeting criteria 1
  to 3.

## Decision

A. It is the one option under which the job holding the write grant runs no repository code and parses nothing
repository code wrote, while the analysis key, each leg's environment and every alert history stay as they are. B
parses repository output where the token is; C changes the analysis key and the order of the jobs; D runs the build
beside the grant.

Costs it accepts:

- Repository code in the analysis job shapes its own leg's results: on the C and C++ and Go legs a hostile build could
  alter the database or the SARIF, and with the job's runtime token write another leg's artifact before it does. That
  is the trust the `wise-ci` job already places in the same build; the property held is the write token's.
- A run with a C and C++ or Go leg runs the repository's build twice, once in each of the two jobs that need it.
- Each analysis leg logs the status-report warning.
- The copied text is longer by the second job.

## Reopen if

- `upload-sarif` stops taking the analysis key and environment from the uploading job.
- GitHub offers an analysis upload that needs no write grant in the uploading job.
