"""The real CodeQL CLI over seed trees, and the query set `cpp` ships read into the suite the leg's action builds.

Never shipped. The CLI does not read `codeql-config.yml`; the action does. `write_suite` is the one reader: `packs:`
entries become query selections of their pack, the remote `uses:` entry F´'s query directory (fetched at its sha),
`cpp`'s own `queries/` pack one more directory, and `query-filters:` the suite's `exclude` and `include`
instructions in order. Its fidelity to the action is the recorded run that reads the leg's SARIF rule list beside
the suite it resolves. Every call passes `--threads=2 --ram=2048`.
"""

import json
import re
import shutil
import subprocess
from collections.abc import Mapping
from pathlib import Path
from typing import Any, NamedTuple

import yaml

from wise_ci import _runner

THREADS = ("--threads=2", "--ram=2048")
LANGUAGE = "cpp"
REMOTE = re.compile(r"^(?P<owner>[^/]+)/(?P<repository>[^/@]+)/(?P<path>[^@]+)@(?P<sha>[0-9a-f]{40})$")
IDENTIFIER = re.compile(r"@id\s+(\S+)")
JPL_PREFIXES = ("cpp/jpl-c/", "cpp/fprime/")
JPL_IDS = Path(__file__).resolve().parent / "captures" / "cpp" / "jpl-c-ids.txt"

CERT = "c/cert/"
JSF = "cpp/jsf/"
FLOAT_OVERFLOW = "wise-ci/cpp/float-overflow"
DYNAMIC_MEMORY = "wise-ci/fprime/dynamic-memory-after-init"
SYSTEM_TYPEDEF = "wise-ci/fprime/system-typedef"
IMPLICIT_THIS = "wise-ci/fprime/implicit-this"
UNQUALIFIED_STATIC = "wise-ci/fprime/unqualified-static"


def branching(name: str, branches: int) -> str:
    """Write a function holding that many `if` statements, so its cyclomatic complexity is one more.

    Args:
        name: The function's name, unique in the seed tree, as CodeQL drops a function defined twice.
        branches: The number of `if` statements.

    Returns:
        The function's source.
    """
    tests = "".join(f"    if (value == {number}) {{\n        return {number};\n    }}\n" for number in range(branches))
    return f"int {name}(int value) {{\n{tests}    return 0;\n}}\n"


