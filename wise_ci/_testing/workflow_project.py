"""The one valid workflow `workflow_audit`'s valid repository holds; never shipped.

`build` writes `.github/workflows/ci.yml`: every action pinned by commit, `permissions: {}` at the top with a
commented grant on the job that needs one, a checkout that keeps no credentials, a workflow-level
`defaults: run: shell: bash`, one `run:` step ShellCheck passes, and one finding zizmor's pedantic persona reports
(`obfuscation`) recorded where it occurs by an inline ignore carrying its reason.
"""

from wise_ci._testing.repo import FixtureRepo

PATH = ".github/workflows/ci.yml"
CHECKOUT = "actions/checkout@3d3c42e5aac5ba805825da76410c181273ba90b1 # v7.0.1"
RECORD = "# zizmor: ignore[obfuscation] -- one configuration per leg"
TEXT = f"""name: ci

on:
  push:
    branches: [main]

permissions: {{}}

concurrency:
  group: ci-${{{{ github.sha }}}}
  cancel-in-progress: false

defaults:
  run:
    shell: bash

jobs:
  plan:
    name: plan
    runs-on: ubuntu-latest
    permissions: {{}}
    outputs:
      config: '{{}}'
    steps:
      - run: echo planned
  build:
    name: build
    needs: plan
    runs-on: ubuntu-latest
    permissions:
      contents: read # the checkout reads the repository
    strategy:
      matrix:
        language: [a, b]
    steps:
      - uses: {CHECKOUT}
        with:
          persist-credentials: false
      - name: Report
        run: echo built
        env:
          LEG: ${{{{ fromJSON(needs.plan.outputs.config || '{{}}')[matrix.language] }}}} {RECORD}
"""


def build(repo: FixtureRepo) -> None:
    """Write the valid workflow.

    Args:
        repo: The repository to write into.
    """
    repo.write(PATH, TEXT)
