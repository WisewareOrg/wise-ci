"""The one valid shell project every shell check's valid repository starts from; never shipped.

`build` writes `shsrc/` and the root `.editorconfig` holding the floor's four properties. Every file meets the guide
predicates (a header comment; function names in the pattern; constants upper case above the first function; `main` last
and called as `main "$@"`; no statement between functions), every executable bash file starts `#!/usr/bin/env bash` and
carries no `.sh` suffix, and one function counts 15. It holds an executable `run` whose first command is `set -euo
pipefail`, a `tool` that sources the non-executable library `lib.sh` and holds the 15-count function, an executable
`#!/bin/sh` script `posix` whose first command is `set -eu`, a script `version` that prints the bash running it, the
`.bats` tests of those scripts (they start each script through its shebang and `load` the library; a `.bats` file has no
shebang), a system test under `shsrc/system/`, a script of exactly 100 lines, a `# shellcheck disable=SC2034` with a
reason over a live finding, and a comment line over 120 characters whose last item runs to its end. It declares the
`conda:bash` pin, read from wise-ci's root `mise.toml`, and the system location.
"""

import subprocess
import tomllib
from pathlib import Path

from wise_ci._testing.repo import FixtureRepo

ROOT_MISE = Path(__file__).resolve().parents[2] / "mise.toml"
BASH_PIN = "conda:bash"
DIRECTORY = "shsrc"
SYSTEM_DIRECTORY = f"{DIRECTORY}/system"
EDITORCONFIG = ".editorconfig"
EDITORCONFIG_TEXT = (
    "root = true\n\n[*]\nindent_style = space\nindent_size = 2\nswitch_case_indent = true\nbinary_next_line = true\n"
)
GITIGNORE = f"{DIRECTORY}/.gitignore"
GITIGNORE_TEXT = "*.log\n"
LONG_REFERENCE = f"# Reference: https://example.com/{'a' * 110}"

RUN = f"{DIRECTORY}/run"
RUN_TEXT = f"""#!/usr/bin/env bash
# Print a greeting for the name given, or for the world.
{LONG_REFERENCE}
set -euo pipefail

readonly GREETING="hello"

main() {{
  echo "${{GREETING}} ${{1:-world}}"
}}

main "$@"
"""
LIBRARY = f"{DIRECTORY}/lib.sh"
LIBRARY_TEXT = """# A library: the constants the scripts beside it share.
# shellcheck shell=bash

# shellcheck disable=SC2034 # the constant is read by the scripts that source this library
readonly SHARED_SEPARATOR=":"
"""
TOOL = f"{DIRECTORY}/tool"
TOOL_TEXT = """#!/usr/bin/env bash
# Classify the words given by their first letter, using the shared library.
set -euo pipefail

# shellcheck source=lib.sh
source "${BASH_SOURCE[0]%/*}/lib.sh"

classify() {
  local word="$1"
  local kind="other"
  local letter
  if [[ "${word}" == a* ]]; then
    kind="a"
  elif [[ "${word}" == b* ]]; then
    kind="b"
  elif [[ "${word}" == c* ]]; then
    kind="c"
  elif [[ "${word}" == d* ]]; then
    kind="d"
  fi
  for letter in x y; do
    [[ "${word}" == "${letter}" ]] && kind="${letter}"
  done
  while [[ "${#kind}" -gt 9 ]]; do
    kind="${kind:1}"
  done
  until [[ "${#kind}" -gt 0 ]]; do
    kind="other"
  done
  case "${word}" in
    p) kind="p" ;;
    q) kind="q" ;;
    *) ;;
  esac
  [[ -n "${word}" ]] || kind="empty"
  [[ -z "${kind}" ]] && kind="none"
  [[ -n "${kind}" ]] || kind="other"
  echo "${word}${SHARED_SEPARATOR}${kind}"
}

main() {
  local word
  for word in "$@"; do
    classify "${word}"
  done
}

main "$@"
"""
POSIX = f"{DIRECTORY}/posix"
POSIX_TEXT = """#!/bin/sh
# Print the one word given, or none, under the POSIX shell.
set -eu

readonly DEFAULT_WORD="none"

main() {
  printf '%s\\n' "${1:-${DEFAULT_WORD}}"
}

main "$@"
"""
VERSION = f"{DIRECTORY}/version"
VERSION_TEXT = """#!/usr/bin/env bash
# Print the version of the bash that runs this script.
set -euo pipefail

main() {
  echo "${BASH_VERSION}"
}

main "$@"
"""
HUNDRED = f"{DIRECTORY}/hundred"
HUNDRED_LINES = 100
HUNDRED_HEAD = (
    "#!/usr/bin/env bash",
    "# A script of exactly one hundred lines, the most SH-3 allows.",
    "set -euo pipefail",
)
HUNDRED_TAIL = ("main() {", "  :", "}", "", 'main "$@"')
HUNDRED_TEXT = (
    "\n".join(
        (
            *HUNDRED_HEAD,
            *(f"# padding line {number}" for number in range(HUNDRED_LINES - len(HUNDRED_HEAD) - len(HUNDRED_TAIL))),
            *HUNDRED_TAIL,
        )
    )
    + "\n"
)
SCRIPT_TESTS = f"{DIRECTORY}/scripts.bats"
SCRIPT_TESTS_TEXT = """# Tests that start the scripts beside this file through their shebangs.

load lib.sh

@test "run greets the world" {
  run "${BATS_TEST_DIRNAME}/run"
  [[ "${status}" -eq 0 ]]
  [[ "${output}" == "hello world" ]]
}

@test "tool classifies a word using the library" {
  run "${BATS_TEST_DIRNAME}/tool" alpha
  [[ "${status}" -eq 0 ]]
  [[ "${output}" == "alpha${SHARED_SEPARATOR}a" ]]
}

@test "posix prints its word" {
  run "${BATS_TEST_DIRNAME}/posix" word
  [[ "${status}" -eq 0 ]]
  [[ "${output}" == "word" ]]
}
"""
VERSION_TESTS = f"{DIRECTORY}/version.bats"
SYSTEM_TESTS = f"{SYSTEM_DIRECTORY}/system.bats"
SYSTEM_TESTS_TEXT = """# A system test, declared under the repository's system location.

@test "a system case passes" {
  true
}
"""
EXECUTABLES = {RUN: RUN_TEXT, TOOL: TOOL_TEXT, POSIX: POSIX_TEXT, VERSION: VERSION_TEXT, HUNDRED: HUNDRED_TEXT}


