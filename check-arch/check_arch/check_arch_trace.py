"""The trace stage: the architecture model and the requirements tree name each other completely.

The README's § The trace half states the rules. Tags to tree: every requirement identifier tagged in
the model resolves to an accepted, active item. Tree to tags: every accepted, active item in an
obliging tier (`SYS`, `SRS`) is tagged somewhere in the model; `TST` is outside the population.

A tag counts on four subject kinds: the logical model's elements and relationships, and the
deployment model's, which the export keeps separate. A tag on a view is not read.

Only the three built-in tier directories are read, so there is no arm for a tier that is neither
obliging nor verification.
"""

import json
import os
import re
import sys
import tempfile
from collections.abc import Mapping
from pathlib import Path
from typing import NamedTuple

import yaml

from .likec4 import run, validate

_UID = re.compile(r"^(?:SYS|SRS|TST)\d{3}$")
# Matched case-insensitively so a mis-cased identifier is reported rather than skipped.
_UID_ANY_CASE = re.compile(_UID.pattern, re.IGNORECASE)

_OBLIGING_TIERS = ("SYS", "SRS")
_VERIFICATION_TIERS = ("TST",)
_STATUSES = ("accepted", "proposed")
_TIERS = _OBLIGING_TIERS + _VERIFICATION_TIERS


class Item(NamedTuple):
    """One requirement item; `tier` is the upper-cased directory name."""

    tier: str
    uid: str
    active: bool
    status: str
    header: str


class Tree(NamedTuple):
    """The requirements tree; `tiers` holds the upper-cased names of the tier directories that exist."""

    tiers: frozenset[str]
    items: tuple[Item, ...]


class Model(NamedTuple):
    """What the export says about tags; `applied` maps a tag to `"<kind> '<title or key>'"` strings."""

    element_count: int
    declared: frozenset[str]
    applied: dict[str, list[str]]
    subject_count: int
    tagged_subject_count: int


def _fail(message: str) -> int:
    print(f"check-arch: {message}", file=sys.stderr)
    return 1


def _item_files(folder: Path) -> list[Path]:
    """The sorted `*.yml` and `*.yaml` files under `folder`, minus dot-stems and embedded documents."""
    paths = []
    for directory, subdirectories, names in os.walk(folder):
        subdirectories[:] = sorted(
            name for name in subdirectories if not (Path(directory) / name / ".doorstop.yml").exists()
        )
        paths.extend(
            Path(directory) / name
            for name in sorted(names)
            if Path(name).suffix in (".yml", ".yaml") and not name.startswith(".")
        )
    return paths


def read_tree(requirements: Path) -> Tree:
    """Read the items under `requirements/{sys,srs,tst}` from their YAML files.

    Reads `*.yml` and `*.yaml` files at any depth under each tier directory, skipping dot-stems and
    any subdirectory holding its own `.doorstop.yml` (an embedded document); the id is the file stem
    and the tier is the top-level directory. An absent `status` reads as `unset`, an absent `active`
    as true, an absent `header` as empty.

    Args:
        requirements: The `docs/requirements` directory.

    Returns:
        The tree. An unreadable file or a non-bool `active` exits through `sys.exit`.
    """
    tiers = set()
    items = []
    for tier in _TIERS:
        folder = requirements / tier.lower()
        if not folder.is_dir():
            continue
        tiers.add(tier)
        for path in _item_files(folder):
            shown = Path(os.path.relpath(path)).as_posix()
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
            except yaml.YAMLError:
                sys.exit(f"check-arch: {shown}: not valid YAML")
            if not isinstance(data, dict):
                sys.exit(f"check-arch: {shown}: not a YAML mapping")
            active = data.get("active", True)
            if not isinstance(active, bool):
                sys.exit(f"check-arch: {shown}: active is not true or false")
            items.append(
                Item(
                    tier,
                    path.stem,
                    active,
                    str(data.get("status") or "").strip() or "unset",
                    str(data.get("header") or "").strip(),
                )
            )
    return Tree(frozenset(tiers), tuple(items))


def read_model(export: Mapping) -> Model:
    """Read the tags and subjects from a LikeC4 `export json` document.

    Args:
        export: The parsed export.
    """
    elements = export.get("elements") or {}
    relations = export.get("relations") or {}
    deployments = export.get("deployments") or {}
    declared = (export.get("specification") or {}).get("tags") or {}
    groups = (
        ("element", elements),
        ("relationship", relations),
        ("deployment element", deployments.get("elements") or {}),
        ("deployment relationship", deployments.get("relations") or {}),
    )

    applied: dict[str, list[str]] = {}
    tagged_subjects = set()
    for kind, group in groups:
        for key, body in group.items():
            for tag in body.get("tags") or []:
                applied.setdefault(tag, []).append(f"{kind} {body.get('title') or key!r}")
                tagged_subjects.add((kind, key))

    return Model(
        element_count=len(elements),
        declared=frozenset(declared),
        applied=applied,
        subject_count=sum(len(group) for _, group in groups),
        tagged_subject_count=len(tagged_subjects),
    )


