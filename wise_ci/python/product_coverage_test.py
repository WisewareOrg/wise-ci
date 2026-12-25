"""Specifies which tracked Python paths the coverage check treats as test code, by the organization standard's rule."""

import pytest

from wise_ci.python.product_coverage import is_test_code, stated_product_code, stated_system_tests

# standards/README.md LANG-17 table row: the worked examples of a path that names test code.
LANG_17_EXAMPLES = ("labgrid_mock.py", "_testing/repo.py", "fixtures.py", "tests/helpers.py")
# standards/python.md: "A `conftest.py`, which pytest loads for tests alone, is the test framework's file (LANG-17)."
CONFTEST_PATHS = ("conftest.py", "wise_ci/arch/conftest.py")
# standards/README.md LANG-17 table row: "in any case, is a word of its tracked path".
ANY_CASE_PATHS = ("Tests/helpers.py", "FIXTURES.py")
# standards/README.md LANG-17 table row: a test word must be "a word of its tracked path", so a longer word holding
# one, and a path with none, are product code; LANG-17 text: "all other code is product code".
PRODUCT_PATHS = ("latest.py", "wise_ci/attest.py", "wise_ci/python/check.py", "wise_ci/_steps.py")

# standards/README.md LANG-17 table row: "A file the repository states as product code is product code whatever its
# path".
STATED = ("wisebench/fixtures",)
NONE_STATED: tuple[str, ...] = ()


@pytest.mark.parametrize("path", [*LANG_17_EXAMPLES, *CONFTEST_PATHS, *ANY_CASE_PATHS])
def test_a_path_the_standard_names_as_test_code_is_test_code(path: str) -> None:
    """A path the standard's LANG-17 examples, its `conftest.py` sentence or its any-case clause name is test code.

    Args:
        path: The tracked path.
    """
    assert is_test_code(path, NONE_STATED), f"{path} is product code, but the standard names it test code"


@pytest.mark.parametrize("path", PRODUCT_PATHS)
def test_a_path_that_only_resembles_test_code_is_product_code(path: str) -> None:
    """A path whose words are not a test word, though a longer word holds one, is product code.

    Args:
        path: The tracked path.
    """
    assert not is_test_code(path, NONE_STATED), f"{path} is test code, but the standard names no test word in it"


@pytest.mark.parametrize("path", ["wisebench/fixtures/board.py", "wisebench/fixtures"])
def test_a_path_the_repository_states_as_product_code_is_product_code(path: str) -> None:
    """A path under, or equal to, an entry of the repository's `[tests] product-code` list is product code.

    Args:
        path: The tracked path.
    """
    assert not is_test_code(path, STATED), f"{path} is test code, but the repository states it product code"


@pytest.mark.parametrize("path", ["other/fixtures/board.py", "wisebench/fixtures_extra/board.py"])
def test_a_path_the_repository_does_not_state_is_still_test_code(path: str) -> None:
    """A fixtures path outside every stated entry stays test code, an entry matching whole path segments only.

    Args:
        path: The tracked path.
    """
    assert is_test_code(path, STATED), f"{path} is product code, but the repository does not state it"


TRACKED = ["wisebench/fixtures/board.py", "app.py"]


def test_a_listed_entry_that_matches_a_tracked_file_is_returned() -> None:
    """The entries of a well-formed `[tests] product-code` list that each match a tracked path are returned."""
    assert stated_product_code({"tests": {"product-code": ["wisebench/fixtures"]}}, TRACKED) == ("wisebench/fixtures",)


def test_no_list_states_nothing() -> None:
    """A `wise-ci.toml` with no `[tests] product-code` states no product code."""
    assert stated_product_code({}, TRACKED) == ()


@pytest.mark.parametrize("value", ["wisebench/fixtures", [1], {"a": "b"}])
def test_a_value_that_is_not_a_list_of_strings_is_refused(value: object) -> None:
    """A `[tests] product-code` value that is not a list of strings is refused.

    Args:
        value: The configured value.
    """
    with pytest.raises(ValueError, match="not a list of strings"):
        stated_product_code({"tests": {"product-code": value}}, TRACKED)


@pytest.mark.parametrize("entry", ["wisebench/fixture", "gone/fixtures"])
def test_an_entry_that_matches_no_tracked_file_is_refused_by_name(entry: str) -> None:
    """An entry matching no tracked path, a partial segment included, is a stale record and is refused naming it.

    Args:
        entry: The configured entry.
    """
    with pytest.raises(ValueError, match=entry):
        stated_product_code({"tests": {"product-code": [entry]}}, TRACKED)


def test_a_listed_system_location_that_matches_a_tracked_file_is_returned() -> None:
    """The entries of a well-formed `[tests] system` list that each match a tracked path are returned."""
    assert stated_system_tests({"tests": {"system": ["wisebench"]}}, TRACKED) == ("wisebench",)


@pytest.mark.parametrize("config", [{}, {"tests": {"system": []}}])
def test_no_system_list_or_an_empty_one_states_no_system_tests(config: dict[str, object]) -> None:
    """An absent `[tests] system` and `system = []` both state no system tests.

    Args:
        config: The parsed `wise-ci.toml`.
    """
    assert stated_system_tests(config, TRACKED) == ()


@pytest.mark.parametrize("value", ["wisebench", [1], {"a": "b"}])
def test_a_system_value_that_is_not_a_list_of_strings_is_refused(value: object) -> None:
    """A `[tests] system` value that is not a list of strings is refused.

    Args:
        value: The configured value.
    """
    with pytest.raises(ValueError, match="not a list of strings"):
        stated_system_tests({"tests": {"system": value}}, TRACKED)


@pytest.mark.parametrize("entry", ["wisebench/fixture", "gone/system"])
def test_a_system_location_that_matches_no_tracked_file_is_refused_by_name(entry: str) -> None:
    """A location matching no tracked path, a partial segment included, is refused naming it.

    Args:
        entry: The configured entry.
    """
    with pytest.raises(ValueError, match=entry):
        stated_system_tests({"tests": {"system": [entry]}}, TRACKED)
