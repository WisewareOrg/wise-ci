"""Specifies `repo_floor`, which compares a repository's live GitHub state against the floor.

The state is the live rulesets and repository settings. The floor is stated once in WisewareOrg/.github's
repository-floor.yml (PROCESS.md PROC-011).

The pure comparison helpers (`values_equal`, `compare_fields`, `compare_ruleset`, `validate_floor_shape`) are each
exercised directly with plain dicts and lists in a class of their own: no YAML, no GitHub mock, no `main()`.
`TestRepoFloor` calls `main()` in-process, with `_github.request` mocked through `GithubMock` and the event payload
written at `GITHUB_EVENT_PATH`, and covers what only `main()` does: the read path (including malformed replies),
ruleset-name matching, bypass reporting, the repository-settings fetch and comparison, collecting every shortfall
rather than stopping at the first, ref selection, and the verdict.
"""

import base64
import json
import re
from email.message import Message
from pathlib import Path

import pytest
import yaml

from wise_ci import _github
from wise_ci._runner import Verdict
from wise_ci._testing.github import GithubMock
from wise_ci.repo_floor import check

API_URL = "https://api.github.com"
REPO = "WisewareOrg/wise-ci"

FLOOR_OWNER_REPO = "WisewareOrg/.github"
FLOOR_PATH = "repository-floor.yml"
FLOOR_URL = f"{API_URL}/repos/{FLOOR_OWNER_REPO}/contents/{FLOOR_PATH}"
RULESETS_URL = f"{API_URL}/repos/{REPO}/rulesets?per_page=100"
REPO_URL = f"{API_URL}/repos/{REPO}"
CONTENTS_URL = f"{API_URL}/repos/{REPO}/contents"
LISTED_DIRECTORIES = ("", "docs", ".github")

Reply = tuple[int, Message, object]


def _reply(body: object, status: int = 200, link: str | None = None) -> Reply:
    """A mocked reply, its headers the type `_github.request` hands back.

    Headers are case-insensitively keyed, so a reply built on this does not pin which case the check queries "Link" by.

    Args:
        body: The parsed body.
        status: The HTTP status.
        link: The `Link` header value, if any.

    Returns:
        The status, the headers and the body.
    """
    headers = Message()
    if link:
        headers["Link"] = link
    return status, headers, body


def _ruleset(
    name: str = "process-gates",
    target: str = "branch",
    enforcement: str = "active",
    conditions: dict | None = None,
    bypass_actors: list | None = None,
    rules: list | None = None,
) -> dict:
    """One floor ruleset entry, as a plain dict -- the builder `_floor_yaml` dumps to YAML.

    Args:
        name: The ruleset's name.
        target: The ruleset's target.
        enforcement: The ruleset's enforcement.
        conditions: The ruleset's conditions; the default branch when None.
        bypass_actors: The ruleset's bypass actors.
        rules: The ruleset's rules.

    Returns:
        The ruleset entry.
    """
    return {
        "name": name,
        "target": target,
        "enforcement": enforcement,
        "conditions": conditions
        if conditions is not None
        else {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}},
        "bypass_actors": bypass_actors or [],
        "rules": rules or [],
    }


def _floor_yaml(*rulesets: dict, repository: dict | None = None) -> str:
    """Dump floor rulesets to the floor file's YAML text.

    Args:
        *rulesets: The floor ruleset entries.
        repository: The floor's `repository:` mapping; omitted when None.

    Returns:
        The YAML text.
    """
    floor = {"rulesets": list(rulesets)}
    if repository is not None:
        floor["repository"] = repository
    return yaml.safe_dump(floor, sort_keys=False)


# A single-ruleset floor used by most main()-level cases below that do not need a second ruleset or the real
# floor's own shape.
ONE_CONTEXT_FLOOR = _floor_yaml(
    _ruleset(
        rules=[
            {
                "type": "required_status_checks",
                "parameters": {"required_status_checks": [{"context": "check-branch", "integration_id": 15368}]},
            }
        ]
    )
)

# The real floor (PR 7's repository-floor.yml, captured in discovery): two rulesets, used for the "fully matches" /
# pagination / extras-pass scenario below.
REAL_FLOOR_YAML = """\
rulesets:
  - name: process-gates
    target: branch
    enforcement: active
    conditions:
      ref_name:
        include:
          - "~DEFAULT_BRANCH"
        exclude: []
    bypass_actors: []
    rules:
      - type: required_status_checks
        parameters:
          required_status_checks:
            - context: check-branch
              integration_id: 15368
            - context: pr-title
              integration_id: 15368
            - context: repo-floor
              integration_id: 15368

  - name: pull-request
    target: branch
    enforcement: active
    conditions:
      ref_name:
        include:
          - "~DEFAULT_BRANCH"
        exclude: []
    bypass_actors:
      - actor_type: OrganizationAdmin
        actor_id: null
        bypass_mode: pull_request
    rules:
      - type: pull_request
        parameters:
          required_approving_review_count: 0
      - type: deletion
      - type: non_fast_forward
"""


def _contents_body(yaml_text: str, sha: str = "deadbeef") -> dict:
    """GitHub's documented default (non-raw) shape for GET /repos/{o}/{r}/contents/{path}.

    Args:
        yaml_text: The floor file's YAML text.
        sha: The file's blob sha.

    Returns:
        The parsed response body.
    """
    return {
        "name": FLOOR_PATH,
        "path": FLOOR_PATH,
        "sha": sha,
        "encoding": "base64",
        "content": base64.b64encode(yaml_text.encode()).decode(),
    }


def _list_entry(
    ruleset_id: int,
    name: str,
    target: str = "branch",
    enforcement: str = "active",
    source_type: str = "Repository",
    source: str = REPO,
) -> dict:
    """One entry of a rulesets-list response.

    Args:
        ruleset_id: The ruleset's id.
        name: The ruleset's name.
        target: The ruleset's target.
        enforcement: The ruleset's enforcement.
        source_type: The ruleset's source type.
        source: The ruleset's source.

    Returns:
        The list entry.
    """
    return {
        "id": ruleset_id,
        "name": name,
        "target": target,
        "source_type": source_type,
        "source": source,
        "enforcement": enforcement,
        "node_id": "RRS_x",
        "_links": {"self": {"href": "x"}, "html": {"href": "x"}},
        "created_at": "2026-09-27T22:19:26.335-04:00",
        "updated_at": "2026-09-30T02:03:04.819-04:00",
    }


