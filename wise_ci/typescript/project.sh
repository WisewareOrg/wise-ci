#!/usr/bin/env bash
# Runs one TypeScript tool over a repository's tsconfig.json extended by the shipped options.
# $1 the shipped options file, $2 the repository's tsconfig.json, $3 the tool: tsc, declarations or svelte-check.
set -euo pipefail
strict=$1 base=$2 tool=$3
cfg=$(mktemp -p . wise-ci-XXXXXX.json)
trap 'rm -f "$cfg"' EXIT
more=
if [[ $tool == declarations ]]; then
  # TS-11 holds on every file but a `*.config.*` file, whose default export TS-1 excepts. `exclude` has no merge in
  # `extends`, so the repository's own list is read from tsc and the three globs are added to it.
  exclude=$(tsc --showConfig -p "$base" | node -p '
    JSON.stringify([...(JSON.parse(require("fs").readFileSync(0, "utf8")).exclude ?? []),
      "**/*.config.ts", "**/*.config.mts", "**/*.config.cts"])')
  more=", \"compilerOptions\": {\"declaration\": true, \"isolatedDeclarations\": true}, \"exclude\": $exclude"
fi
printf '{"extends": ["./%s", "%s"]%s}' "$base" "$strict" "$more" >"$cfg"
case $tool in
  svelte-check) svelte-check --tsconfig "$cfg" --fail-on-warnings ;;
  *) tsc --project "$cfg" ;;
esac
