"""Runs the org C and C++ gate against the repository at the working directory.

The parts and their order are in the check's README; every part runs every time. A `cpp: <name>` header precedes each
part's lines, and a tool's own text is printed as it wrote it, its standard error merged into its standard output.
`warnings` recompiles each tracked entry of every database named by `[cpp] compile-commands` under the standard's
warning set, and `tidy` runs clang-tidy over flight code. The verdict is not judged if any part was not judged, else
failed if any part failed.
"""

import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import xml.etree.ElementTree as ET
from collections.abc import Collection, Mapping, Sequence
from pathlib import Path
from typing import Any, NamedTuple

from wise_ci import _config, _coverage, _mise, _text, _toolchain
from wise_ci._runner import Verdict
from wise_ci._sarif import Review, SarifError, Scope
from wise_ci.cpp import codeql, deps, docs, floor, fpp, nolint, pragmas, tidy, undefined, warnings
from wise_ci.cpp.file_set import TEST_NAMES, file_set, headers, sources
from wise_ci.cpp.warnings import DatabaseError, Diagnostic, Entry

NAME = __name__.split(".")[1]
CODEQL = {"language": "c-cpp", "build-mode": "none"}
COMPILERS = frozenset({"conda:gxx", "conda:gcc", "conda:clangxx", "conda:clang", "gcc", "clang"})
SETUP_ACTIONS = (("aminya/setup-cpp", {"compiler", "gcc", "llvm", "clang"}), ("egor-tensin/setup-gcc", {"version"}))
FORMAT_FLOOR = floor.SHIPPED
TIDY_SETTINGS = Path(__file__).with_name("clang-tidy.yml")
NOT_JUDGED = "not judged: "
NO_COMPILE_COMMANDS = f"{NOT_JUDGED}wise-ci.toml has no [cpp] compile-commands"
NOT_GCC = "(the standard's warning set is GCC's)"
FLIGHT_ONLY = frozenset({"-Wold-style-cast", "-Wsuggest-override", "-Wnon-virtual-dtor"})
FLIGHT_STD = frozenset({"-std=c++14", "-std=gnu++14"})
CPPCHECK_TEMPLATE = r"{file}\t{line}\t{severity}\t{id}\t{cwe}\t{message}"
OVERLAY = {"version": 0, "case-sensitive": "true", "use-external-names": False}
_NOLINT_TEXT = re.compile(r"NOLINT(?:NEXTLINE)?(?:\([^)]*\))?")


class Part(NamedTuple):
    """What one part found.

    Attributes:
        lines: The lines it prints under its header.
        verdict: Its verdict.
    """

    lines: tuple[str, ...]
    verdict: Verdict


class Tree(NamedTuple):
    """The repository's tracked C and C++ files, read once.

    Attributes:
        root: The repository's root.
        config: The repository's `wise-ci.toml`, or None when it has none.
        texts: Each decodable file's text, by repository-relative path.
        undecodable: The files whose bytes are not UTF-8.
        real: Each tracked file's resolved path and its repository-relative path.
        directories: The directories that hold a tracked file.
        test: The files that are test code by name.
        pin: The compiler version the root mise file pins, or None when it pins none.
    """

    root: Path
    config: _config.Config | None
    texts: Mapping[str, str]
    undecodable: tuple[str, ...]
    real: Mapping[Path, str]
    directories: frozenset[Path]
    test: frozenset[str]
    pin: str | None


class Outcome(NamedTuple):
    """What one compile found.

    Attributes:
        lines: The failing lines, each as it prints.
        verdict: Its verdict.
    """

    lines: tuple[str, ...]
    verdict: Verdict


def _run(command: Sequence[str], cwd: Path | None = None, stdin: str | None = None) -> subprocess.CompletedProcess[str]:
    """Run a tool, its standard error merged into its standard output.

    Args:
        command: The command.
        cwd: The directory to run in.
        stdin: What to give the standard input.

    Returns:
        The completed process.
    """
    return subprocess.run(
        list(command),
        cwd=cwd,
        input=stdin,
        stdout=subprocess.PIPE,
        stderr=subprocess.STDOUT,
        encoding="utf-8",
        errors="replace",
        check=False,
    )


def _read(root: Path, config: _config.Config | None) -> Tree:
    """Read the tracked files once.

    Args:
        root: The repository's root.
        config: The repository's `wise-ci.toml`, or None when it has none.

    Returns:
        The tree.
    """
    tracked = file_set(root)
    decoded = {path: _text.decode(root / path) for path in tracked}
    texts = {path: text for path, text in decoded.items() if text is not None}
    product = _coverage.locations(root, config.product_code if config else ()).files
    try:
        pins = [pin for pin in _toolchain.mise_pins(root, COMPILERS) if _toolchain.is_root(pin.path)]
    except _toolchain.Unreadable:
        pins = []
    return Tree(
        root,
        config,
        texts,
        tuple(path for path, text in decoded.items() if text is None),
        {(root / path).resolve(): path for path in tracked},
        frozenset((root / name).parent.resolve() for name in _toolchain.tracked(root)),
        _coverage.test_code(tracked, TEST_NAMES, product),
        min(pins, key=lambda pin: pin.path).value if pins else None,
    )


