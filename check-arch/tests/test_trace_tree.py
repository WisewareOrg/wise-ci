"""Specifies `check_arch_trace.read_tree`, the requirements-tree reader (check-arch/README.md): plain
YAML files and top-level keys under docs/requirements/{sys,srs,tst}, no Doorstop.

Pure: temporary directories only, no node and no git.
"""

from pathlib import Path

import arch_repo
import pytest

from check_arch import check_arch_trace as trace


def by_uid(tree: trace.Tree) -> dict[str, trace.Item]:
    return {item.uid: item for item in tree.items}


@pytest.fixture
def requirements(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> Path:
    """The requirements directory of a tree rooted at the working directory."""
    monkeypatch.chdir(tmp_path)
    return tmp_path / "docs" / "requirements"


class TestReadTree:
    def test_an_item_reads_as_its_tier_uid_active_status_and_header(
        self, tmp_path: Path, requirements: Path
    ):
        arch_repo.write_item(tmp_path, "sys", "SYS001", status="accepted", header="  The head ")

        tree = trace.read_tree(requirements)

        assert tree.items == (trace.Item("SYS", "SYS001", True, "accepted", "The head"),), (
            f"read {tree.items!r}"
        )

    def test_the_tier_comes_from_the_directory_in_upper_case(
        self, tmp_path: Path, requirements: Path
    ):
        arch_repo.write_item(tmp_path, "sys", "SYS001")
        arch_repo.write_item(tmp_path, "srs", "SRS001")
        arch_repo.write_item(tmp_path, "tst", "TST001")

        items = by_uid(trace.read_tree(requirements))

        assert {uid: item.tier for uid, item in items.items()} == {
            "SYS001": "SYS",
            "SRS001": "SRS",
            "TST001": "TST",
        }, f"tiers read as {items!r}"

    def test_the_tiers_are_those_whose_directories_exist_even_when_empty(
        self, tmp_path: Path, requirements: Path
    ):
        (requirements / "sys").mkdir(parents=True)
        (requirements / "srs").mkdir()
        (requirements / "other").mkdir()

        tree = trace.read_tree(requirements)

        assert tree.tiers == frozenset({"SYS", "SRS"}), f"tiers read as {set(tree.tiers)!r}"
        assert tree.items == (), f"read {tree.items!r} from empty directories"

    def test_a_missing_tst_directory_is_not_an_error(self, tmp_path: Path, requirements: Path):
        arch_repo.write_item(tmp_path, "sys", "SYS001")
        arch_repo.write_item(tmp_path, "srs", "SRS001")

        tree = trace.read_tree(requirements)

        assert tree.tiers == frozenset({"SYS", "SRS"}), f"tiers read as {set(tree.tiers)!r}"
        assert sorted(by_uid(tree)) == ["SRS001", "SYS001"], f"read {tree.items!r}"

    def test_yml_and_yaml_files_are_both_read_with_the_stem_as_the_id(
        self, tmp_path: Path, requirements: Path
    ):
        arch_repo.write_item(tmp_path, "sys", "SYS001")
        (requirements / "sys" / "SYS002.yaml").write_text("active: true\nstatus: proposed\n")

        items = by_uid(trace.read_tree(requirements))

        assert sorted(items) == ["SYS001", "SYS002"], f"read ids {sorted(items)!r}"
        assert items["SYS002"].status == "proposed", f"read {items['SYS002']!r}"

    def test_a_dot_stem_file_is_skipped_unread(self, tmp_path: Path, requirements: Path):
        arch_repo.write_item(tmp_path, "sys", "SYS001")
        (requirements / "sys" / ".doorstop.yml").write_text("- not\n- a mapping\n")

        tree = trace.read_tree(requirements)

        assert [item.uid for item in tree.items] == ["SYS001"], f"read {tree.items!r}"

    def test_a_missing_status_reads_as_unset(self, tmp_path: Path, requirements: Path):
        path = requirements / "sys" / "SYS001.yml"
        path.parent.mkdir(parents=True)
        path.write_text("active: true\n")

        assert by_uid(trace.read_tree(requirements))["SYS001"].status == "unset"

    def test_an_empty_status_reads_as_unset_and_a_status_is_stripped(
        self, tmp_path: Path, requirements: Path
    ):
        arch_repo.write_item(tmp_path, "sys", "SYS001", status="")
        arch_repo.write_item(tmp_path, "sys", "SYS002", status=" accepted ")

        items = by_uid(trace.read_tree(requirements))

        assert items["SYS001"].status == "unset", f"read {items['SYS001']!r}"
        assert items["SYS002"].status == "accepted", f"read {items['SYS002']!r}"

    def test_a_missing_active_reads_as_active(self, tmp_path: Path, requirements: Path):
        path = requirements / "sys" / "SYS001.yml"
        path.parent.mkdir(parents=True)
        path.write_text("status: accepted\n")

        assert by_uid(trace.read_tree(requirements))["SYS001"].active is True

    def test_active_false_reads_as_retired(self, tmp_path: Path, requirements: Path):
        arch_repo.write_item(tmp_path, "sys", "SYS001", active=False)

        assert by_uid(trace.read_tree(requirements))["SYS001"].active is False

    def test_a_missing_header_reads_as_empty(self, tmp_path: Path, requirements: Path):
        arch_repo.write_item(tmp_path, "sys", "SYS001")

        assert by_uid(trace.read_tree(requirements))["SYS001"].header == ""

    @pytest.mark.parametrize("active", ['"yes"', "1", "0"])
    def test_a_non_bool_active_exits_naming_the_file(
        self, tmp_path: Path, requirements: Path, active: str
    ):
        path = requirements / "sys" / "SYS001.yml"
        path.parent.mkdir(parents=True)
        path.write_text(f"active: {active}\nstatus: accepted\n")

        with pytest.raises(SystemExit) as raised:
            trace.read_tree(requirements)

        assert raised.value.code == (
            "check-arch: docs/requirements/sys/SYS001.yml: active is not true or false"
        ), f"exited with {raised.value.code!r}"

    def test_an_unparseable_file_exits_naming_the_file(self, tmp_path: Path, requirements: Path):
        path = requirements / "srs" / "SRS001.yml"
        path.parent.mkdir(parents=True)
        path.write_text("key: [unclosed\n")

        with pytest.raises(SystemExit) as raised:
            trace.read_tree(requirements)

        assert raised.value.code == "check-arch: docs/requirements/srs/SRS001.yml: not valid YAML", (
            f"exited with {raised.value.code!r}"
        )

    @pytest.mark.parametrize("text", ["", "- a\n- list\n", "just a string\n"])
    def test_an_empty_or_non_mapping_file_exits_naming_the_file(
        self, tmp_path: Path, requirements: Path, text: str
    ):
        path = requirements / "tst" / "TST001.yml"
        path.parent.mkdir(parents=True)
        path.write_text(text)

        with pytest.raises(SystemExit) as raised:
            trace.read_tree(requirements)

        assert raised.value.code == "check-arch: docs/requirements/tst/TST001.yml: not a YAML mapping", (
            f"exited with {raised.value.code!r}"
        )
