"""Specifies `check_arch_trace.read_tree`, the requirements-tree reader (check-arch/README.md): plain
YAML files and top-level keys under docs/requirements/{sys,srs,tst}, no Doorstop.

Pure: temporary directories only, no node and no git.
"""

from pathlib import Path

import arch_repo
import pytest

from check_arch import check_arch_trace as trace


def by_uid(tree: trace.Tree) -> dict[str, trace.Item]:
    """The tree's items keyed by identifier."""
    return {item.uid: item for item in tree.items}


class TestReadTree:
    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path, monkeypatch: pytest.MonkeyPatch):
        monkeypatch.chdir(tmp_path)
        self.root = tmp_path
        self.requirements = tmp_path / "docs" / "requirements"

    def write_item(self, tier: str, uid: str, **kwargs: object) -> Path:
        """Write an item file under the tree and return its path."""
        return arch_repo.write_item(self.root, tier, uid, **kwargs)

    def write_text(self, relative: str, text: str) -> None:
        """Write `text` to `relative` under the requirements directory, creating its directory."""
        path = self.requirements / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text)

    def read_tree(self) -> trace.Tree:
        """Read the tree rooted at the requirements directory."""
        return trace.read_tree(self.requirements)

    def exit_message_of_read_tree(self) -> object:
        """The message `read_tree` exits with; fails the test when it does not exit."""
        with pytest.raises(SystemExit) as raised:
            self.read_tree()
        return raised.value.code

    def test_an_item_reads_as_its_tier_uid_active_status_and_header(self):
        self.write_item("sys", "SYS001", status="accepted", header="  The head ")

        tree = self.read_tree()

        assert tree.items == (trace.Item("SYS", "SYS001", True, "accepted", "The head"),), f"read {tree.items!r}"

    def test_the_tier_comes_from_the_directory_in_upper_case(self):
        self.write_item("sys", "SYS001")
        self.write_item("srs", "SRS001")
        self.write_item("tst", "TST001")

        items = by_uid(self.read_tree())

        assert {uid: item.tier for uid, item in items.items()} == {
            "SYS001": "SYS",
            "SRS001": "SRS",
            "TST001": "TST",
        }, f"tiers read as {items!r}"

    def test_empty_tier_directories_read_no_item(self):
        (self.requirements / "sys").mkdir(parents=True)
        (self.requirements / "srs").mkdir()
        (self.requirements / "other").mkdir()

        tree = self.read_tree()

        assert tree.items == (), f"read {tree.items!r} from empty directories"

    def test_a_missing_tst_directory_is_not_an_error(self):
        self.write_item("sys", "SYS001")
        self.write_item("srs", "SRS001")

        tree = self.read_tree()

        assert sorted(by_uid(tree)) == ["SRS001", "SYS001"], f"read {tree.items!r}"

    def test_yml_and_yaml_files_are_both_read_with_the_stem_as_the_id(self):
        self.write_item("sys", "SYS001")
        self.write_text("sys/SYS002.yaml", "active: true\nstatus: proposed\n")

        items = by_uid(self.read_tree())

        assert sorted(items) == ["SYS001", "SYS002"], f"read ids {sorted(items)!r}"
        assert items["SYS002"].status == "proposed", f"read {items['SYS002']!r}"

    @pytest.mark.parametrize("suffix", [".YML", ".YAML", ".Yml"])
    def test_an_upper_case_suffix_is_read_and_its_untagged_item_is_reported_unbound(
        self, suffix: str, capsys: pytest.CaptureFixture[str]
    ):
        self.write_item("sys", "SYS001")
        self.write_item("srs", "SRS001")
        self.write_text(f"sys/SYS002{suffix}", 'active: true\nstatus: accepted\nheader: "upper-case suffix"\n')

        tree = self.read_tree()

        assert "SYS002" in by_uid(tree), f"read ids {sorted(by_uid(tree))!r}"
        model = trace.Model(
            element_count=1,
            declared=frozenset({"SYS001", "SRS001"}),
            applied={"SYS001": ["element 'A'"], "SRS001": ["relationship 'uses'"]},
            subject_count=2,
            tagged_subject_count=2,
            links=(),
        )
        code = trace.judge(model, tree)
        err = capsys.readouterr().err
        assert code == 1, f"returned {code}, expected 1"
        assert "  SYS002: upper-case suffix\n" in err, f"stderr {err!r}"

    def test_a_dot_stem_file_is_skipped_unread(self):
        self.write_item("sys", "SYS001")
        self.write_text("sys/.doorstop.yml", "- not\n- a mapping\n")

        tree = self.read_tree()

        assert [item.uid for item in tree.items] == ["SYS001"], f"read {tree.items!r}"

    def test_a_file_that_is_not_yaml_is_not_read(self):
        self.write_item("sys", "SYS001")
        self.write_text("sys/notes.md", "- not\n- a mapping\n")
        self.write_text("sys/.gitkeep", "")

        tree = self.read_tree()

        assert [item.uid for item in tree.items] == ["SYS001"], f"read {tree.items!r}"

    def test_an_item_in_a_subdirectory_is_read_with_the_tier_of_its_top_level_directory(
        self,
    ):
        self.write_text("sys/sub/SYS009.yml", "active: true\nstatus: accepted\n")

        tree = self.read_tree()

        assert tree.items == (trace.Item("SYS", "SYS009", True, "accepted", ""),), f"read {tree.items!r}"

    def test_a_subdirectory_holding_its_own_doorstop_document_is_not_read(self):
        self.write_item("sys", "SYS001")
        self.write_text("sys/sub/.doorstop.yml", "settings: {}\n")
        self.write_text("sys/sub/SYS010.yml", "active: true\nstatus: accepted\n")

        tree = self.read_tree()

        assert [item.uid for item in tree.items] == ["SYS001"], f"read {tree.items!r}"

    def test_a_missing_status_reads_as_unset(self):
        self.write_text("sys/SYS001.yml", "active: true\n")

        status = by_uid(self.read_tree())["SYS001"].status

        assert status == "unset", f"a file with no status read as {status!r}"

    def test_an_empty_status_reads_as_unset_and_a_status_is_stripped(self):
        self.write_item("sys", "SYS001", status="")
        self.write_item("sys", "SYS002", status=" accepted ")

        items = by_uid(self.read_tree())

        assert items["SYS001"].status == "unset", f"read {items['SYS001']!r}"
        assert items["SYS002"].status == "accepted", f"read {items['SYS002']!r}"

    def test_a_missing_active_reads_as_active(self):
        self.write_text("sys/SYS001.yml", "status: accepted\n")

        active = by_uid(self.read_tree())["SYS001"].active

        assert active is True, f"a file with no active key read as active={active!r}"

    def test_active_false_reads_as_retired(self):
        self.write_item("sys", "SYS001", active=False)

        active = by_uid(self.read_tree())["SYS001"].active

        assert active is False, f"a file with active: false read as active={active!r}"

    def test_a_missing_header_reads_as_empty(self):
        self.write_item("sys", "SYS001")

        header = by_uid(self.read_tree())["SYS001"].header

        assert header == "", f"a file with no header read as header={header!r}"

    @pytest.mark.parametrize("active", ['"yes"', "1", "0"])
    def test_a_non_bool_active_exits_naming_the_file(self, active: str):
        self.write_text("sys/SYS001.yml", f"active: {active}\nstatus: accepted\n")

        message = self.exit_message_of_read_tree()

        assert message == ("check-arch: docs/requirements/sys/SYS001.yml: active is not true or false"), (
            f"exited with {message!r}"
        )

    def test_an_unparseable_file_exits_naming_the_file(self):
        self.write_text("srs/SRS001.yml", "key: [unclosed\n")

        message = self.exit_message_of_read_tree()

        assert message == "check-arch: docs/requirements/srs/SRS001.yml: not valid YAML", f"exited with {message!r}"

    @pytest.mark.parametrize("text", ["", "- a\n- list\n", "just a string\n"])
    def test_an_empty_or_non_mapping_file_exits_naming_the_file(self, text: str):
        self.write_text("tst/TST001.yml", text)

        message = self.exit_message_of_read_tree()

        assert message == "check-arch: docs/requirements/tst/TST001.yml: not a YAML mapping", f"exited with {message!r}"