def _toolchain_part(tree: Tree) -> Part:
    """Judge that the compiler is pinned once, to an exact version, in a root mise file.

    Args:
        tree: The tracked files.

    Returns:
        The part.
    """
    try:
        others = (
            *_toolchain.image_pins(tree.root, "cpp"),
            *(pin for action, keys in SETUP_ACTIONS for pin in _toolchain.setup_pins(tree.root, action, keys)),
            *_toolchain.managers(tree.root, "cpp"),
        )
        found = _toolchain.one_pin(_toolchain.mise_pins(tree.root, COMPILERS), others, COMPILERS)
    except _toolchain.Unreadable as unreadable:
        return Part((str(unreadable),), Verdict.NOT_JUDGED)
    return Part(found, Verdict.FAILED if found else Verdict.PASSED)


def _floor_part(tree: Tree) -> Part:
    """Judge that the one root `.clang-format` is the shipped floor.

    Args:
        tree: The tracked files.

    Returns:
        The part.
    """
    found = floor.failures(tree.root)
    return Part(found, Verdict.FAILED if found else Verdict.PASSED)


def _tool_part(name: str, done: subprocess.CompletedProcess[str], after: tuple[str, ...] = ()) -> Part:
    """Read a tool's status: 0 passed, 1 failed, any other not judged.

    Args:
        name: The tool's name.
        done: The completed process.
        after: The lines to print after the tool's own text, which count as findings.

    Returns:
        The part.
    """
    text = tuple(done.stdout.splitlines()) if done.stdout else ()
    if done.returncode not in {0, 1}:
        return Part((*text, f"not judged: {name} exited {done.returncode}"), Verdict.NOT_JUDGED)
    failed = done.returncode == 1 or bool(after)
    return Part((*text, *after), Verdict.FAILED if failed else Verdict.PASSED)


def _format_part(tree: Tree, clang_format: Path) -> Part:
    """Judge that every decodable file is formatted as the shipped floor formats it.

    Args:
        tree: The tracked files.
        clang_format: The pinned clang-format.

    Returns:
        The part.
    """
    files = list(tree.texts)
    if not files:
        return Part((), Verdict.PASSED)
    done = _run([str(clang_format), f"--style=file:{FORMAT_FLOOR}", "--dry-run", "--Werror", *files], tree.root)
    return _tool_part("clang-format", done)


def _doxyfile(tree: Tree, output: Path, files: Collection[str]) -> str:
    """Write the one Doxyfile `docs` runs.

    Args:
        tree: The tracked files.
        output: The output directory.
        files: The tracked headers Doxygen reads.

    Returns:
        The Doxyfile's text.
    """
    settings = (
        "EXTRACT_ALL = YES",
        "EXTRACT_PRIVATE = YES",
        "WARN_AS_ERROR = FAIL_ON_WARNINGS",
        "GENERATE_HTML = NO",
        "GENERATE_LATEX = NO",
        "GENERATE_XML = YES",
        "QUIET = YES",
        "EXTENSION_MAPPING = hp=C++ tcc=C++",
        f"INPUT = {' '.join(json.dumps(path) for path in files)}",
        f"OUTPUT_DIRECTORY = {json.dumps(str(output))}",
        f"STRIP_FROM_PATH = {json.dumps(str(tree.root.resolve()))}",
    )
    return "\n".join(settings) + "\n"


def _docs_part(tree: Tree, doxygen: Path) -> Part:
    """Judge that every declaration of every tracked header carries a description.

    Args:
        tree: The tracked files.
        doxygen: The pinned Doxygen.

    Returns:
        The part.
    """
    files = [path for path in headers(tree.root) if path in tree.texts]
    if not files:
        return Part((), Verdict.PASSED)
    with tempfile.TemporaryDirectory() as scratch:
        output = Path(scratch)
        done = _run([str(doxygen), "-"], tree.root, _doxyfile(tree, output, files))
        status = _tool_part("doxygen", done)
        if status.verdict is Verdict.NOT_JUDGED:
            return status
        try:
            found = docs.undocumented(output / "xml", files)
        except (OSError, ET.ParseError) as error:
            return Part((*status.lines, f"not judged: doxygen: no readable XML: {error}"), Verdict.NOT_JUDGED)
    return Part(
        (*status.lines, *found), Verdict.FAILED if status.verdict is Verdict.FAILED or found else Verdict.PASSED
    )


def _line_length_part(tree: Tree) -> Part:
    """Judge that no tracked file holds a line LANG-7 forbids.

    Args:
        tree: The tracked files.

    Returns:
        The part.
    """
    lines = tuple(_text.long_line(path, line) for path, text in tree.texts.items() for line in _text.long_lines(text))
    return Part(lines, Verdict.FAILED if lines else Verdict.PASSED)


def _utf8_part(tree: Tree) -> Part:
    """Judge that every tracked file decodes as UTF-8.

    Args:
        tree: The tracked files.

    Returns:
        The part.
    """
    lines = tuple(_text.not_utf8(path) for path in tree.undecodable)
    return Part(lines, Verdict.FAILED if lines else Verdict.PASSED)


