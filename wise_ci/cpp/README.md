# cpp

Runs the org C and C++ standard over every tracked file with a suffix GCC's manual gives for C or C++. Each tool's exit
status is the verdict; every step runs, and the tools are pinned in [`../_tools/mise.toml`](../_tools/mise.toml). A
repository tracking no such file has nothing to judge.

| Step | Command | Holds |
|---|---|---|
| clang-format | `clang-format --dry-run --Werror --style=file:clang-format.yml` | CXX-3 |
| osv-scanner | `osv-scanner scan source -r --allow-no-lockfiles --no-ignore --include-git-root --x-no-default-plugins --x-plugins vcs/gitrepo --x-plugins filesystem/vendored .` | CXX-6, over the tree as checked out |
| lizard | `lizard -C 20 -w -l cpp -l c` over the tracked files; a function above 20 fails | CXX-7 |
| compile commands | `jq -s` over each `[cpp] compile-commands` file; an entry whose command or arguments hold `-w` or an option beginning `-Wno-` fails, naming its file | CXX-4, the recorded flags |
| test file names | `git grep` for a `TEST`, `TEST_F`, `TEST_P`, `TYPED_TEST` or `TYPED_TEST_P` macro opening a line, in a tracked C or C++ file not named `*_test` and a suffix; a match fails | CXX-8, LANG-9 |
| line length | `rg -nHP '^(?!.{0,120}$)(?!.{0,120}[^ \t]+$)'` over the tracked files, counting code points; a line over 120 fails unless it ends in one item holding no space or tab with at most 120 before it | LANG-7 |
| utf-8 | `iconv -f UTF-8 -t UTF-8` over each tracked file, naming a file it rejects | LANG-10 |
| no pragma | `git grep` for `#pragma` and `_Pragma`, failing on a match and on a `git grep` error | CXX-10 |
| measured run, sanitizers, gcovr | [`measured-run.sh`](measured-run.sh): the `[cpp] test` command, then `gcovr --config gcovr.cfg` | CXX-4, CXX-8, LANG-5, CXX-1, CXX-6 |
| doxygen | [`doxygen.sh`](doxygen.sh): `doxygen` over the tracked headers, under [`Doxyfile`](Doxyfile) | CXX-5, the pass |
| cppcheck | [`cppcheck.sh`](cppcheck.sh): `cppcheck --project=<database> --enable=warning,unusedFunction` with a template giving severity, CWE and id; a result of severity `error` or `warning` whose CWE the standard lists, or any `unusedFunction` result, fails | CXX-1, CXX-6, LANG-5 |
| clang-tidy over flight code | [`clang-tidy-flight.sh`](clang-tidy-flight.sh): `clang-tidy -p <database> --config-file=clang-tidy.yml --experimental-custom-checks --warnings-as-errors=*` | CXX-1 |
| fpp-locate-defs | `fpp-locate-defs` over the tracked `.fpp` files | CXX-1, the files parse |

The measured run builds with `-g --coverage -fsanitize=address,undefined -fno-sanitize-recover=all`, the GCC warning set
`-Wall -Wextra -Wpedantic -Wconversion -Wfloat-equal -Wduplicated-cond -Wduplicated-branches -Wlogical-op -Wvla` and
`-Werror`, all handed to the build as `CFLAGS`, `CXXFLAGS` and `LDFLAGS`, so a build that reads them from the environment
(CMake does) compiles every unit it builds that way. The command runs with the sanitizer runtimes preloaded and
`ASAN_OPTIONS=detect_leaks=0:new_delete_type_mismatch=0`. A sanitizer report, a warning or a failing test fails the step.
`gcovr` then fails under 100 on lines and on branches over the tracked files, leaving out throw-only and unreachable
branches and nothing else, and test code by gcovr's `--exclude` (`mock`, `mocks`, `test`, `tests`, `testing`, `fixture`,
`fixtures` as a word of the path). A tracked product file the test command never builds has no counts for gcovr to read
and is not in its report: gcovr has no option that counts it as unreached.
A run the repository's test command leaves out, a Monte Carlo or parity run, is not measured or sanitized.

CodeQL runs the published packs the standard names, the selection in [`codeql-config.yml`](codeql-config.yml): the JSF
queries for AV 3, 162, 180 and 202, `JPL_C` with F´'s refinements, and the CERT C queries for INT33-C, FLP32-C, INT32-C
and INT30-C, beside the default suite.

## `wise-ci.toml`

| Key | Meaning |
|---|---|
| `[cpp] test` | The measured run: the command, as a list of words, that builds and runs the unit, integration and contract tests. Absent or empty, the check is not judged. |
| `[cpp] compile-commands` | The compilation databases the tests' build wrote, as a list of paths. Read by cppcheck and clang-tidy. Absent or empty, those steps are not judged. |
| `[cpp] flight` | The directories of flight code (code built on F´ that is neither test code nor a language binding), as a list. clang-tidy runs over the C and C++ sources under them. Absent or empty, the step is not judged. |

Not run, since no tool's exit status decides it: the compile-command reads (a unit built on F´, its `-std=`), the GCC
flight flags, an `-isystem` of a tracked directory in the repository's own flags, a `-w` or `-Wno-` the build adds after the recorded
command, a header no
unit includes compiled alone, the undocumented-declaration read of Doxygen's XML (`EXTRACT_ALL` switches Doxygen's own
warning off), a cppcheck result's location in a tracked file, the Pascal-case and directory
read of `fpp-locate-defs`' output, the `NOLINT` record forms, the sanitizer-flag read of each object, the
`[tests] product-code` exception to the naming rule, and wise-ci's own CodeQL queries.

```sh
uv run --locked wise-ci cpp
```
