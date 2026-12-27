# cpp

Runs the org C and C++ standard over every tracked file with a suffix GCC's manual gives for C or C++. Each tool's exit
status is the verdict; every step runs, and the tools are pinned in [`../_tools/mise.toml`](../_tools/mise.toml). A
repository tracking no such file has nothing to judge.

| Step | Command | Holds |
|---|---|---|
| clang-format | `clang-format --dry-run --Werror --style=file:clang-format.yml` | CXX-3 |
| osv-scanner | `osv-scanner scan source -r --allow-no-lockfiles --no-ignore --include-git-root --x-no-default-plugins --x-plugins vcs/gitrepo --x-plugins filesystem/vendored .` | CXX-6, over the tree as checked out |
| test file names | `git grep` for a `TEST`, `TEST_F`, `TEST_P`, `TYPED_TEST` or `TYPED_TEST_P` macro opening a line, in a tracked C or C++ file not named `*_test` and a suffix; a match fails | CXX-8, LANG-9 |
| line length | the shared step in [`../_steps.py`](../_steps.py) over the tracked files | LANG-7 |
| utf-8 | the shared step in [`../_steps.py`](../_steps.py) over each tracked file | LANG-10 |
| no pragma | `git grep` for `#pragma` and `_Pragma`, failing on a match and on a `git grep` error | CXX-10 |
| measured run, sanitizers, gcovr | [`measured-run.sh`](measured-run.sh): the `[cpp] test` command under the sanitizers in a worktree, again with coverage in the tree, then `gcovr --config gcovr.cfg` | CXX-4, CXX-8, LANG-5, CXX-1, CXX-6 |
| doxygen | [`doxygen.sh`](doxygen.sh): `doxygen` over the tracked headers, under [`Doxyfile`](Doxyfile) | CXX-5, the pass |
| cppcheck | [`cppcheck.sh`](cppcheck.sh): `cppcheck --project=<database> --enable=warning,unusedFunction --library=googletest --relative-paths=<the repository root>` with a template giving severity, CWE and id; a result of severity `error` or `warning` whose CWE the standard lists, or an `unusedFunction` result or a result cppcheck calls critical (an id in the script's `located` list: the analysis of the file ended early) located in a tracked file, fails; [`cppcheck-suppressions.xml`](cppcheck-suppressions.xml) suppresses `unusedFunction` for the symbols and file names it lists | CXX-1, CXX-6, LANG-5 |
| clang-tidy over flight code | [`clang-tidy-flight.sh`](clang-tidy-flight.sh): `clang-tidy -p <database> --config-file=clang-tidy.yml --experimental-custom-checks --header-filter=<the tracked headers> -resource-dir=<the conda clang's> --warnings-as-errors=*` | CXX-1 |
| fpp-locate-defs | `fpp-locate-defs` over the tracked `.fpp` files | CXX-1, the files parse |

The measured run runs the `[cpp] test` command twice, since in one build gcov counts some of
UndefinedBehaviorSanitizer's checks (a shift's exponent, a `memcpy` argument) as branches on lines whose source has none
([GCC bug 90865](https://gcc.gnu.org/bugzilla/show_bug.cgi?id=90865), "ubsan causes coverage branch errors"), and
neither GCC 16.2.0 nor gcovr 8.9 has an option that leaves them out. Each run hands the build the GCC warning set
`-Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion -Warith-conversion -Wfloat-equal -Wduplicated-cond`
`-Wduplicated-branches -Wlogical-op -Wvla` and `-Werror` as `CFLAGS` and `CXXFLAGS`, with the run's sanitizer or
coverage flag as `LDFLAGS`. A sanitizer report, a warning or a failing test in either run fails the step.

`-Wconversion`, `-Wsign-conversion` and `-Warith-conversion` hold JSF AV 180 (C's `-Wconversion` already enables
`-Wsign-conversion`); the CodeQL leg does not run the JSF AV 180 query. They do not report a conversion to `bool`,
`++` or `--` on a type narrower than `int`, a conversion a system header's template makes of a value the code passes
it, or, in C, an integer converted to an enumerated type.

The sanitizer run, `-g -fsanitize=address,undefined -fno-sanitize-recover=all`, with the runtimes preloaded and
`ASAN_OPTIONS=detect_leaks=0:new_delete_type_mismatch=0`, builds in a git worktree of the tracked files, made afresh and
removed after. That fresh checkout holds the tracked files and the working tree's uncommitted changes to them only: an
untracked source file, or anything the build needs that is not tracked, is absent from it, and what the command fetches
into the tree (a framework it clones, an environment it syncs) it fetches again there.

The coverage run, `-g --coverage`, builds in the repository's tree after its `.gcda` files are deleted, and gcovr reads
it. The worktree holds none of the tree's build state, so the sanitizer build configures afresh and the coverage build
cannot reuse a sanitized object. CMake reads the flags only when a build tree is first configured: a build tree an
earlier configure left in the repository's tree keeps that configure's flags, the coverage run then writes no counts,
and the step fails saying so; a fresh checkout, as in CI, has none.

`gcovr` then fails under 100 on lines and on branches over the tracked files, leaving out throw-only and unreachable
branches and the branches of a line that opens with `FW_ASSERT(`, the C library's `assert(` or `PYBIND11_MODULE(`
(gcovr's `exclude-branches-by-pattern`), and no other branch; it leaves out test code by gcovr's `--exclude` (`mock`,
`mocks`, `test`, `tests`, `testing`, `fixture`, `fixtures` as a word of the path). The pattern is gcovr's per line, so
every branch on such a line is left out, a `&&` in the asserted condition included; the line's own line coverage still
counts. No marker comment in the source excludes anything: `no-markers` would turn the patterns off too, so gcovr reads
markers with a prefix that never matches. A run the repository's test command leaves out, a Monte Carlo or parity run,
is not measured or sanitized.

gcov reads the build as the repository optimises it: CMake puts a build type's flags (`-O3` for `Release`) after
`CXXFLAGS`, and in an optimised build gcov can count an executed line as unreached, which fails the line figure (an
accessor's `return` after an `FW_ASSERT` on WiseGncDesign, counted only while UndefinedBehaviorSanitizer's checks put
code on that line).

Three gaps are not held, and nothing fails for any of them:
- A tracked C or C++ file the CodeQL build does not compile, or whose extraction fails, is not analysed: CodeQL reports
  the files it extracted only as a diagnostic, which raises no alert.
- A tracked product file the coverage run does not compile with `--coverage` has no counts and is left out of gcovr's
  report: gcovr has no option that counts it as unreached (its `--include` lists such a file with no lines). An object
  the build takes from a cache outside the tree, keyed on neither the tree's path nor the flags, is reused and not seen.
- The CodeQL results filter matches a result's SARIF URI as a glob against each tracked path, so an alert in a tracked
  file whose path holds a space, a non-ASCII character, `*`, `?`, `\` or `:` is not uploaded, and nothing says so. A
  tracked set whose patterns pass 128 KiB, Linux's limit on one argument, fails the leg instead.

clang-tidy takes the compiler's resource headers (`<stddef.h>` and the like) from `conda:clang`, pinned to clang-tools'
version, through `-resource-dir`: the `clang-tools` package carries none, and without them every unit fails to parse.
A clang-tidy finding in a header is reported only where the header is tracked, by `--header-filter` built from
`git ls-files`; a header the repository does not track (a framework a build clones, an autocoder's output) is not
judged, and a finding in a unit under a flight directory is always reported.
The filter matches a header's path as the compiler spells it, so a tracked header reached through an un-normalised path
or a symlink is not matched; and it lists the suffixes `.h`, `.hh`, `.H`, `.hp`, `.hxx`, `.hpp`, `.HPP`, `.h++` and
`.tcc`, so a tracked header with another suffix is not judged.

CodeQL runs the published packs the standard names, the selection in [`codeql-config.yml`](codeql-config.yml): the JSF
queries for AV 3, 162 and 202, `JPL_C` with F´'s refinements, and the CERT C queries for INT33-C, FLP32-C, INT32-C
and INT30-C, beside the default suite. A leg built `manual` by `[cpp] test` runs the command plain (no sanitizer or
coverage flags) under CodeQL's tracer, so the analysis reads every unit the command compiles with the include paths its
build gives, a header the command fetches (a framework it clones, a package's headers) included. Only the results
located in a tracked file are uploaded (`advanced-security/filter-sarif`, one pattern per path `git ls-files` prints,
then the one below), so code the repository does not track (a framework it clones, an autocoder's output, `.venv`)
raises no alert.

F´'s `cpp/fprime/jpl-c/use-of-assertions-non-boolean` (at the tag `v4.4.2` the configuration names) holds JPL Rule
16's Boolean test: it reports an asserted expression whose type is not `bool`, inside `FW_ASSERT`, `assert`, `c_assert`
or `Assert(x, y)`. In C a comparison or a logical operator has type `int` (C11 6.5.8, 6.5.9, 6.5.13, 6.5.14), so in C
it reports `assert(p != NULL)`. Whether it reads C's `assert` at all depends on the build: on the recorded run (wise-ci
pull request 188) a C unit compiled by `cc -std=c11` or by `g++ -x c` raised it for every assertion, a comparison, a
logical operator, a pointer and an integer, and the same unit compiled by plain `cc` (GNU C) raised it for none. On a
leg built `manual` the results filter's last pattern, `-**/*.c:cpp/fprime/jpl-c/use-of-assertions-non-boolean`, leaves
that query's results located in a `.c` file out of the upload, a later pattern overriding an earlier one; in a `.c`
file nothing then holds the Boolean test, and review reads it (CXX-9). A path does not say how its file was compiled: a
`.c` file compiled as C++ is left out with the rest, and a comparison asserted in a header a C unit includes is still
reported where the query reads that unit, as is every one in a `.c` file on a leg built `none`, where no filter runs,
or under a copy of the workflow not recopied, whose filter lacks this pattern. Such an alert's record is its dismissal
with the reason (LANG-11).

## `wise-ci.toml`

| Key | Meaning |
|---|---|
| `[cpp] test` | The measured run: the command, as a list of words, that builds and runs the unit, integration and contract tests. It runs twice, once in a fresh worktree of the tracked files, so it builds from the tracked files alone, as on a fresh checkout. It also builds the C and C++ CodeQL leg, built `manual`, and a failure of it fails that leg. Absent or empty, the check is not judged, and the leg runs in build mode `none` over the tree as checked out. |
| `[cpp] compile-commands` | The compilation databases the tests' build wrote, as a list of paths. Read by cppcheck and clang-tidy. Absent or empty, those steps are not judged. |
| `[cpp] flight` | The directories of flight code (code built on F´ that is neither test code nor a language binding), as a list. clang-tidy runs over the C and C++ sources under them. Absent or empty, the repository has no flight code and the step passes, saying so; a stated directory holding no tracked C or C++ source fails the step, naming it. |

Not run, since no tool's exit status decides it: the compile-command reads (a unit built on F´, its `-std=`), the GCC
flight flags, an `-isystem` of a tracked directory in the repository's own flags, the removal of a recorded `-w` or
`-Wno-` and the judging of the warnings that remain (CXX-4), a header no unit includes compiled alone, the
undocumented-declaration read of Doxygen's XML (`EXTRACT_ALL` switches Doxygen's own warning off), the location in a
tracked file of a cppcheck result other than `unusedFunction` and cppcheck's critical errors, the Pascal-case and
directory read of `fpp-locate-defs`' output, the `NOLINT` record forms, the sanitizer-flag read of each object, the
`[tests] product-code` exception to the naming rule, and wise-ci's own CodeQL queries. Cyclomatic complexity (CXX-7) is
held by the JSF query that CodeQL runs.

The measured build's `-Werror` reaches the sources the repository's build compiles that it does not track (a cloned
framework, an autocoder's output), where CXX-4 judges a warning located in a tracked file; a repository turns
`-Werror` off for those sources in its own build files. osv-scanner runs before the `[cpp] test` command clones a
framework, so a clone the test command makes is not scanned (CXX-6, recorded above as not run).

With the cppcheck the pin in [`_tools/mise.toml`](../_tools/mise.toml) installs, and without pybind11's headers, it
reads `PYBIND11_MODULE(name, m) { ... }` as a function of that name that nothing calls, though the Python loader calls
the entry point it defines. The step leaves that one symbol out, by
[`cppcheck-suppressions.xml`](cppcheck-suppressions.xml), for every repository; a repository states nothing. It leaves
no other entry macro out (`PYBIND11_EMBEDDED_MODULE`, `BOOST_PYTHON_MODULE`, `NB_MODULE`): one a repository uses is
added to the file. Outside a file named a test file (below), a function that is not that symbol, and an uncalled one in
a file that uses the macro, still fail.

With the same cppcheck, the step loads its GoogleTest configuration, since cppcheck does not read `-isystem` headers;
without it, cppcheck cannot parse `TEST_F` or `TEST_P` and sees no call a test makes. That configuration expands each
`TEST`, `TEST_F` and `TEST_P` into a function named `testBody` that nothing calls, in a class that does not derive from
the fixture, so cppcheck reports `testBody`, and a fixture member a test calls when its name is also a namespace-scope
name. The step therefore does not judge `unusedFunction` in a file named a test file (CXX-8), by the pattern in
[`cppcheck-suppressions.xml`](cppcheck-suppressions.xml): an uncalled helper in such a file passes. A fixture or helper
in a file named otherwise (a `mocks/` or `testing/` header) is still judged, and so is everything in product code.

The ids of cppcheck's critical errors in `cppcheck.sh` are those of the release the pin installs, as that release's
source lists them. A parse failure located in a header the repository does not track, reached from a tracked file, does
not fail.

```sh
uv run --locked wise-ci cpp
```