def _pragmas_part(tree: Tree) -> Part:
    """Judge that no tracked file holds a `#pragma` or a `_Pragma` (JPL Rule 1).

    Args:
        tree: The tracked files.

    Returns:
        The part.
    """
    lines = tuple(
        f"{path}:{line}: a pragma is prohibited (JPL Rule 1)"
        for path, text in tree.texts.items()
        for line in pragmas.lines(text)
    )
    return Part(lines, Verdict.FAILED if lines else Verdict.PASSED)


class Placed(NamedTuple):
    """One tracked entry and the directory of the database it came from.

    Attributes:
        entry: The entry.
        database: The database's directory.
    """

    entry: Entry
    database: Path


class Flight(NamedTuple):
    """What `warnings` found out about flight code, which `tidy` reads.

    Attributes:
        files: The repository-relative paths that are flight code.
        entries: The tracked entries of every database, in database order.
        deps: Each entry's source and the dependency list of its last compile.
        header_deps: Each tracked header and the dependency list of its own one-line unit.
        hosts: The host entry of each flight header no flight entry includes, which `tidy` runs as a unit of its own.
    """

    files: frozenset[str]
    entries: tuple[Placed, ...]
    deps: Mapping[Path, tuple[Path, ...]]
    header_deps: Mapping[Path, tuple[Path, ...]]
    hosts: Mapping[Path, Entry]


def _ask(command: Sequence[str], cwd: Path) -> str | None:
    """Run a command and read its standard output.

    Args:
        command: The command.
        cwd: The directory to run in.

    Returns:
        The standard output, stripped, or None when the command cannot start or exits non-zero.
    """
    try:
        done = subprocess.run(list(command), cwd=cwd, capture_output=True, text=True, errors="replace", check=False)
    except OSError:
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _absolute(listed: Sequence[Path], directory: Path) -> tuple[Path, ...]:
    """Resolve a dependency list against the directory its compile ran in.

    Args:
        listed: The paths as the compiler wrote them.
        directory: The compile's directory.

    Returns:
        The resolved paths.
    """
    return tuple((directory / path).resolve() for path in listed)


