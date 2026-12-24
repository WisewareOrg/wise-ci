"""Specifies the one environment every Go child runs under: the caller's, less what could change what Go builds."""

import pytest

from wise_ci import _testing
from wise_ci.go import environment

CALLER = {"PATH": "/caller/bin", "HOME": "/caller/home"}
FIXED = {"GOENV": "off", "GOTOOLCHAIN": "local", "GOFLAGS": "-mod=readonly", "GOWORK": "off"}
PREFIXED = [
    "GOOS",
    "GOARCH",
    "GODEBUG",
    "GOPACKAGESDRIVER",
    "GOSUMDB",
    "GOPRIVATE",
    "GOEXPERIMENT",
    "GOFUTURE_NOT_A_VARIABLE",
    "CGO_CFLAGS",
    "CGO_ENABLED",
]
KNOWN_ENV_NOT_PREFIXED = ["AR", "CC", "CXX", "FC", "GCCGO", "PKG_CONFIG"]
KEPT = ["GOPATH", "GOMODCACHE", "GOCACHE", "GOPROXY", "GOTMPDIR"]
OVERRIDDEN = [
    pytest.param("GOENV", "/caller/go.env", id="goenv"),
    pytest.param("GOTOOLCHAIN", "auto", id="gotoolchain"),
    pytest.param("GOFLAGS", "-mod=mod", id="goflags"),
    pytest.param("GOWORK", "/caller/go.work", id="gowork"),
]


class TestChildEnv:
    """`child_env()` over a caller's environment; each case asserts the whole mapping."""

    @pytest.fixture(autouse=True)
    def setup(self, monkeypatch: pytest.MonkeyPatch) -> None:
        """Keep `os.environ` apart from the machine's: it holds the caller's `PATH` and `HOME` and what a case adds.

        Args:
            monkeypatch: The case's patcher.
        """
        self.monkeypatch = monkeypatch
        _testing.set_environ(monkeypatch, CALLER)

    def assert_child_env_is(self, expected: dict[str, str]) -> None:
        """Assert the returned mapping, whole, with the variable pytest sets for the running phase taken out first.

        Args:
            expected: The mapping `child_env()` must return.
        """
        self.monkeypatch.delenv("PYTEST_CURRENT_TEST", raising=False)

        found = environment.child_env()

        assert found == expected, f"child_env was {found}, expected {expected}"

    @pytest.mark.parametrize("name", [*PREFIXED, *KNOWN_ENV_NOT_PREFIXED, "GITHUB_TOKEN"])
    def test_a_name_that_could_change_the_build_is_removed(self, name: str) -> None:
        """A name beginning `GO` or `CGO_`, one of Go's other known names, and the token are absent.

        Args:
            name: The variable the caller sets.
        """
        self.monkeypatch.setenv(name, "caller")

        self.assert_child_env_is({**CALLER, **FIXED})

    @pytest.mark.parametrize(("name", "value"), OVERRIDDEN)
    def test_the_four_fixed_variables_win_over_the_callers_value(self, name: str, value: str) -> None:
        """`GOENV`, `GOTOOLCHAIN`, `GOFLAGS` and `GOWORK` hold the check's value whatever the caller set.

        Args:
            name: The variable the caller sets.
            value: The caller's value.
        """
        self.monkeypatch.setenv(name, value)

        self.assert_child_env_is({**CALLER, **FIXED})

    def test_with_none_of_the_four_set_by_the_caller_all_four_are_set(self) -> None:
        """The caller's environment holds none of them, and the mapping holds all four."""
        self.assert_child_env_is({**CALLER, **FIXED})

    @pytest.mark.parametrize("name", KEPT)
    def test_the_variables_that_relocate_the_caches_pass_unchanged(self, name: str) -> None:
        """`GOPATH`, `GOMODCACHE`, `GOCACHE`, `GOPROXY` and `GOTMPDIR` keep the caller's value.

        Args:
            name: The variable the caller sets.
        """
        self.monkeypatch.setenv(name, f"/caller/{name}")

        self.assert_child_env_is({**CALLER, **FIXED, name: f"/caller/{name}"})

    def test_an_unrelated_variable_passes_through(self) -> None:
        """A name that is none of the above is kept."""
        self.monkeypatch.setenv("UNRELATED", "kept")

        self.assert_child_env_is({**CALLER, **FIXED, "UNRELATED": "kept"})
