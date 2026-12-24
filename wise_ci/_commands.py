"""The one reader of tracked commands: just recipes, workflow steps, Dockerfile `RUN` lines and shell files."""

import json
import posixpath
import re
import subprocess
from collections.abc import Iterator, Mapping
from pathlib import Path
from typing import Literal, NamedTuple, cast

from wise_ci import _mise, _shebang, _workflows
from wise_ci.shell import file_set as shell_files

Kind = Literal["recipe", "step", "run", "script"]

_CHECK = "_commands"
_JUST_PLACEHOLDER = "WISECI_JUST"
_EXPRESSION_PLACEHOLDER = "WISECI_EXPR"
_EXPRESSION = re.compile(r"\$\{\{[^\n]*?\}\}")
_SHELLS = frozenset({"bash", "sh"})
_JUSTFILE_NAMES = frozenset({"justfile", ".justfile"})
_RUN_FLAG = re.compile(r"--\S+\s+")


class Command(NamedTuple):
    """One simple command.

    Attributes:
        path: The tracked file's repository-relative path.
        line: The 1-based line of the file the command starts on.
        kind: Where it is written.
        words: Its words, a word that is not a literal `None`.
        assigns: Its assignments, a value that is not a literal `None`.
    """

    path: str
    line: int
    kind: Kind
    words: tuple[str | None, ...]
    assigns: tuple[tuple[str, str | None], ...]


class Body(NamedTuple):
    """One recipe body or one step's `run:` text with its shfmt tree.

    Attributes:
        path: The tracked file's repository-relative path.
        line: The 1-based line of the file the text's first line is on.
        kind: Where it is written.
        shebang: Whether the recipe's first line starts `#!`.
        tree: shfmt's document of the text, `{}` for a shebang recipe.
    """

    path: str
    line: int
    kind: Literal["recipe", "step"]
    shebang: bool
    tree: Mapping[str, object]


class Justfile(NamedTuple):
    """One tracked justfile's settings.

    Attributes:
        path: The file's repository-relative path.
        shell: Its `set shell` command and arguments, or None when it sets none.
    """

    path: str
    shell: tuple[str, ...] | None


class Unparsed(Exception):  # noqa: N818 -- the name is the interface the design and the tests fix
    """A body that cannot be read, so the part is not judged.

    Attributes:
        path: The tracked file.
        line: The 1-based line the body starts on.
    """

    path: str
    line: int

    def __init__(self, path: str, line: int) -> None:
        """Hold the file and the line.

        Args:
            path: The tracked file.
            line: The 1-based line the body starts on.
        """
        super().__init__(path, line)
        self.path = path
        self.line = line

    def __str__(self) -> str:
        """Print the not-judged line every consumer prints.

        Returns:
            The line naming the file and the line.
        """
        return f"not judged: {self.path}:{self.line}: does not parse"


def is_dockerfile(path: str) -> bool:
    """Judge whether a path is a Dockerfile by its name.

    Args:
        path: The repository-relative path.

    Returns:
        Whether its base name is `Dockerfile` or `Containerfile`, or ends `.Dockerfile`.
    """
    name = posixpath.basename(path)
    return name in {"Dockerfile", "Containerfile"} or name.endswith(".Dockerfile")


def _is_justfile(path: str) -> bool:
    """Judge whether a path is a justfile by its name.

    Args:
        path: The repository-relative path.

    Returns:
        Whether its base name, in lower case, is `justfile` or `.justfile`.
    """
    return posixpath.basename(path).lower() in _JUSTFILE_NAMES


def _text(part: Mapping[str, object]) -> str | None:
    """Read one word part as a literal.

    Args:
        part: shfmt's node for the part.

    Returns:
        Its text when it is a literal, or a double-quoted run of literals, else None.
    """
    kind = part.get("Type")
    if kind in {"Lit", "SglQuoted"}:
        return cast("str", part.get("Value", ""))
    if kind == "DblQuoted":
        inner = [_text(cast("Mapping[str, object]", node)) for node in cast("list[object]", part.get("Parts", []))]
        return None if None in inner else "".join(cast("list[str]", inner))
    return None


def _word(word: Mapping[str, object]) -> str | None:
    """Read one word as a literal.

    Args:
        word: shfmt's node for the word.

    Returns:
        Its text when every part is a literal, else None.
    """
    parts = [_text(cast("Mapping[str, object]", part)) for part in cast("list[object]", word.get("Parts", []))]
    return None if None in parts else "".join(cast("list[str]", parts))