class _Warnings:
    """The compiles of the `warnings` part and what they found.

    Attributes:
        tree: The tracked files.
        flight: The repository-relative paths that are flight code, empty until they are known.
    """

    tree: Tree
    flight: frozenset[str]

    def __init__(self, tree: Tree) -> None:
        """Start with nothing found.

        Args:
            tree: The tracked files.
        """
        self.tree = tree
        self.flight: frozenset[str] = frozenset()
        self._lines: list[str] = []
        self._verdicts: list[Verdict] = []
        self._compilers: dict[str, str | None] = {}

    def add(self, lines: Sequence[str], verdict: Verdict) -> None:
        """Record lines and a verdict, each line once.

        Args:
            lines: The lines.
            verdict: The verdict they carry.
        """
        self._lines.extend(line for line in dict.fromkeys(lines) if line not in self._lines)
        self._verdicts.append(verdict)

    def part(self) -> Part:
        """Read the part from everything recorded.

        Returns:
            The part: not judged if any record was, else failed if any failed.
        """
        if Verdict.NOT_JUDGED in self._verdicts:
            return Part(tuple(self._lines), Verdict.NOT_JUDGED)
        return Part(tuple(self._lines), Verdict.FAILED if Verdict.FAILED in self._verdicts else Verdict.PASSED)

    def name(self, entry: Entry) -> str:
        """Name an entry's source as the repository does.

        Args:
            entry: The entry.

        Returns:
            The source's repository-relative path.
        """
        return self.tree.real.get(entry.file.resolve(), str(entry.file))

    def compiler(self, entry: Entry) -> bool:
        """Check an entry's compiler: it starts, it is GCC and it is the pinned version.

        Args:
            entry: The entry.

        Returns:
            Whether the entry may be compiled.
        """
        compiler = entry.arguments[0] if entry.arguments else ""
        if compiler not in self._compilers:
            macros = _ask([compiler, "-E", "-dM", "-x", "c", "/dev/null"], entry.directory)
            if macros is None:
                self._compilers[compiler] = "the compiler could not be started or exited non-zero"
            elif "#define __GNUC__ " not in macros or "#define __clang__ " in macros:
                self._compilers[compiler] = f"the compiler is not GCC {NOT_GCC}"
            else:
                self._compilers[compiler] = None
                version = _ask([compiler, "-dumpfullversion"], entry.directory)
                if self.tree.pin is not None and version != self.tree.pin:
                    line = f"{compiler}: version {version or 'unknown'}, not the root mise pin {self.tree.pin}"
                    self.add((line,), Verdict.FAILED)
        problem = self._compilers[compiler]
        if problem is not None:
            self.add((f"not judged: {self.name(entry)}: {problem}",), Verdict.NOT_JUDGED)
        return problem is None

    def line(self, found: Diagnostic) -> str | None:
        """Write the line of a diagnostic that fails, or nothing for one outside the population.

        Args:
            found: The diagnostic.

        Returns:
            The line, or None when it is located in untracked code, or is a flight warning outside flight code.
        """
        path = self.tree.real.get(Path(found.path).resolve())
        if path is None or (found.option in FLIGHT_ONLY and path not in self.flight):
            return None
        option = f" [{found.option}]" if found.option else ""
        return f"{path}:{found.line}: {found.message}{option}"

    def compile(self, entry: Entry, label: str, *, flight: bool, unit: str | None = None) -> Outcome:
        """Recompile an entry under the standard's set and read its SARIF report by the outcome table.

        Args:
            entry: The entry, or for a header's unit the entry less its source.
            label: What the lines name when the compile cannot be judged.
            flight: Whether the entry is flight code.
            unit: The one-line source to feed the compiler on its standard input, or None to compile the entry's file.

        Returns:
            The outcome.
        """
        with tempfile.TemporaryDirectory() as scratch:
            directory = Path(scratch)
            sarif, listing = directory / "unit.sarif", directory / "unit.d"
            command = warnings.argv(entry, directory / "unit.o", sarif, listing, self.tree.directories, flight)
            if unit is not None:
                command += ["-x", "c++", "-fsyntax-only", "-"]
            try:
                done = _run(command, entry.directory, unit)
            except OSError as error:
                return Outcome((f"not judged: {label}: {error}",), Verdict.NOT_JUDGED)
            found = warnings.results(sarif)
        if found is None:
            line = f"not judged: {label}: no readable SARIF report, the compiler exited {done.returncode}"
            return Outcome((line,), Verdict.NOT_JUDGED)
        errors = [diagnostic for diagnostic in found if diagnostic.level == "error"]
        failing = [line for diagnostic in errors if (line := self.line(diagnostic))]
        warned = [line for diagnostic in found if diagnostic.level != "error" and (line := self.line(diagnostic))]
        if done.returncode == 0:
            return Outcome(tuple(warned), Verdict.FAILED if warned else Verdict.PASSED)
        if failing:
            return Outcome((*failing, *warned), Verdict.FAILED)
        first = errors[0] if errors else None
        cause = f"{first.message} at {first.path}:{first.line}" if first else f"the compiler exited {done.returncode}"
        return Outcome((f"not judged: {label}: {cause}", *warned), Verdict.NOT_JUDGED)

    def language(self, entry: Entry, listed: Sequence[Path]) -> None:
        """Judge an entry's language version: it names one, and on F´ it is C++14.

        Args:
            entry: The entry.
            listed: Its dependency list.
        """
        versions = [argument for argument in entry.arguments if argument.startswith("-std=")]
        name = self.name(entry)
        if not versions:
            self.add((f"{name}: names no language version (CXX-2)",), Verdict.FAILED)
        elif deps.on_fprime(listed) and versions[-1] not in FLIGHT_STD:
            self.add((f"{name}: {versions[-1]} on F´ is not -std=c++14 or -std=gnu++14 (CXX-2)",), Verdict.FAILED)


def _databases(judge: _Warnings, databases: Sequence[str]) -> list[Placed]:
    """Read each database and fail each tracked source it holds no entry for.

    Args:
        judge: The part's recorder.
        databases: The `[cpp] compile-commands` paths.

    Returns:
        The entries whose file is tracked, in database order.
    """
    tree = judge.tree
    found: list[Placed] = []
    wanted = [path for path in sources(tree.root) if path in tree.texts]
    for database in databases:
        try:
            read = warnings.entries(tree.root / database)
        except DatabaseError as error:
            judge.add((f"not judged: {database}: {error.cause}",), Verdict.NOT_JUDGED)
            continue
        kept = [entry for entry in read if entry.file.resolve() in tree.real]
        covered = {entry.file.resolve() for entry in kept}
        missing = [f"{path}: no entry in {database}" for path in wanted if (tree.root / path).resolve() not in covered]
        judge.add(missing, Verdict.FAILED if missing else Verdict.PASSED)
        found += [Placed(entry, (tree.root / database).parent) for entry in kept]
    return found


def _preprocessed(judge: _Warnings, entries: Sequence[Entry]) -> dict[Path, tuple[Path, ...]]:
    """Preprocess each tracked header that is not test code alone, as the unit that includes it.

    Args:
        judge: The part's recorder.
        entries: The tracked entries, in database order.

    Returns:
        Each header that preprocessed and its dependency list.
    """
    tree = judge.tree
    found: dict[Path, tuple[Path, ...]] = {}
    if not entries:
        return found
    for path in headers(tree.root):
        if path in tree.test or path not in tree.texts:
            continue
        header = tree.root / path
        host = deps.host(header, entries)
        try:
            listed = deps.header(header, host)
        except OSError:
            listed = None
        if listed is None:
            judge.add((f"not judged: {path}: does not preprocess alone",), Verdict.NOT_JUDGED)
        else:
            found[header] = _absolute(listed, host.directory)
    return found


