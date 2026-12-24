# shell_tests

Runs the repository's `.bats` tests and judges that none fails and none is skipped. A run is three parts under a
`shell_tests: <name>` header, in this order: `locations`, `tests`, `skips`. The verdict is not judged if any part could
not judge, else failed if any part failed. A repository with no tracked `.bats` file outside `[tests] system` has nothing
to judge, and prints the one line `shell_tests: no shell tests — no tracked .bats file outside [tests] system.`. A script
with no test fails nothing: how scripts are tested is SH-8's, not that each has a test. Nothing is measured, so no
coverage and no reach part exists.

- **`locations`**: `[tests] system` of `wise-ci.toml` names the system-tier files and directories, whose `.bats` files are
  not run. The key absent means no location. A stated location must hold a tracked file; one holding no `.bats` file is no
  failure, since it may be another language's.
- **`tests`** (SH-8, LANG-9): bats-core, pinned in this package, runs once from the root over the tracked `.bats` files
  outside the stated locations, `--report-formatter junit`, under the check's own environment with the caller's `PATH`. The
  repository's pinned bash is on that `PATH` by the workflow's mise step, so bats and each `#!/usr/bin/env bash` script a
  test starts run under it. bats' own text is printed, then one line per failed or errored case,
  `<path>::<test>: <outcome>`, the path repository-relative. A non-zero exit with no failed case is `not judged: bats exited
  <N>`, and a JUnit report that is missing, does not parse or holds no case is `not judged: the JUnit report is missing,
  does not parse or holds no test case`.
- **`skips`** (TST-7): a skipped case fails, `<path>::<test>: skipped`.

Review holds a test that runs a script as `bash x` or `sh x`, or sources an executable script, so it runs under bats'
shell instead of its own.
