"""The trace stage: the architecture model and the requirements tree name each other completely.

Each path link in the model also points to a real path inside the repository.

The README's § The trace half states the rules.
"""

import json
import os
import re
import sys
import tempfile
from collections.abc import Mapping, Sequence
from pathlib import Path
from typing import NamedTuple
from urllib.parse import urlparse
from urllib.request import url2pathname

import yaml

from wise_ci._runner import Verdict

from .likec4 import run, validate

NAME = __name__.split(".")[1]

_UID = re.compile(r"^(?:SYS|SRS|TST)\d{3}$")
# Matched case-insensitively so a mis-cased identifier is reported rather than skipped.
_UID_ANY_CASE = re.compile(_UID.pattern, re.IGNORECASE)

_OBLIGING_TIERS = ("SYS", "SRS")
_VERIFICATION_TIERS = ("TST",)
_STATUSES = ("accepted", "proposed")
_TIERS = _OBLIGING_TIERS + _VERIFICATION_TIERS


class Item(NamedTuple):
    """One requirement item.

    Attributes:
        tier: The upper-cased directory name.
        uid: The item's identifier, the file stem.
        active: Whether the item is active.
        status: The item's status, or `unset` when absent.
        header: The item's header, or empty when absent.
    """

    tier: str
    uid: str
    active: bool
    status: str
    header: str


class Tree(NamedTuple):
    """The requirements tree.

    Attributes:
        items: Every item read.
    """

    items: tuple[Item, ...]


class Link(NamedTuple):
    """A path link in the model.

    Attributes:
        where: The linking subject, as `"<kind> '<title or key>'"`.
        url: The link as written.
        relative: The path the export resolved it to, a model-directory-relative path or a `file://` URL.
    """

    where: str
    url: str
    relative: str


class Model(NamedTuple):
    """What the export says about tags and links.

    Attributes:
        element_count: The number of elements.
        declared: The tags the specification declares.
        applied: Each applied tag, mapped to the `"<kind> '<title or key>'"` strings carrying it.
        subject_count: The number of elements, relationships and deployment subjects that can carry a tag.
        tagged_subject_count: How many of them carry at least one tag.
        links: Every path link.
    """

    element_count: int
    declared: frozenset[str]
    applied: dict[str, list[str]]
    subject_count: int
    tagged_subject_count: int
    links: tuple[Link, ...]


def _fail(message: str) -> int:
    """Print an `arch:` failure message to stderr.

    Args:
        message: The failure message.

    Returns:
        1, the failing exit status.
    """
    print(f"{NAME}: {message}", file=sys.stderr)
    return 1