def _detail_body(
    ruleset_id: int,
    name: str,
    *,
    target: str = "branch",
    enforcement: str = "active",
    conditions: dict | None = None,
    rules: list | None = None,
    source_type: str = "Repository",
    source: str = REPO,
) -> dict:
    """The non-admin/workflow-token ruleset-detail shape (anon.json).

    It has no `bypass_actors` and no `current_user_can_bypass` key at all -- never an empty bypass list.

    Args:
        ruleset_id: The ruleset's id.
        name: The ruleset's name.
        target: The ruleset's target.
        enforcement: The ruleset's enforcement.
        conditions: The ruleset's conditions; the default branch when None.
        rules: The ruleset's rules.
        source_type: The ruleset's source type.
        source: The ruleset's source.

    Returns:
        The parsed response body.
    """
    if conditions is None:
        conditions = {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}}
    return {
        "id": ruleset_id,
        "name": name,
        "target": target,
        "source_type": source_type,
        "source": source,
        "enforcement": enforcement,
        "conditions": conditions,
        "rules": rules or [],
        "node_id": "RRS_x",
        "created_at": "2026-09-27T22:19:26.335-04:00",
        "updated_at": "2026-09-30T02:03:04.819-04:00",
        "_links": {"self": {"href": "x"}, "html": {"href": "x"}},
    }


def _repository_body(**settings: object) -> Reply:
    """Build the reply for GET /repos/{repo}.

    Args:
        **settings: The settings the repository reply carries.

    Returns:
        A 200 reply carrying the settings.
    """
    return _reply({"id": 1, "name": "wise-ci", **settings})


def _listing(directory: str, *entries: tuple[str, str]) -> Reply:
    """Build the reply for a contents listing.

    Args:
        directory: The listed directory, "" for the root.
        *entries: Each entry's name and type ("file" or "dir").

    Returns:
        A 200 reply listing the entries.
    """
    prefix = f"{directory}/" if directory else ""
    return _reply([{"name": name, "path": f"{prefix}{name}", "type": kind} for name, kind in entries])


# Floor-shape faults: validate_floor_shape is pure, so every case but one calls it directly; the last proves main()
# wires it in, before any API call beyond the floor fetch itself.
SHAPE_FAULTS = {
    "not_a_mapping": "- just\n- a\n- list\n",
    "no_rulesets_key": "other_key: 1\n",
    "rulesets_empty": "rulesets: []\n",
    "rulesets_not_a_list": "rulesets: {}\n",
    "entry_without_name": "rulesets:\n  - target: branch\n    enforcement: active\n    rules: []\n",
    "ruleset_name_not_a_string": (
        "rulesets:\n  - name: 123\n    target: branch\n    enforcement: active\n    rules: []\n"
    ),
    "rule_without_type": (
        "rulesets:\n  - name: x\n    target: branch\n    enforcement: active\n    rules:\n      - parameters: {}\n"
    ),
    "rule_type_not_a_string": (
        "rulesets:\n  - name: x\n    target: branch\n    enforcement: active\n    rules:\n      - type: 123\n"
    ),
    "required_status_checks_entry_not_a_mapping": (
        "rulesets:\n  - name: x\n    target: branch\n    enforcement: active\n"
        "    rules:\n      - type: required_status_checks\n        parameters:\n"
        "          required_status_checks:\n            - just-a-string\n"
    ),
    "duplicate_ruleset_names": (
        "rulesets:\n"
        "  - name: x\n    target: branch\n    enforcement: active\n    rules: []\n"
        "  - name: x\n    target: branch\n    enforcement: active\n    rules: []\n"
    ),
    "duplicate_rule_types": (
        "rulesets:\n  - name: x\n    target: branch\n    enforcement: active\n"
        "    rules:\n      - type: deletion\n      - type: deletion\n"
    ),
    "rules_a_mapping": "rulesets:\n  - name: x\n    enforcement: active\n    rules: {}\n",
    "rules_false": "rulesets:\n  - name: x\n    enforcement: active\n    rules: false\n",
    "rules_an_integer": "rulesets:\n  - name: x\n    enforcement: active\n    rules: 5\n",
    "rules_null": "rulesets:\n  - name: x\n    enforcement: active\n    rules:\n",
}


class TestValuesEqual:
    """`values_equal`, called directly with plain values."""

    @pytest.mark.parametrize(
        "floor_value,live_value,expected",
        [
            (0, False, False),
            (0, 0, True),
            ([1], [True], False),
            ([1], [1], True),
            (15368.0, 15368, False),
            (15368, 15368, True),
        ],
        ids=["int-vs-bool", "int-vs-int", "list-int-vs-bool", "list-int-vs-int", "float-vs-int", "int-vs-int-2"],
    )
    def test_values_equal_is_type_strict(self, floor_value: object, live_value: object, expected: bool) -> None:
        """0 != False, [1] != [True].

        A float integration_id never equals the int GitHub sends -- type-strict at every level, not only at the top.

        Args:
            floor_value: The value the floor states.
            live_value: The value the repository has.
            expected: Whether the values are expected to be equal.
        """
        assert check.values_equal(floor_value, live_value) == expected

    def test_values_equal_generic_list_with_one_extra_live_element_fails(self) -> None:
        """Unlike required_status_checks's own subset match.

        Every other list must be equal as a set -- one extra live element fails it.
        """
        assert not check.values_equal(["a", "b"], ["a", "b", "c"])

    def test_values_equal_generic_list_is_order_independent(self) -> None:
        """Values equal generic list is order independent."""
        assert check.values_equal(["a", "b"], ["b", "a"])

    def test_values_equal_list_of_mappings_compares_as_a_set(self) -> None:
        """Order carries no meaning at either nesting level: the list's own order, and each mapping's own key order."""
        floor = [{"tool": "CodeQL", "alerts_threshold": "errors"}, {"tool": "Snyk Code", "alerts_threshold": "all"}]
        live = [{"alerts_threshold": "all", "tool": "Snyk Code"}, {"tool": "CodeQL", "alerts_threshold": "errors"}]

        assert check.values_equal(floor, live)

    def test_values_equal_list_of_mappings_mismatch_fails(self) -> None:
        """Values equal list of mappings mismatch fails."""
        floor = [{"tool": "CodeQL", "alerts_threshold": "errors"}]
        live = [{"tool": "CodeQL", "alerts_threshold": "all"}]

        assert not check.values_equal(floor, live)

    def test_required_status_checks_floor_entry_matches_among_extra_live_entries(self) -> None:
        """required_status_checks allows extra live entries the floor does not name."""
        floor = [{"context": "check-branch"}]
        live = [{"context": "check-branch"}, {"context": "extra"}]

        assert check.values_equal(floor, live, key="required_status_checks")

    def test_required_status_checks_unknown_key_on_floor_entry_never_matches(self) -> None:
        """An unknown key on a floor entry can never be satisfied.

        It is compared exactly like every other field on the entry, not ignored.
        """
        floor = [{"context": "check-branch", "bogus": 1}]
        live = [{"context": "check-branch"}]

        assert not check.values_equal(floor, live, key="required_status_checks")

    def test_required_status_checks_integration_id_mismatch_fails(self) -> None:
        """Required status checks integration id mismatch fails."""
        floor = [{"context": "check-branch", "integration_id": 15368}]
        live = [{"context": "check-branch", "integration_id": 1}]

        assert not check.values_equal(floor, live, key="required_status_checks")

    def test_required_status_checks_integration_id_required_but_absent_live_fails(self) -> None:
        """The floor's context carries no integration_id key.

        Live must therefore carry none either -- a present integration_id of any value fails it, not only a differing
        one.
        """
        floor = [{"context": "check-branch"}]
        live = [{"context": "check-branch", "integration_id": 15368}]

        assert not check.values_equal(floor, live, key="required_status_checks")

    def test_required_status_checks_integration_id_both_absent_passes(self) -> None:
        """Required status checks integration id both absent passes."""
        floor = [{"context": "check-branch"}]
        live = [{"context": "check-branch"}]

        assert check.values_equal(floor, live, key="required_status_checks")


