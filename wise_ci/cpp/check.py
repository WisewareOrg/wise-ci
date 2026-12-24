"""Runs the org C and C++ standard over the tracked C and C++ files; each tool's exit status is the verdict."""

from functools import partial

from wise_ci import _steps
from wise_ci._steps import Step

NAME = __name__.split(".")[1]
SUFFIXES = ("c", "cc", "cp", "cxx", "cpp", "CPP", "c++", "C", "h", "hh", "H", "hp", "hxx", "hpp", "HPP", "h++", "tcc")
GLOBS = tuple(f"*.{suffix}" for suffix in SUFFIXES)
CODEQL = {"language": "c-cpp", "build-mode": "none"}
file_set = partial(_steps.files, GLOBS)
TOOLS = ("conda:clang-format", "aqua:google/osv-scanner")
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
)

main = partial(_steps.run, NAME, GLOBS, STEPS, TOOLS)
