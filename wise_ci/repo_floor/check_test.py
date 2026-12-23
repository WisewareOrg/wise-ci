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
import re
from pathlib import Path

import pytest
import yaml

from wise_ci._runner import Verdict
from wise_ci._testing.github import Reply, install, pull_request_event, push_event, reply, write_event
from wise_ci.repo_floor import check

API_URL = "https://github.example.test/api/v3"
REPO = "WisewareOrg/wise-ci"

# Deliberate independent pins: the floor's owner, path and the listed directories are restated here, not imported from
# the check, so a change to any of them in the check fails these tests.
FLOOR_OWNER_REPO = "WisewareOrg/.github"
FLOOR_PATH = "repository-floor.yml"
FLOOR_URL = f"{API_URL}/repos/{FLOOR_OWNER_REPO}/contents/{FLOOR_PATH}"
RULESETS_URL = f"{API_URL}/repos/{REPO}/rulesets?per_page=100"
REPO_URL = f"{API_URL}/repos/{REPO}"
CONTENTS_URL = f"{API_URL}/repos/{REPO}/contents"
LISTED_DIRECTORIES = ("", "docs", ".github")
ACTIONS_APP_ID = 15368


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


# A single-ruleset floor for the main()-level cases that need no second ruleset.
ONE_CONTEXT_FLOOR = _floor_yaml(
    _ruleset(
        rules=[
            {
                "type": "required_status_checks",
                "parameters": {
                    "required_status_checks": [{"context": "check-branch", "integration_id": ACTIONS_APP_ID}]
                },
            }
        ]
    )
)

# A representative two-ruleset floor, for the fully-matches, pagination and extras-pass cases.
TWO_RULESET_FLOOR = _floor_yaml(
    _ruleset(
        rules=[
            {
                "type": "required_status_checks",
                "parameters": {
                    "required_status_checks": [
                        {"context": context, "integration_id": ACTIONS_APP_ID}
                        for context in ("check-branch", "pr-title", "repo-floor")
                    ]
                },
            }
        ]
    ),
    _ruleset(
        name="pull-request",
        bypass_actors=[{"actor_type": "OrganizationAdmin", "actor_id": None, "bypass_mode": "pull_request"}],
        rules=[
            {"type": "pull_request", "parameters": {"required_approving_review_count": 0}},
            {"type": "deletion"},
            {"type": "non_fast_forward"},
        ],
    ),
)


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
    return reply({"id": 1, "name": "wise-ci", **settings})


def _listing(directory: str, *entries: tuple[str, str]) -> Reply:
    """Build the reply for a contents listing.

    Args:
        directory: The listed directory, "" for the root.
        *entries: Each entry's name and type ("file" or "dir").

    Returns:
        A 200 reply listing the entries.
    """
    prefix = f"{directory}/" if directory else ""
    return reply([{"name": name, "path": f"{prefix}{name}", "type": kind} for name, kind in entries])


# Floor-shape faults: validate_floor_shape is called directly, bar the last case, which goes through main().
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
        "floor_value,live_value,key,expected",
        [
            pytest.param(0, False, None, False, id="int-vs-bool"),
            pytest.param(0, 0, None, True, id="int-vs-int"),
            pytest.param([1], [True], None, False, id="list-int-vs-bool"),
            pytest.param([1], [1], None, True, id="list-int-vs-int"),
            pytest.param(float(ACTIONS_APP_ID), ACTIONS_APP_ID, None, False, id="float-vs-int"),
            pytest.param(ACTIONS_APP_ID, ACTIONS_APP_ID, None, True, id="int-vs-int-2"),
            pytest.param(["a", "b"], ["a", "b", "c"], None, False, id="generic_list_with_one_extra_live_element_fails"),
            pytest.param(["a", "b"], ["b", "a"], None, True, id="generic_list_is_order_independent"),
            pytest.param(
                [{"tool": "CodeQL", "alerts_threshold": "errors"}, {"tool": "Snyk Code", "alerts_threshold": "all"}],
                [{"alerts_threshold": "all", "tool": "Snyk Code"}, {"tool": "CodeQL", "alerts_threshold": "errors"}],
                None,
                True,
                id="list_of_mappings_compares_as_a_set",
            ),
            pytest.param(
                [{"tool": "CodeQL", "alerts_threshold": "errors"}],
                [{"tool": "CodeQL", "alerts_threshold": "all"}],
                None,
                False,
                id="list_of_mappings_mismatch_fails",
            ),
            pytest.param(
                [{"context": "check-branch"}],
                [{"context": "check-branch"}, {"context": "extra"}],
                "required_status_checks",
                True,
                id="required_status_checks_floor_entry_matches_among_extra_live_entries",
            ),
            pytest.param(
                [{"context": "check-branch", "bogus": 1}],
                [{"context": "check-branch"}],
                "required_status_checks",
                False,
                id="required_status_checks_unknown_key_on_floor_entry_never_matches",
            ),
            pytest.param(
                [{"context": "check-branch", "integration_id": ACTIONS_APP_ID}],
                [{"context": "check-branch", "integration_id": 1}],
                "required_status_checks",
                False,
                id="required_status_checks_integration_id_mismatch_fails",
            ),
            pytest.param(
                [{"context": "check-branch"}],
                [{"context": "check-branch", "integration_id": ACTIONS_APP_ID}],
                "required_status_checks",
                False,
                id="required_status_checks_integration_id_required_but_absent_live_fails",
            ),
            pytest.param(
                [{"context": "check-branch"}],
                [{"context": "check-branch"}],
                "required_status_checks",
                True,
                id="required_status_checks_integration_id_both_absent_passes",
            ),
        ],
    )
    def test_values_equal(self, floor_value: object, live_value: object, key: str | None, expected: bool) -> None:
        """Equality is type-strict at every level and a list compares as a set.

        Only `required_status_checks` allows extra live entries, and a floor entry's absent `integration_id` matches
        only a live entry that omits it too.

        Args:
            floor_value: The value the floor states.
            live_value: The value the repository has.
            key: The field's own key, if the value belongs to one.
            expected: Whether the values are expected to be equal.
        """
        equal = check.values_equal(floor_value, live_value, key=key)

        assert equal == expected, (
            f"values_equal({floor_value!r}, {live_value!r}, key={key!r}) was {equal}, not {expected}"
        )