class TestCompareFields:
    """`compare_fields` and `not_verified`, called directly with plain dicts."""

    @pytest.fixture(autouse=True)
    def setup(self, capsys: pytest.CaptureFixture[str]) -> None:
        """Keep the capture fixture, which every case reads the printed lines from.

        Args:
            capsys: The pytest fixture capturing stdout and stderr.
        """
        self.capsys = capsys

    def test_compare_fields_null_floor_value_matches_a_live_key_present_and_null(self) -> None:
        """Compare fields null floor value matches a live key present and null."""
        assert check.compare_fields("x", {"actor_id": None}, {"actor_id": None})

    def test_compare_fields_null_floor_value_fails_against_an_absent_live_key(self) -> None:
        """An absent live key is a shortfall, never treated as an implicit null."""
        assert not check.compare_fields("x", {"actor_id": None}, {})

    def test_compare_fields_shortfall_names_the_full_key_path(self) -> None:
        """A nested mismatch is reported by its full key path.

        It is not only the leaf key -- this is what lets strict_required_status_checks_policy be told apart from any
        other field that mismatches the same way.
        """
        ok = check.compare_fields(
            "process-gates",
            {"required_status_checks": {"strict_required_status_checks_policy": True}},
            {"required_status_checks": {"strict_required_status_checks_policy": False}},
        )

        assert not ok
        err = self.capsys.readouterr().err
        assert (
            "repo_floor: shortfall: process-gates: "
            "required_status_checks.strict_required_status_checks_policy: floor True, repository False" in err
        )

    def test_compare_fields_matching_nested_value_passes(self) -> None:
        """Compare fields matching nested value passes."""
        assert check.compare_fields(
            "process-gates",
            {"required_status_checks": {"strict_required_status_checks_policy": True}},
            {"required_status_checks": {"strict_required_status_checks_policy": True}},
        )

    def test_not_verified_prints_the_line_on_stderr(self) -> None:
        """Not verified prints the line on stderr."""
        check.not_verified("repository", "delete_branch_on_merge")

        captured = self.capsys.readouterr()
        assert "repo_floor: not verified: repository: delete_branch_on_merge" in captured.err, captured.err
        assert "not verified" not in captured.out, "the not-verified line belongs on stderr only"

    def test_compare_fields_absent_key_is_not_verified_when_flagged(self) -> None:
        """Compare fields absent key is not verified when flagged."""
        ok = check.compare_fields("repository", {"allow_auto_merge": True}, {}, absent_not_verified=True)

        assert ok, "an absent key under absent_not_verified is not a shortfall"
        err = self.capsys.readouterr().err
        assert "repo_floor: not verified: repository: allow_auto_merge" in err, err
        assert "shortfall" not in err, f"an absent key must not be a shortfall: {err}"

    def test_compare_fields_absent_leaf_inside_a_present_mapping_names_the_leaf_path(self) -> None:
        """Compare fields absent leaf inside a present mapping names the leaf path."""
        floor = {"security_and_analysis": {"secret_scanning": {"status": "enabled"}}}
        live = {"security_and_analysis": {"secret_scanning": {}}}

        ok = check.compare_fields("repository", floor, live, absent_not_verified=True)

        assert ok, "an absent leaf is not a shortfall"
        err = self.capsys.readouterr().err
        assert "repo_floor: not verified: repository: security_and_analysis.secret_scanning.status" in err, err
        assert "shortfall" not in err, f"an absent leaf must not be a shortfall: {err}"

    def test_compare_fields_absent_whole_mapping_is_one_not_verified_line(self) -> None:
        """Compare fields absent whole mapping is one not verified line."""
        floor = {
            "security_and_analysis": {
                "secret_scanning": {"status": "enabled"},
                "secret_scanning_push_protection": {"status": "enabled"},
            }
        }

        ok = check.compare_fields("repository", floor, {}, absent_not_verified=True)

        assert ok, "an absent mapping is not a shortfall"
        err = self.capsys.readouterr().err
        assert err.count("repo_floor: not verified:") == 1, f"expected one line for the whole mapping: {err}"
        assert "repo_floor: not verified: repository: security_and_analysis\n" in err, err

    def test_compare_fields_absent_key_with_a_null_floor_value_is_not_verified(self) -> None:
        """Compare fields absent key with a null floor value is not verified."""
        ok = check.compare_fields("repository", {"custom_property": None}, {}, absent_not_verified=True)

        assert ok, "an absent key is not a shortfall whatever the floor value"
        assert "repo_floor: not verified: repository: custom_property" in self.capsys.readouterr().err

    def test_compare_fields_present_mismatch_is_still_a_shortfall_when_flagged(self) -> None:
        """A mismatch and an absent key in one comparison report both, and the result is a shortfall."""
        ok = check.compare_fields(
            "repository",
            {"allow_auto_merge": True, "delete_branch_on_merge": True},
            {"allow_auto_merge": False},
            absent_not_verified=True,
        )

        assert not ok, "a present mismatch is a shortfall even beside an absent key"
        err = self.capsys.readouterr().err
        assert "repo_floor: shortfall: repository: allow_auto_merge: floor True, repository False" in err, err
        assert "repo_floor: not verified: repository: delete_branch_on_merge" in err, err

    def test_compare_fields_present_null_against_a_non_null_floor_is_a_shortfall_when_flagged(self) -> None:
        """A live null is a value, not an absence."""
        ok = check.compare_fields(
            "repository", {"allow_auto_merge": True}, {"allow_auto_merge": None}, absent_not_verified=True
        )

        assert not ok, "a live null is a value, so it is a shortfall"
        err = self.capsys.readouterr().err
        assert "repo_floor: shortfall: repository: allow_auto_merge: floor True, repository None" in err, err
        assert "not verified" not in err, f"a present null must not be reported as absent: {err}"

    def test_compare_fields_floor_mapping_against_a_live_non_mapping_is_a_shortfall_when_flagged(self) -> None:
        """Compare fields floor mapping against a live non mapping is a shortfall when flagged."""
        ok = check.compare_fields(
            "repository", {"security_and_analysis": {"a": 1}}, {"security_and_analysis": 5}, absent_not_verified=True
        )

        assert not ok, "a live non-mapping against a floor mapping is a shortfall"
        err = self.capsys.readouterr().err
        assert "repo_floor: shortfall: repository: security_and_analysis: floor {'a': 1}, repository 5" in err, err


