"""The valid repository `workflow_audit` judges `passed`; never shipped."""

from wise_ci._testing.repo import FixtureRepo

WORKFLOW = """name: valid
on: push
permissions: {}
concurrency:
  group: valid
  cancel-in-progress: false
jobs:
  valid:
    name: valid
    runs-on: ubuntu-latest
    permissions:
      contents: read
    steps:
      - uses: actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1
        with:
          persist-credentials: false
      - run: echo hello
"""


def build_valid(repo: FixtureRepo) -> None:
    """Write one workflow every tool passes.

    Args:
        repo: The repository to write into.
    """
    repo.write(".github/workflows/valid.yml", WORKFLOW)