class TestCompareFields:
    """`compare_fields` and `not_verified`, called directly with plain dicts."""

    @pytest.fixture(autouse=True)
    def setup(self, capsys: pytest.CaptureFixture[str]) -> None:
        """Keep the capture fixture, which every case reads the printed lines from.

        Args:
            capsys: The pytest fixture capturing stdout and stderr.
        """
        self.capsys = capsys

    @pytest.mark.parametrize(
        "name,floor,live,absent_not_verified,expected_ok,stderr_has,stderr_lacks",
        [
            pytest.param(
                "x", {"actor_id": None}, {"actor_id": None}, False, True, (), (), id="null_floor_matches_null_live"
            ),
            pytest.param(
                "x", {"actor_id": None}, {}, False, False, (), (), id="null_floor_fails_against_absent_live_key"
            ),
            pytest.param(
                "process-gates",
                {"required_status_checks": {"strict_required_status_checks_policy": True}},
                {"required_status_checks": {"strict_required_status_checks_policy": False}},
                False,
                False,
                (
                    "repo_floor: shortfall: process-gates: "
                    "required_status_checks.strict_required_status_checks_policy: floor True, repository False",
                ),
                (),
                id="shortfall_names_the_full_key_path",
            ),
            pytest.param(
                "process-gates",
                {"required_status_checks": {"strict_required_status_checks_policy": True}},
                {"required_status_checks": {"strict_required_status_checks_policy": True}},
                False,
                True,
                (),
                (),
                id="matching_nested_value_passes",
            ),
            pytest.param(
                "repository",
                {"allow_auto_merge": True},
                {},
                True,
                True,
                ("repo_floor: not verified: repository: allow_auto_merge",),
                ("shortfall",),
                id="absent_key_is_not_verified_when_flagged",
            ),
            pytest.param(
                "repository",
                {"security_and_analysis": {"secret_scanning": {"status": "enabled"}}},
                {"security_and_analysis": {"secret_scanning": {}}},
                True,
                True,
                ("repo_floor: not verified: repository: security_and_analysis.secret_scanning.status",),
                ("shortfall",),
                id="absent_leaf_inside_a_present_mapping_names_the_leaf_path",
            ),
            pytest.param(
                "repository",
                {
                    "security_and_analysis": {
                        "secret_scanning": {"status": "enabled"},
                        "secret_scanning_push_protection": {"status": "enabled"},
                    }
                },
                {},
                True,
                True,
                ("repo_floor: not verified: repository: security_and_analysis\n",),
                ("security_and_analysis.", "shortfall"),
                id="absent_whole_mapping_is_one_not_verified_line",
            ),
            pytest.param(
                "repository",
                {"custom_property": None},
                {},
                True,
                True,
                ("repo_floor: not verified: repository: custom_property",),
                ("shortfall",),
                id="absent_key_with_a_null_floor_value_is_not_verified",
            ),
            pytest.param(
                "repository",
                {"allow_auto_merge": True, "delete_branch_on_merge": True},
                {"allow_auto_merge": False},
                True,
                False,
                (
                    "repo_floor: shortfall: repository: allow_auto_merge: floor True, repository False",
                    "repo_floor: not verified: repository: delete_branch_on_merge",
                ),
                (),
                id="present_mismatch_is_still_a_shortfall_when_flagged",
            ),
            pytest.param(
                "repository",
                {"allow_auto_merge": True},
                {"allow_auto_merge": None},
                True,
                False,
                ("repo_floor: shortfall: repository: allow_auto_merge: floor True, repository None",),
                ("not verified",),
                id="present_null_against_a_non_null_floor_is_a_shortfall_when_flagged",
            ),
            pytest.param(
                "repository",
                {"security_and_analysis": {"a": 1}},
                {"security_and_analysis": 5},
                True,
                False,
                ("repo_floor: shortfall: repository: security_and_analysis: floor {'a': 1}, repository 5",),
                (),
                id="floor_mapping_against_a_live_non_mapping_is_a_shortfall_when_flagged",
            ),
        ],
    )
    def test_compare_fields(
        self,
        name: str,
        floor: dict,
        live: dict,
        absent_not_verified: bool,
        expected_ok: bool,
        stderr_has: tuple[str, ...],
        stderr_lacks: tuple[str, ...],
    ) -> None:
        """Every key the floor lists must equal the live value; an absent key under the flag is not verified.

        Args:
            name: The ruleset's name.
            floor: The floor's fields.
            live: The live fields.
            absent_not_verified: Whether a floor key absent live is reported as not verified.
            expected_ok: Whether nothing is short.
            stderr_has: Lines each printed exactly once.
            stderr_lacks: Text that is not printed.
        """
        ok = check.compare_fields(name, floor, live, absent_not_verified=absent_not_verified)

        err = self.capsys.readouterr().err
        assert ok == expected_ok, f"compare_fields returned {ok}, expected {expected_ok}: {err}"
        for line in stderr_has:
            assert err.count(line) == 1, f"expected {line!r} printed exactly once: {err}"
        for text in stderr_lacks:
            assert text not in err, f"{text!r} must not be printed: {err}"

    def test_not_verified_prints_the_line_on_stderr(self) -> None:
        """A not-verified line goes to stderr only."""
        check.not_verified("repository", "delete_branch_on_merge")

        captured = self.capsys.readouterr()
        assert "repo_floor: not verified: repository: delete_branch_on_merge" in captured.err, captured.err
        assert "not verified" not in captured.out, "the not-verified line belongs on stderr only"


