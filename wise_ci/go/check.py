"""Runs the org Go standard over each tracked Go module; each tool's exit status is the verdict."""

from functools import partial

from wise_ci import _steps
from wise_ci._steps import Step

NAME = __name__.split(".")[1]
GLOBS = ("*.go",)
CODEQL = {"language": "go", "build-mode": "autobuild"}
file_set = partial(_steps.files, GLOBS)
TOOLS = (
    "aqua:golangci/golangci-lint",
    "go:golang.org/x/vuln/cmd/govulncheck",
    "go:github.com/vladopajic/go-test-coverage/v2",
)
# One run measures every package over all of them, and the tool fails under 100 on each file, package and the total.
_COVER = (
    'prof=$(mktemp) || exit 1; go test -race -covermode=atomic -coverpkg=./... -coverprofile="$prof" ./... || exit 1\n'
    'go-test-coverage --config={pkg}/go-test-coverage.yml --profile="$prof"; status=$?; rm -f "$prof"; exit $status'
)
_LOCAL = ("env", "GOTOOLCHAIN=local", "GOFLAGS=-mod=readonly")
MODULE = (":(glob)**/go.mod",)
STEPS = (
    Step(
        "golangci-lint", (*_LOCAL, "golangci-lint", "run", "--config", "{pkg}/golangci.yml", "./..."), MODULE, each=True
    ),
    Step("govulncheck", (*_LOCAL, "govulncheck", "-scan", "symbol", "./..."), MODULE, each=True),
    Step("govulncheck package", (*_LOCAL, "govulncheck", "-scan", "package", "./..."), MODULE, each=True),
    Step("govulncheck module", (*_LOCAL, "govulncheck", "-scan", "module"), MODULE, each=True),
    Step("go test, coverage", (*_LOCAL, "CGO_ENABLED=1", "bash", "-c", _COVER), MODULE, each=True),
    Step("go mod tidy", (*_LOCAL, "go", "mod", "tidy", "-diff"), MODULE, each=True),
)

main = partial(_steps.run, NAME, GLOBS, STEPS, TOOLS, anchor="go.mod")
