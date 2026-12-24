"""The one population and loader of GitHub Actions files."""

import os
import re
import subprocess
from collections.abc import Mapping
from pathlib import Path, PurePosixPath
from typing import cast

import yaml

_WORKFLOW = re.compile(r"\.github/workflows/[^/]+\.ya?ml")
_TEMPLATE = re.compile(r"workflow-templates/[^/]+\.ya?ml")
_ACTION = ("action.yml", "action.yaml")


class Text(str):
    """A string scalar of a loaded file, which knows the line its text starts on.

    Attributes:
        line: The 1-based line of the text's first line: the line after the indicator for a `|` or `>` block, else
            the line of the scalar.
    """

    line: int


class _Loader(yaml.SafeLoader):
    """PyYAML's safe loader, whose string scalars are `Text`."""


def _text(loader: yaml.SafeLoader, node: yaml.ScalarNode) -> Text:
    """Construct a string scalar as `Text`.

    Args:
        loader: The loader.
        node: The scalar's node.

    Returns:
        The text with its line.
    """
    text = Text(loader.construct_scalar(node))
    start = cast("yaml.Mark", node.start_mark)
    text.line = start.line + (2 if node.style in ("|", ">") else 1)
    return text


_Loader.add_constructor("tag:yaml.org,2002:str", _text)


def _tracked(root: Path) -> list[str]:
    """List the tracked paths.

    Args:
        root: The repository's root.

    Returns:
        Every tracked repository-relative path, in `git ls-files` order.
    """
    listing = subprocess.run(["git", "ls-files", "-z"], cwd=root, check=True, stdout=subprocess.PIPE).stdout
    return [os.fsdecode(name) for name in listing.split(b"\0") if name]


def workflows(root: Path) -> tuple[str, ...]:
    """List the tracked workflow files.

    Args:
        root: The repository's root.

    Returns:
        The tracked `.yml` and `.yaml` files directly under `.github/workflows/`.
    """
    return tuple(path for path in _tracked(root) if _WORKFLOW.fullmatch(path))


def step_files(root: Path) -> tuple[str, ...]:
    """List every tracked file whose steps can name a toolchain's version.

    Args:
        root: The repository's root.

    Returns:
        The workflows, the tracked `workflow-templates/*.yml` and `*.yaml`, and every tracked `action.yml` and
        `action.yaml` at any depth.
    """
    return tuple(
        path
        for path in _tracked(root)
        if _WORKFLOW.fullmatch(path) or _TEMPLATE.fullmatch(path) or PurePosixPath(path).name in _ACTION
    )


def load(root: Path, path: str) -> Mapping[str, object] | None:
    """Read one tracked file as YAML.

    Args:
        root: The repository's root.
        path: The file's repository-relative path.

    Returns:
        The mapping the file holds, or None when it does not decode, does not parse or is not a mapping.
    """
    try:
        text = (root / path).read_bytes().decode("utf-8")
        document = yaml.load(text, Loader=_Loader)  # noqa: S506 -- `_Loader` is a safe loader
    except (UnicodeDecodeError, yaml.YAMLError):
        return None
    return document if isinstance(document, dict) else None


def steps(document: Mapping[str, object]) -> tuple[Mapping[str, object], ...]:
    """List the steps of a workflow or a composite action.

    Args:
        document: The loaded file.

    Returns:
        The mappings under `jobs.*.steps` and under `runs.steps`, in document order.
    """
    jobs = document.get("jobs")
    runs = document.get("runs")
    lists = [job.get("steps") for job in jobs.values() if isinstance(job, dict)] if isinstance(jobs, dict) else []
    if isinstance(runs, dict):
        lists.append(runs.get("steps"))
    return tuple(
        step for steps_list in lists if isinstance(steps_list, list) for step in steps_list if isinstance(step, dict)
    )
