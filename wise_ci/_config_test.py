"""Specifies the reader of `wise-ci.toml`: what it returns and what it refuses."""

import json
import re
from pathlib import Path

import pytest

from wise_ci import _config
from wise_ci._runner import Verdict
from wise_ci._testing.repo import FixtureRepo, Untracked

RECORD_ID = "GHSA-xvch-5gv4-984h"
RECORD_REASON = "The vulnerable parser is reached only with trusted input from the build."

CPP_TABLE = (
    '[cpp]\ncompile-commands = ["build/compile_commands.json"]\n'
    'test = ["cmake", "--workflow", "--preset", "coverage"]\njunit = "build/junit.xml"\n'
)


def record_text(**fields: str | int | None) -> str:
    """Write one `[[audit.not-exploitable]]` entry, valid unless a field is overridden or given as None.

    Args:
        **fields: Fields that replace the valid ones; a field whose value is None is left out.

    Returns:
        The entry's TOML text.
    """
    valid: dict[str, str | int | None] = {
        "ecosystem": "PyPI",
        "id": RECORD_ID,
        "package": "example",
        "reason": RECORD_REASON,
    }
    merged = {**valid, **fields}
    lines = [f"{key} = {json.dumps(value)}\n" for key, value in merged.items() if value is not None]
    return "[[audit.not-exploitable]]\n" + "".join(lines)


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
                {
                    "prepare": ("just", "build"),
                    "system": None,
                    "product_code": (),
                    "not_exploitable": (),
                    "cpp_compile_commands": None,
                    "cpp_test": None,
                    "cpp_junit": None,
                },
                id="environment",
            ),
            pytest.param(
                '[tests]\nsystem = ["tests/system"]\nproduct-code = ["wisebench/fixtures"]\n',
                {
                    "prepare": None,
                    "system": ("tests/system",),
                    "product_code": ("wisebench/fixtures",),
                    "not_exploitable": (),
                    "cpp_compile_commands": None,
                    "cpp_test": None,
                    "cpp_junit": None,
                },
                id="tests",
            ),
            pytest.param(
                record_text(),
                {
                    "prepare": None,
                    "system": None,
                    "product_code": (),
                    "not_exploitable": (("PyPI", RECORD_ID, "example", RECORD_REASON),),
                    "cpp_compile_commands": None,
                    "cpp_test": None,
                    "cpp_junit": None,
                },
                id="audit-record",
            ),
            pytest.param(
                CPP_TABLE,
                {
                    "prepare": None,
                    "system": None,
                    "product_code": (),
                    "not_exploitable": (),
                    "cpp_compile_commands": ("build/compile_commands.json",),
                    "cpp_test": ("cmake", "--workflow", "--preset", "coverage"),
                    "cpp_junit": "build/junit.xml",
                },
                id="cpp",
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
        found = {
            "prepare": config.prepare,
            "system": config.system,
            "product_code": config.product_code,
            "not_exploitable": config.not_exploitable,
            "cpp_compile_commands": config.cpp_compile_commands,
            "cpp_test": config.cpp_test,
            "cpp_junit": config.cpp_junit,
        }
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
            pytest.param(record_text(bogus=1), "bogus", id="record"),
            pytest.param('[cpp]\ncompile-commands = ["a"]\nbogus = 1\n', "bogus", id="cpp"),
        ],
    )
    def test_an_unknown_key_is_refused_naming_it(self, text: str, key: str) -> None:
        """An unknown key at the top level, in `[environment]`, `[tests]`, a record or `[cpp]` raises `ConfigError` naming it.

        Args:
            text: The file's content.
            key: The unknown key.
        """
        message = self.refusal(text)

        assert re.search(rf"(?<![\w-]){re.escape(key)}(?![\w-])", message), (
            f"the message did not name {key}: {message!r}"
        )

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
            pytest.param(record_text(id=5), "id", id="record-id-an-integer"),
            pytest.param("audit = 1\n", "audit", id="audit-an-integer"),
            pytest.param("cpp = 1\n", "cpp", id="cpp-an-integer"),
            pytest.param('[cpp]\ncompile-commands = "x"\n', "compile-commands", id="compile-commands-a-string"),
            pytest.param('[cpp]\ntest = "make"\n', "test", id="test-a-string"),
            pytest.param('[cpp]\njunit = ["x"]\n', "junit", id="junit-a-list"),
            pytest.param("[audit]\nnot-exploitable = 1\n", "not-exploitable", id="records-not-a-list"),
            pytest.param("[audit]\nnot-exploitable = [1]\n", "not-exploitable", id="records-a-list-of-numbers"),
        ],
    )
    def test_a_value_of_the_wrong_type_is_refused_naming_the_key(self, text: str, key: str) -> None:
        """A key of the wrong type, or a table given as a number, raises `ConfigError` naming the key.

        Args:
            text: The file's content.
            key: The key or table at fault.
        """
        message = self.refusal(text)

        assert re.search(rf"(?<![\w-]){re.escape(key)}(?![\w-])", message), (
            f"the message did not name {key}: {message!r}"
        )

    @pytest.mark.parametrize("field", ["ecosystem", "id", "package", "reason"])
    def test_a_record_missing_a_field_is_refused_naming_the_field(self, field: str) -> None:
        """A `[[audit.not-exploitable]]` entry without one of its four fields raises `ConfigError` naming it.

        Args:
            field: The field the entry lacks.
        """
        message = self.refusal(record_text(**{field: None}))

        assert re.search(rf"(?<![\w-]){field}(?![\w-])", message), f"the message did not name {field}: {message!r}"

    @pytest.mark.parametrize(
        ("value", "member"),
        [
            pytest.param("PyPI", "PYPI", id="pypi"),
            pytest.param("Go", "GO", id="go"),
            pytest.param("GIT", "GIT", id="git"),
        ],
    )
    def test_each_ecosystem_value_is_read_as_its_member(self, value: str, member: str) -> None:
        """A record's `ecosystem` is returned as the closed set's member that the value spells.

        Args:
            value: The value as written in the file.
            member: The name of the member it must read as.
        """
        config = self.read(record_text(ecosystem=value))

        assert config is not None, "a tracked valid file was read as no file"
        found = [record.ecosystem for record in config.not_exploitable]
        expected = _config.Ecosystem[member]
        assert found == [expected], f"the ecosystem was read as {found!r}, expected {expected!r}"
        assert all(isinstance(ecosystem, _config.Ecosystem) for ecosystem in found), f"not members: {found!r}"

    @pytest.mark.parametrize("value", ["crates.io", "pypi"])
    def test_an_ecosystem_outside_the_closed_set_is_refused_naming_the_value(self, value: str) -> None:
        """A value that is not exactly a member's, however close, raises `ConfigError` naming the value.

        Args:
            value: The value written as the record's `ecosystem`.
        """
        message = self.refusal(record_text(ecosystem=value))

        assert value in message, f"the message did not name {value}: {message!r}"

    def test_an_empty_prepare_is_refused_naming_the_key(self) -> None:
        """An empty `prepare` list raises `ConfigError` naming `prepare`."""
        message = self.refusal("[environment]\nprepare = []\n")

        assert "prepare" in message, f"the message did not name prepare: {message!r}"

    @pytest.mark.parametrize("key", ["test", "compile-commands"])
    def test_an_empty_cpp_list_is_refused_naming_the_key(self, key: str) -> None:
        """An empty `[cpp] test` or `[cpp] compile-commands` list raises `ConfigError` naming the key.

        Args:
            key: The `[cpp]` key stated as an empty list.
        """
        message = self.refusal(f"[cpp]\n{key} = []\n")

        assert re.search(rf"(?<![\w-]){re.escape(key)}(?![\w-])", message), (
            f"the message did not name {key}: {message!r}"
        )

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
