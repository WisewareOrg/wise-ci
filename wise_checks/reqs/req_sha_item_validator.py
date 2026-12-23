"""Fails Doorstop's own validation when a referenced file has changed since the item reviewed it.

Compares each `references` entry's recorded `sha` against a fresh hash of the file at its `path`;
an entry with no recorded `sha` is skipped.
"""

from collections.abc import Iterator

from doorstop import Item
from doorstop.common import DoorstopError


def item_validator(item: Item) -> Iterator[DoorstopError]:
    """Yield an error for each reference whose file changed since the item's review.

    Args:
        item: The Doorstop item whose `references` are checked.

    Yields:
        DoorstopError: A `DoorstopError` per reference whose recorded `sha` no longer matches its file.
    """
    for reference in item.references or []:
        recorded = reference.get("sha")
        if recorded is not None and recorded != item._hash_reference(reference["path"]):
            yield DoorstopError("referenced file changed since review: {}".format(reference["path"]))
