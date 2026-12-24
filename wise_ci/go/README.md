# go

Runs the org Go standard over each tracked Go module, from the module's own directory, with `GOTOOLCHAIN=local` and
`GOFLAGS=-mod=readonly`. Each tool's exit status is the verdict, and the tools are pinned in
[`../_tools/mise.toml`](../_tools/mise.toml). The Go toolchain is the repository's own, from the root mise file. A
repository tracking no `.go` file has nothing to judge, and a tracked `.go` file under no `go.mod` is reached by none of
these, so the check reports it not judged.

| Step | Command | Holds |
|---|---|---|
| golangci-lint | `golangci-lint run --config golangci.yml ./...` (linters, gosec, `gofmt`, `gci`, and `depguard` denying the `testing` package and every package under `testing/` in a file whose name does not end `_test.go`) | GO-5, COD-3, LANG-6, LANG-9 and the lint rules |
| govulncheck | `govulncheck -scan symbol ./...` | GO-5, the called symbols |
| govulncheck package | `govulncheck -scan package ./...` | GO-5, a vulnerability in an imported package |
| govulncheck module | `govulncheck -scan module` | GO-5, a vulnerability in a required module |
| go test, coverage | [`cover.sh`](cover.sh): `go test -race -covermode=atomic -coverpkg=./... -coverprofile=<file> ./...`, then `go-test-coverage --config go-test-coverage.yml` | GO-6, GO-8, LANG-5 |
| go mod tidy | `go mod tidy -diff` | GO-7 |
| utf-8 | the shared step in [`../_steps.py`](../_steps.py) over every tracked `.go` file | LANG-10 |

`go-test-coverage` fails a file, a package or the total under 100% of statements. Its configuration leaves out a file whose
path names it test code (`mock`, `mocks`, `test`, `tests`, `testing`, `fixture`, `fixtures` as a word, the module path
trimmed). `go test` alone reports a percentage and has no threshold flag. Considered: `go-test-coverage`
(`vladopajic/go-test-coverage`, one binary, a YAML file of thresholds and exclusions, exit status is the verdict);
`gotestsum` and `gocover-cobertura` (they convert and summarise, neither fails under a threshold); `octocov` (reads the
GitHub API); an `awk` over `go tool cover -func` (code that reads a tool's output).

Not run, since no tool's exit status decides it: the `#nosec` that suppresses no finding (needs a diff of two gosec runs),
the system-test locations and the toolchain pin. A test is found by its import of `testing` or of a package under `testing/` (`testing/fstest`, `testing/quick`), so a file
not named `_test.go` that imports one for a helper fails too, and a test that does not import it is not found.

```sh
uv run --locked wise-ci go
```
