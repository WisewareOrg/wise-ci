#!/usr/bin/env bash
# Runs clang-tidy over the tracked C and C++ sources under each flight directory, once per compilation database.
# $1 the clang-tidy configuration, then the flight directories, `--`, and the compilation databases.
set -euo pipefail
config=$1
shift
flight=()
while [[ $1 != -- ]]; do
  flight+=("$1")
  shift
done
shift
status=0
for db in "$@"; do
  for dir in "${flight[@]}"; do
    git ls-files -z -- "$dir/*.c" "$dir/*.cc" "$dir/*.cpp" "$dir/*.cxx" \
      | xargs -0 -r clang-tidy -p "$(dirname "$db")" --config-file="$config" --experimental-custom-checks \
        --extra-arg=-Wno-unknown-warning-option --warnings-as-errors='*' || status=1
  done
done
exit "$status"
