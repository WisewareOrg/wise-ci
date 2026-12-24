# cpp

Runs the org C and C++ standard against the repository at the working directory: the `toolchain`, `floor`, `format`,
`warnings`, `docs`, `line length`, `utf-8`, `pragmas` and `tidy` parts, in that order, every part every run, each under a
`cpp: <name>` header. A tool's own text is printed as it wrote it, its standard error merged into its standard output.
The verdict is not judged if any part was not judged, else failed if any part failed. A repository with no tracked C or
C++ file has nothing to judge.

A **C or C++ file** is a tracked file with one of the suffixes GCC reads: `.c .cc .cp .cxx .cpp .CPP .c++ .C` for a
source and `.h .hh .H .hp .hxx .hpp .HPP .h++ .tcc` for a header, matched case-sensitively as GCC matches them. The set
is [`file_set.py`](file_set.py)'s and no part spells a suffix.

One C and C++ project is described per repository in `wise-ci.toml`'s `[cpp]` table. `compile-commands` names the JSON
compilation databases the repository's `[environment] prepare` writes, one for each configuration it builds. A
repository holding C or C++ with no `[cpp] compile-commands` has `warnings` not judged, `not judged: wise-ci.toml has no
[cpp] compile-commands`; every other part still runs. The `[cpp] test` and `[cpp] junit` keys are
[`cpp_coverage`](../cpp_coverage/README.md)'s.

## The parts

- **`toolchain`** (LANG-3): the compiler is named once, at an exact `X.Y.Z`, as `conda:gxx` (or `conda:gcc`, `conda:clang`,
  `conda:clangxx`, `gcc`, `clang`) in one tracked root mise file. Any second pin fails, naming the file: another mise file,
  a `.tool-versions`, a `FROM gcc:` line, a compiler variable or toolchain file in a CMake preset, `CMAKE_<LANG>_COMPILER` in
  a CMake file, `CC` or `CXX` in an environment, a Makefile, a Meson or Conan file or a `.bazelrc`, the CMake compiler flags
  on a command line, the `gcc` and `devcontainers/cpp` images, and the compiler inputs of `aminya/setup-cpp` and
  `egor-tensin/setup-gcc`.
- **`floor`** (CXX-3): the repository holds exactly one `.clang-format`, at the root, equal as YAML to the shipped
  [`clang-format-floor.yml`](clang-format-floor.yml). A second `.clang-format` or `_clang-format` anywhere fails.
- **`format`** (CXX-3): clang-format 23.1.7, `--style=file:<the shipped floor> --dry-run --Werror`, over every file that
  decodes. `file:` makes a `.clang-format` beside a source govern nothing. Exit 1 fails; any other non-zero exit is
  `not judged: clang-format exited <N>`.
- **`warnings`** (CXX-4, CXX-2, LANG-3): every tracked source needs an entry in each database, or fails,
  `<source>: no entry in <database>`. Each entry whose file is tracked is compiled again by its own compiler, from its own
  directory, under its own arguments with these changes: `-o` points at a temporary file, `-MF` and its argument are
  dropped, every `-Werror` is dropped and `-Werror=<name>` becomes `-W<name>`, `-w` and every `-Wno-*` are dropped, every
  `-isystem` and `-idirafter` naming a directory that holds a tracked file becomes `-I`, and the standard's set is
  appended with no `-Werror`: `-Wall -Wextra -Wpedantic -Wconversion -Wfloat-equal -Wduplicated-cond -Wduplicated-branches
  -Wlogical-op -Wvla`. GCC writes SARIF to a temporary file, which is read after the compiler exits. A result whose primary
  location is a tracked file fails, `<path>:<line>: <message> [<option>]`, a vendored tracked header included; one located
  in an untracked file is outside the population. A compile that exits non-zero with an error located in a tracked file
  fails, naming each such error; one with no error in a tracked file is not judged, naming the first error. A missing or
  unreadable SARIF file, a compiler that cannot start and a database that is missing or not a JSON array are not judged.
  The set is GCC's, so an entry whose compiler does not define `__GNUC__`, or defines `__clang__`, is not judged. A compiler
  whose `-dumpfullversion` is not the root mise pin's fails, naming the compiler and both versions. An entry that names no
  `-std=` fails, and one built on F´ (its dependency list holds a header under a directory holding `cmake/FPrime.cmake` and
  `Fw/`) must end at `-std=c++14` or `-std=gnu++14`.
  A header is judged through the sources that include it. A tracked header no entry includes is compiled alone, as the
  one-line unit `#include "<header>"` under the arguments of the entry whose source shares the longest directory prefix
  with it. A header that does not preprocess alone is `not judged: <header>: does not preprocess alone`.
  **Flight code** is the F´ rules' scope: a tracked file whose own compile lists a header under F´'s framework directory,
  that is not test code by name and whose list holds neither `Python.h` nor a `pybind11/` header. Its compile also carries
  `-Wold-style-cast -Wsuggest-override -Wnon-virtual-dtor -fno-exceptions -fno-rtti`, and the three warnings count only
  where they are located in a flight file. The dependency list of each entry comes from `cpp/deps.lists`, one
  preprocess per entry before its one compile.