class TestCompareRuleset:
    """`compare_ruleset`: wiring from a ruleset entry down into its own fields and its rules' parameters."""

    @pytest.fixture(autouse=True)
    def setup(self, capsys: pytest.CaptureFixture[str]) -> None:
        """Keep the capture fixture, which every case reads the printed lines from.

        Args:
            capsys: The pytest fixture capturing stdout and stderr.
        """
        self.capsys = capsys

    def test_compare_ruleset_target_mismatch_is_a_shortfall(self) -> None:
        """Compare ruleset target mismatch is a shortfall."""
        floor_entry = _ruleset(target="branch")
        live = {"target": "tag", "enforcement": "active", "conditions": floor_entry["conditions"], "rules": []}

        ok = check.compare_ruleset("process-gates", floor_entry, live)

        assert not ok
        assert "process-gates: target: floor branch, repository tag" in self.capsys.readouterr().err

    def test_compare_ruleset_matching_target_passes(self) -> None:
        """Compare ruleset matching target passes."""
        floor_entry = _ruleset(target="branch")
        live = {"target": "branch", "enforcement": "active", "conditions": floor_entry["conditions"], "rules": []}

        assert check.compare_ruleset("process-gates", floor_entry, live)

    def test_compare_ruleset_enforcement_mismatch_is_a_shortfall(self) -> None:
        """A seeded typo ("actve") is not a real enforcement value.

        No live value can ever satisfy it -- fail-closed, no vocabulary list needed.
        """
        floor_entry = _ruleset(enforcement="actve")
        live = {"target": "branch", "enforcement": "active", "conditions": floor_entry["conditions"], "rules": []}

        ok = check.compare_ruleset("pull-request", floor_entry, live)

        assert not ok
        assert (
            "repo_floor: shortfall: pull-request: enforcement: floor actve, repository active"
            in self.capsys.readouterr().err
        )

    def test_compare_ruleset_rule_type_with_no_live_match_is_a_shortfall(self) -> None:
        """A floor rule type no live rule carries.

        "non_fast_forwards" (plural) is not a real rule type -- is reported as missing, never satisfied by
        coincidence.
        """
        floor_entry = _ruleset(rules=[{"type": "non_fast_forwards"}])
        live = {
            "target": "branch",
            "enforcement": "active",
            "conditions": floor_entry["conditions"],
            "rules": [{"type": "non_fast_forward"}],
        }

        ok = check.compare_ruleset("pull-request", floor_entry, live)

        assert not ok
        err = self.capsys.readouterr().err
        assert "pull-request" in err
        assert "non_fast_forwards: missing" in err

    def test_compare_ruleset_unknown_parameter_key_never_matches(self) -> None:
        """A bogus parameter key the live rule's parameters do not carry can never be satisfied."""
        floor_entry = _ruleset(
            rules=[
                {
                    "type": "pull_request",
                    "parameters": {"required_approving_review_count": 0, "bogus_key": 1},
                }
            ]
        )
        live = {
            "target": "branch",
            "enforcement": "active",
            "conditions": floor_entry["conditions"],
            "rules": [{"type": "pull_request", "parameters": {"required_approving_review_count": 0}}],
        }

        ok = check.compare_ruleset("pull-request", floor_entry, live)

        assert not ok
        assert "pull_request.parameters.bogus_key: floor 1, repository missing" in self.capsys.readouterr().err

    def test_compare_ruleset_plumbs_a_rule_parameter_list_of_mappings(self) -> None:
        """Wiring: compare_ruleset reaches a rule's own parameters.

        These have their own list-of-mappings set-comparison (values_equal's own contract, proven above).
        """
        floor_entry = _ruleset(
            rules=[
                {
                    "type": "code_scanning",
                    "parameters": {"code_scanning_tools": [{"tool": "CodeQL", "alerts_threshold": "errors"}]},
                }
            ]
        )
        live = {
            "target": "branch",
            "enforcement": "active",
            "conditions": floor_entry["conditions"],
            "rules": [
                {
                    "type": "code_scanning",
                    "parameters": {"code_scanning_tools": [{"tool": "CodeQL", "alerts_threshold": "all"}]},
                }
            ],
        }

        ok = check.compare_ruleset("process-gates", floor_entry, live)

        assert not ok
        assert "code_scanning.parameters.code_scanning_tools" in self.capsys.readouterr().err

    def test_compare_ruleset_misspelled_parameters_key_is_a_shortfall(self) -> None:
        """A misspelled `paramters` key (typo for `parameters`) is a rule key like any other.

        The live rule carries no such key, so it is reported missing. It is never confused with "parameters" and never
        silently skipped, even though the live rule's own (correctly spelled) parameters would fail the floor's
        intended value too.
        """
        floor_entry = _ruleset(
            rules=[
                {
                    "type": "pull_request",
                    "paramters": {"required_approving_review_count": 2},
                }
            ]
        )
        live = {
            "target": "branch",
            "enforcement": "active",
            "conditions": floor_entry["conditions"],
            "rules": [{"type": "pull_request", "parameters": {"required_approving_review_count": 0}}],
        }

        ok = check.compare_ruleset("pull-request", floor_entry, live)

        assert not ok
        assert (
            "pull_request.paramters: floor {'required_approving_review_count': 2}, repository missing"
            in self.capsys.readouterr().err
        )

    def test_compare_ruleset_correctly_spelled_parameters_with_matching_value_passes(self) -> None:
        """Compare ruleset correctly spelled parameters with matching value passes."""
        floor_entry = _ruleset(
            rules=[
                {
                    "type": "pull_request",
                    "parameters": {"required_approving_review_count": 2},
                }
            ]
        )
        live = {
            "target": "branch",
            "enforcement": "active",
            "conditions": floor_entry["conditions"],
            "rules": [{"type": "pull_request", "parameters": {"required_approving_review_count": 2}}],
        }

        assert check.compare_ruleset("pull-request", floor_entry, live)

    def test_compare_ruleset_plumbs_a_ruleset_level_list_of_mappings(self) -> None:
        """Wiring: compare_ruleset reaches a ruleset's own top-level fields (conditions).

        These carry the same list-of-mappings set-comparison a rule's parameters do.
        """
        floor_entry = _ruleset(
            conditions={
                "repository_property": {"include": [{"name": "team", "property_values": ["platform"]}], "exclude": []}
            }
        )
        live = {
            "target": "branch",
            "enforcement": "active",
            "conditions": {
                "repository_property": {"include": [{"name": "team", "property_values": ["other"]}], "exclude": []}
            },
            "rules": [],
        }

        ok = check.compare_ruleset("process-gates", floor_entry, live)

        assert not ok
        assert "conditions.repository_property" in self.capsys.readouterr().err


