"""Runs the org C and C++ standard over the tracked C and C++ files; each tool's exit status is the verdict."""

from functools import partial

from wise_ci import _steps
from wise_ci._steps import Step

NAME = __name__.split(".")[1]
SUFFIXES = ("c", "cc", "cp", "cxx", "cpp", "CPP", "c++", "C", "h", "hh", "H", "hp", "hxx", "hpp", "HPP", "h++", "tcc")
GLOBS = tuple(f"*.{suffix}" for suffix in SUFFIXES)
CODEQL = {"language": "c-cpp", "build-mode": "none"}
file_set = partial(_steps.files, GLOBS)
TOOLS = ("conda:clang-format", "conda:clang-tools", "aqua:google/osv-scanner")
_NO_PRAGMA = '! git grep -nE "^[[:space:]]*#[[:space:]]*pragma|_Pragma" -- "$@"'
_OSV = (
    "osv-scanner",
    "scan",
    "source",
    "-r",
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
    Step(
        "clang-tidy",
        ("run-clang-tidy", "-p", "{value}", "-config-file", "{pkg}/clang-tidy.yml", "-warnings-as-errors", "*"),
        key="compile-commands",
    ),
    Step("osv-scanner", _OSV),
    Step("no pragma", ("bash", "-c", _NO_PRAGMA, "_", "{files}")),
)

main = partial(_steps.run, NAME, GLOBS, STEPS, TOOLS)
