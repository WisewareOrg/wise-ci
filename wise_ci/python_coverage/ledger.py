"""A pytest plugin that fails a run in which a collected case never ran, naming each such case.

The check registers it with `-p`. It records every nodeid `pytest_itemcollected` sees and every nodeid that gets a
report; at the end of a run whose status is 0 or 1 it prints each collected nodeid with no report and sets the status
to 1. A session fixture writes the JUnit testsuite property `wise-ci-ledger=ran` when it collected anything, so the
report of a run that unregistered the ledger carries no such property.
"""

from collections.abc import Callable
from typing import cast

import pytest

PROPERTY = "wise-ci-ledger"


class Ledger:
    """What one run collected and what it ran.

    Attributes:
        collected: Each collected nodeid, in collection order.
        reported: Each nodeid that got a report.
    """

    collected: dict[str, None]
    reported: set[str]

    def __init__(self) -> None:
        """Start with nothing collected and nothing reported."""
        self.collected: dict[str, None] = {}
        self.reported: set[str] = set()

    def pytest_itemcollected(self, item: pytest.Item) -> None:
        """Record a collected case.

        Args:
            item: The case.
        """
        self.collected[item.nodeid] = None

    def pytest_runtest_logreport(self, report: pytest.TestReport) -> None:
        """Record that a case got a report.

        Args:
            report: The report of one phase of a case.
        """
        self.reported.add(report.nodeid)

    def pytest_sessionfinish(self, session: pytest.Session, exitstatus: int) -> None:
        """Print each collected case that got no report, and fail the run, when its status is 0 or 1.

        Args:
            session: The session.
            exitstatus: The run's status.
        """
        unrun = [nodeid for nodeid in self.collected if nodeid not in self.reported]
        if unrun and exitstatus in (0, 1):
            terminal = cast("pytest.TerminalReporter", session.config.pluginmanager.get_plugin("terminalreporter"))
            terminal.write_line("")
            for nodeid in unrun:
                terminal.write_line(f"{nodeid}: collected but not run")
            session.exitstatus = 1


@pytest.fixture(scope="session", autouse=True)
def _record_that_the_ledger_ran(
    request: pytest.FixtureRequest, record_testsuite_property: Callable[[str, object], None]
) -> None:
    """Write the testsuite property when the registered ledger collected anything.

    Args:
        request: The fixture's request.
        record_testsuite_property: pytest's fixture recording one property of the report's testsuite.
    """
    registered = request.config.pluginmanager.get_plugin(PROPERTY)
    if registered is not None and registered.collected:
        record_testsuite_property(PROPERTY, "ran")


def pytest_configure(config: pytest.Config) -> None:
    """Register the ledger for the run.

    Args:
        config: The run's configuration.
    """
    config.pluginmanager.register(Ledger(), PROPERTY)
