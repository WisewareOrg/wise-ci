"""Specifies the reader of `wise-ci.toml`: what it returns and what it refuses."""

import re
from pathlib import Path

import pytest

from wise_ci import _config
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

    def test_a_valid_environment_table_is_read_as_written(self) -> None:
        """An `[environment]` table's `prepare` is returned as the tuple written."""
        config = self.read('[environment]\nprepare = ["just", "build"]\n')

        assert config is not None, "a tracked valid file was read as no file"
        assert config.prepare == ("just", "build"), f"prepare was {config.prepare!r}"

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
        ],
    )
    def test_an_unknown_key_is_refused_naming_it(self, text: str, key: str) -> None:
        """An unknown key at the top level or in `[environment]` raises `ConfigError` naming the key.

        Args:
            text: The file's content.
            key: The unknown key.
        """
        message = self.refusal(text)

        assert key in message, f"the message did not name {key}: {message!r}"

    @pytest.mark.parametrize(
        "prepare",
        [
            pytest.param('"just build"', id="a-string"),
            pytest.param("[1]", id="a-list-of-numbers"),
        ],
    )
    def test_a_prepare_of_the_wrong_type_is_refused_naming_the_key(self, prepare: str) -> None:
        """A `prepare` that is not a list of strings raises `ConfigError` naming `prepare`.

        Args:
            prepare: The TOML value given to `prepare`.
        """
        message = self.refusal(f"[environment]\nprepare = {prepare}\n")

        assert "prepare" in message, f"the message did not name prepare: {message!r}"

    def test_a_table_given_as_a_value_is_refused_naming_the_key(self) -> None:
        """An `environment` given as a number rather than a table raises `ConfigError` naming `environment`."""
        message = self.refusal("environment = 1\n")

        assert "environment" in message, f"the message did not name environment: {message!r}"

    def test_an_empty_prepare_is_refused_naming_the_key(self) -> None:
        """An empty `prepare` list raises `ConfigError` naming `prepare`."""
        message = self.refusal("[environment]\nprepare = []\n")

        assert "prepare" in message, f"the message did not name prepare: {message!r}"