class TestValidateFloorShape:
    """`validate_floor_shape`, called directly with parsed floors."""

    @pytest.mark.parametrize("fault", list(SHAPE_FAULTS), ids=list(SHAPE_FAULTS))
    def test_floor_shape_fault_is_broken(self, fault: str) -> None:
        """Floor shape fault is broken.

        Args:
            fault: The name of the malformed floor.
        """
        with pytest.raises(SystemExit) as exc_info:
            check.validate_floor_shape(yaml.safe_load(SHAPE_FAULTS[fault]))

        assert exc_info.value.code == Verdict.FAILED

    @pytest.mark.parametrize("rules", ["", "    rules: []\n"], ids=["rules_absent", "rules_empty"])
    def test_floor_ruleset_without_rules_is_a_legal_shape(self, rules: str) -> None:
        """Floor ruleset without rules is a legal shape.

        Args:
            rules: The ruleset's rules.
        """
        check.validate_floor_shape(yaml.safe_load(f"rulesets:\n  - name: x\n    enforcement: active\n{rules}"))

    @pytest.mark.parametrize(
        "floor_text",
        ["repository: [a, b]\n", "repository: just-a-string\n", "repository: 5\n", "repository:\n"],
        ids=["list", "string", "integer", "null"],
    )
    def test_floor_repository_key_not_a_mapping_is_broken(self, floor_text: str) -> None:
        """`repository:` with no value parses to null; it is present and not a mapping.

        Args:
            floor_text: The floor file's text, from `repository:` onward.
        """
        floor = yaml.safe_load(f"rulesets:\n  - name: x\n    enforcement: active\n{floor_text}")

        with pytest.raises(SystemExit) as exc_info:
            check.validate_floor_shape(floor)

        assert exc_info.value.code == Verdict.FAILED

    @pytest.mark.parametrize("repository", [{}, {"delete_branch_on_merge": True}], ids=["empty", "settings"])
    def test_floor_repository_key_mapping_is_a_legal_shape(self, repository: dict) -> None:
        """Floor repository key mapping is a legal shape.

        Args:
            repository: The floor's `repository:` mapping.
        """
        floor = yaml.safe_load(_floor_yaml(_ruleset(), repository=repository))

        check.validate_floor_shape(floor)