SEEDS: dict[str, str] = {
    "av/av162.cpp": "bool mixed(long long s, unsigned int u) { return s < u; }\n",
    "av/av180.cpp": "short narrow(int wide) { return wide; }\n",
    "av/av202.cpp": "bool same(double a, double b) { return a == b; }\n",
    "av/av3_21.cpp": branching("over_limit", 20),
    "av/av3_20.cpp": branching("at_limit", 19),
    "cert/int33.c": "unsigned int quotient_c(unsigned int a, unsigned int b) { return a / b; }\n",
    "cert/int33.cpp": "unsigned int quotient(unsigned int a, unsigned int b) { return a / b; }\n",
    "cert/flp32.c": "#include <math.h>\ndouble inverse_c(double x) { return acos(x); }\n",
    "cert/flp32.cpp": "#include <cmath>\ndouble inverse(double x) { return std::acos(x); }\n",
    "cert/int32_add.cpp": "int add_unguarded(int a, int b) { return a + b; }\n",
    "cert/int32_mul.cpp": "int multiply(int a, int b) { return a * b; }\n",
    "cert/int32_div.cpp": (
        "int divide(int a, int b) {\n    if (b == 0) {\n        return 0;\n    }\n    return a / b;\n}\n"
    ),
    "cert/int32_guarded.cpp": (
        "int add_guarded(int a, int b) {\n"
        "    if (a > -1000 && a < 1000 && b > -1000 && b < 1000) {\n"
        "        return a + b;\n"
        "    }\n"
        "    return 0;\n"
        "}\n"
    ),
    "cert/int30_sub.cpp": "unsigned int subtract(unsigned int a, unsigned int b) { return a - b; }\n",
    "cert/int30_cert.cpp": (
        "unsigned int subtract_checked(unsigned int a, unsigned int b) {\n"
        "    unsigned int difference = 0U;\n"
        "    if (a < b) {\n"
        "        difference = 0U;\n"
        "    } else {\n"
        "        difference = a - b;\n"
        "    }\n"
        "    return difference;\n"
        "}\n"
    ),
    "valid.cpp": "typedef unsigned int U32;\nU32 zero() { return 0U; }\n",
    "jpl/stock.cpp": (
        "typedef unsigned int U32;\nU32 factorial(U32 n) { return n == 0U ? 1U : n * factorial(n - 1U); }\n"
    ),
    "jpl/printf.cpp": '#include <cstdio>\nvoid say() { std::printf("seed"); }\n',
    "jpl/fp_bad.cpp": (
        "#include <cassert>\n"
        "typedef unsigned int U32;\n"
        "static U32 twice(U32 value) { return value * 2U; }\n"
        "void run() {\n"
        "    int count = 0;\n"
        "    assert(++count > 0);\n"
        "    twice(3U);\n"
        "    while (count != 9) {\n"
        "        count = 1;\n"
        "    }\n"
        "}\n"
    ),
    "jpl/fp_ok.cpp": (
        "#include <cassert>\n"
        "typedef unsigned int U32;\n"
        "static U32 twice(U32 value) { return value * 2U; }\n"
        "void run() {\n"
        "    U32 total = 0U;\n"
        "    assert(total == 0U);\n"
        "    const U32 doubled = twice(total);\n"
        "    for (U32 index = 0U; index < 4U; ++index) {\n"
        "        total += index;\n"
        "    }\n"
        "    (void)doubled;\n"
        "}\n"
    ),
    "cmake/FPrime.cmake": "",
    "Fw/FwTypes.hpp": (
        "#ifndef FW_FWTYPES_HPP\n"
        "#define FW_FWTYPES_HPP\n"
        "typedef unsigned int U32;\n"
        "typedef double F64;\n"
        "typedef unsigned long FwSizeType;\n"
        "#endif\n"
    ),
    "gen/ProbeComponentAc.hpp": (
        "#ifndef GEN_PROBECOMPONENTAC_HPP\n"
        "#define GEN_PROBECOMPONENTAC_HPP\n"
        '#include "Fw/FwTypes.hpp"\n'
        "class ProbeComponentBase {\n"
        "  public:\n"
        "    virtual ~ProbeComponentBase() {}\n"
        "  protected:\n"
        "    virtual void schedIn_handler(U32 context) = 0;\n"
        "    virtual void reset_cmdHandler(U32 opCode) = 0;\n"
        "    virtual void preamble() {}\n"
        "};\n"
        "#endif\n"
    ),
    "flight/Probe.hpp": (
        "#ifndef FLIGHT_PROBE_HPP\n"
        "#define FLIGHT_PROBE_HPP\n"
        "#include <cstddef>\n"
        "#include <vector>\n"
        '#include "gen/ProbeComponentAc.hpp"\n'
        "class Probe final : public ProbeComponentBase {\n"
        "  public:\n"
        "    Probe();\n"
        "    void init(U32 size);\n"
        "  private:\n"
        "    void schedIn_handler(U32 context) override;\n"
        "    void reset_cmdHandler(U32 opCode) override;\n"
        "    void grow();\n"
        "    void keep(U32 value);\n"
        "    U32* m_buffer;\n"
        "    U32 m_count;\n"
        "    std::vector<U32> m_history;\n"
        "    static U32 s_instances;\n"
        "    static void count();\n"
        "};\n"
        "#endif\n"
    ),
    "flight/Probe.cpp": (
        '#include "flight/Probe.hpp"\n'
        "#include <cstring>\n"
        "\n"
        "U32 Probe::s_instances = 0;  // static-definition\n"
        "\n"
        "Probe::Probe() : m_buffer(new U32[4]), m_count(0) {}  // constructor-new\n"
        "\n"
        "void Probe::init(U32 size) {\n"
        "    delete[] this->m_buffer;  // init-delete\n"
        "    this->m_buffer = new U32[size];  // init-new\n"
        "}\n"
        "\n"
        "void Probe::count() {\n"
        "    Probe::s_instances++;\n"
        "}\n"
        "\n"
        "void Probe::grow() {\n"
        "    U32* bigger = new U32[8];  // helper-new\n"
        "    delete[] this->m_buffer;  // helper-delete\n"
        "    this->m_buffer = bigger;\n"
        "}\n"
        "\n"
        "void Probe::keep(U32 value) {\n"
        "    this->m_history.push_back(value);  // push-back\n"
        "}\n"
        "\n"
        "void Probe::schedIn_handler(U32 context) {\n"
        "    this->grow();  // handler-grow\n"
        "    this->keep(context);\n"
        "    m_count++;  // implicit-increment\n"
        "    keep(m_count);  // implicit-call\n"
        "    s_instances++;  // unqualified-increment\n"
        "    count();  // unqualified-call\n"
        "    Probe::count();  // call-through-class\n"
        "    this->m_count = Probe::s_instances;  // qualified-access\n"
        "}\n"
        "\n"
        "void Probe::reset_cmdHandler(U32 opCode) {\n"
        "    this->m_count = opCode;\n"
        '    const size_t length = std::strlen("reset");  // size-type\n'
        "    const FwSizeType kept = static_cast<FwSizeType>(length);  // fprime-type\n"
        "    this->m_count = static_cast<U32>(kept);\n"
        "}\n"
    ),
    "flight/Stream.cpp": (
        "#include <streambuf>\n"
        '#include "Fw/FwTypes.hpp"\n'
        "class Sink final : public std::streambuf {\n"
        "  protected:\n"
        "    std::streamsize xsputn(const char* s, std::streamsize n) override {\n"
        "        this->m_written += static_cast<U32>(n);\n"
        "        return s == nullptr ? 0 : n;\n"
        "    }\n"
        "  private:\n"
        "    U32 m_written = 0;\n"
        "};\n"
    ),
    "flight/Overflow.cpp": (
        '#include "Fw/FwTypes.hpp"\n'
        "F64 square(F64 x) { return x * x; }  // unguarded-square\n"
        "F64 sum(F64 a, F64 b) { return a + b; }  // unguarded-sum\n"
        "F64 guardedInside(F64 x) {\n"
        "    if (x > -1.0e150 && x < 1.0e150) {\n"
        "        return x * x;  // square-in-bounds\n"
        "    }\n"
        "    return 0.0;\n"
        "}\n"
    ),
}