- **`docs`** (CXX-5): Doxygen 1.18.0 reads the tracked headers under a Doxyfile of the check's own, so a repository's
  `Doxyfile` governs nothing: `EXTRACT_ALL`, `EXTRACT_PRIVATE`, `WARN_AS_ERROR = FAIL_ON_WARNINGS`, XML output and
  `EXTENSION_MAPPING = hp=C++ tcc=C++`. Doxygen's warnings print as it wrote them and fail (exit 1). Each compound, member
  or enumerator located in a tracked header with neither a brief nor a detailed description fails,
  `<file>:<line>: <name> is undocumented (CXX-5)`. Any other non-zero exit is `not judged: doxygen exited <N>`.
- **`line length`** (LANG-7) and **`utf-8`** (LANG-10): the count every static check shares. A file whose bytes are not
  UTF-8 fails once, `<path>: not UTF-8 (LANG-10)`, and joins no other part's file list.
- **`pragmas`** (JPL Rule 1): a `#pragma` directive or a `_Pragma(` in a tracked file fails, naming the file and line,
  `#pragma once` and `#pragma GCC system_header` included. A `_Pragma(` written in a comment or a string fails too.
- **`tidy`** (CXX-1 over flight code): clang-tidy 23.1.8 under the shipped [`clang-tidy.yml`](clang-tidy.yml)
  (`--config-file`, `--experimental-custom-checks`), so a repository's `.clang-tidy` is never read. It runs once per
  flight-code entry of every database, and once per flight header no flight entry includes, as `clang-tidy <header> --
  -x c++ <its host entry's arguments>`. Each run takes the compiler's own include search list as `-isystem`, the PyPI wheel
  carrying no C++ library headers. The checks are `modernize-use-nullptr`, `cppcoreguidelines-macro-usage`,
  `fuchsia-multiple-inheritance`, `google-explicit-constructor`, `cppcoreguidelines-init-variables`,
  `cppcoreguidelines-virtual-class-destructor`, `cppcoreguidelines-pro-type-reinterpret-cast`,
  `cppcoreguidelines-pro-type-const-cast`, `readability-static-accessed-through-instance`,
  `readability-identifier-naming` with the F´ style guide's cases and prefixes, and two custom checks for CPP-3,
  `custom-bare-float` and `custom-bare-float-return`. Each warning located in a tracked flight file fails, printed as
  clang-tidy wrote it. A line ending `[clang-tidy-config]` is `not judged`, as is a non-zero exit, `not judged: clang-tidy
  exited <N>: <file>`.
  A record is `// NOLINT(<check>) -- <reason>` or `// NOLINTNEXTLINE(<check>) -- <reason>`, naming each check it
  suppresses. A `NOLINT` naming no check or `*`, one with no reason and any `NOLINTBEGIN` or `NOLINTEND` fail, naming the
  line. A record that suppresses no finding of a check it names fails, `<path>:<line>: <check> suppresses no finding`:
  clang-tidy runs once more over each unit that reads a file holding a record, with those files replaced through
  `--vfsoverlay` by copies whose `NOLINT` text is blanked, and a named check with no finding on the line the record covers
  is stale.
