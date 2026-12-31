"""Specifies which tracked paths the checks that measure product code treat as test code, by the standard's LANG-17.

And how they read the `[tests]` lists of a repository's `wise-ci.toml`.
"""

from collections.abc import Callable
from functools import partial

import pytest

from wise_ci._test_code import is_test_code, stated_product_code, stated_system_tests, stated_test_code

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
    assert is_test_code(path, NONE_STATED, ()), f"{path} is product code, but the standard names it test code"


@pytest.mark.parametrize("path", PRODUCT_PATHS)
def test_a_path_that_only_resembles_test_code_is_product_code(path: str) -> None:
    """A path whose words are not a test word, though a longer word holds one, is product code.

    Args:
        path: The tracked path.
    """
    assert not is_test_code(path, NONE_STATED, ()), f"{path} is test code, but the standard names no test word in it"


@pytest.mark.parametrize("path", ["wisebench/fixtures/board.py", "wisebench/fixtures"])
def test_a_path_the_repository_states_as_product_code_is_product_code(path: str) -> None:
    """A path under, or equal to, an entry of the repository's `[tests] product-code` list is product code.

    Args:
        path: The tracked path.
    """
    assert not is_test_code(path, STATED, ()), f"{path} is test code, but the repository states it product code"


@pytest.mark.parametrize("path", ["other/fixtures/board.py", "wisebench/fixtures_extra/board.py"])
def test_a_path_the_repository_does_not_state_is_still_test_code(path: str) -> None:
    """A fixtures path outside every stated entry stays test code, an entry matching whole path segments only.

    Args:
        path: The tracked path.
    """
    assert is_test_code(path, STATED, ()), f"{path} is product code, but the repository does not state it"


@pytest.mark.parametrize("path", ["gates/check_x.py", "gates"])
def test_a_path_the_repository_states_as_test_code_is_test_code(path: str) -> None:
    """A path under, or equal to, an entry of `[tests] test-code` is test code though no word of it says so.

    Args:
        path: The tracked path.
    """
    assert is_test_code(path, NONE_STATED, ("gates",)), (
        f"{path} is product code, but the repository states it test code"
    )


def test_a_path_stated_as_product_code_stays_product_code_over_a_test_code_entry() -> None:
    """The product-code statement is read first, as the standard's rule says a stated file is product code."""
    assert not is_test_code("wisebench/fixtures/board.py", STATED, ("wisebench",))


Reader = Callable[[dict[str, object], list[str]], tuple[str, ...]]
TRACKED = ["wisebench/fixtures/board.py", "app.py", "web/live.ts"]
EVERY_LIST = pytest.mark.parametrize(
    ("key", "read"),
    [
        pytest.param("product-code", stated_product_code, id="product-code"),
        pytest.param("test-code", partial(stated_test_code, product_code=NONE_STATED), id="test-code"),
        pytest.param("system", stated_system_tests, id="system"),
    ],
)


@EVERY_LIST
@pytest.mark.parametrize("entry", ["wisebench/fixtures", "app.py", "web/live.ts", "web"])
def test_a_listed_entry_that_matches_a_tracked_file_of_any_kind_is_returned(key: str, read: Reader, entry: str) -> None:
    """LANG-14: an entry that is, or holds, a tracked file is returned, whatever the file's language.

    Args:
        key: The list's key under `[tests]`.
        read: The key's reader.
        entry: The configured entry.
    """
    assert read({"tests": {key: [entry]}}, TRACKED) == (entry,)


@EVERY_LIST
@pytest.mark.parametrize("stated", [{}, {"tests": {}}, []], ids=["no-table", "no-key", "empty-list"])
def test_no_list_or_an_empty_one_states_nothing(key: str, read: Reader, stated: object) -> None:
    """An absent `[tests]`, an absent key and an empty list each state nothing.

    Args:
        key: The list's key under `[tests]`.
        read: The key's reader.
        stated: The parsed `wise-ci.toml`, or the key's value.
    """
    config = stated if isinstance(stated, dict) else {"tests": {key: stated}}

    assert read(config, TRACKED) == ()


@EVERY_LIST
@pytest.mark.parametrize("value", ["wisebench", [1], {"a": "b"}])
def test_a_value_that_is_not_a_list_of_strings_is_refused(key: str, read: Reader, value: object) -> None:
    """A value that is not a list of strings is refused.

    Args:
        key: The list's key under `[tests]`.
        read: The key's reader.
        value: The configured value.
    """
    with pytest.raises(ValueError, match=rf"\[tests\] {key} .* is not a list of strings"):
        read({"tests": {key: value}}, TRACKED)


@EVERY_LIST
@pytest.mark.parametrize("entry", ["wisebench/fixture", "gone/fixtures"])
def test_an_entry_that_matches_no_tracked_file_is_refused_by_name(key: str, read: Reader, entry: str) -> None:
    """An entry matching no tracked path, a partial segment included, is a stale record and is refused naming it.

    Args:
        key: The list's key under `[tests]`.
        read: The key's reader.
        entry: The configured entry.
    """
    with pytest.raises(ValueError, match=f"{entry}.* matches no tracked file"):
        read({"tests": {key: [entry]}}, TRACKED)


def test_a_path_stated_as_both_test_code_and_product_code_is_refused_naming_it() -> None:
    """A tracked path under an entry of each list is refused."""
    with pytest.raises(ValueError, match="app.py is stated under both"):
        stated_test_code({"tests": {"test-code": ["app.py"]}}, TRACKED, ("app.py",))
