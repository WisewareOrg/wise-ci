#!/usr/bin/env bash
# Builds and runs the repository's tests under the sanitizers and with coverage, then holds the counts to the gcovr
# settings.
# $1 the gcovr configuration, then the tracked C and C++ files, `--`, and the test command.
set -euo pipefail
config=$1
shift
# Test code is not measured (LANG-17): a path holding one of these words, separated or in camel case. The patterns are
# given here, not in the configuration file, because gcovr reads a relative pattern there from the file's own directory.
filters=(
  --exclude '(?i)(.*[/._-])?(mocks?|tests?|testing|fixtures?)([/._-]|$)'
  --exclude '(.*[/._-])?(Mocks?|Tests?|Testing|Fixtures?)[A-Z]'
  --exclude '.*[a-z](Mocks?|Tests?|Testing|Fixtures?)([/._A-Z-]|$)'
)
while [[ $1 != -- ]]; do
  filters+=(--filter "^$(sed -E 's/[][\\.*^$+?(){}|]/\\&/g' <<<"$1")\$")
  shift
done
shift
sanitize=-fsanitize=address,undefined
warnings="-Wall -Wextra -Wpedantic -Wconversion -Wsign-conversion -Warith-conversion -Wfloat-equal -Wduplicated-cond"
warnings+=" -Wduplicated-branches -Wlogical-op -Wvla"
# The sanitizer run builds in a worktree of the tracked files as they stand, the coverage run in this tree after its
# counts are deleted, so neither run reuses the other's build (README.md says why there are two).
copy=$(mktemp -d)
trap 'git worktree remove --force "$copy"' EXIT
git worktree add --quiet --detach "$copy"
git diff --no-ext-diff --no-textconv --no-color --binary HEAD | git -C "$copy" apply --allow-empty
flags="-g $sanitize -fno-sanitize-recover=all $warnings -Werror"
asan=$(g++ -print-file-name=libasan.so)
ubsan=$(g++ -print-file-name=libubsan.so)
(cd "$copy" && CFLAGS="$flags" CXXFLAGS="$flags" LDFLAGS="$sanitize" LD_PRELOAD="$asan:$ubsan" \
  ASAN_OPTIONS=detect_leaks=0:new_delete_type_mismatch=0 UBSAN_OPTIONS=print_stacktrace=1 "$@")
flags="-g --coverage $warnings -Werror"
find . -name '*.gcda' -delete
CFLAGS="$flags" CXXFLAGS="$flags" LDFLAGS=--coverage "$@"
counts=$(find . -name '*.gcda' -print -quit)
if [[ -z $counts ]]; then
  echo "measured-run: the coverage run wrote no counts: its build compiled nothing with --coverage, as a build tree" \
    "configured before the run keeps its flags" >&2
  exit 1
fi
# gcov must be the compiler's own: a gcov of another version on PATH cannot read the compiler's `.gcda` files.
cc1plus=$(g++ -print-prog-name=cc1plus)
gcov="$(dirname "$cc1plus")/../../../../bin/gcov"
gcovr --config "$config" --gcov-executable "$gcov" "${filters[@]}"
