"""Specifies `cpp`'s CodeQL hooks: the query set against the real CLI, and the review of the analysis's SARIF.

`TestSarifReview` is unit over the seed run's SARIF, captured from CodeQL 2.27.7 at `_testing/captures/cpp/seeds.sarif`:
one run holding the `cpp/baseline/expected-extracted-files` and `cpp/diagnostics/successfully-extracted-files`
notifications and the five `wise-ci/` results. It reads the pure functions of `cpp.codeql`; the hook that uses them is
`cpp/check_test.py`'s.

`TestQuerySet`, `TestJplSuite` and `TestWiseCiQueries` run the real CodeQL CLI from the root `mise.toml`'s bundle
over one session database of the seed tree (`_testing/codeql.py`), under the suite the shipped
`codeql-config.yml` resolves to.
They are the only classes that fetch it, and the plain job deselects them by name.
"""

import os
from typing import NamedTuple

import pytest

from wise_ci._testing import codeql as contract
from wise_ci.cpp import codeql, fixtures


class TestSarifReview:
    """`cpp.codeql`'s pure reading of the SARIF: the extracted files and the tracked files the analysis did not read."""

    @pytest.mark.parametrize(
        "path",
        [
            pytest.param(fixtures.LACKING, id="the-captures-lacking-file"),
            pytest.param("flight/Extra.C", id="a-dot-C-file-codeql-never-extracts"),
        ],
    )
    def test_a_tracked_c_or_cpp_file_the_extracted_list_lacks_is_one_not_analysed_entry(self, path: str) -> None:
        """The file is in the tracked set and not in the extracted list, which the expected list lacks too: one entry.

        Args:
            path: The tracked file the extracted list lacks.
        """
        files = [*fixtures.listed(fixtures.seeds(), fixtures.EXTRACTED), path]

        found = codeql.not_analysed(files, codeql.extracted(fixtures.seeds()) or ())

        assert found == (fixtures.not_extracted(path),), f"the entries were {found!r}"

    def test_a_file_the_extracted_list_lacks_that_is_not_in_the_tracked_set_is_no_entry(self) -> None:
        """The expected list names `flight/Unextracted.cpp`, which the repository does not track: no entry."""
        files = fixtures.listed(fixtures.seeds(), fixtures.EXTRACTED)

        found = codeql.not_analysed(files, codeql.extracted(fixtures.seeds()) or ())

        assert found == (), f"the entries were {found!r}"

    def test_no_expected_list_changes_the_extracted_files_read(self) -> None:
        """The reading does not use the baseline's expected list: without it the same files are read."""
        document = fixtures.without_notifications(fixtures.seeds(), fixtures.EXPECTED)

        read = codeql.extracted(document)

        assert read == frozenset(fixtures.listed(fixtures.seeds(), fixtures.EXTRACTED)), f"the files read were {read!r}"

    def test_a_notification_location_with_no_uri_is_skipped(self) -> None:
        """An extracted-files notification whose location names no file adds none to the files read."""
        document = fixtures.seeds()
        document["runs"][0]["invocations"][0]["toolExecutionNotifications"].append(
            {"descriptor": {"id": fixtures.EXTRACTED}, "locations": [{"physicalLocation": {"artifactLocation": {}}}]}
        )

        read = codeql.extracted(document)

        assert read == frozenset(fixtures.listed(fixtures.seeds(), fixtures.EXTRACTED)), f"the files read were {read!r}"


class QuerySeed(NamedTuple):
    """One seed of the query set and what its rule does with it.

    Attributes:
        rule: The query ID.
        path: The seed file.
        fires: Whether the rule fires in the file.
    """

    rule: str
    path: str
    fires: bool