def line_of(path: str, marker: str) -> int:
    """Find the line of a seed that carries a marker.

    Args:
        path: The seed's path.
        marker: The text that one line of the seed holds.

    Returns:
        The line's number, counted from 1.
    """
    lines = [number for number, text in enumerate(SEEDS[path].splitlines(), start=1) if marker in text]
    assert len(lines) == 1, f"{path}: {marker!r} must mark one line, marks {lines}"
    return lines[0]


class Cli:
    """The CodeQL command line from the root `mise.toml`'s bundle, run under one environment.

    Attributes:
        executable: The `codeql` binary.
        environment: The environment every call runs under.
        caches: The directory of CodeQL's common caches, its downloaded packs among them.
    """

    executable: str
    environment: dict[str, str]
    caches: Path

    def __init__(self, environment: Mapping[str, str], caches: Path) -> None:
        """Find the bundle's `codeql`.

        Args:
            environment: The environment every call runs under.
            caches: The directory of CodeQL's common caches.
        """
        found = shutil.which("codeql", path=environment.get("PATH"))
        assert found is not None, "codeql: expected the root mise.toml's CodeQL bundle on PATH, found none"
        self.executable = found
        self.environment = dict(environment)
        self.caches = caches

    def run(self, *arguments: str, cwd: Path | None = None) -> str:
        """Run the CLI once, with its common caches.

        Args:
            *arguments: The command and its arguments.
            cwd: The working directory.

        Returns:
            Standard output.
        """
        done = subprocess.run(
            [self.executable, *arguments, f"--common-caches={self.caches}"],
            cwd=cwd,
            env=self.environment,
            capture_output=True,
            text=True,
            check=False,
        )
        assert done.returncode == 0, f"codeql {' '.join(arguments)} exited {done.returncode}: {done.stderr[-2000:]}"
        return done.stdout


