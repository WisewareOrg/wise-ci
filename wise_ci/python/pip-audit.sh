#!/usr/bin/env bash
# Runs pip-audit over the locked dependencies, each advisory the repository records in wise-ci.toml passed as one
# --ignore-vuln word. $1 the interpreter that reads the record.
set -euo pipefail
output=$("$1" -c 'import sys; from wise_ci.python.advisories import main; sys.exit(main())')
recorded=()
[[ -z $output ]] || mapfile -t recorded <<<"$output"
ignore=()
for advisory in "${recorded[@]}"; do
  ignore+=(--ignore-vuln "$advisory")
done
uv export --locked --no-emit-project --no-hashes -q | pip-audit -r /dev/stdin -s pypi --no-deps --disable-pip "${ignore[@]}"