def _assignment(node: Mapping[str, object]) -> tuple[str, str | None]:
    """Read one assignment.

    Args:
        node: shfmt's node for it.

    Returns:
        The variable and its value, None when the value is not a literal.
    """
    name = cast("str", cast("Mapping[str, object]", node["Name"])["Value"])
    value = node.get("Value")
    if node.get("Array") is not None:
        return name, None
    return name, "" if value is None else _word(cast("Mapping[str, object]", value))


def _simple_commands(node: object) -> Iterator[Mapping[str, object]]:
    """Walk a shfmt tree for its simple commands.

    Args:
        node: Any node of the tree.

    Yields:
        Mapping[str, object]: Each `CallExpr` and `DeclClause`.
    """
    if isinstance(node, dict):
        if node.get("Type") in {"CallExpr", "DeclClause"}:
            yield node
        for value in node.values():
            yield from _simple_commands(value)
    elif isinstance(node, list):
        for value in node:
            yield from _simple_commands(value)


def _shfmt(shfmt: Path, text: str, path: str, line: int, kind: Kind) -> Mapping[str, object]:
    """Parse shell text into shfmt's tree.

    Args:
        shfmt: The binary.
        text: The shell text.
        path: The tracked file the text is from.
        line: The file line the text starts on.
        kind: Where the text is written; a tracked file's text is read under its own name.

    Returns:
        The tree.

    Raises:
        Unparsed: When shfmt cannot read the text.
    """
    named = ["--filename", path] if kind == "script" else []
    done = subprocess.run([str(shfmt), "--to-json", *named], input=text, capture_output=True, text=True, check=False)
    if done.returncode != 0:
        raise Unparsed(path, line)
    return cast("Mapping[str, object]", json.loads(done.stdout))


def _commands_of(tree: Mapping[str, object], *, path: str, line: int, kind: Kind) -> tuple[Command, ...]:
    """List the simple commands of a tree.

    Args:
        tree: shfmt's document.
        path: The tracked file.
        line: The file line the text starts on.
        kind: Where the text is written.

    Returns:
        The commands, in the order they are written.
    """
    found: list[tuple[int, Command]] = []
    for node in _simple_commands(tree):
        start = cast("Mapping[str, int]", node["Pos"])
        where = line + start["Line"] - 1
        if node["Type"] == "DeclClause":
            variant = cast("Mapping[str, str]", node["Variant"])["Value"]
            assigns = tuple(
                _assignment(item)
                for item in cast("list[Mapping[str, object]]", node.get("Args", []))
                if "Name" in item and not item.get("Naked")
            )
            command = Command(path, where, kind, (variant,), assigns)
        else:
            words = tuple(
                _word(cast("Mapping[str, object]", word)) for word in cast("list[object]", node.get("Args", []))
            )
            assigns = tuple(_assignment(item) for item in cast("list[Mapping[str, object]]", node.get("Assigns", [])))
            command = Command(path, where, kind, words, assigns)
        found.append((start["Offset"], command))
    return tuple(command for _, command in sorted(found, key=lambda item: item[0]))


def _shfmt_binary() -> Path:
    """Find shfmt, installing it from the shipped tools file.

    Returns:
        The binary.
    """
    return _mise.executable(_CHECK, tool="aqua:mvdan/sh", binary="shfmt")


def parse(text: str, *, path: str, line: int, kind: Kind) -> tuple[Command, ...]:
    """Parse command text into its simple commands.

    Args:
        text: The shell text.
        path: The tracked file the text is from.
        line: The file line the text's first line is on.
        kind: Where the text is written.

    Returns:
        Each simple command, a word that is not a literal `None`.

    Raises:
        Unparsed: When shfmt cannot read the text.
    """
    return _commands_of(_shfmt(_shfmt_binary(), text, path, line, kind), path=path, line=line, kind=kind)


def _tracked(root: Path) -> list[str]:
    """List the tracked paths.

    Args:
        root: The repository's root.

    Returns:
        Every tracked path, sorted.
    """
    return sorted(_workflows._tracked(root))


def _just_dump(just: Path, root: Path, path: str) -> Mapping[str, object]:
    """Dump one tracked justfile as just reads it.

    Args:
        just: The binary.
        root: The repository's root.
        path: The justfile's repository-relative path.

    Returns:
        just's JSON dump.

    Raises:
        Unparsed: When just cannot read the file.
    """
    done = subprocess.run(
        [str(just), "--justfile", path, "--working-directory", ".", "--dump", "--dump-format", "json"],
        cwd=root,
        capture_output=True,
        text=True,
        check=False,
    )
    if done.returncode != 0:
        raise Unparsed(path, 1)
    return cast("Mapping[str, object]", json.loads(done.stdout))