def _alone(
    judge: _Warnings, entries: Sequence[Entry], included: Collection[Path], preprocessed: Collection[Path]
) -> None:
    """Compile each tracked header no entry includes as the one-line unit that includes it.

    Args:
        judge: The part's recorder.
        entries: The tracked entries, in database order.
        included: The resolved paths in some entry's dependency list.
        preprocessed: The headers that preprocessed alone, which are not test code.
    """
    tree = judge.tree
    if not entries:
        return
    for path in headers(tree.root):
        header = tree.root / path
        skipped = path not in tree.texts or header.resolve() in included
        if skipped or (path not in tree.test and header not in preprocessed):
            continue
        host = deps.host(header, entries)
        stripped = Entry(host.directory, host.file, tuple(a for a in host.arguments if host.directory / a != host.file))
        unit = f'#include "{header.resolve()}"\n'
        outcome = judge.compile(stripped, path, flight=path in judge.flight, unit=unit)
        judge.add(outcome.lines, outcome.verdict)


class _Located(NamedTuple):
    """What the databases say about flight code, before anything is compiled.

    Attributes:
        placed: The tracked entries of every database, in database order.
        ready: The entries whose compiler may be run.
        listed: Each entry's source and the dependency list of its preprocess.
        header_deps: Each tracked header and the dependency list of its own one-line unit.
        files: The repository-relative paths that are flight code.
    """

    placed: list[Placed]
    ready: list[Entry]
    listed: dict[Path, tuple[Path, ...]]
    header_deps: dict[Path, tuple[Path, ...]]
    files: frozenset[str]


def _locate_flight(judge: _Warnings, databases: Sequence[str]) -> _Located:
    """Read the databases, preprocess their entries and the tracked headers, and take the flight files from them.

    Args:
        judge: The recorder of what could not be read.
        databases: The `[cpp] compile-commands` paths.

    Returns:
        What the databases say about flight code; the judge holds a line for each input it could not judge.
    """
    placed = _databases(judge, databases)
    entries = [item.entry for item in placed]
    ready = [entry for entry in entries if judge.compiler(entry)]
    directories = {entry.file: entry.directory for entry in reversed(entries)}
    listed = {file: _absolute(paths, directories[file]) for file, paths in deps.lists(entries).items()}
    header_deps = _preprocessed(judge, entries)
    flight = deps.flight(judge.tree.root, entries, listed, header_deps, judge.tree.test)
    judge.flight = flight
    return _Located(placed, ready, listed, header_deps, flight)


def _warnings_part(tree: Tree) -> tuple[Part, Flight]:
    """Recompile every tracked entry of every database under the standard's warning set.

    Args:
        tree: The tracked files.

    Returns:
        The part and what it found out about flight code.
    """
    config = tree.config
    if config is None or config.cpp_compile_commands is None:
        return Part((NO_COMPILE_COMMANDS,), Verdict.NOT_JUDGED), Flight(frozenset(), (), {}, {}, {})
    judge = _Warnings(tree)
    located = _locate_flight(judge, config.cpp_compile_commands)
    placed, entries = located.placed, [item.entry for item in located.placed]
    listed, header_deps, flight = located.listed, located.header_deps, located.files
    for entry in located.ready:
        name = judge.name(entry)
        outcome = judge.compile(entry, name, flight=name in flight)
        judge.add(outcome.lines, outcome.verdict)
        judge.language(entry, listed.get(entry.file, ()))
    _alone(judge, entries, {path for paths in listed.values() for path in paths}, header_deps)
    flight_listed = {
        path for file, paths in listed.items() if tree.real.get(file.resolve()) in flight for path in paths
    }
    hosts = {
        header: deps.host(header, entries)
        for header in header_deps
        if tree.real.get(header.resolve()) in flight and header.resolve() not in flight_listed
    }
    return judge.part(), Flight(flight, tuple(placed), listed, header_deps, hosts)


def sarif_review(root: Path, sarif: Mapping[str, Any]) -> Review:
    """Review the C and C++ analysis's SARIF: the tracked files it did not extract and the flight scope.

    Args:
        root: The repository's root.
        sarif: The analysis's SARIF document.

    Returns:
        The flight scope, none when the document holds no result of an F´ rule and no compile database is named, and
        one entry for each tracked C or C++ file the analysis did not extract.

    Raises:
        SarifError: When the document lists no extracted files, or holds an F´ result and flight code cannot be told.
    """
    read = codeql.extracted(sarif)
    if read is None:
        raise SarifError(None, "no extracted-files diagnostics")
    missing = codeql.not_analysed(file_set(root), read)
    fprime = codeql.has_fprime_result(sarif)
    config = _config.read(root)
    if config is None or config.cpp_compile_commands is None:
        if fprime:
            raise SarifError(None, "results of F´ rules need [cpp] compile-commands to tell flight code")
        return Review(None, missing)
    judge = _Warnings(_read(root, config))
    located = _locate_flight(judge, config.cpp_compile_commands)
    unread = [line for line in judge.part().lines if line.startswith(NOT_JUDGED)]
    if fprime and unread:
        cause = unread[0].removeprefix(NOT_JUDGED)
        raise SarifError(None, f"results of F´ rules cannot be scoped to flight code: {cause}")
    return Review(Scope(codeql.FPRIME, located.files), missing)