AV3 = f"{contract.JSF}av-rule-3"
INT33 = f"{contract.CERT}div-or-rem-by-zero"
FLP32 = f"{contract.CERT}unchecked-range-domain-pole-errors"
INT32 = f"{contract.CERT}signed-integer-overflow"
INT30 = f"{contract.CERT}unsigned-integer-operations-wrap-around"
QUERY_SEEDS = [
    QuerySeed(f"{contract.JSF}av-rule-162", "av/av162.cpp", True),
    QuerySeed(f"{contract.JSF}av-rule-180", "av/av180.cpp", True),
    QuerySeed(f"{contract.JSF}av-rule-202", "av/av202.cpp", True),
    QuerySeed(AV3, "av/av3_21.cpp", True),
    QuerySeed(AV3, "av/av3_20.cpp", False),
    QuerySeed(INT33, "cert/int33.c", True),
    QuerySeed(INT33, "cert/int33.cpp", True),
    QuerySeed(FLP32, "cert/flp32.c", True),
    QuerySeed(FLP32, "cert/flp32.cpp", True),
    QuerySeed(INT32, "cert/int32_add.cpp", True),
    QuerySeed(INT32, "cert/int32_mul.cpp", True),
    QuerySeed(INT32, "cert/int32_div.cpp", True),
    QuerySeed(INT32, "cert/int32_guarded.cpp", False),
    QuerySeed(INT30, "cert/int30_sub.cpp", True),
    QuerySeed(INT30, "cert/int30_cert.cpp", False),
]
FPRIME_BASIC_INT = "cpp/fprime/jpl-c/basic-int-types"
STOCK_BASIC_INT = "cpp/jpl-c/basic-int-types"
FPRIME_MAP = [
    pytest.param(FPRIME_BASIC_INT, id="cpp-3-basic-int-types"),
    pytest.param("cpp/fprime/jpl-c/use-of-assertions-side-effect", id="cpp-29-assertion-side-effect"),
    pytest.param("cpp/fprime/jpl-c/checking-return-values", id="cpp-32-checking-return-values"),
    pytest.param("cpp/fprime/jpl-c/loop-bounds", id="cpp-34-loop-bounds"),
]


@pytest.fixture(scope="session")
def cli(tmp_path_factory: pytest.TempPathFactory) -> contract.Cli:
    """Find the real CodeQL CLI, running under the environment the session started with.

    Args:
        tmp_path_factory: The session's temporary directory factory.

    Returns:
        The CLI, its common caches under the session's cache home.
    """
    return contract.Cli(os.environ, tmp_path_factory.getbasetemp() / "xdg-cache" / "codeql")


@pytest.fixture(scope="session")
def suite(cli: contract.Cli, tmp_path_factory: pytest.TempPathFactory) -> contract.Suite:
    """Read the shipped configuration into a suite, fetching F´'s query directory at the sha the file names.

    Args:
        cli: The CLI.
        tmp_path_factory: The session's temporary directory factory.

    Returns:
        The suite.
    """
    config = contract.shipped_config()
    root = tmp_path_factory.mktemp("codeql-suite")
    fprime = contract.fetch(contract.remote_queries(config), root / "fprime", cli.environment)
    return contract.write_suite(cli, config, fprime, root)


@pytest.fixture(scope="session")
def findings(cli: contract.Cli, suite: contract.Suite, tmp_path_factory: pytest.TempPathFactory) -> contract.Findings:
    """Create the one database of the seed tree and analyse it with the suite, once for the session.

    Args:
        cli: The CLI.
        suite: The suite.
        tmp_path_factory: The session's temporary directory factory.

    Returns:
        Every result of the analysis.
    """
    return contract.analyse(cli, suite, contract.SEEDS, tmp_path_factory.mktemp("codeql-database"))


