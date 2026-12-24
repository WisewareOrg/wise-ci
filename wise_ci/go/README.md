# go

Runs the org Go standard against the repository at the working directory: the `toolchain`, `lint` and `utf-8` parts, in
that order, every part every run, each under a `go: <name>` header. A tool's own text is printed as it wrote it, its
standard error merged into its standard output. The verdict is not judged if any part was not judged, else failed if
any part failed. A repository with no tracked `.go` file and no tracked `go.mod` has nothing to judge.

A **module** is each tracked `go.mod`; a Go file belongs to the nearest module directory above it, and every tool runs
once per module, from that directory, since `./...` from the root does not enter a nested module. A tracked `go.mod`
whose module holds no Go file is not judged, `go: <dir>/go.mod: module holds no Go file` on standard error, and none of
that module's tools runs. Every Go child runs under one environment: the caller's, without `GITHUB_TOKEN`, without
every name beginning `GO` or `CGO_` and without `AR`, `CC`, `CXX`, `FC`, `GCCGO` and `PKG_CONFIG`, except the variables
that relocate Go's caches (`GOPATH`, `GOMODCACHE`, `GOCACHE`, `GOPROXY`, `GOTMPDIR`); then `GOENV=off`,
`GOTOOLCHAIN=local`, `GOFLAGS=-mod=readonly` and `GOWORK=off`, so the pinned Go runs and each module is judged alone.

## The parts

- **`toolchain`** (LANG-3): Go is named once, at an exact `X.Y.Z`, as `go` or `core:go` in one tracked root mise file.
  Any second pin fails, naming the file: another mise file, a `.tool-versions`, a `.go-version`, a `toolchain` line in a
  `go.mod` or `go.work`, a `FROM golang:` image, an `actions/setup-go` step with `go-version` or `go-version-file`, and
  the other forms of another manager's file. The `go` line of a `go.mod` is the module's language version, not a pin.
- **`lint`** (GO-1 to GO-5): golangci-lint, run per module under the shipped
  [`golangci-settings.yml`](golangci-settings.yml) (`--config`), so a repository's own `.golangci.yml` governs nothing.
  It runs the `standard` linters with gosec, gocyclo (15), godoclint, nolintlint and the `gofmt` formatter, tests
  included, generated files included, and no cap on the findings. Every path is repository-relative (`relative-path-mode:
  gitroot`). Exit 1 is a finding, any other non-zero exit is `not judged: <go.mod>: golangci-lint exited <N>`. A `#nosec`
  that suppresses no finding of a rule it names fails, `<path>:<line>: <code> suppresses no finding`: golangci-lint runs
  once more with only gosec, gosec told to ignore every `#nosec`. A Go file under no module fails,
  `<path>: not in a Go module`.
- **`utf-8`** (LANG-10): a tracked Go file whose bytes are not UTF-8 fails, `<path>: not UTF-8 (LANG-10)`.

Go sets no line length, so LANG-7 does not apply. A repository's tests are run by [`go_coverage`](../go_coverage/README.md)
and its modules' sums and advisories by [`go_audit`](../go_audit/README.md).

## CodeQL

`go` declares the CodeQL analysis of the Go leg with `build-mode: manual`; the leg's toolchain and build are workflow
text, and `--codeql-go-build` of the runner builds each module the analysis traces. Extraction covers what compiles after
the repository's prepare, and a `go generate` step belongs to that prepare. No check is built for cgo.
