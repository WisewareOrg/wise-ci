#!/usr/bin/env bash
# SH-3: a script of more than 100 lines fails, every line counted; grep -c '' also counts an unterminated last line.
set -euo pipefail
status=0
for script; do
  count=$(grep -c '' "$script") || [[ $count == 0 ]]
  if ((count > 100)); then
    echo "$script: $count lines, more than 100"
    status=1
  fi
done
exit "$status"
