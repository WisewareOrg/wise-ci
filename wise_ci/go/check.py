"""Runs the org Go standard over each tracked Go module; each tool's exit status is the verdict."""

from functools import partial

from wise_ci import _steps
from wise_ci._steps import Step

NAME = __name__.split(".")[1]
GLOBS = ("*.go",)
CODEQL = {"language": "go", "build-mode": "autobuild"}
file_set = partial(_steps.files, GLOBS)
TOOLS = ("aqua:golangci/golangci-lint", "go:golang.org/x/vuln/cmd/govulncheck")
_LOCAL = ("env", "GOTOOLCHAIN=local", "GOFLAGS=-mod=readonly")
MODULE = (":(glob)**/go.mod",)
STEPS = (
    Step("golangci-lint", (*_LOCAL, "golangci-lint", "run", "--config", "{pkg}/golangci.yml", "./..."), MODULE, True),
    Step("govulncheck", (*_LOCAL, "govulncheck", "-scan", "symbol", "./..."), MODULE, True),
    Step("go test", (*_LOCAL, "CGO_ENABLED=1", "go", "test", "-race", "./..."), MODULE, True),
    Step("go mod tidy", (*_LOCAL, "go", "mod", "tidy", "-diff"), MODULE, True),
)

main = partial(_steps.run, NAME, GLOBS, STEPS, TOOLS)