class Suite(NamedTuple):
    """A query suite and the directories its packs are looked up in.

    Attributes:
        path: The `.qls` file.
        additional: The `--additional-packs` value.
    """

    path: Path
    additional: str


def own_pack() -> Path:
    """Find `cpp`'s own query pack from the discovered check, never retyped.

    Returns:
        The check's `queries/` directory.
    """
    check = next(found for found in _runner.discover(_runner.PACKAGE).checks if found.name == "cpp")
    return check.path / "queries"


def shipped_config() -> dict[str, Any]:
    """Read the CodeQL configuration `cpp` ships.

    Returns:
        The parsed file.
    """
    check = next(found for found in _runner.discover(_runner.PACKAGE).checks if found.name == "cpp")
    config: dict[str, Any] = yaml.safe_load((check.path / _runner.CODEQL_CONFIG).read_text(encoding="utf-8"))
    return config


def remote_queries(config: Mapping[str, Any]) -> str:
    """Name the one remote query directory a configuration uses.

    Args:
        config: The parsed configuration.

    Returns:
        The `owner/repository/path@sha` text of its one `uses:` entry that is not a local path.
    """
    named = [entry["uses"] for entry in config["queries"] if not entry["uses"].startswith("./")]
    assert len(named) == 1, f"expected one remote queries entry, found {named}"
    return str(named[0])


def fetch(uses: str, directory: Path, environment: Mapping[str, str]) -> Path:
    """Fetch a remote query directory at its sha, the bytes the sha fixes.

    Args:
        uses: The `owner/repository/path@sha` text.
        directory: Where the sparse checkout goes.
        environment: The environment git runs under.

    Returns:
        The query directory.
    """
    named = REMOTE.match(uses)
    assert named is not None, f"expected owner/repository/path@sha, found {uses!r}"
    steps = (
        ["init", "-q"],
        ["remote", "add", "origin", f"https://github.com/{named['owner']}/{named['repository']}.git"],
        ["sparse-checkout", "set", "--no-cone", f"/{named['path']}/"],
        ["fetch", "-q", "--depth", "1", "--filter=blob:none", "origin", named["sha"]],
        ["checkout", "-q", "FETCH_HEAD"],
    )
    directory.mkdir(parents=True)
    for step in steps:
        done = subprocess.run(
            ["git", "-C", str(directory), *step], env=dict(environment), capture_output=True, text=True, check=False
        )
        assert done.returncode == 0, f"git {' '.join(step)} exited {done.returncode}: {done.stderr[-1000:]}"
    return directory / named["path"]


def write_suite(cli: Cli, config: Mapping[str, Any], fprime: Path, directory: Path) -> Suite:
    """Turn the shipped configuration into a query suite and download the packs it names by version.

    Args:
        cli: The CLI that downloads the packs.
        config: The parsed configuration.
        fprime: F´'s fetched query directory.
        directory: Where the suite file is written.

    Returns:
        The suite and the directories of its local packs.
    """
    instructions: list[dict[str, Any]] = []
    for entry in config["packs"]:
        pack, _, path = entry.partition(":")
        name, _, version = pack.partition("@")
        selection: dict[str, Any] = {("query" if path.endswith(".ql") else "queries"): path, "from": name}
        if version:
            selection["version"] = version
            cli.run("pack", "download", pack)
        instructions.append(selection)
    local = (fprime, own_pack())
    for query_directory in local:
        name = yaml.safe_load((query_directory / "qlpack.yml").read_text(encoding="utf-8"))["name"]
        instructions.append({"queries": ".", "from": name})
    instructions.extend(config["query-filters"])
    directory.mkdir(parents=True, exist_ok=True)
    path = directory / "query-set.qls"
    path.write_text(yaml.safe_dump(instructions), encoding="utf-8")
    return Suite(path, ":".join(str(found) for found in local))


