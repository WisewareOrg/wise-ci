# go_coverage

Runs each Go module's own tests measured and judges that they reach all of its product code. A run is five parts under a
`go_coverage: <name>` header, in this order: `locations`, `tests`, `skips`, `system tier`, `reach`; a clean part prints
nothing, and a stated location that is unusable stops the check after `locations`. The verdict is not judged if any part
could not judge, else failed if any part failed. A repository with no tracked `.go` file and no tracked `go.mod` has
nothing to judge. A **module** and the environment of every Go child are [`go`](../go/README.md)'s; each module is run
from its own directory.

## The parts

- **`locations`**: `[tests] system` of `wise-ci.toml` names the system-tier files and directories, and `[tests]
  product-code` the files that are product code whatever their names say. Each must hold a tracked file. The check
  requires `[tests] system`, and states `not judged` without it.
- **`tests`** (GO-6): `go test -race -covermode=atomic -coverpkg=./... -coverprofile=<temporary file> -json` over every
  package of the module outside a stated location. A failed test prints `<package>: <Test>: failed`, a failed build
  `<package>: build failed`, and a package that fails with no failed test `<package>: failed`, each followed by the
  tool's output, in the order of `go list` and in the stream's order within a package. A `go list` or `go test` that
  exits with any other status, or with no event stream, is `not judged: <go.mod>: go list exited <N>` or `... go test
  exited <N>`, followed by the tool's text; a `go test` that fails with no failed test is not judged the same way. The race
  detector needs cgo, so a repository holding Go needs a C compiler on `PATH`.
- **`skips`** (TST-7): any skipped test fails, `<package>: <Test>: skipped`.
- **`system tier`**: any block of a file under a stated system location that a measured test reached fails, naming the file.
- **`reach`** (GO-8, LANG-5): the product files are the module's tracked `.go` files outside the stated locations, less
  test code by name (every `_test.go` file, and every file a word of whose path is `mock`, `mocks`, `test`, `tests`,
  `testing`, `fixture` or `fixtures`, outside the `[tests] product-code` locations). A block of a product file whose count,
  summed over every test binary, is 0 fails, `<path>:<line>: line not reached`; a product file built out of the measured
  run by a constraint fails, `<path>: absent from the coverage report (not built or not loaded in the measured run)`. A file
  with no statement passes. An unreadable profile is read as empty, so every product file fails as absent.

A Go file under no module is `go`'s to name, and is no part of a module's measured run.
