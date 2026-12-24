#!/usr/bin/env bash
# Measures every package of the module over all of them, then fails under the thresholds of the shipped configuration.
# $1 the go-test-coverage configuration.
set -euo pipefail
profile=$(mktemp)
trap 'rm -f "$profile"' EXIT
go test -race -covermode=atomic -coverpkg=./... -coverprofile="$profile" ./...
go-test-coverage --config="$1" --profile="$profile"
