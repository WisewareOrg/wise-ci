#!/usr/bin/env bash
# Runs cppcheck over each compilation database given; a result of severity error or warning whose CWE the standard
# lists fails, and so does any unusedFunction result.
set -euo pipefail
status=0
for db in "$@"; do
  out=$(cppcheck --quiet --project="$db" --enable=warning,unusedFunction --template='{severity} {cwe} {id} {file}:{line}: {message}' 2>&1) || exit 1
  printf '%s\n' "$out"
  if grep -qE '^(error|warning) (119|125|128|131|190|191|369|415|416|457|476|562|590|664|758|762|786|787|788|908) |^[a-z]+ [0-9]+ unusedFunction ' <<<"$out"; then
    status=1
  fi
done
exit "$status"