def _header_line(lines: list[str], name: str) -> int | None:
    """Find the line a recipe's header is written on.

    Args:
        lines: The justfile's lines.
        name: The recipe's name.

    Returns:
        The 1-based line of the first line holding the name, after one optional `@`, followed by whitespace, `:` or
        `(`, and no `:=`; None when there is none.
    """
    header = re.compile(rf"@?{re.escape(name)}[\s:(]")
    return next((number for number, text in enumerate(lines, 1) if header.match(text) and ":=" not in text), None)


def _recipe_bodies(just: Path, root: Path, path: str) -> list[tuple[int, str, bool]]:
    """Read the bodies of one justfile's recipes.

    Args:
        just: The binary.
        root: The repository's root.
        path: The justfile's repository-relative path.

    Returns:
        Each body's first line, its text and whether its first line starts `#!`, in the order the recipes are written.

    Raises:
        Unparsed: When just cannot read the file or a recipe's header is not in it.
    """
    dump = _just_dump(just, root, path)
    lines = (root / path).read_text(encoding="utf-8").splitlines()
    found: list[tuple[int, str, bool]] = []
    for name, recipe in cast("Mapping[str, Mapping[str, object]]", dump["recipes"]).items():
        header = _header_line(lines, name)
        if header is None:
            raise Unparsed(path, 1)
        body = cast("list[list[object]]", recipe["body"])
        texts = [
            "".join(fragment if isinstance(fragment, str) else _JUST_PLACEHOLDER for fragment in fragments)
            for fragments in body
        ]
        shebang = bool(recipe["shebang"])
        if not shebang:
            texts = [text.lstrip("@-") for text in texts]
        if texts:
            found.append((header + 1, "\n".join(texts), shebang))
    return sorted(found)


def _default_shell(holder: Mapping[str, object]) -> object:
    """Read the `defaults.run.shell` a workflow or a job sets.

    Args:
        holder: The workflow or the job.

    Returns:
        The shell, or None when it sets none.
    """
    defaults = holder.get("defaults")
    run = defaults.get("run") if isinstance(defaults, dict) else None
    return run.get("shell") if isinstance(run, dict) else None


def _step_shell(document: Mapping[str, object], job: Mapping[str, object], step: Mapping[str, object]) -> object:
    """Find a step's effective shell.

    Args:
        document: The workflow.
        job: The step's job.
        step: The step.

    Returns:
        The step's `shell:`, else the job's `defaults.run.shell`, else the workflow's, else `bash`.
    """
    for shell in (step.get("shell"), _default_shell(job), _default_shell(document)):
        if shell is not None:
            return shell
    return "bash"


def _step_texts(document: Mapping[str, object]) -> Iterator[tuple[int, str]]:
    """List the `run:` texts a bash or sh step holds.

    Args:
        document: The loaded workflow or action.

    Yields:
        tuple[int, str]: Each text's first line and the text, with every Actions expression a placeholder.
    """
    jobs = document.get("jobs")
    holders: list[tuple[Mapping[str, object], object]] = []
    if isinstance(jobs, dict):
        holders.extend((job, job.get("steps")) for job in jobs.values() if isinstance(job, dict))
    runs = document.get("runs")
    if isinstance(runs, dict):
        holders.append(({}, runs.get("steps")))
    for job, steps in holders:
        for step in steps if isinstance(steps, list) else []:
            run = step.get("run") if isinstance(step, dict) else None
            if not isinstance(run, _workflows.Text):
                continue
            shell = _step_shell(document, job, step)
            first = str(shell).split()[0] if isinstance(shell, str) and shell.split() else ""
            if posixpath.basename(first) in _SHELLS:
                yield run.line, _EXPRESSION.sub(_EXPRESSION_PLACEHOLDER, str(run))


