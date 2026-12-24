# go_audit

Judges that every Go module has a committed, current `go.sum` and that no module holds an advisory the repository has
not recorded. A run is three parts under a `go_audit: <name>` header, in this order: `committed`, `current`,
`advisories`; a clean part prints nothing. The verdict is not judged if any part could not judge, else failed if any part
failed. A repository with no tracked `.go` file, no tracked `go.mod` and no record of the Go ecosystem has nothing to
judge. A **module** and the environment of every Go child are [`go`](../go/README.md)'s.

## The parts

- **`committed`**: a module whose `go mod edit -json` lists a `require` has a tracked `go.sum` beside its `go.mod`, or
  fails, `<go.mod>: <dir>/go.sum is not tracked`. A failed `go mod edit` is `not judged: <go.mod>: go mod edit exited
  <N>`.
- **`current`** (GO-7): `go mod tidy -diff` over each module. Exit 0 passes. Any non-zero exit prints `<go.mod>: go mod
  tidy -diff exited <N>` and fails when govulncheck reached its database for that module, and prints `not judged:
  <go.mod>: go mod tidy -diff exited <N> and govulncheck's database was not reached for this module` when it did not;
  tidy's diff follows either line. Tidy loads the module graph, so a failed network read is not a stale module.
- **`advisories`** (GO-5): govulncheck, `-scan symbol -format json ./...`, per module. It exits 0 with findings, so the
  verdict is read from the stream: any non-zero exit is `not judged: <go.mod>: govulncheck exited <N>`, and a stream with
  no `config` object is `not judged: <go.mod>: govulncheck printed no config object`. Every vulnerability the stream
  reports fails, a module-level, package-level or called one alike, until it is fixed or recorded. A vulnerability
  reached only from a test still fails.

## The record

A repository records an advisory in its own `wise-ci.toml`, with `ecosystem = "Go"`, the advisory's `id` (or an alias),
the `package` (the module path, or `stdlib`) and a `reason`. The record is matched against the findings of every module
at once, so a record of one module's finding is never stale while another module could not be judged. A record that
matches no finding fails as stale, in a repository with no Go as in any other.
