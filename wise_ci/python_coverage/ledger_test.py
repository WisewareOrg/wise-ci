"""Specifies the ledger plugin: a collected case that never ran fails the run, named, whichever hook removed it.

Each row runs pytest in-process through its `pytester` over one shared project (`t_test.py`, four cases), under
`-p wise_ci.python_coverage.ledger`, with the `conftest.py` source the row gives. A row expects pytest's exit status
and the nodeids named as `<nodeid>: collected but not run`.
"""

import xml.etree.ElementTree as ET
from pathlib import Path

import pytest

PLUGIN = "wise_ci.python_coverage.ledger"
LEDGER_SUFFIX = ": collected but not run"
T_TEST = """import pytest


@pytest.mark.parametrize("n", [1, 2, 3])
def test_p(n):
    assert n


def test_q():
    pass
"""
P3 = "t_test.py::test_p[3]"
P2 = "t_test.py::test_p[2]"
Q = "t_test.py::test_q"
ALL_FOUR = ("t_test.py::test_p[1]", P2, P3, Q)

REMOVE_P3 = """def pytest_collection_modifyitems(items):
    items[:] = [item for item in items if item.name != "test_p[3]"]
"""
WRAPPER_REMOVES_P3_AFTER_YIELD = """import pytest


@pytest.hookimpl(wrapper=True, tryfirst=True)
def pytest_collection_modifyitems(items):
    yield
    items[:] = [item for item in items if item.name != "test_p[3]"]
"""
FINISH_TRIMS_LAST = """def pytest_collection_finish(session):
    del session.items[-1]
"""
LOOP_RUNS_TWO_OF_FOUR = """def pytest_runtestloop(session):
    for item in session.items[:2]:
        item.config.hook.pytest_runtest_protocol(item=item, nextitem=None)
    return True
"""
KEYWORD_DESELECTS_P3 = """def pytest_configure(config):
    config.option.keyword = "not [3]"
"""
DESELECT_OPTION_P3 = """def pytest_configure(config):
    config.option.deselect = ["t_test.py::test_p[3]"]
"""
DESELECTED_HOOK_REMOVES_Q = """def pytest_collection_modifyitems(config, items):
    removed = [item for item in items if item.name == "test_q"]
    config.hook.pytest_deselected(items=removed)
    items[:] = [item for item in items if item.name != "test_q"]
"""
LOOP_RUNS_NONE = """def pytest_runtestloop(session):
    return True
"""
UNREGISTERS_LEDGER = """import pytest


@pytest.hookimpl(trylast=True)
def pytest_configure(config):
    config.pluginmanager.unregister(name="wise-ci-ledger")
"""

SEEDS = [
    pytest.param(REMOVE_P3, (P3,), id="1-modifyitems-removes-a-case"),
    pytest.param(WRAPPER_REMOVES_P3_AFTER_YIELD, (P3,), id="2-a-tryfirst-wrapper-removes-after-its-yield"),
    pytest.param(FINISH_TRIMS_LAST, (Q,), id="3-collection-finish-trims-the-items"),
    pytest.param(LOOP_RUNS_TWO_OF_FOUR, (P3, Q), id="4-the-run-loop-runs-two-of-four"),
    pytest.param(KEYWORD_DESELECTS_P3, (P3,), id="5-a-keyword-set-at-configure"),
    pytest.param(DESELECT_OPTION_P3, (P3,), id="6-a-deselect-set-at-configure"),
    pytest.param(DESELECTED_HOOK_REMOVES_Q, (Q,), id="7-a-case-reported-deselected-and-removed"),
    pytest.param(LOOP_RUNS_NONE, ALL_FOUR, id="8-the-run-loop-runs-nothing"),
]