def _run_instructions(text: str) -> Iterator[tuple[int, str]]:
    """List the shell-form `RUN` instructions of a Dockerfile.

    Args:
        text: The Dockerfile's text.

    Yields:
        tuple[int, str]: Each instruction's first line and its shell text, its flags removed and its continuations as written.
    """
    lines = text.splitlines()
    index = 0
    while index < len(lines):
        first = index
        stripped = lines[index].strip()
        if not stripped or stripped.startswith("#"):
            index += 1
            continue
        block = [lines[index]]
        while block[-1].rstrip().endswith("\\") and index + 1 < len(lines):
            index += 1
            block.append(lines[index])
        index += 1
        words = block[0].split(None, 1)
        if words[0].upper() != "RUN" or len(words) < 2:
            continue
        rest = words[1]
        while _RUN_FLAG.match(rest):
            rest = _RUN_FLAG.sub("", rest, count=1)
        if not rest.lstrip().startswith("["):
            yield first + 1, "\n".join([rest, *block[1:]])


def _texts(root: Path, just: Path) -> Iterator[tuple[str, int, Kind, str, bool]]:
    """List every body of text in the tracked files.

    Args:
        root: The repository's root.
        just: The just binary.

    Yields:
        tuple[str, int, Kind, str, bool]: Each body's path, first line, kind, text and whether it is a shebang recipe.

    Raises:
        Unparsed: When a justfile or an Actions file cannot be read.
    """
    step_files = set(_workflows.step_files(root))
    scripts = set(shell_files.file_set(root))
    for path in _tracked(root):
        if _is_justfile(path):
            for line, text, shebang in _recipe_bodies(just, root, path):
                yield path, line, "recipe", text, shebang
        elif path in step_files:
            document = _workflows.load(root, path)
            if document is None:
                raise Unparsed(path, 1)
            for line, text in _step_texts(document):
                yield path, line, "step", text, False
        elif is_dockerfile(path):
            try:
                text = (root / path).read_bytes().decode("utf-8")
            except UnicodeDecodeError as error:
                raise Unparsed(path, 1) from error
            for line, run in _run_instructions(text):
                yield path, line, "run", run, False
        elif path in scripts:
            try:
                text = (root / path).read_bytes().decode("utf-8")
            except UnicodeDecodeError:
                continue
            if shell_files.dialect(path, _shebang.read(root / path), text) is not None:
                yield path, 1, "script", text, False


def commands(root: Path) -> tuple[Command, ...]:
    """List every simple command in the tracked justfiles, workflow steps, Dockerfiles and shell files.

    Args:
        root: The repository's root.

    Returns:
        The commands, a word that is not a literal `None`; a tracked shell file that shfmt cannot read gives none.

    Raises:
        Unparsed: When a recipe, step or `RUN` body cannot be read.
    """
    just = _mise.executable(_CHECK, tool="aqua:casey/just", binary="just")
    shfmt = _shfmt_binary()
    found: list[Command] = []
    for path, line, kind, text, shebang in _texts(root, just):
        if shebang:
            continue
        try:
            tree = _shfmt(shfmt, text, path, line, kind)
        except Unparsed:
            if kind != "script":
                raise
            continue
        found.extend(_commands_of(tree, path=path, line=line, kind=kind))
    return tuple(found)


def bodies(root: Path) -> tuple[Body, ...]:
    """List every recipe body and step `run:` text with its shfmt tree.

    Args:
        root: The repository's root.

    Returns:
        The bodies; a shebang recipe's tree is `{}`.

    Raises:
        Unparsed: When a body cannot be read.
    """
    just = _mise.executable(_CHECK, tool="aqua:casey/just", binary="just")
    shfmt = _shfmt_binary()
    found: list[Body] = []
    for path, line, kind, text, shebang in _texts(root, just):
        if kind in {"recipe", "step"}:
            tree = {} if shebang else _shfmt(shfmt, text, path, line, kind)
            found.append(Body(path, line, kind, shebang, tree))
    return tuple(found)


def justfiles(root: Path) -> tuple[Justfile, ...]:
    """List the tracked justfiles with their `set shell`.

    Args:
        root: The repository's root.

    Returns:
        Each justfile's path and its shell command and arguments, None when it sets none.

    Raises:
        Unparsed: When just cannot read a justfile.
    """
    just = _mise.executable(_CHECK, tool="aqua:casey/just", binary="just")
    found: list[Justfile] = []
    for path in _tracked(root):
        if _is_justfile(path):
            settings = cast("Mapping[str, object]", _just_dump(just, root, path)["settings"])
            shell = cast("Mapping[str, object] | None", settings.get("shell"))
            found.append(
                Justfile(
                    path,
                    None if shell is None else (cast("str", shell["command"]), *cast("list[str]", shell["arguments"])),
                )
            )
    return tuple(found)
