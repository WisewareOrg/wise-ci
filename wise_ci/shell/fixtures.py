"""The valid repository `shell` judges `passed`; never shipped."""

from wise_ci._testing.repo import FixtureRepo


def build_valid(repo: FixtureRepo) -> None:
    """Write one script every tool passes, and a bats test of it.

    Args:
        repo: The repository to write into.
    """
    repo.write(
        "valid.sh",
        '#!/usr/bin/env bash\nset -euo pipefail\n\nmain() {\n  if [[ -n "${1:-}" ]]; then\n    echo "$1"\n  fi\n}\n\n'
        'main "$@"\n',
    )
    repo.write(
        "valid.bats",
        '#!/usr/bin/env bats\n\n@test "valid prints its argument" {\n  run bash valid.sh hello\n'
        '  [ "$status" -eq 0 ]\n  [ "$output" = "hello" ]\n}\n',
    )
