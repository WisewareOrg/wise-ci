"""Specifies the reader of `wise-ci.toml`: what it returns and what it refuses."""

import re
from pathlib import Path

import pytest

from wise_ci import _config
from wise_ci._runner import Verdict
from wise_ci._testing.repo import FixtureRepo, Untracked


class TestConfig:
    """`_config.read` over a committed fixture repository holding one `wise-ci.toml`."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build the committed fixture repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.commit()

    def read(self, text: str | bytes) -> _config.Config | None:
        """Write `wise-ci.toml` at the root, stage it and read it.

        Args:
            text: The file's content.

        Returns:
            What `_config.read` returned.
        """
        self.repo.seed({"wise-ci.toml": text})
        return _config.read(self.repo.root)

    def refusal(self, text: str | bytes) -> str:
        """Write `wise-ci.toml`, stage it and read it, expecting the reader to refuse it.

        Args:
            text: The file's content.

        Returns:
            The `ConfigError`'s message.
        """
        with pytest.raises(_config.ConfigError) as refused:
            self.read(text)
        return str(refused.value)

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param(
                '[environment]\nprepare = ["just", "build"]\n',
                {"prepare": ("just", "build"), "system": None, "product_code": ()},
                id="environment",
            ),
            pytest.param(
                '[tests]\nsystem = ["tests/system"]\nproduct-code = ["wisebench/fixtures"]\n',
                {"prepare": None, "system": ("tests/system",), "product_code": ("wisebench/fixtures",)},
                id="tests",
            ),
        ],
    )
    def test_a_valid_table_is_read_as_written_and_every_absent_key_is_none(
        self, text: str, expected: dict[str, object]
    ) -> None:
        """A valid table's keys are returned as written, and every key it does not state is absent.

        Args:
            text: The file's content, one table.
            expected: Each field the reader returns.
        """
        config = self.read(text)

        assert config is not None, "a tracked valid file was read as no file"
        found = {"prepare": config.prepare, "system": config.system, "product_code": config.product_code}
        assert found == expected, f"the fields were {found!r}, expected {expected!r}"

    @pytest.mark.parametrize(
        "untracked",
        [
            pytest.param(False, id="no-file"),
            pytest.param(True, id="an-untracked-file"),
        ],
    )
    def test_no_tracked_file_is_no_configuration(self, untracked: bool) -> None:
        """Without a tracked `wise-ci.toml` the reader returns None, whatever the working tree holds.

        Args:
            untracked: Whether a valid but untracked file lies at the root.
        """
        if untracked:
            self.repo.seed({"wise-ci.toml": Untracked('[environment]\nprepare = ["just"]\n')})

        config = _config.read(self.repo.root)

        assert config is None, f"read returned {config!r} with no tracked wise-ci.toml"

    def test_bytes_that_do_not_decode_are_refused(self) -> None:
        """A file that is not UTF-8 raises `ConfigError`."""
        message = self.refusal(b'[environment]\nprepare = ["\xff\xfe"]\n')

        assert message, "the refusal carried no message"

    def test_toml_that_does_not_parse_is_refused_naming_the_line(self) -> None:
        """TOML that does not parse raises `ConfigError` naming the line of the fault."""
        message = self.refusal("[environment]\n\nprepare ==\n")

        assert re.search(r"\bline 3\b", message), f"the message did not name line 3: {message!r}"

    @pytest.mark.parametrize(
        ("text", "key"),
        [
            pytest.param("bogus = 1\n", "bogus", id="top-level"),
            pytest.param('[environment]\nprepare = ["just"]\nbogus = 1\n', "bogus", id="environment"),
            pytest.param('[tests]\nsystem = ["a"]\nbogus = 1\n', "bogus", id="tests"),
        ],
    )
    def test_an_unknown_key_is_refused_naming_it(self, text: str, key: str) -> None:
        """An unknown key at the top level, in `[environment]` or in `[tests]` raises `ConfigError` naming the key.

        Args:
            text: The file's content.
            key: The unknown key.
        """
        message = self.refusal(text)

        assert key in message, f"the message did not name {key}: {message!r}"

    @pytest.mark.parametrize(
        ("text", "key"),
        [
            pytest.param('[environment]\nprepare = "just build"\n', "prepare", id="prepare-a-string"),
            pytest.param("[environment]\nprepare = [1]\n", "prepare", id="prepare-a-list-of-numbers"),
            pytest.param('[tests]\nsystem = "tests"\n', "system", id="system-a-string"),
            pytest.param('[tests]\nproduct-code = "wisebench"\n', "product-code", id="product-code-a-string"),
            pytest.param("[tests]\nproduct-code = [1]\n", "product-code", id="product-code-a-list-of-numbers"),
            pytest.param("environment = 1\n", "environment", id="environment-an-integer"),
            pytest.param("tests = 1\n", "tests", id="tests-an-integer"),
        ],
    )
    def test_a_value_of_the_wrong_type_is_refused_naming_the_key(self, text: str, key: str) -> None:
        """A key of the wrong type, or a table given as a number, raises `ConfigError` naming the key.

        Args:
            text: The file's content.
            key: The key or table at fault.
        """
        message = self.refusal(text)

        assert key in message, f"the message did not name {key}: {message!r}"

    def test_an_empty_prepare_is_refused_naming_the_key(self) -> None:
        """An empty `prepare` list raises `ConfigError` naming `prepare`."""
        message = self.refusal("[environment]\nprepare = []\n")

        assert "prepare" in message, f"the message did not name prepare: {message!r}"

    def test_an_empty_system_list_is_valid_and_states_no_system_tier(self) -> None:
        """`[tests] system = []` is read as an empty tuple, not as absent."""
        config = self.read("[tests]\nsystem = []\n")

        assert config is not None, "a tracked valid file was read as no file"
        assert config.system == (), f"system was {config.system!r}"

    @pytest.mark.parametrize(
        ("text", "expected"),
        [
            pytest.param(
                '[tests]\nsystem = ["tests/system"]\nproduct-code = ["wisebench/fixtures", "a.py"]\n',
                ("wisebench/fixtures", "a.py"),
                id="stated-beside-system",
            ),
            pytest.param('[tests]\nsystem = ["tests/system"]\n', (), id="absent-is-empty"),
        ],
    )
    def test_product_code_is_the_stated_locations_in_order_or_empty(self, text: str, expected: tuple[str, ...]) -> None:
        """`[tests] product-code` is returned as written, and as an empty tuple when not stated.

        Args:
            text: The file's content.
            expected: The `product_code` field.
        """
        config = self.read(text)

        assert config is not None, "a tracked valid file was read as no file"
        assert config.product_code == expected, f"product_code was {config.product_code!r}"


class TestLoad:
    """`_config.load`: the reader every check calls, over a committed fixture repository."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build the committed fixture repository.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        self.repo.commit()

    def test_an_invalid_file_ends_the_check_not_judged_with_the_one_line(
        self, capsys: pytest.CaptureFixture[str]
    ) -> None:
        """An invalid file exits `NOT_JUDGED`, printing one line on standard error under the check's name.

        Args:
            capsys: Captures what `load` prints.
        """
        self.repo.seed({"wise-ci.toml": "bogus = 1\n"})

        with pytest.raises(SystemExit) as ended:
            _config.load(self.repo.root, "probe")

        captured = capsys.readouterr()
        assert ended.value.code == Verdict.NOT_JUDGED, f"the exit status was {ended.value.code!r}"
        assert captured.err == "probe: wise-ci.toml is not valid; its row in the table names the cause\n", (
            f"standard error was {captured.err!r}"
        )

    @pytest.mark.parametrize(
        "text",
        [
            pytest.param('[tests]\nsystem = ["tests/system"]\n', id="a-valid-file"),
            pytest.param(None, id="no-file"),
        ],
    )
    def test_a_file_that_is_valid_or_absent_is_what_read_returns(self, text: str | None) -> None:
        """`load` returns exactly what `read` returns for a valid file and for none.

        Args:
            text: The file's content, or None for no file.
        """
        if text is not None:
            self.repo.seed({"wise-ci.toml": text})

        loaded = _config.load(self.repo.root, "probe")

        assert loaded == _config.read(self.repo.root), f"load returned {loaded!r}"
