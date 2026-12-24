"""Fails when an item lacks a justification, has an unrecognised method, or outranks its children.

An item carrying no verification-justification, an unrecognised verification-method, or sitting at a
method its own children do not support fails.

Loads every item under the three required silos below `root`. `verification-method` ranks by
mechanical decidability (`test` > `analysis` > `inspection` > `demonstration`); a parent's rank must
equal its least-decidable child's, unless it sits below with a verification-justification.
"""

import sys
from pathlib import Path

import yaml

RANK = {"test": 4, "analysis": 3, "inspection": 2, "demonstration": 1}


def _load(root: Path) -> tuple[dict[str, str], dict[str, list[str]], set[str], set[str]]:
    """Read every item's `verification-method`, parent links, and whether it is normative and justified.

    The items come from the three required silos below `root`.

    Args:
        root: The directory holding the sys/srs/tst documents.

    Returns:
        Each item's method, its children by parent, the justified items, and the normative items.
    """
    method, children, justified, obliging = {}, {}, set(), set()
    for silo in ("sys", "srs", "tst"):
        for path in sorted([*(root / silo).glob("*.yml"), *(root / silo).glob("*.yaml")]):
            if path.stem.startswith("."):
                continue  # the silo's own .doorstop.yml, not an item
            item = yaml.safe_load(path.read_text()) or {}
            uid = path.stem
            method[uid] = str(item.get("verification-method") or "").strip()
            if item.get("normative") is not False:
                obliging.add(uid)
            if str(item.get("verification-justification") or "").strip():
                justified.add(uid)
            for link in item.get("links") or []:
                parent = next(iter(link)) if isinstance(link, dict) else link
                children.setdefault(str(parent), []).append(uid)
    return method, children, justified, obliging


def main(root: Path) -> int:
    """Run the method-consistency check over the tree.

    Args:
        root: The directory holding the sys/srs/tst documents.

    Returns:
        1 if any item is unjustified, unranked or inconsistent with its children, else 0.
    """
    method, children, justified, obliging = _load(root)
    unjustified = sorted(obliging - justified)
    unranked = sorted(uid for uid in obliging if method[uid] not in RANK)
    failures = []
    for parent, kids in sorted(children.items()):
        rank = RANK.get(method.get(parent, ""))
        kid_ranks = [RANK[method[k]] for k in kids if method.get(k) in RANK]
        if rank is None or not kid_ranks:
            continue
        least = min(kid_ranks)
        if rank == least:
            continue
        if rank < least and parent in justified:
            continue  # residual obligation no child carries, argued in the justification
        weakest = ", ".join(f"{k} ({method[k]})" for k in kids if RANK.get(method[k]) == least)
        if rank > least:
            reason = "above its least-decidable child"
        else:
            reason = "below every child with no verification-justification"
        failures.append(f"{parent} ({method[parent]}) is {reason}: {weakest}")

    if unjustified:
        print(f"{len(unjustified)} item(s) carry no verification-justification:", file=sys.stderr)
        for prefix in ("SYS", "SRS", "TST"):
            tier = [u for u in unjustified if u.startswith(prefix)]
            if tier:
                print(f"  {prefix} ({len(tier)}): {' '.join(tier)}", file=sys.stderr)
        print(
            "\nEvery item argues why it is verified the way it is: why this method, and why that"
            "\nmethod is sound for this item (below `test`, what blocks a mechanical check). What"
            "\nits verification leaves unproven belongs in `rationale`, not here"
            "\n(README.md § check_method_consistency).",
            file=sys.stderr,
        )

    if unranked:
        print(f"\n{len(unranked)} item(s) carry an unrecognised verification-method:", file=sys.stderr)
        for uid in unranked:
            print(f"  {uid}  '{method[uid]}' is not one of {', '.join(RANK)}", file=sys.stderr)
        print(
            "\nAn unrecognised value ranks as nothing, so the rule above cannot judge the item and"
            "\nwould pass it in silence. Spell the method as one of the four"
            "\n(README.md § check_method_consistency).",
            file=sys.stderr,
        )

    if failures:
        print("\nVerification-method inconsistency:", file=sys.stderr)
        for line in failures:
            print(f"  {line}", file=sys.stderr)
        print(
            f"\n{len(failures)} item(s). A parent is verified by the aggregate of its children, so it"
            "\ncan be no more decidable than the least. Promote the lagging child, split the parent so"
            "\neach clause sits at its own honest method, or - where the parent holds a residue no child"
            "\ncarries - record a verification-justification"
            "\n(README.md § check_method_consistency).",
            file=sys.stderr,
        )

    if unjustified or unranked or failures:
        return 1

    print(
        f"All {len(obliging)} obliging item(s) carry a verification-justification; methods are "
        f"consistent across {len(children)} parent items."
    )
    return 0
