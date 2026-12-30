#!/usr/bin/env bash
# Runs cppcheck over each compilation database given; a result of severity error or warning whose CWE the standard
# lists fails, and so does an unusedFunction result, or an error cppcheck calls critical (the file's analysis ended
# early), located in a tracked file.
set -euo pipefail
listed='^(error|warning) (119|125|128|131|190|191|369|415|416|457|476|562|590|664|758|762|786|787|788|908) '
template='{severity} {cwe} {id} {file}:{line}: {message}'
suppressions="$(dirname "$0")/cppcheck-suppressions.xml"
located='unusedFunction cppcheckError cppcheckLimit directiveAsMacroParameter includeNestedTooDeeply internalAstError
  instantiationError internalError missingFile preprocessorErrorDirective syntaxError unhandledChar unknownMacro'
tracked=$(git -c core.quotePath=false ls-files \
  | awk -v ids="$located" '{ n = split(ids, id); for (i = 1; i <= n; i++) print " " id[i] " " $0 ":" }')
root=$(pwd -P)
status=0
for db in "$@"; do
  out=$(cppcheck --quiet --project="$db" --enable=warning,unusedFunction \
    --library=googletest --relative-paths="$root" \
    --suppress-xml="$suppressions" --template="$template" 2>&1) || exit 1
  printf '%s\n' "$out"
  if grep -qE "$listed" <<<"$out" || grep -qF "$tracked" <<<"$out"; then
    status=1
  fi
done
exit "$status"
