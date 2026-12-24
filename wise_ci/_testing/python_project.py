"""The one valid Python project every Python check's valid repository starts from; never shipped.

It is dependency-free, so a lock over it needs no package. `build` writes the project; `pyproject` is the one
renderer of its `pyproject.toml`, which a case turns one knob of to write a violation. The ruff tables read the
floor's constants, never a retyped copy.
"""

from wise_ci._testing.repo import FixtureRepo

PYPROJECT = "pyproject.toml"
GITIGNORE = ".gitignore"
GITIGNORE_TEXT = ".venv/\n"
PYTHON_VERSION = ".python-version"
PYTHON_VERSION_TEXT = "3.13.2\n"
MODULE = "clean.py"
MODULE_TEXT = '''"""A module every tool passes."""


def add(a: int, b: int) -> int:
    """Add two numbers.

    Args:
        a: The first number.
        b: The second number.

    Returns:
        The sum.
    """
    return a + b
'''


def _array(values: list[str]) -> str:
    """Render strings as a TOML array.

    Args:
        values: The strings.

    Returns:
        The TOML array text.
    """
    return "[" + ", ".join(f'"{v}"' for v in values) + "]"


def pyproject(
    *,
    requires: str | None = ">=3.12",
    line_length: int | None = None,
    select: list[str] | None = None,
    convention: str | None = None,
    src: str = '["src"]',
    ruff_extra: str = "",
    lint_extra: str = "",
    pydocstyle_extra: str = "",
    ruff: bool = True,
    tail: str = "",
) -> str:
    """Render `pyproject.toml`, floor-conformant by default; each argument turns one thing.

    Args:
        requires: The `requires-python` value, or None to omit the key.
        line_length: The ruff `line-length`, or None for the floor's.
        select: The ruff `lint.select` rules, or None for the floor's.
        convention: The pydocstyle convention, or None for the floor's.
        src: The ruff `src` value as TOML text.
        ruff_extra: Extra lines in `[tool.ruff]`.
        lint_extra: Extra lines in `[tool.ruff.lint]`.
        pydocstyle_extra: Extra lines in `[tool.ruff.lint.pydocstyle]`.
        ruff: False to omit the whole `[tool.ruff]` family.
        tail: Text appended after the ruff tables.

    Returns:
        The `pyproject.toml` text.
    """
    from wise_ci.python_floor import check as floor

    project = '[project]\nname = "fixture"\nversion = "0"\n'
    if requires is not None:
        project += f'requires-python = "{requires}"\n'
    if not ruff:
        return f"{project}\n{tail}"
    line_length = floor.LINE_LENGTH if line_length is None else line_length
    select = floor.SELECT if select is None else select
    convention = floor.CONVENTION if convention is None else convention
    return (
        f"{project}\n"
        f"[tool.ruff]\nline-length = {line_length}\nsrc = {src}\n{ruff_extra}\n"
        f"[tool.ruff.lint]\nselect = {_array(select)}\n{lint_extra}\n"
        f'[tool.ruff.lint.pydocstyle]\nconvention = "{convention}"\n{pydocstyle_extra}\n'
        f"{tail}"
    )


def build(repo: FixtureRepo) -> None:
    """Write the floor-conformant `pyproject.toml`, the `.gitignore`, the interpreter pin and one clean module.

    Args:
        repo: The repository to write into.
    """
    repo.write(PYPROJECT, pyproject())
    repo.write(GITIGNORE, GITIGNORE_TEXT)
    repo.write(PYTHON_VERSION, PYTHON_VERSION_TEXT)
    repo.write(MODULE, MODULE_TEXT)