class TestCompareRuleset:
    """`compare_ruleset`: wiring from a ruleset entry down into its own fields and its rules' parameters."""

    @pytest.fixture(autouse=True)
    def setup(self, capsys: pytest.CaptureFixture[str]) -> None:
        """Keep the capture fixture, which every case reads the printed lines from.

        Args:
            capsys: The pytest fixture capturing stdout and stderr.
        """
        self.capsys = capsys

    @pytest.mark.parametrize(
        "name,floor_entry,live_fields,expected_ok,stderr_has",
        [
            pytest.param(
                "process-gates",
                _ruleset(target="branch"),
                {"target": "tag"},
                False,
                ("process-gates: target: floor branch, repository tag",),
                id="target_mismatch_is_a_shortfall",
            ),
            pytest.param(
                "process-gates", _ruleset(target="branch"), {"target": "branch"}, True, (), id="matching_target_passes"
            ),
            pytest.param(
                "pull-request",
                _ruleset(enforcement="actve"),
                {"enforcement": "active"},
                False,
                ("repo_floor: shortfall: pull-request: enforcement: floor actve, repository active",),
                id="enforcement_mismatch_is_a_shortfall",
            ),
            pytest.param(
                "pull-request",
                _ruleset(rules=[{"type": "non_fast_forwards"}]),
                {"rules": [{"type": "non_fast_forward"}]},
                False,
                ("pull-request", "non_fast_forwards: missing"),
                id="rule_type_with_no_live_match_is_a_shortfall",
            ),
            pytest.param(
                "pull-request",
                _ruleset(
                    rules=[
                        {"type": "pull_request", "parameters": {"required_approving_review_count": 0, "bogus_key": 1}}
                    ]
                ),
                {"rules": [{"type": "pull_request", "parameters": {"required_approving_review_count": 0}}]},
                False,
                ("pull_request.parameters.bogus_key: floor 1, repository missing",),
                id="unknown_parameter_key_never_matches",
            ),
            pytest.param(
                "process-gates",
                _ruleset(
                    rules=[
                        {
                            "type": "code_scanning",
                            "parameters": {"code_scanning_tools": [{"tool": "CodeQL", "alerts_threshold": "errors"}]},
                        }
                    ]
                ),
                {
                    "rules": [
                        {
                            "type": "code_scanning",
                            "parameters": {"code_scanning_tools": [{"tool": "CodeQL", "alerts_threshold": "all"}]},
                        }
                    ]
                },
                False,
                ("code_scanning.parameters.code_scanning_tools",),
                id="plumbs_a_rule_parameter_list_of_mappings",
            ),
            pytest.param(
                "pull-request",
                _ruleset(rules=[{"type": "pull_request", "paramters": {"required_approving_review_count": 2}}]),
                {"rules": [{"type": "pull_request", "parameters": {"required_approving_review_count": 0}}]},
                False,
                ("pull_request.paramters: floor {'required_approving_review_count': 2}, repository missing",),
                id="misspelled_parameters_key_is_a_shortfall",
            ),
            pytest.param(
                "pull-request",
                _ruleset(rules=[{"type": "pull_request", "parameters": {"required_approving_review_count": 2}}]),
                {"rules": [{"type": "pull_request", "parameters": {"required_approving_review_count": 2}}]},
                True,
                (),
                id="correctly_spelled_parameters_with_matching_value_passes",
            ),
            pytest.param(
                "process-gates",
                _ruleset(
                    conditions={
                        "repository_property": {
                            "include": [{"name": "team", "property_values": ["platform"]}],
                            "exclude": [],
                        }
                    }
                ),
                {
                    "conditions": {
                        "repository_property": {
                            "include": [{"name": "team", "property_values": ["other"]}],
                            "exclude": [],
                        }
                    }
                },
                False,
                ("conditions.repository_property",),
                id="plumbs_a_ruleset_level_list_of_mappings",
            ),
        ],
    )
    def test_compare_ruleset(
        self, name: str, floor_entry: dict, live_fields: dict, expected_ok: bool, stderr_has: tuple[str, ...]
    ) -> None:
        """A ruleset's own fields, and each rule's type and parameters, compare against the live detail.

        An unknown or misspelled key is never skipped: it is absent live and so a shortfall.

        Args:
            name: The ruleset's name.
            floor_entry: The floor's entry for the ruleset.
            live_fields: The `_detail_body` fields the live ruleset sets.
            expected_ok: Whether nothing is short.
            stderr_has: Text the shortfall lines carry.
        """
        ok = check.compare_ruleset(name, floor_entry, _detail_body(1001, name, **live_fields))

        err = self.capsys.readouterr().err
        assert ok == expected_ok, f"compare_ruleset returned {ok}, expected {expected_ok}: {err}"
        for text in stderr_has:
            assert text in err, f"expected {text!r} in the printed lines: {err}"