def _search_list(compiler: str, directory: Path) -> tuple[Path, ...]:
    """Read the directories a compiler searches for `<...>` includes.

    Args:
        compiler: The compiler.
        directory: The directory to run in.

    Returns:
        The directories, which clang-tidy takes as `-isystem`; none when the compiler cannot be asked.
    """
    try:
        done = _run([compiler, "-E", "-x", "c++", "-v", "/dev/null"], directory)
    except OSError:
        return ()
    return tidy.search_list(done.stdout)


def _blanked(text: str, lines: Collection[int]) -> str:
    """Blank the NOLINT text of the given lines, keeping every line number.

    Args:
        text: A file's text.
        lines: The 1-based lines whose record is blanked.

    Returns:
        The text with each `NOLINT`, `NOLINTNEXTLINE` and their checks on those lines replaced by spaces.
    """
    return "".join(
        _NOLINT_TEXT.sub(lambda found: " " * len(found[0]), line) if number in lines else line
        for number, line in enumerate(text.splitlines(keepends=True), start=1)
    )


class Unit(NamedTuple):
    """One clang-tidy run: a source or a header and the compile arguments it runs under.

    Attributes:
        entry: The entry whose compiler's search list and directory the run takes.
        file: The file clang-tidy is given.
        arguments: The compile arguments after `--`.
        label: What the lines name when the run cannot be judged.
        closure: The tracked files the unit's compile reads.
    """

    entry: Entry
    file: str
    arguments: tuple[str, ...]
    label: str
    closure: frozenset[str]


def _arguments(entry: Entry, *, header: bool) -> tuple[str, ...]:
    """Take an entry's arguments for clang-tidy: not the compiler, the source nor the object.

    Args:
        entry: The entry.
        header: Whether the unit is a header, which clang-tidy is told is C++.

    Returns:
        The remaining arguments, led by `-x c++` for a header.
    """
    kept: list[str] = ["-x", "c++"] if header else []
    arguments = iter(entry.arguments[1:])
    for argument in arguments:
        if argument == "-o":
            next(arguments, None)
        elif entry.directory / argument != entry.file:
            kept.append(argument)
    return tuple(kept)


class _Tidy:
    """The clang-tidy runs of the `tidy` part and what they found.

    Attributes:
        tree: The tracked files.
        flight: What `warnings` found out about flight code.
        tool: The pinned clang-tidy.
    """

    tree: Tree
    flight: Flight
    tool: Path

    def __init__(self, tree: Tree, flight: Flight) -> None:
        """Start with nothing found.

        Args:
            tree: The tracked files.
            flight: What `warnings` found out about flight code.
        """
        self.tree = tree
        self.flight = flight
        self.tool = Path(sys.executable).with_name("clang-tidy")
        self.lines: list[str] = []
        self.verdicts: list[Verdict] = []
        self.found: list[tuple[str, int, str]] = []
        self._searches: dict[str, tuple[Path, ...]] = {}

    def command(self, unit: Unit, *options: str) -> list[str]:
        """Write the command that runs the shipped configuration over one unit.

        Args:
            unit: The unit.
            *options: Options to add before the file.

        Returns:
            The command.
        """
        compiler = unit.entry.arguments[0] if unit.entry.arguments else ""
        if compiler not in self._searches:
            self._searches[compiler] = _search_list(compiler, unit.entry.directory)
        return [
            str(self.tool),
            f"--config-file={TIDY_SETTINGS}",
            "--experimental-custom-checks",
            "--extra-arg=-Wno-unknown-warning-option",
            *(f"--extra-arg=-isystem{directory}" for directory in self._searches[compiler]),
            *options,
            unit.file,
            "--",
            *unit.arguments,
        ]

    def run(self, unit: Unit, *options: str, rerun: bool = False) -> bool:
        """Run clang-tidy over one unit and record what it found.

        Args:
            unit: The unit.
            *options: Options to add before the file.
            rerun: Whether this is the stale-record rerun, whose warnings are findings and are never printed.

        Returns:
            Whether the run could be judged.
        """
        try:
            done = _run(self.command(unit, *options), unit.entry.directory)
        except OSError as error:
            self.record((f"not judged: {unit.label}: {error}",), Verdict.NOT_JUDGED)
            return False
        read = tidy.read(done.stdout)
        if done.returncode != 0:
            text = tuple(done.stdout.splitlines())
            self.record((*text, f"not judged: clang-tidy exited {done.returncode}: {unit.label}"), Verdict.NOT_JUDGED)
            return False
        if read.config_errors:
            self.record(read.config_errors, Verdict.NOT_JUDGED)
            return False
        for found in read.warnings:
            path = self.tree.real.get((unit.entry.directory / found.path).resolve())
            if path is not None and rerun:
                self.found.append((path, found.line, found.check))
            elif path in self.flight.files:
                line = f"{found.path}:{found.line}:{found.column}: warning: {found.text} [{found.check}]"
                self.record((line,), Verdict.FAILED)
        return True

    def record(self, lines: Sequence[str], verdict: Verdict) -> None:
        """Record lines and a verdict, each line once.

        Args:
            lines: The lines.
            verdict: The verdict they carry.
        """
        self.lines.extend(line for line in dict.fromkeys(lines) if line not in self.lines)
        self.verdicts.append(verdict)


