#!/usr/bin/env bash
# Runs Doxygen over the tracked headers: it reads its settings from standard input, so the shipped file, an output
# directory and the headers are fed to it. $1 the shipped Doxyfile, then the headers.
set -euo pipefail
config=$1
shift
out=$(mktemp -d)
trap 'rm -rf "$out"' EXIT
{
  cat "$config"
  printf 'OUTPUT_DIRECTORY = "%s"\nINPUT =' "$out"
  printf ' "%s"' "$@"
  printf '\n'
} | doxygen -
