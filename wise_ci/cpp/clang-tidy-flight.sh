#!/usr/bin/env bash
# Runs clang-tidy over the tracked C and C++ sources under each flight directory, once per compilation database.
# $1 the clang-tidy configuration, then the flight directories, `--`, and the compilation databases. The
# compiler's resource headers come from the conda clang that matches clang-tidy. No flight directory is a repository
# with no flight code: nothing to judge, a pass. A flight directory holding no tracked C or C++ source fails, naming it.
set -euo pipefail
config=$1
shift
flight=()
while [[ $1 != -- ]]; do
  flight+=("$1")
  shift
done
shift
if [[ ${#flight[@]} -eq 0 ]]; then
  echo "cpp: nothing to judge, wise-ci.toml states no [cpp] flight, so the repository has no flight code"
  exit 0
fi
resource=$(clang -print-resource-dir)
status=0
for dir in "${flight[@]}"; do
  sources=$(git ls-files -- "$dir/*.c" "$dir/*.cc" "$dir/*.cpp" "$dir/*.cxx")
  if [[ -z $sources ]]; then
    echo "cpp: failed, [cpp] flight states $dir, which holds no tracked C or C++ source"
    status=1
  fi
done
[[ $status -eq 0 ]] || exit "$status"
for db in "$@"; do
  for dir in "${flight[@]}"; do
    git ls-files -z -- "$dir/*.c" "$dir/*.cc" "$dir/*.cpp" "$dir/*.cxx" \
      | xargs -0 -r clang-tidy -p "$(dirname "$db")" --config-file="$config" --experimental-custom-checks \
        --extra-arg=-resource-dir="$resource" --extra-arg=-Wno-unknown-warning-option \
        --warnings-as-errors='*' || status=1
  done
done
exit "$status"
