"""The valid repository `python_coverage` judges `passed`; never shipped."""

from wise_ci._testing import python_project
from wise_ci._testing.repo import FixtureRepo

SYSTEM_TESTS = "tests/system"
BROWSER_TESTS = "web/e2e"
SYSTEM_CONFTEST = f"{SYSTEM_TESTS}/conftest.py"
SYSTEM_CONFTEST_TEXT = '''"""Fixtures of the system tier."""

import pytest


@pytest.fixture
def tier() -> str:
    """Name the tier.

    Returns:
        The tier's name.
    """
    return "system"
'''
SYSTEM_TEST = f"{SYSTEM_TESTS}/tier_test.py"
SYSTEM_TEST_TEXT = '''"""A system-tier test, which the measured run leaves out."""


def test_the_tier_has_a_name(tier: str) -> None:
    """The tier's fixture names it.

    Args:
        tier: The tier's name.
    """
    assert tier == "system"
'''
BROWSER_CASES = f"{BROWSER_TESTS}/cases.txt"
BROWSER_CASES_TEXT = "Browser system tests are run by a runner outside Python; this entry holds no Python file.\n"


def build_valid(repo: FixtureRepo) -> None:
    """Write the shared Python project, a system tier with its own `conftest.py` and a browser tier.

    `wise-ci.toml` is written by `commit()` from the declared locations.

    Args:
        repo: The repository to write into.
    """
    python_project.build(repo)
    repo.declare_system(SYSTEM_TESTS, BROWSER_TESTS)
    repo.write(SYSTEM_CONFTEST, SYSTEM_CONFTEST_TEXT)
    repo.write(SYSTEM_TEST, SYSTEM_TEST_TEXT)
    repo.write(BROWSER_CASES, BROWSER_CASES_TEXT)