class TestLedger:
    """pytest run in-process over one shared project, with the ledger registered by `-p`."""

    @pytest.fixture(autouse=True)
    def project(self, pytester: pytest.Pytester) -> None:
        """Write the shared `t_test.py` into the pytester project.

        Args:
            pytester: pytest's own fixture for running pytest.
        """
        self.pytester = pytester
        pytester.makepyfile(t_test=T_TEST)

    def run_ledger(self, *args: str) -> pytest.RunResult:
        """Run pytest in-process with the ledger registered and no cache.

        Args:
            *args: Arguments after the fixed ones.

        Returns:
            The run's result.
        """
        return self.pytester.runpytest("-p", PLUGIN, "-p", "no:cacheprovider", *args)

    def named(self, result: pytest.RunResult) -> list[str]:
        """List the nodeids the ledger named, sorted.

        Args:
            result: The run's result.

        Returns:
            Each nodeid of a line `<nodeid>: collected but not run`, sorted.
        """
        return sorted(line.removesuffix(LEDGER_SUFFIX) for line in result.outlines if line.endswith(LEDGER_SUFFIX))

    @pytest.mark.parametrize(("conftest", "removed"), SEEDS)
    def test_a_removed_case_fails_the_run_naming_it(self, conftest: str, removed: tuple[str, ...]) -> None:
        """Whichever hook removed a case, the run ends with status 1 and each removed nodeid named whole.

        Args:
            conftest: The `conftest.py` source.
            removed: The nodeids the hook left unrun.
        """
        self.pytester.makeconftest(conftest)

        result = self.run_ledger()

        assert result.ret == 1, f"status was {result.ret}; output:\n{result.stdout.str()}"
        assert self.named(result) == sorted(removed), f"named {self.named(result)}, expected {sorted(removed)}"
        for nodeid in removed:
            assert f"{nodeid}{LEDGER_SUFFIX}" in result.outlines, f"no line for {nodeid}; output:\n{result.outlines}"

    def test_an_unmodified_collection_passes_and_names_nothing(self) -> None:
        """Four cases run: status 0 and no ledger line."""
        result = self.run_ledger()

        assert result.ret == 0, f"status was {result.ret}; output:\n{result.stdout.str()}"
        assert self.named(result) == [], f"named {self.named(result)}, expected nothing"

    def test_every_form_of_skip_passes_and_names_nothing(self) -> None:
        """A skip marker, a `skipif`, an imperative skip and a module-level skip leave the ledger silent."""
        self.pytester.makepyfile(
            skips_test="""import pytest


@pytest.mark.skip(reason="x")
def test_marker():
    pass


@pytest.mark.skipif(True, reason="x")
def test_condition():
    pass


def test_imperative():
    pytest.skip("x")
""",
            module_skip_test="""import pytest

pytest.skip("x", allow_module_level=True)
""",
        )

        result = self.run_ledger()

        assert result.ret == 0, f"status was {result.ret}; output:\n{result.stdout.str()}"
        assert self.named(result) == [], f"named {self.named(result)}, expected nothing"

    def test_an_ignored_directory_is_not_a_removal(self) -> None:
        """A system tier left out with `--ignore` is never collected, so the ledger stays silent."""
        system = self.pytester.mkdir("system")
        (system / "s_test.py").write_text("def test_s():\n    pass\n", encoding="utf-8")

        result = self.run_ledger("--ignore=system")

        assert result.ret == 0, f"status was {result.ret}; output:\n{result.stdout.str()}"
        assert self.named(result) == [], f"named {self.named(result)}, expected nothing"

    def test_a_collection_error_beside_a_removal_names_nothing(self) -> None:
        """Status 2 is left alone: the items un-run by design yield no second finding."""
        self.pytester.makeconftest(REMOVE_P3)
        self.pytester.makepyfile(broken_test="import nonesuch\n")

        result = self.run_ledger()

        assert result.ret == 2, f"status was {result.ret}; output:\n{result.stdout.str()}"
        assert self.named(result) == [], f"named {self.named(result)}, expected nothing"

    def property_values(self, report: Path) -> dict[str, str]:
        """Read the JUnit report's testsuite properties.

        Args:
            report: The report file.

        Returns:
            Each property's value by name.
        """
        properties = ET.parse(report).iter("property")  # noqa: S314 -- pytest's own report, in a temporary directory
        return {item.get("name", ""): item.get("value", "") for item in properties}

    def test_a_run_that_collected_cases_records_the_ledger_ran(self) -> None:
        """The report's testsuite holds the property `wise-ci-ledger` with the value `ran`."""
        self.run_ledger("--junitxml=report.xml")

        found = self.property_values(self.pytester.path / "report.xml")

        assert found.get("wise-ci-ledger") == "ran", f"properties were {found}"

    def test_a_run_that_collected_nothing_records_no_ledger_property(self) -> None:
        """With no case collected the report holds no `wise-ci-ledger` property."""
        (self.pytester.path / "t_test.py").unlink()

        self.run_ledger("--junitxml=report.xml")

        found = self.property_values(self.pytester.path / "report.xml")
        assert "wise-ci-ledger" not in found, f"properties were {found}"

    def test_a_run_whose_ledger_was_unregistered_records_no_ledger_property(self) -> None:
        """With the ledger instance unregistered and its module still loaded, the report holds no property."""
        self.pytester.makeconftest(UNREGISTERS_LEDGER)

        result = self.run_ledger("--junitxml=report.xml")

        found = self.property_values(self.pytester.path / "report.xml")
        assert result.ret == 0, f"status was {result.ret}; output:\n{result.stdout.str()}"
        assert "wise-ci-ledger" not in found, f"properties were {found}"