class TestRepoFloor:
    """`main()` in-process over a mocked `_github.request` and an event payload written at `GITHUB_EVENT_PATH`.

    The rulesets-list, ruleset-detail, repository and contents listings default to nothing answered, so a request a
    case did not arrange is a lookup miss. Contents listings default to empty directories.
    """

    @pytest.fixture(autouse=True)
    def setup(self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
        """Mock `_github.request`, name the repository and the API, and write a `push` event.

        Args:
            monkeypatch: The pytest monkeypatch fixture.
            capsys: The pytest fixture capturing stdout and stderr.
            tmp_path: The case's temporary directory.
        """
        self.monkeypatch = monkeypatch
        self.capsys = capsys
        self.event_path = tmp_path / "event.json"
        self.answers: dict[str, Reply] = {}
        self.github = GithubMock(self.answers)
        monkeypatch.setattr(_github, "request", self.github.request)
        monkeypatch.setenv("GITHUB_API_URL", API_URL)
        monkeypatch.setenv("GITHUB_EVENT_PATH", str(self.event_path))
        self.use_repository(REPO)
        self.push()
        self.serve_contents_listings_empty()

    def use_repository(self, repository: str) -> None:
        """Name the repository the run judges.

        Args:
            repository: The `GITHUB_REPOSITORY` value.
        """
        self.repository = repository
        self.monkeypatch.setenv("GITHUB_REPOSITORY", repository)

    def push(self) -> None:
        """Write a `push` event, which carries no pull request."""
        self.event_path.write_text(json.dumps({"repository": {"default_branch": "main"}}))

    def pull_request(self, head_sha: str) -> None:
        """Write a `pull_request` event whose head is a commit.

        Args:
            head_sha: The pull request's head commit.
        """
        event = {
            "pull_request": {"number": 7, "head": {"ref": "task_7-a_branch", "sha": head_sha}},
            "repository": {"default_branch": "main"},
        }
        self.event_path.write_text(json.dumps(event))

    def run(self) -> Verdict:
        """Call `main()`, reading a `sys.exit` as the verdict it carries.

        Returns:
            The verdict.
        """
        try:
            return check.main()
        except SystemExit as exit_:
            return Verdict(exit_.code)

    def requested(self) -> list[str]:
        """List every URL requested, in order.

        Returns:
            The URLs.
        """
        return [call.url for call in self.github.calls]

    def serve_floor(self, floor: str, ref: str = "main") -> None:
        """Answer the floor read with a floor file's text.

        Args:
            floor: The floor file's YAML text.
            ref: The ref the floor is read at.
        """
        self.answers[f"{FLOOR_URL}?ref={ref}"] = _reply(_contents_body(floor))

    def serve_contents_listings_empty(self, query: str = "") -> None:
        """Answer the root, `docs` and `.github` listings with no entries.

        Args:
            query: The query every listing's URL carries.
        """
        for directory in LISTED_DIRECTORIES:
            self.answers[f"{CONTENTS_URL}/{directory}{query}"] = _reply([])

    def serve_listing(self, directory: str, reply: Reply) -> None:
        """Answer one contents listing read at the default branch.

        Args:
            directory: The listed directory, "" for the root.
            reply: The reply.
        """
        self.answers[f"{CONTENTS_URL}/{directory}"] = reply

    def serve_matching_floor(self, repository_floor: dict | None, repository_reply: Reply | None) -> None:
        """Serve a floor of one rule-less `process-gates` ruleset the live one matches, and the settings reply.

        Args:
            repository_floor: The floor's `repository:` mapping; none when None.
            repository_reply: The reply for GET /repos/{repo}; unanswered when None.
        """
        self.serve_floor(_floor_yaml(_ruleset(), repository=repository_floor))
        base = f"{API_URL}/repos/{self.repository}"
        self.answers[f"{base}/rulesets?per_page=100"] = _reply([_list_entry(1001, "process-gates")])
        self.answers[f"{base}/rulesets/1001"] = _reply(_detail_body(1001, "process-gates"))
        if repository_reply is not None:
            self.answers[base] = repository_reply

    def test_full_floor_matches_passes_with_pagination_extras_and_org_source(self) -> None:
        """Full floor matches passes with pagination extras and org source.

        Page 1 holds an extra ruleset the floor does not name and "process-gates", linking to page 2; page 2 holds
        "pull-request", sourced from the organization rather than the repository (counted by name regardless of
        source).
        """
        self.serve_floor(REAL_FLOOR_YAML)
        next_url = f"{RULESETS_URL}&page=2"
        self.answers[RULESETS_URL] = _reply(
            [_list_entry(24094525, "tag immutability", target="tag"), _list_entry(1001, "process-gates")],
            link=f'<{next_url}>; rel="next"',
        )
        self.answers[next_url] = _reply(
            [_list_entry(1002, "pull-request", source_type="Organization", source="WisewareOrg")]
        )
        self.answers[f"{REPO_URL}/rulesets/24094525"] = _reply(
            _detail_body(24094525, "tag immutability", target="tag", rules=[{"type": "update"}, {"type": "deletion"}])
        )
        self.answers[f"{REPO_URL}/rulesets/1001"] = _reply(
            _detail_body(
                1001,
                "process-gates",
                rules=[
                    # An extra rule type the floor does not list.
                    {"type": "required_linear_history"},
                    {
                        "type": "required_status_checks",
                        "parameters": {
                            "required_status_checks": [
                                {"context": "check-branch", "integration_id": 15368},
                                {"context": "pr-title", "integration_id": 15368},
                                {"context": "repo-floor", "integration_id": 15368},
                                # An extra context the floor does not list.
                                {"context": "coverage", "integration_id": 15368},
                            ]
                        },
                    },
                ],
            )
        )
        self.answers[f"{REPO_URL}/rulesets/1002"] = _reply(
            _detail_body(
                1002,
                "pull-request",
                source_type="Organization",
                source="WisewareOrg",
                rules=[
                    {"type": "pull_request", "parameters": {"required_approving_review_count": 0}},
                    {"type": "deletion"},
                    {"type": "non_fast_forward"},
                ],
            )
        )

        verdict = self.run()

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}"
        captured = self.capsys.readouterr()
        assert "repo_floor: repository meets the floor" in captured.out
        assert "repo_floor: shortfall:" not in captured.err
        assert "repo_floor: broken:" not in captured.err
        assert "repo_floor: bypass not verified: process-gates" in captured.err
        assert "repo_floor: bypass not verified: pull-request" in captured.err
        # The non-floor-named extra ruleset gets no bypass line: bypass is reported only for a floor ruleset found
        # live.
        assert "tag immutability" not in captured.err

    def test_floor_named_ruleset_entirely_absent_live_is_a_shortfall_not_broken(self) -> None:
        """Floor named ruleset entirely absent live is a shortfall not broken."""
        self.serve_floor(ONE_CONTEXT_FLOOR)
        self.answers[RULESETS_URL] = _reply([_list_entry(9999, "something-else")])

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}"
        err = self.capsys.readouterr().err
        assert "repo_floor: shortfall:" in err
        assert "process-gates" in err
        assert "repository missing" in err
        assert "repo_floor: broken:" not in err

    def test_ruleset_name_differing_only_by_case_is_a_shortfall(self) -> None:
        """Matching is exact and case-sensitive.

        A live ruleset named with different case is not the same ruleset and is reported the same way a wholly absent
        one is.
        """
        self.serve_floor(ONE_CONTEXT_FLOOR)
        self.answers[RULESETS_URL] = _reply([_list_entry(1001, "Process-Gates")])
        self.answers[f"{REPO_URL}/rulesets/1001"] = _reply(_detail_body(1001, "Process-Gates", rules=[]))

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}"
        err = self.capsys.readouterr().err
        assert "repo_floor: shortfall:" in err
        assert "process-gates" in err
        assert "repository missing" in err

    def test_duplicate_live_ruleset_names_are_an_ambiguous_shortfall(self) -> None:
        """Both duplicates are built to otherwise fully satisfy the floor.

        So this can only be caught by an implementation that actually detects two live rulesets sharing the floor name
        -- an implementation that just takes the first match would wrongly pass.
        """
        live_rules = [
            {
                "type": "required_status_checks",
                "parameters": {"required_status_checks": [{"context": "check-branch", "integration_id": 15368}]},
            }
        ]
        self.serve_floor(ONE_CONTEXT_FLOOR)
        self.answers[RULESETS_URL] = _reply([_list_entry(1001, "process-gates"), _list_entry(1002, "process-gates")])
        self.answers[f"{REPO_URL}/rulesets/1001"] = _reply(_detail_body(1001, "process-gates", rules=live_rules))
        self.answers[f"{REPO_URL}/rulesets/1002"] = _reply(_detail_body(1002, "process-gates", rules=live_rules))

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}"
        err = self.capsys.readouterr().err
        assert "repo_floor: shortfall:" in err
        assert "process-gates" in err
        assert "ambiguous" in err
        assert "repo_floor: broken:" not in err

    def test_multiple_shortfalls_across_rulesets_are_all_reported(self) -> None:
        """Multiple shortfalls across rulesets are all reported.

        process-gates is missing the required context entirely; pull-request has an enforcement mismatch.
        """
        floor = _floor_yaml(
            _ruleset(
                rules=[
                    {
                        "type": "required_status_checks",
                        "parameters": {"required_status_checks": [{"context": "check-branch"}]},
                    }
                ]
            ),
            _ruleset(name="pull-request", rules=[{"type": "deletion"}]),
        )
        self.serve_floor(floor)
        self.answers[RULESETS_URL] = _reply([_list_entry(1001, "process-gates"), _list_entry(1002, "pull-request")])
        self.answers[f"{REPO_URL}/rulesets/1001"] = _reply(
            _detail_body(
                1001,
                "process-gates",
                rules=[{"type": "required_status_checks", "parameters": {"required_status_checks": []}}],
            )
        )
        self.answers[f"{REPO_URL}/rulesets/1002"] = _reply(
            _detail_body(1002, "pull-request", enforcement="disabled", rules=[{"type": "deletion"}])
        )

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}"
        err = self.capsys.readouterr().err
        assert "repo_floor: shortfall: process-gates:" in err
        assert "repo_floor: shortfall: pull-request: enforcement: floor active, repository disabled" in err

    @pytest.mark.parametrize("status", [404, 403, 429, 500])
    def test_floor_fetch_http_error_is_broken(self, status: int) -> None:
        """Floor fetch HTTP error is broken.

        Args:
            status: The HTTP status code.
        """
        self.answers[f"{FLOOR_URL}?ref=main"] = _reply(None, status=status)

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}"
        captured = self.capsys.readouterr()
        assert "repo_floor: broken:" in captured.err
        assert "repo_floor: shortfall:" not in captured.err
        assert "repo_floor: repository meets the floor" not in captured.out

    def test_floor_unparseable_yaml_is_broken(self) -> None:
        """Floor unparseable YAML is broken."""
        self.serve_floor("rulesets: [this is not: valid: yaml")

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}"
        captured = self.capsys.readouterr()
        assert "repo_floor: broken:" in captured.err
        assert "repo_floor: shortfall:" not in captured.err

    def test_floor_contents_json_list_body_is_broken(self) -> None:
        """A JSON list where the contents envelope's own mapping (with its `content` field) is expected."""
        self.answers[f"{FLOOR_URL}?ref=main"] = _reply([1, 2, 3])

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}"
        assert "repo_floor: broken:" in self.capsys.readouterr().err

    def test_rulesets_list_fetch_failure_is_broken(self) -> None:
        """Rulesets list fetch failure is broken."""
        self.serve_floor(ONE_CONTEXT_FLOOR)
        self.answers[RULESETS_URL] = _reply(None, status=404)

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}"
        err = self.capsys.readouterr().err
        assert "repo_floor: broken:" in err
        assert "repo_floor: shortfall:" not in err

    def test_ruleset_detail_fetch_failure_is_broken(self) -> None:
        """Ruleset detail fetch failure is broken."""
        self.serve_floor(ONE_CONTEXT_FLOOR)
        self.answers[RULESETS_URL] = _reply([_list_entry(1001, "process-gates")])
        self.answers[f"{REPO_URL}/rulesets/1001"] = _reply(None, status=500)

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}"
        err = self.capsys.readouterr().err
        assert "repo_floor: broken:" in err
        assert "repo_floor: shortfall:" not in err

    def test_floor_shape_fault_is_broken_through_the_full_pipeline(self) -> None:
        """Floor shape fault is broken through the full pipeline."""
        self.serve_floor(SHAPE_FAULTS["not_a_mapping"])

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}"
        captured = self.capsys.readouterr()
        assert "repo_floor: broken:" in captured.err
        assert "repo_floor: shortfall:" not in captured.err
        assert "repo_floor: repository meets the floor" not in captured.out

    def test_repository_settings_matching_the_floor_pass(self) -> None:
        """Repository settings matching the floor pass."""
        self.serve_matching_floor(
            {"allow_auto_merge": True, "security_and_analysis": {"secret_scanning": {"status": "enabled"}}},
            _repository_body(
                allow_auto_merge=True,
                delete_branch_on_merge=False,
                security_and_analysis={"secret_scanning": {"status": "enabled"}},
            ),
        )

        verdict = self.run()

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}"
        captured = self.capsys.readouterr()
        assert "repo_floor: repository meets the floor" in captured.out, captured.out
        assert "shortfall" not in captured.err, captured.err
        assert "not verified: repository" not in captured.err, captured.err
        requested = self.requested()
        assert requested.count(REPO_URL) == 1, f"expected exactly one GET {REPO_URL}, saw calls {requested}"
        detail_call = requested.index(f"{REPO_URL}/rulesets/1001")
        assert requested.index(REPO_URL) > detail_call, "the settings fetch comes after the rulesets comparison"

    def test_repository_setting_shortfall_fails_the_run(self) -> None:
        """Repository setting shortfall fails the run."""
        self.serve_matching_floor(
            {"delete_branch_on_merge": True, "allow_auto_merge": True},
            _repository_body(delete_branch_on_merge=False),
        )

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}: a settings shortfall fails the run"
        captured = self.capsys.readouterr()
        assert (
            "repo_floor: shortfall: repository: delete_branch_on_merge: floor True, repository False" in captured.err
        ), captured.err
        assert "repo_floor: not verified: repository: allow_auto_merge" in captured.err, captured.err
        assert "repo_floor: repository meets the floor" not in captured.out, captured.out

    @pytest.mark.parametrize("live_value", [False, True], ids=["settings_short", "settings_met"])
    def test_ruleset_shortfall_fails_the_run_whether_or_not_the_settings_fall_short(self, live_value: object) -> None:
        """The settings comparison must neither overwrite nor mask the rulesets verdict.

        Args:
            live_value: The value the repository has.
        """
        self.serve_matching_floor({"delete_branch_on_merge": True}, _repository_body(delete_branch_on_merge=live_value))
        self.serve_floor(_floor_yaml(_ruleset(enforcement="evaluate"), repository={"delete_branch_on_merge": True}))

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}: a rulesets shortfall fails the run"
        err = self.capsys.readouterr().err
        assert "repo_floor: shortfall: process-gates: enforcement: floor evaluate, repository active" in err, err
        settings_line = "repo_floor: shortfall: repository: delete_branch_on_merge: floor True, repository False"
        assert (settings_line in err) == (not live_value), err

    def test_repository_nested_shortfall_names_the_full_key_path(self) -> None:
        """Repository nested shortfall names the full key path."""
        self.serve_matching_floor(
            {"security_and_analysis": {"secret_scanning": {"status": "enabled"}}},
            _repository_body(security_and_analysis={"secret_scanning": {"status": "disabled"}}),
        )

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}: a nested settings shortfall fails the run"
        err = self.capsys.readouterr().err
        assert (
            "repo_floor: shortfall: repository: security_and_analysis.secret_scanning.status: "
            "floor enabled, repository disabled"
        ) in err, err

    def test_floor_without_a_repository_key_makes_no_settings_fetch(self) -> None:
        """A floor without `repository:` makes no settings fetch."""
        self.serve_matching_floor(None, None)

        verdict = self.run()

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}"
        assert "repo_floor: repository meets the floor" in self.capsys.readouterr().out
        assert REPO_URL not in self.requested(), f"no settings fetch expected, saw {self.requested()}"

    def test_floor_with_an_empty_repository_mapping_makes_no_settings_fetch(self) -> None:
        """Floor with an empty repository mapping makes no settings fetch."""
        self.serve_matching_floor({}, None)

        verdict = self.run()

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}"
        assert "repo_floor: repository meets the floor" in self.capsys.readouterr().out
        assert REPO_URL not in self.requested(), f"no settings fetch expected, saw {self.requested()}"

    @pytest.mark.parametrize("repository", ["[a]", ""], ids=["list", "null"])
    def test_floor_repository_key_not_a_mapping_is_broken_through_the_full_pipeline(self, repository: str) -> None:
        """Floor repository key not a mapping is broken through the full pipeline.

        Args:
            repository: The YAML text after `repository:`.
        """
        self.serve_floor(f"rulesets:\n  - name: x\n    rules: []\nrepository: {repository}\n")

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}: a non-mapping repository key breaks the run"
        captured = self.capsys.readouterr()
        assert "repo_floor: broken: floor's repository is not a mapping" in captured.err, captured.err
        assert "repo_floor: repository meets the floor" not in captured.out, captured.out

    def test_repository_key_absent_live_is_not_verified_and_the_run_passes(self) -> None:
        """Wiring: main() compares `repository:` with absent_not_verified set."""
        self.serve_matching_floor({"allow_auto_merge": True}, _repository_body(delete_branch_on_merge=False))

        verdict = self.run()

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}"
        captured = self.capsys.readouterr()
        assert "repo_floor: not verified: repository: allow_auto_merge" in captured.err, captured.err
        assert "shortfall" not in captured.err, captured.err
        assert "repo_floor: repository meets the floor" in captured.out, captured.out

    @pytest.mark.parametrize("status", [403, 404, 500])
    def test_repository_settings_fetch_http_error_is_broken(self, status: int) -> None:
        """Repository settings fetch HTTP error is broken.

        Args:
            status: The HTTP status code.
        """
        self.serve_matching_floor({"allow_auto_merge": True}, _reply(None, status=status))

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}: a {status} on the settings fetch is broken"
        captured = self.capsys.readouterr()
        assert f"repo_floor: broken: repository fetch returned {status} for {REPO_URL}" in captured.err, captured.err
        assert "shortfall" not in captured.err, captured.err
        assert "repo_floor: repository meets the floor" not in captured.out, captured.out

    @pytest.mark.parametrize(
        "repository,pull_request_sha,expected_ref",
        [
            (FLOOR_OWNER_REPO, "abc123sha", "abc123sha"),
            (FLOOR_OWNER_REPO, None, "main"),
            (REPO, "abc123sha", "main"),
            ("WISEWAREORG/.GITHUB", "abc123sha", "abc123sha"),
        ],
        ids=[
            "floor-repository-pull-request",
            "floor-repository-push",
            "other-repository-pull-request",
            "floor-repository-other-case",
        ],
    )
    def test_floor_ref_selection(self, repository: str, pull_request_sha: str | None, expected_ref: str) -> None:
        """WisewareOrg/.github's own pull request reads the floor at the PR head, every other case reads "main".

        Keyed on the repository, not generically on the event. Each case fails the floor fetch itself (a deliberate
        404) after it is made, since only the requested URL matters.

        Args:
            repository: The `GITHUB_REPOSITORY` value.
            pull_request_sha: The head commit of the `pull_request` event written; a `push` event when None.
            expected_ref: The ref the floor fetch must request.
        """
        self.use_repository(repository)
        if pull_request_sha is not None:
            self.pull_request(pull_request_sha)
        expected_url = f"{FLOOR_URL}?ref={expected_ref}"
        self.answers[expected_url] = _reply(None, status=404)

        self.run()

        assert self.requested() == [expected_url], f"requested {self.requested()}, expected only {expected_url}"

    @pytest.mark.parametrize(
        "directory,name,kind",
        [
            ("", "CONTRIBUTING.md", "file"),
            ("docs", "contributing.rst", "file"),
            (".github", "Contributing", "file"),
            ("", "CONTRIBUTING.md", "symlink"),
            ("", "CONTRIBUTING.md", "submodule"),
        ],
    )
    def test_own_contributing_guide_is_a_shortfall(self, directory: str, name: str, kind: str) -> None:
        """A contributing guide of the repository's own, any extension, letter case or entry type, fails the run.

        Args:
            directory: The directory holding the guide.
            name: The guide's file name.
            kind: The guide's entry type.
        """
        self.serve_matching_floor(None, None)
        self.serve_listing(directory, _listing(directory, ("README.md", "file"), (name, kind)))

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}"
        path = f"{directory}/{name}" if directory else name
        assert f"repo_floor: shortfall: contents: {path}:" in self.capsys.readouterr().err

    def test_no_contributing_guide_passes(self) -> None:
        """Names that only resemble a guide, a directory named like one, and a `.github` that is a file, pass."""
        self.serve_matching_floor(None, None)
        self.serve_listing(
            "",
            _listing(
                "",
                ("CONTRIBUTORS.md", "file"),
                ("contributing-notes.md", "file"),
                ("contributing", "dir"),
                ("README.md", "file"),
            ),
        )
        self.serve_listing("docs", _reply(None, status=404))
        self.serve_listing(".github", _reply({"name": ".github", "path": ".github", "type": "file"}))

        verdict = self.run()

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}"
        captured = self.capsys.readouterr()
        assert "repo_floor: repository meets the floor" in captured.out
        assert "shortfall" not in captured.err

    def test_floor_repository_is_exempt_from_the_contributing_check(self) -> None:
        """WisewareOrg/.github holds the organization guide, so its contents are never listed."""
        self.use_repository(FLOOR_OWNER_REPO)
        self.serve_matching_floor(None, None)
        self.serve_listing("", _listing("", ("CONTRIBUTING.md", "file")))

        self.run()

        listings = [url for url in self.requested() if re.search(r"/contents/(docs|\.github)?(\?|$)", url)]
        assert not listings, f"no contents listing expected, saw {listings}"

    @pytest.mark.parametrize(
        "pull_request_sha,expected_query",
        [("abc123sha", "?ref=abc123sha"), (None, "")],
        ids=["pull_request", "push"],
    )
    def test_contents_ref_selection(self, pull_request_sha: str | None, expected_query: str) -> None:
        """A pull request's listings read its head commit; any other event reads the default branch.

        Args:
            pull_request_sha: The head commit of the `pull_request` event written; a `push` event when None.
            expected_query: The query each contents listing must carry.
        """
        self.serve_matching_floor(None, None)
        if pull_request_sha is not None:
            self.pull_request(pull_request_sha)
        self.serve_contents_listings_empty(expected_query)

        verdict = self.run()

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}"
        listings = [url for url in self.requested() if url.startswith(CONTENTS_URL)]
        assert listings == [f"{CONTENTS_URL}/{directory}{expected_query}" for directory in LISTED_DIRECTORIES]

    @pytest.mark.parametrize(
        "reply",
        [_reply(None, status=404), _reply(None, status=500)],
        ids=["root_404", "server_error"],
    )
    def test_contents_read_failure_is_broken(self, reply: Reply) -> None:
        """A root listing that cannot be read fails the run as broken, never as a pass.

        Args:
            reply: The root listing's reply.
        """
        self.serve_matching_floor(None, None)
        self.serve_listing("", reply)

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}"
        err = self.capsys.readouterr().err
        assert "repo_floor: broken: contents" in err
        assert "shortfall" not in err