def resolved_ids(cli: Cli, suite: Suite) -> frozenset[str]:
    """Resolve a suite to the query IDs it selects, with no database.

    Args:
        cli: The CLI.
        suite: The suite.

    Returns:
        Each selected query's `@id`.
    """
    listed = cli.run("resolve", "queries", "--format=json", f"--additional-packs={suite.additional}", str(suite.path))
    identifiers = set()
    for path in json.loads(listed):
        found = IDENTIFIER.search(Path(path).read_text(encoding="utf-8"))
        assert found is not None, f"{path}: no @id"
        identifiers.add(found[1])
    return frozenset(identifiers)


def jpl_ids() -> frozenset[str]:
    """Read the captured IDs of the JPL_C selection.

    Returns:
        The 42 query IDs.
    """
    return frozenset(JPL_IDS.read_text(encoding="utf-8").split())


class Findings(NamedTuple):
    """The results of one analysis, one tuple per result.

    Attributes:
        results: Each result's query ID, file (relative to the seed tree) and line.
    """

    results: tuple[tuple[str, str, int], ...]

    def files(self, rule: str) -> frozenset[str]:
        """List the files a rule fires in.

        Args:
            rule: The query ID.

        Returns:
            The files.
        """
        return frozenset(path for found, path, _ in self.results if found == rule)

    def lines(self, rule: str, path: str) -> frozenset[int]:
        """List the lines a rule fires at in one file.

        Args:
            rule: The query ID.
            path: The file.

        Returns:
            The lines.
        """
        return frozenset(line for found, where, line in self.results if found == rule and where == path)

    def rules(self, path: str) -> frozenset[str]:
        """List every rule that fires in one file.

        Args:
            path: The file.

        Returns:
            The query IDs.
        """
        return frozenset(found for found, where, _ in self.results if where == path)


def analyse(cli: Cli, suite: Suite, tree: Mapping[str, str], directory: Path) -> Findings:
    """Create one database over a seed tree with no build and analyse it with a suite.

    Args:
        cli: The CLI.
        suite: The suite.
        tree: The seed files, by path.
        directory: Where the tree, the database and the SARIF go.

    Returns:
        The results.
    """
    source = directory / "src"
    for path, text in tree.items():
        (source / path).parent.mkdir(parents=True, exist_ok=True)
        (source / path).write_text(text, encoding="utf-8")
    database = directory / "database"
    cli.run(
        "database",
        "create",
        str(database),
        f"--language={LANGUAGE}",
        "--build-mode=none",
        f"--source-root={source}",
        *THREADS,
    )
    output = directory / "seeds.sarif"
    cli.run(
        "database",
        "analyze",
        str(database),
        str(suite.path),
        f"--additional-packs={suite.additional}",
        "--format=sarif-latest",
        f"--output={output}",
        *THREADS,
    )
    return read_sarif(output)


def read_sarif(path: Path) -> Findings:
    """Read the results of a SARIF file.

    Args:
        path: The file.

    Returns:
        Each result's query ID, file and first line.
    """
    document = json.loads(path.read_text(encoding="utf-8"))
    found: list[tuple[str, str, int]] = []
    for run in document["runs"]:
        for result in run.get("results", []):
            physical = result["locations"][0]["physicalLocation"]
            found.append((result["ruleId"], physical["artifactLocation"]["uri"], physical["region"]["startLine"]))
    return Findings(tuple(found))