def pin() -> str:
    """Read the bash pin from wise-ci's root `mise.toml`, never retyped.

    Returns:
        The pinned version.
    """
    tools = tomllib.loads(ROOT_MISE.read_text(encoding="utf-8")).get("tools", {})
    assert BASH_PIN in tools, f"wise-ci's root mise.toml pins no {BASH_PIN}, which the shell fixture reads"
    return str(tools[BASH_PIN])


def version_tests_text() -> str:
    """Write the `.bats` test that shows which bash runs a script started through its shebang.

    Returns:
        The test's text, which expects the pinned version.
    """
    return f"""# A test that shows which bash runs a script started through its shebang.

@test "the script runs under the pinned bash" {{
  run "${{BATS_TEST_DIRNAME}}/version"
  [[ "${{status}}" -eq 0 ]]
  [[ "${{output}}" == "{pin()}("* ]]
}}
"""


def build(repo: FixtureRepo) -> None:
    """Write the valid shell project into `shsrc/` and the root `.editorconfig`, and declare the pin and the location.

    Args:
        repo: The repository to write into.
    """
    repo.declare_pin(BASH_PIN, pin())
    repo.declare_system(SYSTEM_DIRECTORY)
    repo.write(EDITORCONFIG, EDITORCONFIG_TEXT)
    repo.write(GITIGNORE, GITIGNORE_TEXT)
    repo.write(LIBRARY, LIBRARY_TEXT)
    for path, text in EXECUTABLES.items():
        repo.write(path, text, executable=True)
    repo.write(SCRIPT_TESTS, SCRIPT_TESTS_TEXT)
    repo.write(VERSION_TESTS, version_tests_text())
    repo.write(SYSTEM_TESTS, SYSTEM_TESTS_TEXT)


def assert_toolchain() -> None:
    """Assert the `bash` on `PATH` is the one the root `mise.toml` pins.

    Raises:
        AssertionError: In one sentence naming the tool, the version expected and the version found.
    """
    banner = subprocess.run(["bash", "--version"], capture_output=True, text=True, check=False).stdout.splitlines()
    found = banner[0] if banner else "none"
    assert f"version {pin()}(" in found, f"bash: expected {pin()} from the root mise.toml, found {found}"
