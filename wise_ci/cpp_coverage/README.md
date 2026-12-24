# cpp_coverage

Runs a repository's own C and C++ tests measured and judges that they reach all of its product code. A run is six parts
under a `cpp_coverage: <name>` header, in this order: `locations`, `tests`, `skips`, `sanitizers`, `system tier`, `reach`; a clean part
prints nothing, and a stated location that is unusable, or a missing `[cpp] test` or `[cpp] junit`, stops the check after
that part. The verdict is not judged if any part could not judge, else failed if any part failed. A repository with no
tracked C or C++ file has nothing to judge; a C or C++ file is [`cpp`](../cpp/README.md)'s.

The measured run is the repository's own statement, the `[cpp] test` argv of `wise-ci.toml`, run from the root without a
shell, so each element reaches the program as written. It builds with `--coverage` and runs every tier but the system
tier, and it writes a JUnit report at `[cpp] junit`. A Monte Carlo run, a parity run and a run of that kind are exempt
from the sanitizers and are left out of that command (a marker, a path deselection or a CTest label, as the repository's
runner allows) and run under the repository's own recipes. Two consequences: such a run is also outside `reach`, which
reads the same run, so a line only an exempt run reaches fails `reach` and is reached by a unit, integration or contract
test instead; and whether a run left out is of the exempt kind is a judgement of what it runs, which stays with review. `[cpp] compile-commands` names the compilation databases the reach
read takes its compiler from; without it `reach` is `not judged: wise-ci.toml has no [cpp] compile-commands`.

## The parts

- **`locations`**: `[tests] system` names the system-tier files and directories, and `[tests] product-code` the files that
  are product code whatever their names say. Each must hold a tracked file. The check requires `[tests] system`, and states
  `not judged` without it.
- **`tests`** (CXX-8): every untracked `.gcda` below the root and the `[cpp] junit` file are deleted, so an earlier local
  run's counts and report are never read, and then `[cpp] test` runs under the runner's environment without `GITHUB_TOKEN`
  and with `GTEST_OUTPUT` naming a temporary directory, so every GoogleTest binary the command starts writes its own report
  there. A command that exits non-zero prints its output and `failed: [cpp] test exited <N>`, `failed: [cpp] test ended by
  signal <NAME>` or `failed: [cpp] test cannot start: <ExceptionType>: <first line>`; its output is not printed when it
  exits 0. After exit 0, a case with a failure or an error in any report prints `<case>: failed` or `<case>: error`, and a
  case whose `file` names a tracked C or C++ file not named `*_test` with one of the source suffixes prints `<file>: a test
  file not named *_test`. A missing, unparseable or empty report is `not judged: the JUnit report is missing, does not parse
  or holds no test case`. A plain CTest `add_test` carries no source in CTest's report, so a misnamed source behind one is
  not found.
- **`skips`** (TST-7): a case with `<skipped>` in `[cpp] junit` or in any GoogleTest report fails, `<case>: skipped`. A
  GoogleTest binary registered by one `add_test` reports its skip as passed in CTest's JUnit, which is why its own report
  is read. After a non-zero exit this part, `system tier` and `reach` print `not read: the measured run failed`.
- **`sanitizers`** (JPL Rule 1 on executed paths): the repository's build carries `-g --coverage -fsanitize=address,undefined
  -fno-sanitize-recover=all`, which wise-ci cannot add to it. `[cpp] test` runs with `LD_PRELOAD` naming the first compiler's
  `libasan.so` and `libubsan.so` (`<compiler> -print-file-name=<name>`, resolved), `ASAN_OPTIONS=detect_leaks=0:
  new_delete_type_mismatch=0:log_path=<temporary directory>/asan` and `UBSAN_OPTIONS=print_stacktrace=1`. Leak detection
  is off because CPython frees nothing at exit and a leak is not undefined behaviour; the delete-type-mismatch check is
  off because the preloaded runtime would check every library in the process, uninstrumented ones included. A report
  aborts the run, so `tests` fails it, and an UndefinedBehaviorSanitizer report is the command's own output printed above
  that line. Each AddressSanitizer log is one line, `<file>:<line>: AddressSanitizer: <kind>`, the file being the first
  frame in a tracked file, else the first frame as written. Then, for each `.gcda` file the run wrote, the object beside it
  is read with the toolchain's `readelf --debug-dump=info`: a unit of product code whose compiler record does not name
  `-fsanitize=` with both `address` and `undefined` and `-fno-sanitize-recover=all` fails, `<source>: built without the
  sanitizers`; an object with no compiler record fails, `<object>: built without -g, so its flags cannot be read`; a
  missing object is `not judged: <object>: no object beside its .gcda`. After a non-zero exit the logs are read and the
  build read prints `not read: the measured run failed`. A bare-name or missing toolchain tool is `not judged` as under `reach`.
- **`system tier`**: any line or branch of a file under a stated system location that the measured run reached fails,
  `<path>: a system-tier file ran in the measured run`.
- **`reach`** (CXX-8, LANG-5): gcovr 8.9 reads the counts the run left (`--root`, `--config /dev/null`,
  `--exclude-throw-branches --exclude-unreachable-branches`, the toolchain's own gcov), so a repository's gcovr
  configuration governs nothing, and an exclusion marker exempts no line. The toolchain directory is found from the
  compile database's compiler (`<compiler> -print-prog-name=readelf`); a bare name, a missing tool, a gcov of another
  version than the compiler, or a command that fails is `not judged: <compiler>: <tried>: <cause>`.
  The product files are the tracked C and C++ files outside the stated locations, less test code by name (every
  `*_test.<ext>` file and every file a word of whose path is `mock`, `mocks`, `test`, `tests`, `testing`, `fixture` or
  `fixtures`, outside the `[tests] product-code` locations). A product source absent from the report fails, `<path>: absent
  from the coverage report (not built or not loaded in the measured run)`; a line or a branch counted 0 fails,
  `<path>:<line>: line not reached` or `<path>: branch <line>:<index> not taken`. A header holds a count only where some
  compiled source included code from it, so every product header is also compiled alone as `cpp`'s one-line unit under
  `--coverage -O0 -fkeep-inline-functions`, and its lines, all 0, are merged with the report: an inline function no unit
  includes or calls fails. A header with no code, declarations only, is outside the population. A header that does not compile alone is
  `not judged: <header>: does not compile alone`.
  gcov counts no line of a template nobody instantiates, so cppcheck 2.23.0 runs once per database
  (`--enable=unusedFunction`, no suppression comments read), and a function in a product file that every database's run
  reports as unused fails, `<path>:<line>: <message>`. cppcheck's own status is not read; a run that wrote nothing and
  exited non-zero is `not judged: cppcheck exited <N>: <database>`.
