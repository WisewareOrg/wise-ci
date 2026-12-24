"""A Doorstop requirements tree in the consumers' shape, and the builders that grow it; never shipped.

The tree holds three documents and one reviewed, accepted item per tier, every stamp written by the real `doorstop`
CLI's `clear` and `review` commands.
"""

import sys
from pathlib import Path

import yaml

from wise_ci._testing.repo import FixtureRepo

DOORSTOP = str(Path(sys.executable).with_name("doorstop"))

REQUIREMENTS = "docs/requirements"
SYS_UID = "SYS001"
SRS_UID = "SRS001"

_SETTINGS = {"digits": 3, "itemformat": "yaml", "sep": ""}
_ATTRIBUTES = {
    "defaults": {
        "status": "proposed",
        "verification-method": "",
        "verification-justification": "",
        "rationale": "",
    },
    "reviewed": ["rationale", "verification-method", "verification-justification"],
}
_TST_EXTENSIONS = {"item_sha_required": True, "item_validator": ".req_sha_item_validator.py"}
_SHIM = (
    '"""The item validator Doorstop loads."""\n\n'
    "from wise_ci.reqs.req_sha_item_validator import item_validator\n\n"
    '__all__ = ["item_validator"]\n'
)
_SHIM_TEST = (
    '"""The shim loads the shared item validator."""\n\n'
    "from pathlib import Path\n\n"
    "from doorstop.common import import_path_as_module\n"
    "from wise_ci.reqs import req_sha_item_validator\n\n\n"
    "def test_the_shim_loads_the_shared_item_validator() -> None:\n"
    '    """Doorstop\'s own loader gives the shim\'s `item_validator` as the shared one."""\n'
    '    module = import_path_as_module(Path(__file__).with_name(".req_sha_item_validator.py"))\n'
    "    assert module.item_validator is req_sha_item_validator.item_validator\n"
)


def add_document(repo: FixtureRepo, relpath: str, prefix: str, *, parent: str | None = None) -> Path:
    """Write `relpath/.doorstop.yml`; the document holds no items.

    Args:
        repo: The repository to write into.
        relpath: The document's path relative to the repository's root.
        prefix: The document's prefix.
        parent: The parent document's prefix, if any.

    Returns:
        The document's directory.
    """
    settings = dict(_SETTINGS, prefix=prefix)
    if parent:
        settings["parent"] = parent
    config: dict = {"settings": settings}
    if prefix == "TST":
        config["extensions"] = dict(_TST_EXTENSIONS)
        repo.write(f"{relpath}/.req_sha_item_validator.py", _SHIM)
        repo.write(f"{relpath}/req_sha_item_validator_test.py", _SHIM_TEST)
    config["attributes"] = _ATTRIBUTES
    repo.write(f"{relpath}/.doorstop.yml", yaml.safe_dump(config, sort_keys=False))
    return repo.root / relpath


def add_reviewed_item(
    repo: FixtureRepo,
    relpath: str,
    prefix: str,
    *,
    header: str,
    text: str,
    verification_method: str = "test",
    verification_justification: str = "",
    rationale: str = "",
    parent_uid: str | None = None,
) -> str:
    """Add one item to a document, fill and link it, and clear and review it.

    The item goes to the document at `relpath` (by its `prefix`); its fields are filled, it is linked to
    `parent_uid` if given, and it is cleared and reviewed so every stamp is Doorstop's own.

    Args:
        repo: The repository holding the document.
        relpath: The document's path relative to the repository's root.
        prefix: The document's prefix.
        header: The item's header.
        text: The item's text.
        verification_method: The item's `verification-method`.
        verification_justification: The item's `verification-justification`.
        rationale: The item's `rationale`.
        parent_uid: The UID of the item to link to, if any.

    Returns:
        The new item's UID.
    """
    document = repo.root / relpath
    before = {p.stem for p in document.glob("*.yml") if not p.stem.startswith(".")}
    repo.run(DOORSTOP, "add", prefix)
    uid = next(iter({p.stem for p in document.glob("*.yml") if not p.stem.startswith(".")} - before))

    item = f"{relpath}/{uid}.yml"
    data = yaml.safe_load((repo.root / item).read_text())
    data["header"] = header
    data["text"] = text
    data["status"] = "accepted"
    data["verification-method"] = verification_method
    data["verification-justification"] = verification_justification
    data["rationale"] = rationale
    repo.write(item, yaml.safe_dump(data, sort_keys=False))

    if parent_uid:
        repo.run(DOORSTOP, "link", uid, parent_uid)
        repo.run(DOORSTOP, "clear", uid)
    repo.run(DOORSTOP, "review", uid)
    repo.track(item)
    return uid


def build(repo: FixtureRepo) -> None:
    """Write the three-tier requirements tree, fully reviewed and cleared.

    The tree is built once: a second call, which the composer makes, finds it and writes nothing more.

    Args:
        repo: The repository to write into.
    """
    if (repo.root / REQUIREMENTS / "sys/.doorstop.yml").exists():
        return
    add_document(repo, f"{REQUIREMENTS}/sys", "SYS")
    add_document(repo, f"{REQUIREMENTS}/srs", "SRS", parent="SYS")
    add_document(repo, f"{REQUIREMENTS}/tst", "TST", parent="SRS")

    sys_uid = add_reviewed_item(
        repo,
        f"{REQUIREMENTS}/sys",
        "SYS",
        header="Sample system need",
        text="The system shall do the sample thing.",
        verification_justification="Settled by its children.",
        rationale="Exists to give the tree a reviewable SYS item.",
    )
    assert sys_uid == SYS_UID, f"the SYS item is {sys_uid}, not {SYS_UID}"
    srs_uid = add_reviewed_item(
        repo,
        f"{REQUIREMENTS}/srs",
        "SRS",
        header="Sample software requirement",
        text="The software shall do the sample thing.",
        verification_justification="Settled by its TST child.",
        # A correct citation, not SYS001's: the header-change case changes SYS001's header, which would turn a
        # citation of it into a header mismatch.
        rationale="Decomposed by TST001<!-- Sample verification -->, which is fine to name here.",
        parent_uid=sys_uid,
    )
    assert srs_uid == SRS_UID, f"the SRS item is {srs_uid}, not {SRS_UID}"
    add_reviewed_item(
        repo,
        f"{REQUIREMENTS}/tst",
        "TST",
        header="Sample verification",
        text="Asserts the sample thing happens.",
        verification_justification="Settles the sample obligation directly.",
        parent_uid=srs_uid,
    )
