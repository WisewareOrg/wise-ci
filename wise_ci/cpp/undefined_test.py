"""Specifies `undefined`'s set of CWE numbers, the undefined behaviour cpp.md's row names."""

from wise_ci.cpp import undefined

NUMBERS = frozenset(
    {119, 125, 128, 131, 190, 191, 369, 415, 416, 457, 476, 562, 590, 664, 758, 762, 786, 787, 788, 908}
)


def test_the_cwe_set_is_the_twenty_numbers_of_the_standards_row() -> None:
    """The set holds exactly the numbers cpp.md's row lists; a number added or dropped is a decision, never a drift."""
    assert undefined.CWES == NUMBERS, f"CWES differs by {undefined.CWES ^ NUMBERS!r}"