def judge(model: Model, tree: Tree) -> int:
    """Judge the model against the tree; print the verdict.

    Five guards each print their message to stderr and return 1 on the spot. Otherwise the tag
    problems, the items this rule cannot place and the unbound items are reported in full on stderr,
    returning 1 if any; else two success lines go to stdout.

    Args:
        model: What the export says about tags.
        tree: The requirements tree.

    Returns:
        0 when both directions hold, else 1.
    """
    if model.element_count == 0:
        return _fail("the export names no element, so nothing here judged the model")
    if not model.declared and not model.applied:
        return _fail(
            "the model names no requirement, so the architecture → requirements link is absent "
            "rather than holding"
        )
    if not tree.items:
        return _fail(
            "the requirements tree loaded no item from docs/requirements/{sys,srs,tst}, so "
            "nothing here judged a tag"
        )

    items = {item.uid: item for item in tree.items}
    problems = []
    for tag in sorted(model.declared | model.applied.keys()):
        where = "; ".join(model.applied.get(tag, []))
        if not _UID_ANY_CASE.match(tag):
            problems.append(
                f"{tag}: not a requirement identifier ({where or 'declared only'}). Every tag in "
                "this model carries one; a tag that carries something else is a decision, not an "
                "exemption to add here"
            )
        elif not _UID.match(tag):
            problems.append(f"{tag}: mis-cased — items are upper-case ({where or 'declared only'})")
        elif tag not in model.applied:
            problems.append(f"{tag}: declared and applied to nothing")
        elif tag not in items:
            problems.append(f"{tag}: no such item in the requirements tree ({where})")
        elif not items[tag].active:
            problems.append(f"{tag}: the item is retired ({where})")
        elif items[tag].status != "accepted":
            problems.append(f"{tag}: the item is {items[tag].status}, not accepted ({where})")

    if not tree.tiers.intersection(_OBLIGING_TIERS):
        return _fail("no document carries an obliging tier, so nothing here judged allocation")

    unbound = []
    unplaceable = []
    population = []
    proposed = retired = verification = 0
    for item in tree.items:
        if item.tier in _VERIFICATION_TIERS:
            verification += 1
        elif item.status not in _STATUSES:
            unplaceable.append(
                f"{item.uid}: status {item.status} is outside the vocabulary this rule reads, so "
                "whether it must bind is undecided rather than settled"
            )
        elif item.status != "accepted":
            proposed += 1
        elif not item.active:
            retired += 1
        else:
            population.append(item)
            if item.uid not in model.applied:
                unbound.append(item)

    if not population:
        return _fail("no item is accepted and active, so nothing here judged allocation")

    if problems:
        print(f"check-arch: {len(problems)} tag(s) do not resolve:", file=sys.stderr)
        for problem in problems:
            print("  " + problem, file=sys.stderr)
    if unplaceable:
        print(
            f"check-arch: {len(unplaceable)} item(s) this rule cannot place, leaving "
            f"{len(population)} in the population it judged:",
            file=sys.stderr,
        )
        for problem in unplaceable:
            print("  " + problem, file=sys.stderr)
    if unbound:
        print(
            f"check-arch: {len(unbound)} of {len(population)} accepted, active item(s) are "
            "tagged nowhere in the model:",
            file=sys.stderr,
        )
        for item in sorted(unbound, key=lambda item: item.uid):
            print(f"  {item.uid}: {item.header}", file=sys.stderr)
    if problems or unplaceable or unbound:
        return 1

    applications = sum(len(where) for where in model.applied.values())
    print(
        f"check-arch: architecture → requirements holds: {applications} tag application(s) on "
        f"{model.tagged_subject_count} of {model.subject_count} element(s) and relationship(s), "
        f"naming {len(model.declared | model.applied.keys())} accepted item(s).",
        flush=True,
    )
    print(
        f"check-arch: requirements → architecture holds: all {len(population)} accepted, active "
        f"item(s) in an obliging tier are tagged, of {len(tree.items)} item(s) in the tree — "
        f"{proposed} proposed, {retired} retired and {verification} verification item(s) are "
        "outside the population.",
        flush=True,
    )
    return 0


def main(root: Path) -> int:
    """Run the trace stage over the repository at `root`; return 0 when it passes, else 1."""
    model = root / "docs" / "architecture" / "model"
    if not validate(model):
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "model.json"
        run("export", "json", str(model), "-o", str(out))
        export = json.loads(out.read_text(encoding="utf-8"))
    return judge(read_model(export), read_tree(root / "docs" / "requirements"))
