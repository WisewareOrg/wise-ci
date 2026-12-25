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
warnings="-Wall -Wextra -Wpedantic -Wconversion -Wfloat-equal -Wduplicated-cond -Wduplicated-branches -Wlogical-op -Wvla"
# The command runs twice: under the sanitizers, then for coverage. In one build gcov counts some of
# UndefinedBehaviorSanitizer's checks as branches the source does not have (GCC bug 90865). The coverage run is last, so
# a build that reuses the sanitized objects leaves gcovr no counts, which fails.
flags="-g $sanitize -fno-sanitize-recover=all $warnings -Werror"
asan=$(g++ -print-file-name=libasan.so)
ubsan=$(g++ -print-file-name=libubsan.so)
CFLAGS="$flags" CXXFLAGS="$flags" LDFLAGS="$sanitize" LD_PRELOAD="$asan:$ubsan" \
  ASAN_OPTIONS=detect_leaks=0:new_delete_type_mismatch=0 UBSAN_OPTIONS=print_stacktrace=1 "$@"
flags="-g --coverage $warnings -Werror"
CFLAGS="$flags" CXXFLAGS="$flags" LDFLAGS=--coverage "$@"
# gcov must be the compiler's own: a gcov of another version on PATH cannot read the compiler's `.gcda` files.
cc1plus=$(g++ -print-prog-name=cc1plus)
gcov="$(dirname "$cc1plus")/../../../../bin/gcov"
gcovr --config "$config" --gcov-executable "$gcov" "${filters[@]}"