class TestValidateFloorShape:
    """`validate_floor_shape`, called directly with parsed floors."""

    @pytest.mark.parametrize("fault", list(SHAPE_FAULTS), ids=list(SHAPE_FAULTS))
    def test_floor_shape_fault_is_broken(self, fault: str) -> None:
        """A malformed floor exits not-judged, whichever field is malformed.

        Args:
            fault: The name of the malformed floor.
        """
        with pytest.raises(SystemExit) as exc_info:
            check.validate_floor_shape(yaml.safe_load(SHAPE_FAULTS[fault]))

        assert exc_info.value.code == Verdict.NOT_JUDGED, (
            f"a malformed floor exited {exc_info.value.code!r}, not not-judged"
        )

    @pytest.mark.parametrize("rules", ["", "    rules: []\n"], ids=["rules_absent", "rules_empty"])
    def test_floor_ruleset_without_rules_is_a_legal_shape(self, rules: str) -> None:
        """A ruleset with no `rules` key, or an empty one, is accepted.

        Args:
            rules: The ruleset's rules.
        """
        shape = yaml.safe_load(f"rulesets:\n  - name: x\n    enforcement: active\n{rules}")

        assert check.validate_floor_shape(shape) is None, "a ruleset without rules was refused as malformed"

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

        assert exc_info.value.code == Verdict.NOT_JUDGED, (
            f"a malformed floor exited {exc_info.value.code!r}, not not-judged"
        )

    @pytest.mark.parametrize("repository", [{}, {"delete_branch_on_merge": True}], ids=["empty", "settings"])
    def test_floor_repository_key_mapping_is_a_legal_shape(self, repository: dict) -> None:
        """A `repository:` mapping, empty or not, is accepted.

        Args:
            repository: The floor's `repository:` mapping.
        """
        floor = yaml.safe_load(_floor_yaml(_ruleset(), repository=repository))

        assert check.validate_floor_shape(floor) is None, "a mapping under `repository:` was refused as malformed"