class TestQuerySet:
    """The queries `codeql-config.yml` names, each over its seed, through the real CLI."""

    @pytest.mark.parametrize(
        "seed",
        [
            pytest.param(seed, id=f"{seed.rule.rsplit('/', 1)[1]}-{'fires' if seed.fires else 'passes'}-{seed.path}")
            for seed in QUERY_SEEDS
        ],
    )
    def test_a_rule_fires_in_its_seed_files_and_in_no_other_seed_of_the_set(
        self, findings: contract.Findings, seed: QuerySeed
    ) -> None:
        """The rule's results lie in exactly the files whose seeds it fires on, among the query set's own seeds.

        Args:
            findings: The session analysis.
            seed: The seed and whether its rule fires in it.
        """
        own = {found.path for found in QUERY_SEEDS}
        expected = {found.path for found in QUERY_SEEDS if found.rule == seed.rule and found.fires}

        fired = findings.files(seed.rule) & own

        assert fired == expected, f"{seed.rule} fired in {sorted(fired)}, the seeds expect {sorted(expected)}"

    def test_the_valid_file_raises_nothing(self, findings: contract.Findings) -> None:
        """No query of the suite has a result in the valid file.

        Args:
            findings: The session analysis.
        """
        assert findings.rules("valid.cpp") == frozenset(), f"valid.cpp raised {sorted(findings.rules('valid.cpp'))}"


class TestJplSuite:
    """The JPL_C selection: the `packs:` entry, F´'s remote `uses:` and the three filters, through the real CLI."""

    def test_the_resolved_query_set_is_the_captured_42_ids(self, cli: contract.Cli, suite: contract.Suite) -> None:
        """`codeql resolve queries` over the suite selects the JPL_C and F´ queries the capture lists, no more or fewer.

        Args:
            cli: The CLI.
            suite: The suite.
        """
        resolved = {found for found in contract.resolved_ids(cli, suite) if found.startswith(contract.JPL_PREFIXES)}

        assert resolved == contract.jpl_ids(), (
            f"extra {sorted(resolved - contract.jpl_ids())}, missing {sorted(contract.jpl_ids() - resolved)}"
        )

    def test_a_stock_query_f_prime_does_not_refine_fires_on_its_seed(self, findings: contract.Findings) -> None:
        """The `packs:` entry selects the stock JPL_C queries: recursion, which F´ does not refine, fires.

        Args:
            findings: The session analysis.
        """
        assert "jpl/stock.cpp" in findings.files("cpp/jpl-c/recursion"), "cpp/jpl-c/recursion did not fire"

    def test_the_f_prime_refinement_fires_on_a_bare_int(self, findings: contract.Findings) -> None:
        """The remote `uses:` at its sha brings F´'s `basic-int-types`, which fires on a bare `int`.

        Args:
            findings: The session analysis.
        """
        assert "jpl/fp_bad.cpp" in findings.files(FPRIME_BASIC_INT), f"{FPRIME_BASIC_INT} did not fire"

    def test_the_stock_query_the_refinement_replaces_does_not_fire(self, findings: contract.Findings) -> None:
        """The third filter excludes the stock `basic-int-types`: it has no result in any seed.

        Args:
            findings: The session analysis.
        """
        assert findings.files(STOCK_BASIC_INT) == frozenset(), f"{STOCK_BASIC_INT} fired"

    def test_f_prime_s_no_printf_does_not_fire_on_a_printf(self, findings: contract.Findings) -> None:
        """The first two filters keep F´'s other queries out: `no-printf` has no result over a `printf`.

        Args:
            findings: The session analysis.
        """
        assert findings.files("cpp/fprime/no-printf") == frozenset(), "cpp/fprime/no-printf fired"

    @pytest.mark.parametrize("rule", FPRIME_MAP)
    def test_a_mapped_f_prime_query_fires_on_the_bad_seed_and_not_on_the_ok_one(
        self, findings: contract.Findings, rule: str
    ) -> None:
        """The F´ query map: each mapped rule fires in `fp_bad.cpp` and `fp_ok.cpp` has none of it.

        Args:
            findings: The session analysis.
            rule: The mapped query's ID.
        """
        assert (rule in findings.rules("jpl/fp_bad.cpp"), rule in findings.rules("jpl/fp_ok.cpp")) == (True, False), (
            f"{rule}: bad fires in {sorted(findings.files(rule))}"
        )


