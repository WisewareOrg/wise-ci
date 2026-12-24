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
    "pipx:lizard",
    "aqua:BurntSushi/ripgrep",
    "aqua:jqlang/jq",
)
# git grep exits 1 when nothing matches and 128 on its own error, so only 1 passes.
_NO_PRAGMA = 'git grep -nE "^[[:space:]]*#[[:space:]]*pragma|_Pragma" -- "$@"; [ $? -eq 1 ]'
# A test macro in a file not named `*_test` and a source suffix; the search excludes the files so named.
_TEST_NAMES = (
    'git grep -lE "^[[:space:]]*(TEST|TEST_F|TEST_P|TYPED_TEST|TYPED_TEST_P)\\(" -- "$@" ":(exclude,glob)**/*_test.*"; '
    "[ $? -eq 1 ]"
)
_NO_WARNING_FLAG = (
    '[.[][] | select((.command // (.arguments | join(" "))) | test("(^| )(-w( |$)|-Wno-)")) | .file] '
    '| if length > 0 then ("-w or -Wno- in the compile command of:\\n" + join("\\n") + "\\n") | halt_error(1) '
    "else empty end"
)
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
    Step("lizard", ("lizard", "-C", "20", "-w", "-l", "cpp", "-l", "c", "{files}")),
    Step("compile commands", ("jq", "-s", _NO_WARNING_FLAG, "{toml:cpp.compile-commands}")),
    Step("test file names", ("bash", "-c", _TEST_NAMES, "_", "{files}")),
    _steps.LINE_LENGTH,
    _steps.UTF8,
    Step("no pragma", ("bash", "-c", _NO_PRAGMA, "_", "{files}")),
    Step(
        "measured run, sanitizers, gcovr",
        ("bash", "{pkg}/measured-run.sh", "{pkg}/gcovr.cfg", "{files}", "--", "{toml:cpp.test}"),
    ),
    Step("doxygen", ("bash", "{pkg}/doxygen.sh", "{pkg}/Doxyfile", "{files}"), HEADERS),
    Step("cppcheck", ("bash", "{pkg}/cppcheck.sh", "{toml:cpp.compile-commands}")),
    Step(
        "clang-tidy over flight code",
        (
            "bash",
            "{pkg}/clang-tidy-flight.sh",
            "{pkg}/clang-tidy.yml",
            "{toml:cpp.flight}",
            "--",
            "{toml:cpp.compile-commands}",
        ),
    ),
    Step("fpp-locate-defs", ("fpp-locate-defs", "{files}"), ("*.fpp",)),
)

main = partial(_steps.run, NAME, GLOBS, STEPS, TOOLS)
