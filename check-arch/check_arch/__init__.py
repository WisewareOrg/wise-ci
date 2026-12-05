"""Runs the architecture gate: check_arch_model, then check_arch_trace, every stage every run.

Exits 1 if a stage failed; a `check-arch: <stage>` header precedes each stage's own output.

The repository is the working directory: an action's script runs from the consumer's checkout.
"""

from pathlib import Path

from . import check_arch_model, check_arch_trace

STAGES = (
    ("check_arch_model", check_arch_model.main),
    ("check_arch_trace", check_arch_trace.main),
)


def main() -> int:
    """Run both stages under their `check-arch: <stage>` headers.

    Returns:
        1 if any stage failed, else 0.
    """
    root = Path.cwd()

    failed = False
    for name, stage in STAGES:
        print(f"check-arch: {name}", flush=True)
        if stage(root) != 0:
            failed = True
    return 1 if failed else 0
