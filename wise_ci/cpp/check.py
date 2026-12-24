"""Runs the org C and C++ standard over the tracked C and C++ files; each tool's exit status is the verdict."""

from functools import partial
from pathlib import Path

from wise_ci import _steps
from wise_ci._steps import Step

NAME = __name__.split(".")[1]
SUFFIXES = ("c", "cc", "cp", "cxx", "cpp", "CPP", "c++", "C", "h", "hh", "H", "hp", "hxx", "hpp", "HPP", "h++", "tcc")
GLOBS = tuple(f"*.{suffix}" for suffix in SUFFIXES)
CODEQL = {
    "language": "c-cpp",
    "build-mode": "none",
    "config": (Path(__file__).parent / "codeql-config.yml").read_text(),
}
file_set = partial(_steps.files, GLOBS)
HEADERS = tuple(f"*.{suffix}" for suffix in ("h", "hh", "H", "hp", "hxx", "hpp", "HPP", "h++", "tcc"))
TOOLS = (
    "conda:clang-format",
    "aqua:google/osv-scanner",
    "conda:gcovr",
    "conda:doxygen",
    "conda:cppcheck",
    "conda:clang-tools",
    "pipx:fprime-fpp",
)
_SANITIZE = "-fsanitize=address,undefined"
_WARNINGS = (
    "-Wall -Wextra -Wpedantic -Wconversion -Wfloat-equal -Wduplicated-cond -Wduplicated-branches -Wlogical-op -Wvla"
)
# The words that name test code: a separator-delimited word in any case, and a camel-case word.
_WORD = "(^|[/._-])(mocks?|tests?|testing|fixtures?)([/._-]|$)"
_CAMEL = "(^|[/._-])(Mocks?|Tests?|Testing|Fixtures?)[A-Z]|[a-z](Mocks?|Tests?|Testing|Fixtures?)([/._A-Z-]|$)"
# The repository's measured run builds with these flags through the environment and runs under the sanitizer
# runtimes; gcovr then reads the counts it left over the tracked files that are not test code, failing under 100 on
# lines and branches. The tracked files come before the `--`, the test command after it.
_MEASURED = (
    'files=(); while [ "$1" != -- ]; do files+=("$1"); shift; done; shift\n'
    f"mapfile -t product < <(printf '%s\\n' \"${{files[@]}}\" | grep -vEi '{_WORD}' | grep -vE '{_CAMEL}')\n"
    'filters=(); for file in "${product[@]}"; do filters+=(--filter "^${file//./\\\\.}\\$"); done\n'
    f'flags="-g --coverage {_SANITIZE} -fno-sanitize-recover=all {_WARNINGS} -Werror"\n'
    f'export CFLAGS="$flags" CXXFLAGS="$flags" LDFLAGS="--coverage {_SANITIZE}"\n'
    "export ASAN_OPTIONS=detect_leaks=0:new_delete_type_mismatch=0 UBSAN_OPTIONS=print_stacktrace=1\n"
    'LD_PRELOAD="$(g++ -print-file-name=libasan.so):$(g++ -print-file-name=libubsan.so)" "$@" || exit 1\n'
    'gcovr --config {pkg}/gcovr.cfg --gcov-executable "$(dirname "$(g++ -print-prog-name=cc1plus)")/../../../../bin/gcov"'
    ' "${filters[@]}"'
)
# Each flight directory against each compilation database; the directories come before the `--`.
_TIDY = (
    'flight=(); while [ "$1" != -- ]; do flight+=("$1"); shift; done; shift; status=0\n'
    'for db in "$@"; do for dir in "${flight[@]}"; do\n'
    '  git ls-files -z -- "$dir/*.c" "$dir/*.cc" "$dir/*.cpp" "$dir/*.cxx" |\n'
    '    xargs -0 -r clang-tidy -p "$(dirname "$db")" --config-file={pkg}/clang-tidy.yml'
    ' --experimental-custom-checks --extra-arg=-Wno-unknown-warning-option --warnings-as-errors="*" || status=1\n'
    "done; done\nexit $status"
)
# One database at a time: cppcheck reads one project file.
_CPPCHECK = (
    'for db in "$@"; do cppcheck --project="$db" --enable=warning,unusedFunction --error-exitcode=1 || exit 1; done'
)
# Doxygen reads its settings from standard input, so the tracked headers and an output directory join the shipped file.
_DOXYGEN = '{ cat "$1"; shift; printf "INPUT = %s\\nOUTPUT_DIRECTORY = %s\\n" "$*" "$(mktemp -d)"; } | doxygen -'
# git grep exits 1 when nothing matches and 128 on its own error, so only 1 passes.
_NO_PRAGMA = 'git grep -nE "^[[:space:]]*#[[:space:]]*pragma|_Pragma" -- "$@"; [ $? -eq 1 ]'
_OSV = (
    "osv-scanner",
    "scan",
    "source",
    "-r",
    "--allow-no-lockfiles",
    "--no-ignore",
    "--include-git-root",
    "--x-no-default-plugins",
    "--x-plugins",
    "vcs/gitrepo",
    "--x-plugins",
    "filesystem/vendored",
    ".",
)
STEPS = (
    Step("clang-format", ("clang-format", "--dry-run", "--Werror", "--style=file:{pkg}/clang-format.yml", "{files}")),
    Step("osv-scanner", _OSV),
    Step("no pragma", ("bash", "-c", _NO_PRAGMA, "_", "{files}")),
    Step("measured run, sanitizers, gcovr", ("bash", "-c", _MEASURED, "_", "{files}", "--", "{toml:cpp.test}")),
    Step("doxygen", ("bash", "-c", _DOXYGEN, "_", "{pkg}/Doxyfile", "{files}"), HEADERS),
    Step("cppcheck", ("bash", "-c", _CPPCHECK, "_", "{toml:cpp.compile-commands}")),
    Step(
        "clang-tidy over flight code",
        ("bash", "-c", _TIDY, "_", "{toml:cpp.flight}", "--", "{toml:cpp.compile-commands}"),
    ),
    Step("fpp-locate-defs", ("fpp-locate-defs", "{files}"), ("*.fpp",)),
)

main = partial(_steps.run, NAME, GLOBS, STEPS, TOOLS)