PROBE = "flight/Probe.cpp"
OVERFLOW = "flight/Overflow.cpp"
STREAM = "flight/Stream.cpp"
RULE_FILES = {
    contract.FLOAT_OVERFLOW: {OVERFLOW},
    contract.DYNAMIC_MEMORY: {PROBE},
    contract.SYSTEM_TYPEDEF: {PROBE},
    contract.IMPLICIT_THIS: {PROBE},
    contract.UNQUALIFIED_STATIC: {PROBE},
}
WISE_CI_SEEDS = [
    pytest.param(contract.FLOAT_OVERFLOW, OVERFLOW, ("unguarded-square",), True, id="float-an-unguarded-product"),
    pytest.param(contract.FLOAT_OVERFLOW, OVERFLOW, ("unguarded-sum",), True, id="float-an-unguarded-sum"),
    pytest.param(contract.FLOAT_OVERFLOW, OVERFLOW, ("square-in-bounds",), False, id="float-a-guarded-product"),
    pytest.param(
        contract.DYNAMIC_MEMORY,
        PROBE,
        ("helper-new", "helper-delete", "handler-grow"),
        True,
        id="dynamic-memory-a-helper-and-the-handlers-call",
    ),
    pytest.param(contract.DYNAMIC_MEMORY, PROBE, ("push-back",), True, id="dynamic-memory-push-back"),
    pytest.param(
        contract.DYNAMIC_MEMORY,
        PROBE,
        ("constructor-new", "init-delete", "init-new"),
        False,
        id="dynamic-memory-the-constructor-and-init",
    ),
    pytest.param(contract.SYSTEM_TYPEDEF, PROBE, ("size-type",), True, id="system-typedef-size-t"),
    pytest.param(contract.SYSTEM_TYPEDEF, PROBE, ("fprime-type",), False, id="system-typedef-fw-size-type"),
    pytest.param(contract.IMPLICIT_THIS, PROBE, ("implicit-increment", "implicit-call"), True, id="implicit-this-two"),
    pytest.param(
        contract.IMPLICIT_THIS,
        PROBE,
        ("constructor-new", "qualified-access", "handler-grow"),
        False,
        id="implicit-this-explicit-and-initializer-list",
    ),
    pytest.param(
        contract.UNQUALIFIED_STATIC,
        PROBE,
        ("unqualified-increment", "unqualified-call"),
        True,
        id="unqualified-static-two",
    ),
    pytest.param(
        contract.UNQUALIFIED_STATIC,
        PROBE,
        ("call-through-class", "qualified-access", "static-definition"),
        False,
        id="unqualified-static-qualified-and-definition",
    ),
]


class TestWiseCiQueries:
    """wise-ci's own five queries, shipped in `cpp`'s `queries/` pack, each over its seeds, through the real CLI."""

    @pytest.mark.parametrize(("rule", "path", "markers", "fires"), WISE_CI_SEEDS)
    def test_a_rule_fires_on_the_marked_lines_or_passes_them_and_fires_in_no_other_file(
        self, findings: contract.Findings, rule: str, path: str, markers: tuple[str, ...], fires: bool
    ) -> None:
        """Every marked line has a result of the rule, or none does, and the rule has results in no other seed file.

        Args:
            findings: The session analysis.
            rule: The query ID.
            path: The seed file the marked lines are in.
            markers: The marker comments of the lines.
            fires: Whether the rule has a result on each of them.
        """
        lines = {contract.line_of(path, marker) for marker in markers}

        reported = findings.lines(rule, path)

        on_lines = lines <= reported if fires else not lines & reported
        assert on_lines, f"{rule} reported {sorted(reported)} in {path}, the marked lines are {sorted(lines)}"
        assert findings.files(rule) == RULE_FILES[rule], f"{rule} fired in {sorted(findings.files(rule))}"

    def test_a_system_typedef_in_an_override_of_a_standard_virtual_is_not_reported(
        self, findings: contract.Findings
    ) -> None:
        """`std::streamsize` in an override of `std::streambuf::xsputn` has no result.

        Args:
            findings: The session analysis.
        """
        assert findings.lines(contract.SYSTEM_TYPEDEF, STREAM) == frozenset(), f"reported in {STREAM}"