def _units(runs: _Tidy) -> list[Unit]:
    """List the units tidy runs: each flight entry once, each flight header no flight entry includes.

    Args:
        runs: The part's recorder.

    Returns:
        The units, entries first.
    """
    tree, flight = runs.tree, runs.flight
    units: list[Unit] = []
    seen: set[tuple[str, ...]] = set()
    for item in flight.entries:
        entry = item.entry
        name = tree.real[entry.file.resolve()]
        key = (str(entry.directory), str(entry.file), *entry.arguments)
        if name in flight.files and key not in seen:
            seen.add(key)
            closure = frozenset(tree.real[path] for path in flight.deps.get(entry.file, ()) if path in tree.real)
            units.append(Unit(entry, str(entry.file), _arguments(entry, header=False), name, closure | {name}))
    for header, host in flight.hosts.items():
        name = tree.real[header.resolve()]
        closure = frozenset(tree.real[path] for path in flight.header_deps[header] if path in tree.real)
        units.append(Unit(host, str(header), _arguments(host, header=True), name, closure | {name}))
    return units


def _stale(runs: _Tidy, units: Sequence[Unit], scratch: Path) -> None:
    """Find the records that suppress no finding, by one rerun for each unit that reads a file holding a record.

    Args:
        runs: The part's recorder.
        units: The units.
        scratch: A directory the overlay and the blanked copies are written to.
    """
    tree = runs.tree
    records = [
        record
        for path in sorted(runs.flight.files)
        if path in tree.texts
        for record in nolint.records(path, tree.texts[path])
    ]
    judged = True
    for index, unit in enumerate(units):
        held = {record.path for record in records} & unit.closure
        if not held:
            continue
        overlays = []
        for number, path in enumerate(sorted(held)):
            blanked = scratch / f"blank{index}-{number}"
            lines = {record.line for record in records if record.path == path}
            blanked.write_text(_blanked(tree.texts[path], lines), encoding="utf-8")
            overlays.append({"name": str(tree.root / path), "type": "file", "external-contents": str(blanked)})
        overlay = scratch / f"overlay{index}.json"
        overlay.write_text(json.dumps({**OVERLAY, "roots": overlays}), encoding="utf-8")
        judged = runs.run(unit, f"--vfsoverlay={overlay}", rerun=True) and judged
    if not judged:
        return
    lines = tuple(
        f"{item.record.path}:{item.record.line}: {item.code} suppresses no finding"
        for item in nolint.stale(records, runs.found)
    )
    runs.record(lines, Verdict.FAILED if lines else Verdict.PASSED)


def _tidy_part(tree: Tree, flight: Flight) -> Part:
    """Run clang-tidy over flight code under the shipped configuration and judge its records.

    Args:
        tree: The tracked files.
        flight: What `warnings` found out about flight code.

    Returns:
        The part.
    """
    runs = _Tidy(tree, flight)
    forms = tuple(
        f"{path}:{line}: NOLINT is not the record form (LANG-11)"
        for path in sorted(flight.files)
        if path in tree.texts
        for line in nolint.failures(tree.texts[path])
    )
    runs.record(forms, Verdict.FAILED if forms else Verdict.PASSED)
    units = _units(runs)
    for unit in units:
        runs.run(unit)
    with tempfile.TemporaryDirectory() as directory:
        _stale(runs, units, Path(directory))
    if Verdict.NOT_JUDGED in runs.verdicts:
        return Part(tuple(runs.lines), Verdict.NOT_JUDGED)
    return Part(tuple(runs.lines), Verdict.FAILED if Verdict.FAILED in runs.verdicts else Verdict.PASSED)


def _fpp_tool(name: str) -> str:
    """Find an FPP tool on the `PATH`, else beside the running interpreter.

    Args:
        name: The tool's name.

    Returns:
        The tool's path.
    """
    return shutil.which(name) or str(Path(sys.executable).with_name(name))


def _fpp_run(tool: str, files: Sequence[str], root: Path, *options: str) -> tuple[str, list[str]]:
    """Run an FPP tool over files and read its answer.

    Args:
        tool: The tool's name.
        files: The files, repository-relative.
        root: The repository's root.
        *options: The options before the files.

    Returns:
        The standard output, and the not-judged lines of a tool that cannot start or exits non-zero.
    """
    path = _fpp_tool(tool)
    try:
        done = subprocess.run(
            [path, *options, *files], cwd=root, capture_output=True, encoding="utf-8", errors="replace", check=False
        )
    except OSError as error:
        return "", [f"{NOT_JUDGED}{path}: {error.strerror}"]
    if done.returncode != 0:
        errors = done.stderr.strip().splitlines()
        return "", [f"{NOT_JUDGED}{tool} exited {done.returncode}", *errors[-1:]]
    return done.stdout, []