class TestRepoFloor:
    """`main()` in-process over a mocked `_github.request` and an event payload written at `GITHUB_EVENT_PATH`.

    The rulesets-list, ruleset-detail, repository and contents listings default to nothing answered, so a request a
    case did not arrange is a lookup miss. Contents listings default to empty directories.
    """

    @pytest.fixture(autouse=True)
    def setup(self, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], tmp_path: Path) -> None:
        """Mock `_github.request`, name the repository and an API host other than the default, write a `push` event.

        Args:
            monkeypatch: The pytest monkeypatch fixture.
            capsys: The pytest fixture capturing stdout and stderr.
            tmp_path: The case's temporary directory.
        """
        self.monkeypatch = monkeypatch
        self.capsys = capsys
        self.tmp_path = tmp_path
        self.answers: dict[str, Reply] = {}
        self.github = install(monkeypatch, self.answers)
        monkeypatch.setenv("GITHUB_API_URL", API_URL)
        self.use_repository(REPO)
        write_event(tmp_path, monkeypatch, push_event())
        self.serve_contents_listings_empty()

    def use_repository(self, repository: str) -> None:
        """Name the repository the run judges.

        Args:
            repository: The `GITHUB_REPOSITORY` value.
        """
        self.repository = repository
        self.monkeypatch.setenv("GITHUB_REPOSITORY", repository)

    def run(self) -> Verdict:
        """Call `main()`, reading a `sys.exit` as the verdict it carries.

        Returns:
            The verdict.
        """
        try:
            return check.main()
        except SystemExit as exit_:
            return Verdict(exit_.code)

    def assert_broken(self, message: str = "") -> None:
        """Run `main()` and judge that it was not judged: a broken line, no shortfall and no pass.

        Args:
            message: Text the broken line begins with after its tag.
        """
        verdict = self.run()

        captured = self.capsys.readouterr()
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}, expected not judged"
        assert f"repo_floor: broken: {message}" in captured.err, f"no broken line {message!r}: {captured.err}"
        assert "shortfall" not in captured.err, f"a broken read must not be a shortfall: {captured.err}"
        assert "repo_floor: repository meets the floor" not in captured.out, "a broken read must not pass"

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
        self.answers[f"{FLOOR_URL}?ref={ref}"] = reply(_contents_body(floor))

    def serve_contents_listings_empty(self, query: str = "") -> None:
        """Answer the root, `docs` and `.github` listings with no entries.

        Args:
            query: The query every listing's URL carries.
        """
        for directory in LISTED_DIRECTORIES:
            self.answers[f"{CONTENTS_URL}/{directory}{query}"] = reply([])

    def serve_listing(self, directory: str, answer: Reply) -> None:
        """Answer one contents listing read at the default branch.

        Args:
            directory: The listed directory, "" for the root.
            answer: The reply.
        """
        self.answers[f"{CONTENTS_URL}/{directory}"] = answer

    def serve_matching_floor(
        self, repository_floor: dict | None, repository_reply: Reply | None, floor_ruleset: dict | None = None
    ) -> None:
        """Serve a floor of one rule-less `process-gates` ruleset the live one matches, and the settings reply.

        Args:
            repository_floor: The floor's `repository:` mapping; none when None.
            repository_reply: The reply for GET /repos/{repo}; unanswered when None.
            floor_ruleset: The floor's ruleset entry; the one the live ruleset matches when None.
        """
        self.serve_floor(_floor_yaml(floor_ruleset or _ruleset(), repository=repository_floor))
        base = f"{API_URL}/repos/{self.repository}"
        self.answers[f"{base}/rulesets?per_page=100"] = reply([_list_entry(1001, "process-gates")])
        self.answers[f"{base}/rulesets/1001"] = reply(_detail_body(1001, "process-gates"))
        if repository_reply is not None:
            self.answers[base] = repository_reply

    def test_full_floor_matches_passes_with_pagination_extras_and_org_source(self) -> None:
        """A live state meeting the floor passes, however the rulesets are paged, extended or sourced.

        Page 1 holds an extra ruleset the floor does not name and "process-gates", linking to page 2; page 2 holds
        "pull-request", sourced from the organization rather than the repository (counted by name regardless of
        source).
        """
        self.serve_floor(TWO_RULESET_FLOOR)
        next_url = f"{RULESETS_URL}&page=2"
        self.answers[RULESETS_URL] = reply(
            [_list_entry(24094525, "tag immutability", target="tag"), _list_entry(1001, "process-gates")],
            headers={"Link": f'<{next_url}>; rel="next"'},
        )
        self.answers[next_url] = reply(
            [_list_entry(1002, "pull-request", source_type="Organization", source="WisewareOrg")]
        )
        self.answers[f"{REPO_URL}/rulesets/24094525"] = reply(
            _detail_body(24094525, "tag immutability", target="tag", rules=[{"type": "update"}, {"type": "deletion"}])
        )
        self.answers[f"{REPO_URL}/rulesets/1001"] = reply(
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
                                {"context": "check-branch", "integration_id": ACTIONS_APP_ID},
                                {"context": "pr-title", "integration_id": ACTIONS_APP_ID},
                                {"context": "repo-floor", "integration_id": ACTIONS_APP_ID},
                                # An extra context the floor does not list.
                                {"context": "coverage", "integration_id": ACTIONS_APP_ID},
                            ]
                        },
                    },
                ],
            )
        )
        self.answers[f"{REPO_URL}/rulesets/1002"] = reply(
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
        assert "repo_floor: repository meets the floor" in captured.out, f"no pass line: {captured.out}"
        assert "repo_floor: shortfall:" not in captured.err, f"a matching floor reported a shortfall: {captured.err}"
        assert "repo_floor: broken:" not in captured.err, f"a matching floor was reported broken: {captured.err}"
        assert "repo_floor: bypass not verified: process-gates" in captured.err, captured.err
        assert "repo_floor: bypass not verified: pull-request" in captured.err, captured.err
        # The non-floor-named extra ruleset gets no bypass line: bypass is reported only for a floor ruleset found
        # live.
        assert "tag immutability" not in captured.err, f"a ruleset the floor does not name was reported: {captured.err}"

    def test_floor_named_ruleset_entirely_absent_live_is_a_shortfall_not_broken(self) -> None:
        """A ruleset the floor names and the repository lacks is reported missing, not broken."""
        self.serve_floor(ONE_CONTEXT_FLOOR)
        self.answers[RULESETS_URL] = reply([_list_entry(9999, "something-else")])

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}"
        err = self.capsys.readouterr().err
        assert "repo_floor: shortfall: process-gates: repository missing" in err, f"no missing-ruleset line: {err}"
        assert "repo_floor: broken:" not in err, f"an absent ruleset must not be broken: {err}"

    def test_ruleset_name_differing_only_by_case_is_a_shortfall(self) -> None:
        """Matching is exact and case-sensitive.

        A live ruleset named with different case is not the same ruleset and is reported the same way a wholly absent
        one is.
        """
        self.serve_floor(ONE_CONTEXT_FLOOR)
        self.answers[RULESETS_URL] = reply([_list_entry(1001, "Process-Gates")])
        self.answers[f"{REPO_URL}/rulesets/1001"] = reply(_detail_body(1001, "Process-Gates", rules=[]))

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}"
        err = self.capsys.readouterr().err
        assert "repo_floor: shortfall: process-gates: repository missing" in err, f"no missing-ruleset line: {err}"

    def test_duplicate_live_ruleset_names_are_an_ambiguous_shortfall(self) -> None:
        """Both duplicates are built to otherwise fully satisfy the floor.

        So this can only be caught by an implementation that actually detects two live rulesets sharing the floor name
        -- an implementation that just takes the first match would wrongly pass.
        """
        live_rules = [
            {
                "type": "required_status_checks",
                "parameters": {
                    "required_status_checks": [{"context": "check-branch", "integration_id": ACTIONS_APP_ID}]
                },
            }
        ]
        self.serve_floor(ONE_CONTEXT_FLOOR)
        self.answers[RULESETS_URL] = reply([_list_entry(1001, "process-gates"), _list_entry(1002, "process-gates")])
        self.answers[f"{REPO_URL}/rulesets/1001"] = reply(_detail_body(1001, "process-gates", rules=live_rules))
        self.answers[f"{REPO_URL}/rulesets/1002"] = reply(_detail_body(1002, "process-gates", rules=live_rules))

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}"
        err = self.capsys.readouterr().err
        assert "repo_floor: shortfall: process-gates: ambiguous" in err, f"no ambiguity line: {err}"
        assert "repo_floor: broken:" not in err, f"two live rulesets of one name must not be broken: {err}"

    def test_multiple_shortfalls_across_rulesets_are_all_reported(self) -> None:
        """Every ruleset's shortfall is reported, not only the first.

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
        self.answers[RULESETS_URL] = reply([_list_entry(1001, "process-gates"), _list_entry(1002, "pull-request")])
        self.answers[f"{REPO_URL}/rulesets/1001"] = reply(
            _detail_body(
                1001,
                "process-gates",
                rules=[{"type": "required_status_checks", "parameters": {"required_status_checks": []}}],
            )
        )
        self.answers[f"{REPO_URL}/rulesets/1002"] = reply(
            _detail_body(1002, "pull-request", enforcement="disabled", rules=[{"type": "deletion"}])
        )

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}"
        err = self.capsys.readouterr().err
        assert "repo_floor: shortfall: process-gates:" in err, f"the first ruleset's shortfall was not reported: {err}"
        assert "repo_floor: shortfall: pull-request: enforcement: floor active, repository disabled" in err, (
            f"the second ruleset's shortfall was not reported: {err}"
        )

    @pytest.mark.parametrize("status", [404, 403, 429, 500])
    def test_floor_fetch_http_error_is_broken(self, status: int) -> None:
        """A non-200 on the floor read is not judged.

        Args:
            status: The HTTP status code.
        """
        self.answers[f"{FLOOR_URL}?ref=main"] = reply(None, status=status)

        self.assert_broken()

    def test_floor_unparseable_yaml_is_broken(self) -> None:
        """A floor that is not valid YAML is not judged."""
        self.serve_floor("rulesets: [this is not: valid: yaml")

        self.assert_broken()

    def test_floor_contents_json_list_body_is_broken(self) -> None:
        """A floor body that is a JSON list, not the contents envelope mapping, is not judged."""
        self.answers[f"{FLOOR_URL}?ref=main"] = reply([1, 2, 3])

        self.assert_broken()

    def test_rulesets_list_fetch_failure_is_broken(self) -> None:
        """A non-200 on the rulesets list is not judged."""
        self.serve_floor(ONE_CONTEXT_FLOOR)
        self.answers[RULESETS_URL] = reply(None, status=404)

        self.assert_broken()

    def test_ruleset_detail_fetch_failure_is_broken(self) -> None:
        """A non-200 on a ruleset detail read is not judged."""
        self.serve_floor(ONE_CONTEXT_FLOOR)
        self.answers[RULESETS_URL] = reply([_list_entry(1001, "process-gates")])
        self.answers[f"{REPO_URL}/rulesets/1001"] = reply(None, status=500)

        self.assert_broken()

    def test_floor_shape_fault_is_broken_through_the_full_pipeline(self) -> None:
        """A malformed floor read through `main()` is not judged."""
        self.serve_floor(SHAPE_FAULTS["not_a_mapping"])

        self.assert_broken()

    def test_repository_settings_matching_the_floor_pass(self) -> None:
        """Settings that meet the floor pass after one settings fetch, made after the rulesets comparison."""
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
        assert "repo_floor: repository meets the floor" in captured.out, f"no pass line: {captured.out}"
        assert "shortfall" not in captured.err, f"matching settings reported a shortfall: {captured.err}"
        assert "not verified: repository" not in captured.err, f"a present setting was not verified: {captured.err}"
        requested = self.requested()
        assert requested.count(REPO_URL) == 1, f"expected exactly one GET {REPO_URL}, saw calls {requested}"
        detail_call = requested.index(f"{REPO_URL}/rulesets/1001")
        assert requested.index(REPO_URL) > detail_call, "the settings fetch comes after the rulesets comparison"

    def test_repository_setting_shortfall_fails_the_run(self) -> None:
        """A setting below the floor fails the run and an absent one is reported not verified."""
        self.serve_matching_floor(
            {"delete_branch_on_merge": True, "allow_auto_merge": True},
            _repository_body(delete_branch_on_merge=False),
        )

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}: a settings shortfall fails the run"
        captured = self.capsys.readouterr()
        assert (
            "repo_floor: shortfall: repository: delete_branch_on_merge: floor True, repository False" in captured.err
        ), f"the settings shortfall was not reported: {captured.err}"
        assert "repo_floor: not verified: repository: allow_auto_merge" in captured.err, (
            f"the absent setting was not reported as not verified: {captured.err}"
        )
        assert "repo_floor: repository meets the floor" not in captured.out, "a shortfall run printed the pass line"

    @pytest.mark.parametrize("live_value", [False, True], ids=["settings_short", "settings_met"])
    def test_ruleset_shortfall_fails_the_run_whether_or_not_the_settings_fall_short(self, live_value: object) -> None:
        """The settings comparison must neither overwrite nor mask the rulesets verdict.

        Args:
            live_value: The value the repository has.
        """
        self.serve_matching_floor(
            {"delete_branch_on_merge": True},
            _repository_body(delete_branch_on_merge=live_value),
            floor_ruleset=_ruleset(enforcement="evaluate"),
        )

        verdict = self.run()

        assert verdict == Verdict.FAILED, f"verdict was {verdict!r}: a rulesets shortfall fails the run"
        err = self.capsys.readouterr().err
        assert "repo_floor: shortfall: process-gates: enforcement: floor evaluate, repository active" in err, (
            f"the rulesets shortfall was not reported: {err}"
        )
        settings_line = "repo_floor: shortfall: repository: delete_branch_on_merge: floor True, repository False"
        assert (settings_line in err) == (not live_value), (
            f"the settings shortfall line must appear exactly when the live value falls short: {err}"
        )

    def test_repository_nested_shortfall_names_the_full_key_path(self) -> None:
        """A nested setting below the floor fails the run, named by its full key path."""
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
        ) in err, f"the nested shortfall was not named by its full key path: {err}"

    def test_floor_without_a_repository_key_makes_no_settings_fetch(self) -> None:
        """A floor with no `repository:` key passes without reading the repository settings."""
        self.serve_matching_floor(None, None)

        verdict = self.run()

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}"
        assert "repo_floor: repository meets the floor" in self.capsys.readouterr().out, "no pass line was printed"
        assert REPO_URL not in self.requested(), f"no settings fetch expected, saw {self.requested()}"

    def test_floor_with_an_empty_repository_mapping_makes_no_settings_fetch(self) -> None:
        """A floor with an empty `repository:` mapping passes without reading the repository settings."""
        self.serve_matching_floor({}, None)

        verdict = self.run()

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}"
        assert "repo_floor: repository meets the floor" in self.capsys.readouterr().out, "no pass line was printed"
        assert REPO_URL not in self.requested(), f"no settings fetch expected, saw {self.requested()}"

    def test_repository_key_absent_live_is_not_verified_and_the_run_passes(self) -> None:
        """A floor setting the repository reply lacks is reported not verified and the run passes."""
        self.serve_matching_floor({"allow_auto_merge": True}, _repository_body(delete_branch_on_merge=False))

        verdict = self.run()

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}"
        captured = self.capsys.readouterr()
        assert "repo_floor: not verified: repository: allow_auto_merge" in captured.err, (
            f"the absent setting was not reported as not verified: {captured.err}"
        )
        assert "shortfall" not in captured.err, f"an absent setting must not be a shortfall: {captured.err}"
        assert "repo_floor: repository meets the floor" in captured.out, f"no pass line: {captured.out}"

    @pytest.mark.parametrize("status", [403, 404, 500])
    def test_repository_settings_fetch_http_error_is_broken(self, status: int) -> None:
        """A non-200 on the repository settings read is not judged.

        Args:
            status: The HTTP status code.
        """
        self.serve_matching_floor({"allow_auto_merge": True}, reply(None, status=status))

        self.assert_broken(f"repository fetch returned {status} for {REPO_URL}")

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
            write_event(self.tmp_path, self.monkeypatch, pull_request_event(head_sha=pull_request_sha))
        expected_url = f"{FLOOR_URL}?ref={expected_ref}"
        self.answers[expected_url] = reply(None, status=404)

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
        err = self.capsys.readouterr().err
        assert f"repo_floor: shortfall: contents: {path}:" in err, f"the guide {path} was not reported: {err}"

    @pytest.mark.parametrize(
        "listings",
        [
            pytest.param(
                {
                    "": _listing(
                        "", ("CONTRIBUTORS.md", "file"), ("contributing-notes.md", "file"), ("README.md", "file")
                    )
                },
                id="names-that-only-resemble-a-guide",
            ),
            pytest.param(
                {"": _listing("", ("contributing", "dir"), ("README.md", "file"))}, id="directory-named-like-a-guide"
            ),
            pytest.param(
                {".github": reply({"name": ".github", "path": ".github", "type": "file"})}, id="github-is-a-file-object"
            ),
            pytest.param({"docs": reply(None, status=404)}, id="docs-absent"),
        ],
    )
    def test_no_contributing_guide_passes(self, listings: dict[str, Reply]) -> None:
        """A repository with no guide of its own passes, whichever way the listings fall short of naming one.

        Args:
            listings: The reply for each directory the case answers; the others list nothing.
        """
        self.serve_matching_floor(None, None)
        for directory, answer in listings.items():
            self.serve_listing(directory, answer)

        verdict = self.run()

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}"
        captured = self.capsys.readouterr()
        assert "repo_floor: repository meets the floor" in captured.out, f"no pass line: {captured.out}"
        assert "shortfall" not in captured.err, f"a repository with no guide was reported short: {captured.err}"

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
            write_event(self.tmp_path, self.monkeypatch, pull_request_event(head_sha=pull_request_sha))
        self.serve_contents_listings_empty(expected_query)

        verdict = self.run()

        assert verdict == Verdict.PASSED, f"verdict was {verdict!r}"
        listings = [url for url in self.requested() if url.startswith(CONTENTS_URL)]
        expected = [f"{CONTENTS_URL}/{directory}{expected_query}" for directory in LISTED_DIRECTORIES]
        assert listings == expected, f"listings requested were {listings}, expected {expected}"

    @pytest.mark.parametrize(
        "directory,status",
        [("", 404), ("", 500), ("docs", 500), (".github", 403)],
        ids=["root_404", "server_error", "docs_500", "github_403"],
    )
    def test_contents_read_failure_is_broken(self, directory: str, status: int) -> None:
        """A listing that cannot be read is not judged, never a pass; only a 404 on a subdirectory is "nothing there".

        Args:
            directory: The listed directory, "" for the root.
            status: The status its listing answers with.
        """
        self.serve_matching_floor(None, None)
        self.serve_listing(directory, reply(None, status=status))

        self.assert_broken("contents")
