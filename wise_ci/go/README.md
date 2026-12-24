# go

Runs the org Go standard over each tracked Go module, from the module's own directory, with `GOTOOLCHAIN=local` and
`GOFLAGS=-mod=readonly`: `golangci-lint run --config golangci.yml ./...` (linters, `gofmt` and `gci`),
`govulncheck -scan symbol ./...` and `go mod tidy -diff`. Each tool's exit status is the verdict. The Go toolchain is the
repository's own, from the root mise file; the tools are pinned in [`../_tools/mise.toml`](../_tools/mise.toml).
A repository tracking no `.go` file has nothing to judge.

Not decided by a tool's exit status, and so not run: the tests under `-race` and their coverage, vulnerabilities
`govulncheck` reports below symbol level (its exit status counts only the called ones), and the toolchain pin.

```sh
uv run --locked wise-ci go
```