def _fpp_part(tree: Tree) -> Part:
    """Judge the tracked `.fpp` files that are not test code against the F´ style guide's Pascal case and layout.

    Args:
        tree: The tracked files.

    Returns:
        The part.
    """
    root = tree.root
    listing = subprocess.run(
        ["git", "ls-files", "-z", "--", "*.fpp"], cwd=root, check=True, stdout=subprocess.PIPE
    ).stdout
    tracked = sorted(os.fsdecode(name) for name in listing.split(b"\0") if name)
    product = _coverage.locations(root, tree.config.product_code if tree.config else ()).files
    tests = _coverage.test_code(tracked, (), product)
    files = [path for path in tracked if path not in tests]
    if not files:
        return Part((), Verdict.PASSED)
    text, problems = _fpp_run("fpp-locate-defs", files, root)
    if problems:
        return Part(tuple(problems), Verdict.NOT_JUDGED)
    try:
        found = fpp.definitions(text)
    except fpp.FppOutput as error:
        return Part((f"{NOT_JUDGED}{error}",), Verdict.NOT_JUDGED)
    holders = sorted({str(item.path) for item in found if item.kind == "instance"})
    topologies: set[tuple[str, tuple[str, ...]]] = set()
    for holder in holders:
        ast, problems = _fpp_run("fpp-syntax", [holder], root, "-a")
        if problems:
            return Part(tuple(problems), Verdict.NOT_JUDGED)
        topologies |= {(holder, name) for name in fpp.topologies(ast)}
    judged = [item._replace(kind="topology") if (str(item.path), item.name) in topologies else item for item in found]
    lines = fpp.failures(judged)
    return Part(lines, Verdict.FAILED if lines else Verdict.PASSED)


def _undefined_part(tree: Tree, cppcheck: Path) -> Part:
    """Judge the tracked files against the undefined behaviour cppcheck finds, whether or not a test runs the path.

    Args:
        tree: The tracked files.
        cppcheck: The pinned cppcheck.

    Returns:
        The part.
    """
    config = tree.config
    if config is None or config.cpp_compile_commands is None:
        return Part((NO_COMPILE_COMMANDS,), Verdict.NOT_JUDGED)
    lines: list[str] = []
    for database in config.cpp_compile_commands:
        done = subprocess.run(
            [
                str(cppcheck),
                f"--project={tree.root / database}",
                "--enable=warning",
                "--quiet",
                f"--template={CPPCHECK_TEMPLATE}",
            ],
            cwd=tree.root,
            capture_output=True,
            encoding="utf-8",
            errors="replace",
            check=False,
        )
        text = f"{done.stdout}\n{done.stderr}"
        if done.returncode != 0 and not text.strip():
            return Part((f"{NOT_JUDGED}cppcheck exited {done.returncode}: {database}",), Verdict.NOT_JUDGED)
        for record in text.splitlines():
            fields = record.split("\t", 5)
            if len(fields) != 6 or fields[2] not in ("error", "warning") or not fields[4].isdigit():
                continue
            path = tree.real.get((tree.root / fields[0]).resolve())
            if path is not None and int(fields[4]) in undefined.CWES:
                line = f"{path}:{fields[1]}: {fields[3]} (CWE-{fields[4]}): {fields[5]}"
                if line not in lines:
                    lines.append(line)
    return Part(tuple(lines), Verdict.FAILED if lines else Verdict.PASSED)


def _print(name: str, part: Part) -> Verdict:
    """Print a part under its header.

    Args:
        name: The part's name.
        part: The part.

    Returns:
        The part's verdict.
    """
    print(f"{NAME}: {name}", flush=True)
    for line in part.lines:
        print(line, flush=True)
    return part.verdict


def main() -> Verdict:
    """Run every part, each under its header.

    Returns:
        NOTHING_TO_JUDGE for a repository tracking no C or C++ file, NOT_JUDGED when a part could not judge, FAILED
        if a part failed, else PASSED.
    """
    root = Path.cwd()
    config = _config.load(root, NAME)
    if not file_set(root):
        return Verdict.NOTHING_TO_JUDGE
    clang_format = _mise.executable(NAME, tool="conda:clang-format", binary="clang-format")
    doxygen = _mise.executable(NAME, tool="conda:doxygen", binary="doxygen")
    cppcheck = _mise.executable(NAME, tool="conda:cppcheck", binary="cppcheck")
    tree = _read(root, config)
    verdicts = [
        _print("toolchain", _toolchain_part(tree)),
        _print("floor", _floor_part(tree)),
        _print("format", _format_part(tree, clang_format)),
    ]
    warned, flight = _warnings_part(tree)
    verdicts.append(_print("warnings", warned))
    verdicts += [
        _print("docs", _docs_part(tree, doxygen)),
        _print("line length", _line_length_part(tree)),
        _print("utf-8", _utf8_part(tree)),
        _print("pragmas", _pragmas_part(tree)),
        _print("tidy", _tidy_part(tree, flight)),
        _print("fpp", _fpp_part(tree)),
        _print("undefined", _undefined_part(tree, cppcheck)),
    ]
    if Verdict.NOT_JUDGED in verdicts:
        return Verdict.NOT_JUDGED
    return Verdict.FAILED if Verdict.FAILED in verdicts else Verdict.PASSED