def _item_files(folder: Path) -> list[Path]:
    """List the sorted `*.yml` and `*.yaml` files under `folder`, minus dot-stems and embedded documents.

    Args:
        folder: A tier directory.

    Returns:
        The item files.
    """
    paths = []
    for directory, subdirectories, names in os.walk(folder):
        subdirectories[:] = sorted(
            name for name in subdirectories if not (Path(directory) / name / ".doorstop.yml").exists()
        )
        paths.extend(
            Path(directory) / name
            for name in sorted(names)
            if Path(name).suffix.lower() in (".yml", ".yaml") and not name.startswith(".")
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
        The tree. An unreadable file or a non-bool `active` prints its reason and exits FAILED.
    """
    items = []
    for tier in _TIERS:
        folder = requirements / tier.lower()
        if not folder.is_dir():
            continue
        for path in _item_files(folder):
            shown = Path(os.path.relpath(path)).as_posix()
            try:
                data = yaml.safe_load(path.read_text(encoding="utf-8"))
            except yaml.YAMLError:
                print(f"{NAME}: {shown}: not valid YAML", file=sys.stderr)
                sys.exit(Verdict.FAILED)
            if not isinstance(data, dict):
                print(f"{NAME}: {shown}: not a YAML mapping", file=sys.stderr)
                sys.exit(Verdict.FAILED)
            active = data.get("active", True)
            if not isinstance(active, bool):
                print(f"{NAME}: {shown}: active is not true or false", file=sys.stderr)
                sys.exit(Verdict.FAILED)
            items.append(
                Item(
                    tier,
                    path.stem,
                    active,
                    str(data.get("status") or "").strip() or "unset",
                    str(data.get("header") or "").strip(),
                )
            )
    return Tree(tuple(items))


def read_model(export: Mapping) -> Model:
    """Read the tags, subjects and path links from a LikeC4 `export json` document.

    A link counts when its entry carries a `relative` key, which LikeC4 adds for path links only; a
    URL link is skipped. Links are read from elements, relationships, deployment elements, deployment
    relationships and views, in that order.

    Args:
        export: The parsed export.

    Returns:
        The tags, subjects and path links read.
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
    links = []
    for kind, group in (*groups, ("view", export.get("views") or {})):
        for key, body in group.items():
            where = f"{kind} {body.get('title') or key!r}"
            for link in body.get("links") or []:
                if "relative" in link:
                    links.append(Link(where, link["url"], link["relative"]))
            if kind == "view":
                continue
            for tag in body.get("tags") or []:
                applied.setdefault(tag, []).append(where)
                tagged_subjects.add((kind, key))

    return Model(
        element_count=len(elements),
        declared=frozenset(declared),
        applied=applied,
        subject_count=sum(len(group) for _, group in groups),
        tagged_subject_count=len(tagged_subjects),
        links=tuple(links),
    )


def resolve_links(links: Sequence[Link], model_dir: Path, root: Path) -> list[str]:
    """Report each path link whose target does not exist or whose realpath leaves the repository.

    Args:
        links: The path links read from the model.
        model_dir: The model directory a model-directory-relative link resolves against.
        root: The repository root.

    Returns:
        One problem string per dangling link, in input order.
    """
    real_root = Path(os.path.realpath(root))
    problems = []
    for link in links:
        parsed = urlparse(link.relative)
        path = Path(url2pathname(parsed.path)) if parsed.scheme == "file" else model_dir / link.relative
        if not path.exists():
            shown = Path(os.path.relpath(path, root)).as_posix()
            problems.append(f"{link.where}: link {link.url} does not exist ({shown})")
        elif not Path(os.path.realpath(path)).is_relative_to(real_root):
            problems.append(f"{link.where}: link {link.url} resolves outside the repository ({os.path.realpath(path)})")
    return problems


def _tag_problems(model: Model, items: Mapping[str, Item]) -> list[str]:
    """Find every tag of the model that does not resolve to an accepted, active item.

    Args:
        model: What the export says about tags.
        items: The requirements tree's items by identifier.

    Returns:
        One problem per tag.
    """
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
    return problems


def _report(heading: str, lines: Sequence[str]) -> None:
    """Print a heading and its indented lines to stderr.

    Args:
        heading: The line that names the group.
        lines: The group's lines.
    """
    print(heading, file=sys.stderr)
    for line in lines:
        print("  " + line, file=sys.stderr)


def _classify(tree: Tree, model: Model) -> tuple[list[Item], list[str], list[Item], int, int, int]:
    """Sort the tree's items into the population this rule judges and the items outside it.

    Args:
        tree: The requirements tree.
        model: What the export says about tags.

    Returns:
        The unbound items, the items this rule cannot place, the population, and the counts of proposed, retired
        and verification items.
    """
    unbound: list[Item] = []
    unplaceable: list[str] = []
    population: list[Item] = []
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
    return unbound, unplaceable, population, proposed, retired, verification


def judge(model: Model, tree: Tree, link_problems: Sequence[str]) -> int:
    """Judge the model against the tree; print the verdict.

    Five guards each print their message to stderr and return 1 on the spot. Otherwise the tag
    problems, the items this rule cannot place and the unbound items are reported in full on stderr,
    then the link problems, returning 1 if any; else three success lines go to stdout.

    Args:
        model: What the export says about tags and links.
        tree: The requirements tree.
        link_problems: One string per dangling link, from `resolve_links`.

    Returns:
        0 when both directions hold and every path link resolves, else 1.
    """
    if model.element_count == 0:
        return _fail("the export names no element, so nothing here judged the model")
    if not model.declared and not model.applied:
        return _fail(
            "the model names no requirement, so the architecture → requirements link is absent rather than holding"
        )
    if not tree.items:
        return _fail(
            "the requirements tree loaded no item from docs/requirements/{sys,srs,tst}, so nothing here judged a tag"
        )

    problems = _tag_problems(model, {item.uid: item for item in tree.items})

    if not any(item.tier in _OBLIGING_TIERS for item in tree.items):
        return _fail("no document carries an obliging tier, so nothing here judged allocation")

    unbound, unplaceable, population, proposed, retired, verification = _classify(tree, model)

    if not population:
        return _fail("no item is accepted and active, so nothing here judged allocation")

    if problems:
        _report(f"{NAME}: {len(problems)} tag(s) do not resolve:", problems)
    if unplaceable:
        _report(
            f"{NAME}: {len(unplaceable)} item(s) this rule cannot place, leaving "
            f"{len(population)} in the population it judged:",
            unplaceable,
        )
    if unbound:
        _report(
            f"{NAME}: {len(unbound)} of {len(population)} accepted, active item(s) are tagged nowhere in the model:",
            [f"{item.uid}: {item.header}" for item in sorted(unbound, key=lambda item: item.uid)],
        )
    if link_problems:
        _report(f"{NAME}: {len(link_problems)} link(s) do not resolve:", link_problems)
    if problems or unplaceable or unbound or link_problems:
        return 1

    applications = sum(len(where) for where in model.applied.values())
    print(
        f"{NAME}: architecture → requirements holds: {applications} tag application(s) on "
        f"{model.tagged_subject_count} of {model.subject_count} element(s) and relationship(s), "
        f"naming {len(model.declared | model.applied.keys())} accepted item(s).",
        flush=True,
    )
    print(
        f"{NAME}: requirements → architecture holds: all {len(population)} accepted, active "
        f"item(s) in an obliging tier are tagged, of {len(tree.items)} item(s) in the tree — "
        f"{proposed} proposed, {retired} retired and {verification} verification item(s) are "
        "outside the population.",
        flush=True,
    )
    print(
        f"{NAME}: architecture links hold: {len(model.links)} path link(s) resolve inside the repository.",
        flush=True,
    )
    return 0


def main(root: Path) -> int:
    """Run the trace stage over the repository at `root`.

    Args:
        root: The repository root.

    Returns:
        0 when the model and the requirements tree trace to each other and every path link resolves, else 1.
    """
    model = root / "docs" / "architecture" / "model"
    if not validate(model):
        return 1
    with tempfile.TemporaryDirectory() as tmp:
        out = Path(tmp) / "model.json"
        run("export", "json", str(model), "-o", str(out))
        export = json.loads(out.read_text(encoding="utf-8"))
    model_read = read_model(export)
    return judge(
        model_read,
        read_tree(root / "docs" / "requirements"),
        resolve_links(model_read.links, model, root),
    )
