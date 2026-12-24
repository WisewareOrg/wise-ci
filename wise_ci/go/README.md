# go

Runs the org Go standard over each tracked Go module, from the module's own directory, with `GOTOOLCHAIN=local` and
`GOFLAGS=-mod=readonly`: `golangci-lint run --config golangci.yml ./...` (linters, `gofmt` and `gci`),
`govulncheck -scan symbol ./...`, `go test -race ./...` and `go mod tidy -diff`. Each tool's exit status is the verdict.
The Go toolchain is the repository's own, from the root mise file; the tools are pinned in
[`../_tools/mise.toml`](../_tools/mise.toml). A repository tracking no `.go` file has nothing to judge, and a tracked
`.go` file under no `go.mod` is reached by none of these, so the check reports it not judged.

Not decided by a tool's exit status, and so not run: Go coverage (`go test` has no threshold flag), vulnerabilities
`govulncheck` reports below symbol level (its exit status counts only the called ones), and the toolchain pin.

```sh
uv run --locked wise-ci go
```
