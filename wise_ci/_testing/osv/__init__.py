"""zlib v1.2.11 as test data: a git bundle of the tag, and the constants a row names it by; never shipped.

The bundle holds the tag's whole history, because git cannot clone a bundle cut from a shallow clone (the commit's
parent is missing). A clone of it has zlib's own commit, which the advisory snapshot's commit query is keyed by, and
nothing is fetched. `build.py` makes it.
"""

from pathlib import Path

DIRECTORY = Path(__file__).resolve().parent
BUNDLE = DIRECTORY / "zlib-v1.2.11.bundle"
TAG = "v1.2.11"
COMMIT = "cacf7f1d4e3d44d871b605da3b647f07d718623f"
