"""Tests repo-floor.py, which compares a repository's live GitHub state against the floor.

The state is the live rulesets and repository settings. The floor is stated once in WisewareOrg/.github's
repository-floor.yml (PROCESS.md PROC-011).

The pure comparison helpers (`values_equal`, `compare_fields`, `compare_ruleset`,
`validate_floor_shape`) are exercised directly with plain dicts/lists -- no YAML, no API double,
no `main()`. `main()`-level tests, via a `FakeAPI` double for `api_get`, cover what only `main()`
does: the read path (including malformed responses), ruleset-name matching, bypass reporting,
the repository-settings fetch and comparison, collecting every shortfall rather than stopping at
the first, ref selection, and output/exit codes. `api_get` itself is tested separately at the
bottom, patching `urllib.request.urlopen`.
"""

import base64
import importlib.util
import json
import re
import runpy
import urllib.error
import urllib.request
from collections.abc import Callable
from email.message import Message
from pathlib import Path
from typing import Any

import pytest
import yaml

SCRIPT = Path(__file__).resolve().parents[1] / "repo-floor.py"

API_URL = "https://api.github.com"
REPO = "WisewareOrg/wise-ci"
TOKEN = "test-token-xyz789"  # noqa: S105 -- a fixture value, never a real credential

FLOOR_OWNER_REPO = "WisewareOrg/.github"
FLOOR_PATH = "repository-floor.yml"


def _load_module():
    """Load repo-floor.py as a module.

    Returns:
        The loaded module.
    """
    spec = importlib.util.spec_from_file_location("repo_floor", SCRIPT)
    assert spec is not None and spec.loader is not None
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


rf = _load_module()


def _env(
    monkeypatch: pytest.MonkeyPatch,
    *,
    repository: str | None = REPO,
    event_name: str | None = "push",
    api_url: str | None = API_URL,
    token: str | None = TOKEN,
    pr_head_sha: str | None = None,
):
    """Set the environment `main()` reads, unsetting any variable given as None.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        repository: The `GITHUB_REPOSITORY` value.
        event_name: The `GITHUB_EVENT_NAME` value.
        api_url: The `GITHUB_API_URL` value.
        token: The bearer token; an empty token sends no `Authorization` header.
        pr_head_sha: The `PR_HEAD_SHA` value.
    """
    for name, value in (
        ("GITHUB_REPOSITORY", repository),
        ("GITHUB_EVENT_NAME", event_name),
        ("GITHUB_API_URL", api_url),
        ("GITHUB_TOKEN", token),
        ("PR_HEAD_SHA", pr_head_sha),
    ):
        if value is None:
            monkeypatch.delenv(name, raising=False)
        else:
            monkeypatch.setenv(name, value)


def _headers(link: str | None = None):
    """The same object type urllib hands `api_get` for a real response.

    It is case-insensitively keyed, so a test double built on this does not pin which case repo-floor.py queries "Link"
    by.

    Args:
        link: The `Link` header value, if any.

    Returns:
        A `Message` carrying the `Link` header if one is given.
    """
    message = Message()
    if link:
        message["Link"] = link
    return message


def _ruleset(
    name: str = "process-gates",
    target: str = "branch",
    enforcement: str = "active",
    conditions: dict | None = None,
    bypass_actors: list | None = None,
    rules: list | None = None,
):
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


def _floor_yaml(*rulesets: dict, repository: dict | None = None):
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


# A single-ruleset floor used by most main()-level fixtures below that do not need a second
# ruleset or the real floor's own shape.
_ONE_CONTEXT_FLOOR = _floor_yaml(
    _ruleset(
        rules=[
            {
                "type": "required_status_checks",
                "parameters": {"required_status_checks": [{"context": "check-branch", "integration_id": 15368}]},
            }
        ]
    )
)

# The real floor (PR 7's repository-floor.yml, captured in discovery): two rulesets, used for the
# "fully matches" / collect-all / pagination / extras-pass scenario below.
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


def _contents_body(yaml_text: str, sha: str = "deadbeef"):
    """GitHub's documented default (non-raw) shape for GET /repos/{o}/{r}/contents/{path}.

    Args:
        yaml_text: The floor file's YAML text.
        sha: The file's blob sha.

    Returns:
        The JSON response body.
    """
    return json.dumps(
        {
            "name": FLOOR_PATH,
            "path": FLOOR_PATH,
            "sha": sha,
            "encoding": "base64",
            "content": base64.b64encode(yaml_text.encode()).decode(),
        }
    )


def _list_entry(
    ruleset_id: int,
    name: str,
    target: str = "branch",
    enforcement: str = "active",
    source_type: str = "Repository",
    source: str = REPO,
):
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
):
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
        The JSON response body.
    """
    if conditions is None:
        conditions = {"ref_name": {"include": ["~DEFAULT_BRANCH"], "exclude": []}}
    body = {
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
    return json.dumps(body)


class FakeAPI:
    """Stands in for repo-floor.py's `api_get`."""

    def __init__(self):
        """Start with no canned replies and no recorded calls."""
        self.floor = None  # (status, headers, body_text) for the contents call
        self.list_pages = []  # consumed in call order by any call matching the list shape
        self.details = {}  # ruleset id -> (status, headers, body_text)
        self.repository = None  # (status, headers, body_text) for the bare GET /repos/{repo} call
        self.contents = {}  # "" | "docs" | ".github" -> reply; an unset directory lists empty
        self.calls = []

    def __call__(self, url: str, token: str | None):
        """Record the call and return the canned reply for its URL shape.

        Args:
            url: The request URL.
            token: The bearer token; an empty token sends no `Authorization` header.

        Returns:
            The canned status, headers and body text.

        Raises:
            AssertionError: When the call is one the test does not expect.
        """
        self.calls.append(url)
        match = re.search(r"/repos/[^/?]+/[^/?]+/contents/(docs|\.github)?(?:\?|$)", url)
        if match:
            return self.contents.get(match.group(1) or "", (200, _headers(), "[]"))
        if re.search(r"/repos/[^/?]+/[^/?]+$", url):
            if self.repository is None:
                raise AssertionError(f"unexpected repository-settings fetch: {url}")
            return self.repository
        if re.search(r"/contents/repository-floor\.yml", url):
            if self.floor is None:
                raise AssertionError(f"unexpected floor fetch: {url}")
            return self.floor
        match = re.search(r"/rulesets/(\d+)(?:\?|$)", url)
        if match:
            ruleset_id = int(match.group(1))
            if ruleset_id not in self.details:
                raise AssertionError(f"unexpected ruleset-detail call: {url}")
            return self.details[ruleset_id]
        if re.search(r"/rulesets(\?|$)", url):
            if not self.list_pages:
                raise AssertionError(f"unexpected rulesets-list call: {url}")
            assert "per_page=100" in url, f"rulesets-list call is missing per_page=100: {url}"
            return self.list_pages.pop(0)
        raise AssertionError(f"unexpected API call: {url}")


def _run(monkeypatch: pytest.MonkeyPatch, fake: Callable[..., Any], **env_kwargs: str | None):
    """Install the `api_get` stand-in and the environment.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        fake: The stand-in for the script's `api_get`.
        **env_kwargs: Environment settings, by variable name, passed on to the environment helper.
    """
    monkeypatch.setattr(rf, "api_get", fake)
    _env(monkeypatch, **env_kwargs)


def _expect_fail(monkeypatch: pytest.MonkeyPatch, fake: Callable[..., Any], **env_kwargs: str | None):
    """Run `main()` and expect it to exit.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        fake: The stand-in for the script's `api_get`.
        **env_kwargs: Environment settings, by variable name, passed on to the environment helper.

    Returns:
        The exit code.
    """
    _run(monkeypatch, fake, **env_kwargs)
    with pytest.raises(SystemExit) as exc_info:
        rf.main()
    return exc_info.value.code


def _expect_pass(monkeypatch: pytest.MonkeyPatch, fake: Callable[..., Any], **env_kwargs: str | None):
    """Run `main()` and expect it to return.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        fake: The stand-in for the script's `api_get`.
        **env_kwargs: Environment settings, by variable name, passed on to the environment helper.
    """
    _run(monkeypatch, fake, **env_kwargs)
    rf.main()  # must return, not raise


# Pure helpers: values_equal / _canonicalize, called directly with plain dicts and lists.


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
def test_values_equal_is_type_strict(floor_value: object, live_value: object, expected: bool):
    """0 != False, [1] != [True].

    A float integration_id never equals the int GitHub sends -- type-strict at every level, not only at the top.

    Args:
        floor_value: The value the floor states.
        live_value: The value the repository has.
        expected: Whether the values are expected to be equal.
    """
    assert rf.values_equal(floor_value, live_value) == expected


def test_compare_fields_null_floor_value_matches_a_live_key_present_and_null():
    """Compare fields null floor value matches a live key present and null."""
    assert rf.compare_fields("x", {"actor_id": None}, {"actor_id": None})


def test_compare_fields_null_floor_value_fails_against_an_absent_live_key():
    """An absent live key is a shortfall, never treated as an implicit null."""
    assert not rf.compare_fields("x", {"actor_id": None}, {})


def test_values_equal_generic_list_with_one_extra_live_element_fails():
    """Unlike required_status_checks's own subset match.

    Every other list must be equal as a set -- one extra live element fails it.
    """
    assert not rf.values_equal(["a", "b"], ["a", "b", "c"])


def test_values_equal_generic_list_is_order_independent():
    """Values equal generic list is order independent."""
    assert rf.values_equal(["a", "b"], ["b", "a"])


def test_values_equal_list_of_mappings_compares_as_a_set():
    """Order carries no meaning at either nesting level: the list's own order, and each mapping's own key order."""
    floor = [{"tool": "CodeQL", "alerts_threshold": "errors"}, {"tool": "Snyk Code", "alerts_threshold": "all"}]
    live = [{"alerts_threshold": "all", "tool": "Snyk Code"}, {"tool": "CodeQL", "alerts_threshold": "errors"}]
    assert rf.values_equal(floor, live)


def test_values_equal_list_of_mappings_mismatch_fails():
    """Values equal list of mappings mismatch fails."""
    floor = [{"tool": "CodeQL", "alerts_threshold": "errors"}]
    live = [{"tool": "CodeQL", "alerts_threshold": "all"}]
    assert not rf.values_equal(floor, live)


def test_required_status_checks_floor_entry_matches_among_extra_live_entries():
    """required_status_checks allows extra live entries the floor does not name."""
    floor = [{"context": "check-branch"}]
    live = [{"context": "check-branch"}, {"context": "extra"}]
    assert rf.values_equal(floor, live, key="required_status_checks")


def test_required_status_checks_unknown_key_on_floor_entry_never_matches():
    """An unknown key on a floor entry can never be satisfied.

    It is compared exactly like every other field on the entry, not ignored.
    """
    floor = [{"context": "check-branch", "bogus": 1}]
    live = [{"context": "check-branch"}]
    assert not rf.values_equal(floor, live, key="required_status_checks")


def test_required_status_checks_integration_id_mismatch_fails():
    """Required status checks integration id mismatch fails."""
    floor = [{"context": "check-branch", "integration_id": 15368}]
    live = [{"context": "check-branch", "integration_id": 1}]
    assert not rf.values_equal(floor, live, key="required_status_checks")


def test_required_status_checks_integration_id_required_but_absent_live_fails():
    """The floor's context carries no integration_id key.

    Live must therefore carry none either -- a present integration_id of any value fails it, not only a differing one.
    """
    floor = [{"context": "check-branch"}]
    live = [{"context": "check-branch", "integration_id": 15368}]
    assert not rf.values_equal(floor, live, key="required_status_checks")


def test_required_status_checks_integration_id_both_absent_passes():
    """Required status checks integration id both absent passes."""
    floor = [{"context": "check-branch"}]
    live = [{"context": "check-branch"}]
    assert rf.values_equal(floor, live, key="required_status_checks")


def test_compare_fields_shortfall_names_the_full_key_path(capsys: pytest.CaptureFixture[str]):
    """A nested mismatch is reported by its full key path.

    It is not only the leaf key -- this is what lets strict_required_status_checks_policy be told apart from any other
    field that mismatches the same way.

    Args:
        capsys: The pytest fixture capturing stdout and stderr.
    """
    ok = rf.compare_fields(
        "process-gates",
        {"required_status_checks": {"strict_required_status_checks_policy": True}},
        {"required_status_checks": {"strict_required_status_checks_policy": False}},
    )

    assert not ok
    err = capsys.readouterr().err
    assert (
        "repo-floor: shortfall: process-gates: "
        "required_status_checks.strict_required_status_checks_policy: floor True, repository False" in err
    )


def test_compare_fields_matching_nested_value_passes():
    """Compare fields matching nested value passes."""
    assert rf.compare_fields(
        "process-gates",
        {"required_status_checks": {"strict_required_status_checks_policy": True}},
        {"required_status_checks": {"strict_required_status_checks_policy": True}},
    )


# compare_ruleset: wiring from a ruleset entry down into its own fields and its rules' parameters.


def test_compare_ruleset_target_mismatch_is_a_shortfall(capsys: pytest.CaptureFixture[str]):
    """Compare ruleset target mismatch is a shortfall.

    Args:
        capsys: The pytest fixture capturing stdout and stderr.
    """
    floor_entry = _ruleset(target="branch")
    live = {"target": "tag", "enforcement": "active", "conditions": floor_entry["conditions"], "rules": []}

    ok = rf.compare_ruleset("process-gates", floor_entry, live)

    assert not ok
    assert "process-gates: target: floor branch, repository tag" in capsys.readouterr().err


def test_compare_ruleset_matching_target_passes():
    """Compare ruleset matching target passes."""
    floor_entry = _ruleset(target="branch")
    live = {"target": "branch", "enforcement": "active", "conditions": floor_entry["conditions"], "rules": []}

    assert rf.compare_ruleset("process-gates", floor_entry, live)


def test_compare_ruleset_enforcement_mismatch_is_a_shortfall(capsys: pytest.CaptureFixture[str]):
    """A seeded typo ("actve") is not a real enforcement value.

    No live value can ever satisfy it -- fail-closed, no vocabulary list needed.

    Args:
        capsys: The pytest fixture capturing stdout and stderr.
    """
    floor_entry = _ruleset(enforcement="actve")
    live = {"target": "branch", "enforcement": "active", "conditions": floor_entry["conditions"], "rules": []}

    ok = rf.compare_ruleset("pull-request", floor_entry, live)

    assert not ok
    assert "repo-floor: shortfall: pull-request: enforcement: floor actve, repository active" in capsys.readouterr().err


def test_compare_ruleset_rule_type_with_no_live_match_is_a_shortfall(capsys: pytest.CaptureFixture[str]):
    """A floor rule type no live rule carries.

    "non_fast_forwards" (plural) is not a real rule type -- is reported as missing, never satisfied by coincidence.

    Args:
        capsys: The pytest fixture capturing stdout and stderr.
    """
    floor_entry = _ruleset(rules=[{"type": "non_fast_forwards"}])
    live = {
        "target": "branch",
        "enforcement": "active",
        "conditions": floor_entry["conditions"],
        "rules": [{"type": "non_fast_forward"}],
    }

    ok = rf.compare_ruleset("pull-request", floor_entry, live)

    assert not ok
    err = capsys.readouterr().err
    assert "pull-request" in err
    assert "non_fast_forwards: missing" in err


def test_compare_ruleset_unknown_parameter_key_never_matches(capsys: pytest.CaptureFixture[str]):
    """A bogus parameter key the live rule's parameters do not carry can never be satisfied.

    Args:
        capsys: The pytest fixture capturing stdout and stderr.
    """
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

    ok = rf.compare_ruleset("pull-request", floor_entry, live)

    assert not ok
    assert "pull_request.parameters.bogus_key: floor 1, repository missing" in capsys.readouterr().err


def test_compare_ruleset_plumbs_a_rule_parameter_list_of_mappings(capsys: pytest.CaptureFixture[str]):
    """Wiring: compare_ruleset reaches a rule's own parameters.

    These have their own list-of-mappings set-comparison (values_equal's own contract, proven above).

    Args:
        capsys: The pytest fixture capturing stdout and stderr.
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

    ok = rf.compare_ruleset("process-gates", floor_entry, live)

    assert not ok
    assert "code_scanning.parameters.code_scanning_tools" in capsys.readouterr().err


def test_compare_ruleset_misspelled_parameters_key_is_a_shortfall(capsys: pytest.CaptureFixture[str]):
    """A misspelled `paramters` key (typo for `parameters`) is a rule key like any other.

    The live rule carries no such key, so it is reported missing. It is never confused with "parameters" and never
    silently skipped, even though the live rule's own (correctly spelled) parameters would fail the floor's intended
    value too.

    Args:
        capsys: The pytest fixture capturing stdout and stderr.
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

    ok = rf.compare_ruleset("pull-request", floor_entry, live)

    assert not ok
    assert (
        "pull_request.paramters: floor {'required_approving_review_count': 2}, repository missing"
        in capsys.readouterr().err
    )


def test_compare_ruleset_correctly_spelled_parameters_with_matching_value_passes():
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

    assert rf.compare_ruleset("pull-request", floor_entry, live)


def test_compare_ruleset_plumbs_a_ruleset_level_list_of_mappings(capsys: pytest.CaptureFixture[str]):
    """Wiring: compare_ruleset reaches a ruleset's own top-level fields (conditions).

    These carry the same list-of-mappings set-comparison a rule's parameters do.

    Args:
        capsys: The pytest fixture capturing stdout and stderr.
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

    ok = rf.compare_ruleset("process-gates", floor_entry, live)

    assert not ok
    assert "conditions.repository_property" in capsys.readouterr().err


# Full pass: exact match, pagination, extras, org-sourced ruleset counting by name, both floor
# rulesets' bypass reported "not verified" -- consolidated to keep the fixture budget down; each
# property otherwise has its own direct-helper test above or its own main()-level test below.


def test_full_floor_matches_passes_with_pagination_extras_and_org_source(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """Full floor matches passes with pagination extras and org source.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = FakeAPI()
    fake.floor = (200, _headers(), _contents_body(REAL_FLOOR_YAML))

    next_url = f"{API_URL}/repos/{REPO}/rulesets?per_page=100&page=2"
    # Page 1: an extra ruleset the floor does not name, plus "process-gates".
    fake.list_pages = [
        (
            200,
            _headers(link=f'<{next_url}>; rel="next"'),
            json.dumps(
                [
                    _list_entry(24094525, "tag immutability", target="tag"),
                    _list_entry(1001, "process-gates"),
                ]
            ),
        ),
        # Page 2 (no Link header -- pagination stops here): "pull-request", sourced from the
        # organization rather than the repository (counts by name regardless of source).
        (
            200,
            _headers(),
            json.dumps([_list_entry(1002, "pull-request", source_type="Organization", source="WisewareOrg")]),
        ),
    ]
    fake.details = {
        24094525: (
            200,
            _headers(),
            _detail_body(24094525, "tag immutability", target="tag", rules=[{"type": "update"}, {"type": "deletion"}]),
        ),
        1001: (
            200,
            _headers(),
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
            ),
        ),
        1002: (
            200,
            _headers(),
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
            ),
        ),
    }

    _expect_pass(monkeypatch, fake)

    captured = capsys.readouterr()
    out, err = captured.out, captured.err
    assert "repo-floor: repository meets the floor" in out
    assert "repo-floor: shortfall:" not in err
    assert "repo-floor: broken:" not in err
    assert "repo-floor: bypass not verified: process-gates" in err
    assert "repo-floor: bypass not verified: pull-request" in err
    # The non-floor-named extra ruleset gets no bypass line: bypass is reported only for a floor
    # ruleset found live.
    assert "tag immutability" not in err


# Ruleset-name matching: missing, case-differing, and ambiguous (duplicate live names) -- only
# main() does this, by walking live_entries, so it cannot be tested at compare_ruleset's level.


def test_floor_named_ruleset_entirely_absent_live_is_a_shortfall_not_broken(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """Floor named ruleset entirely absent live is a shortfall not broken.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = FakeAPI()
    fake.floor = (200, _headers(), _contents_body(_ONE_CONTEXT_FLOOR))
    fake.list_pages = [(200, _headers(), json.dumps([_list_entry(9999, "something-else")]))]
    fake.details = {}

    code = _expect_fail(monkeypatch, fake)

    assert code == 1
    captured = capsys.readouterr().err
    assert "repo-floor: shortfall:" in captured
    assert "process-gates" in captured
    assert "repository missing" in captured
    assert "repo-floor: broken:" not in captured


def test_ruleset_name_differing_only_by_case_is_a_shortfall(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """Matching is exact and case-sensitive.

    A live ruleset named with different case is not the same ruleset and is reported the same way a wholly absent
    one is.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = FakeAPI()
    fake.floor = (200, _headers(), _contents_body(_ONE_CONTEXT_FLOOR))
    fake.list_pages = [(200, _headers(), json.dumps([_list_entry(1001, "Process-Gates")]))]
    fake.details = {1001: (200, _headers(), _detail_body(1001, "Process-Gates", rules=[]))}

    code = _expect_fail(monkeypatch, fake)

    assert code == 1
    captured = capsys.readouterr().err
    assert "repo-floor: shortfall:" in captured
    assert "process-gates" in captured
    assert "repository missing" in captured


def test_duplicate_live_ruleset_names_are_an_ambiguous_shortfall(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """Both duplicates are built to otherwise fully satisfy the floor.

    So this can only be caught by an implementation that actually detects two live rulesets sharing the floor name
    -- an implementation that just takes the first match would wrongly pass.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    live_rules = [
        {
            "type": "required_status_checks",
            "parameters": {"required_status_checks": [{"context": "check-branch", "integration_id": 15368}]},
        }
    ]
    fake = FakeAPI()
    fake.floor = (200, _headers(), _contents_body(_ONE_CONTEXT_FLOOR))
    fake.list_pages = [
        (200, _headers(), json.dumps([_list_entry(1001, "process-gates"), _list_entry(1002, "process-gates")]))
    ]
    fake.details = {
        1001: (200, _headers(), _detail_body(1001, "process-gates", rules=live_rules)),
        1002: (200, _headers(), _detail_body(1002, "process-gates", rules=live_rules)),
    }

    code = _expect_fail(monkeypatch, fake)

    assert code == 1
    captured = capsys.readouterr().err
    assert "repo-floor: shortfall:" in captured
    assert "process-gates" in captured
    assert "ambiguous" in captured
    assert "repo-floor: broken:" not in captured


# collect-all: every shortfall is printed, not only the first.


def test_multiple_shortfalls_across_rulesets_are_all_reported(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """Multiple shortfalls across rulesets are all reported.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    # process-gates: missing the required context entirely. pull-request: enforcement mismatch.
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
    fake = FakeAPI()
    fake.floor = (200, _headers(), _contents_body(floor))
    fake.list_pages = [
        (200, _headers(), json.dumps([_list_entry(1001, "process-gates"), _list_entry(1002, "pull-request")]))
    ]
    fake.details = {
        1001: (
            200,
            _headers(),
            _detail_body(
                1001,
                "process-gates",
                rules=[{"type": "required_status_checks", "parameters": {"required_status_checks": []}}],
            ),
        ),
        1002: (
            200,
            _headers(),
            _detail_body(1002, "pull-request", enforcement="disabled", rules=[{"type": "deletion"}]),
        ),
    }

    code = _expect_fail(monkeypatch, fake)

    assert code == 1
    captured = capsys.readouterr().err
    assert "repo-floor: shortfall: process-gates:" in captured
    assert "repo-floor: shortfall: pull-request: enforcement: floor active, repository disabled" in captured


# Read failures: broken, never a shortfall, never a pass -- on any call, including a malformed
# (but syntactically-200) response body at any of the three read sites.


@pytest.mark.parametrize("status", [404, 403, 429, 500])
def test_floor_fetch_http_error_is_broken(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], status: int
):
    """Floor fetch HTTP error is broken.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
        status: The HTTP status code.
    """
    fake = FakeAPI()
    fake.floor = (status, _headers(), "")

    code = _expect_fail(monkeypatch, fake)

    assert code == 1
    captured = capsys.readouterr()
    assert "repo-floor: broken:" in captured.err
    assert "repo-floor: shortfall:" not in captured.err
    assert "repo-floor: repository meets the floor" not in captured.out


def test_floor_unparseable_yaml_is_broken(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    """Floor unparseable YAML is broken.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = FakeAPI()
    fake.floor = (200, _headers(), _contents_body("rulesets: [this is not: valid: yaml"))

    code = _expect_fail(monkeypatch, fake)

    assert code == 1
    captured = capsys.readouterr()
    assert "repo-floor: broken:" in captured.err
    assert "repo-floor: shortfall:" not in captured.err


def test_floor_contents_non_json_body_is_broken(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    """Floor contents non JSON body is broken.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = FakeAPI()
    fake.floor = (200, _headers(), "not json at all")

    code = _expect_fail(monkeypatch, fake)

    assert code == 1
    captured = capsys.readouterr()
    assert "repo-floor: broken:" in captured.err
    assert "repo-floor: shortfall:" not in captured.err


def test_floor_contents_json_list_body_is_broken(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    """A JSON list where the contents envelope's own mapping (with its `content` field) is expected.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = FakeAPI()
    fake.floor = (200, _headers(), json.dumps([1, 2, 3]))

    code = _expect_fail(monkeypatch, fake)

    assert code == 1
    assert "repo-floor: broken:" in capsys.readouterr().err


def test_rulesets_list_fetch_failure_is_broken(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    """Rulesets list fetch failure is broken.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = FakeAPI()
    fake.floor = (200, _headers(), _contents_body(_ONE_CONTEXT_FLOOR))
    fake.list_pages = [(404, _headers(), "")]

    code = _expect_fail(monkeypatch, fake)

    assert code == 1
    captured = capsys.readouterr().err
    assert "repo-floor: broken:" in captured
    assert "repo-floor: shortfall:" not in captured


def test_rulesets_list_non_json_body_is_broken(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    """Rulesets list non JSON body is broken.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = FakeAPI()
    fake.floor = (200, _headers(), _contents_body(_ONE_CONTEXT_FLOOR))
    fake.list_pages = [(200, _headers(), "not json at all")]

    code = _expect_fail(monkeypatch, fake)

    assert code == 1
    assert "repo-floor: broken:" in capsys.readouterr().err


def test_ruleset_detail_fetch_failure_is_broken(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    """Ruleset detail fetch failure is broken.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = FakeAPI()
    fake.floor = (200, _headers(), _contents_body(_ONE_CONTEXT_FLOOR))
    fake.list_pages = [(200, _headers(), json.dumps([_list_entry(1001, "process-gates")]))]
    fake.details = {1001: (500, _headers(), "")}

    code = _expect_fail(monkeypatch, fake)

    assert code == 1
    captured = capsys.readouterr().err
    assert "repo-floor: broken:" in captured
    assert "repo-floor: shortfall:" not in captured


def test_ruleset_detail_non_json_body_is_broken(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    """Ruleset detail non JSON body is broken.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = FakeAPI()
    fake.floor = (200, _headers(), _contents_body(_ONE_CONTEXT_FLOOR))
    fake.list_pages = [(200, _headers(), json.dumps([_list_entry(1001, "process-gates")]))]
    fake.details = {1001: (200, _headers(), "not json at all")}

    code = _expect_fail(monkeypatch, fake)

    assert code == 1
    assert "repo-floor: broken:" in capsys.readouterr().err


# Floor-shape faults: validate_floor_shape is pure, so every case but one calls it directly; the
# last proves main() actually wires it in, before any API call beyond the floor fetch itself.

_SHAPE_FAULTS = {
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


@pytest.mark.parametrize("fault", list(_SHAPE_FAULTS), ids=list(_SHAPE_FAULTS))
def test_floor_shape_fault_is_broken(fault: str):
    """Floor shape fault is broken.

    Args:
        fault: The name of the malformed floor.
    """
    with pytest.raises(SystemExit) as exc_info:
        rf.validate_floor_shape(yaml.safe_load(_SHAPE_FAULTS[fault]))

    assert exc_info.value.code == 1


@pytest.mark.parametrize("rules", ["", "    rules: []\n"], ids=["rules_absent", "rules_empty"])
def test_floor_ruleset_without_rules_is_a_legal_shape(rules: str):
    """Floor ruleset without rules is a legal shape.

    Args:
        rules: The ruleset's rules.
    """
    rf.validate_floor_shape(yaml.safe_load(f"rulesets:\n  - name: x\n    enforcement: active\n{rules}"))


def test_floor_shape_fault_is_broken_through_the_full_pipeline(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """Floor shape fault is broken through the full pipeline.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = FakeAPI()
    fake.floor = (200, _headers(), _contents_body(_SHAPE_FAULTS["not_a_mapping"]))

    code = _expect_fail(monkeypatch, fake)

    assert code == 1
    captured = capsys.readouterr()
    assert "repo-floor: broken:" in captured.err
    assert "repo-floor: shortfall:" not in captured.err
    assert "repo-floor: repository meets the floor" not in captured.out


# The `repository:` floor key: a mapping of live GET /repos/{repo} fields, compared once after the
# rulesets, with a key the live response omits reported not verified rather than a shortfall.

_REPO_URL = f"{API_URL}/repos/{REPO}"


@pytest.mark.parametrize(
    "floor_text",
    ["repository: [a, b]\n", "repository: just-a-string\n", "repository: 5\n", "repository:\n"],
    ids=["list", "string", "integer", "null"],
)
def test_floor_repository_key_not_a_mapping_is_broken(floor_text: str):
    """`repository:` with no value parses to null; it is present and not a mapping.

    Args:
        floor_text: The floor file's text, from `repository:` onward.
    """
    floor = yaml.safe_load(f"rulesets:\n  - name: x\n    enforcement: active\n{floor_text}")

    with pytest.raises(SystemExit) as exc_info:
        rf.validate_floor_shape(floor)

    assert exc_info.value.code == 1


@pytest.mark.parametrize("repository", [{}, {"delete_branch_on_merge": True}], ids=["empty", "settings"])
def test_floor_repository_key_mapping_is_a_legal_shape(repository: dict):
    """Floor repository key mapping is a legal shape.

    Args:
        repository: The floor's `repository:` mapping.
    """
    floor = yaml.safe_load(_floor_yaml(_ruleset(), repository=repository))

    rf.validate_floor_shape(floor)


def test_not_verified_prints_the_line_on_stderr(capsys: pytest.CaptureFixture[str]):
    """Not verified prints the line on stderr.

    Args:
        capsys: The pytest fixture capturing stdout and stderr.
    """
    rf.not_verified("repository", "delete_branch_on_merge")

    captured = capsys.readouterr()
    assert "repo-floor: not verified: repository: delete_branch_on_merge" in captured.err, captured.err
    assert "not verified" not in captured.out, "the not-verified line belongs on stderr only"


def test_compare_fields_absent_key_is_not_verified_when_flagged(capsys: pytest.CaptureFixture[str]):
    """Compare fields absent key is not verified when flagged.

    Args:
        capsys: The pytest fixture capturing stdout and stderr.
    """
    ok = rf.compare_fields("repository", {"allow_auto_merge": True}, {}, absent_not_verified=True)

    assert ok, "an absent key under absent_not_verified is not a shortfall"
    err = capsys.readouterr().err
    assert "repo-floor: not verified: repository: allow_auto_merge" in err, err
    assert "shortfall" not in err, f"an absent key must not be a shortfall: {err}"


def test_compare_fields_absent_leaf_inside_a_present_mapping_names_the_leaf_path(capsys: pytest.CaptureFixture[str]):
    """Compare fields absent leaf inside a present mapping names the leaf path.

    Args:
        capsys: The pytest fixture capturing stdout and stderr.
    """
    floor = {"security_and_analysis": {"secret_scanning": {"status": "enabled"}}}
    live = {"security_and_analysis": {"secret_scanning": {}}}

    ok = rf.compare_fields("repository", floor, live, absent_not_verified=True)

    assert ok, "an absent leaf is not a shortfall"
    err = capsys.readouterr().err
    assert "repo-floor: not verified: repository: security_and_analysis.secret_scanning.status" in err, err
    assert "shortfall" not in err, f"an absent leaf must not be a shortfall: {err}"


def test_compare_fields_absent_whole_mapping_is_one_not_verified_line(capsys: pytest.CaptureFixture[str]):
    """Compare fields absent whole mapping is one not verified line.

    Args:
        capsys: The pytest fixture capturing stdout and stderr.
    """
    floor = {
        "security_and_analysis": {
            "secret_scanning": {"status": "enabled"},
            "secret_scanning_push_protection": {"status": "enabled"},
        }
    }

    ok = rf.compare_fields("repository", floor, {}, absent_not_verified=True)

    assert ok, "an absent mapping is not a shortfall"
    err = capsys.readouterr().err
    assert err.count("repo-floor: not verified:") == 1, f"expected one line for the whole mapping: {err}"
    assert "repo-floor: not verified: repository: security_and_analysis\n" in err, err


def test_compare_fields_absent_key_with_a_null_floor_value_is_not_verified(capsys: pytest.CaptureFixture[str]):
    """Compare fields absent key with a null floor value is not verified.

    Args:
        capsys: The pytest fixture capturing stdout and stderr.
    """
    ok = rf.compare_fields("repository", {"custom_property": None}, {}, absent_not_verified=True)

    assert ok, "an absent key is not a shortfall whatever the floor value"
    assert "repo-floor: not verified: repository: custom_property" in capsys.readouterr().err


def test_compare_fields_present_mismatch_is_still_a_shortfall_when_flagged(capsys: pytest.CaptureFixture[str]):
    """A mismatch and an absent key in one comparison report both, and the result is a shortfall.

    Args:
        capsys: The pytest fixture capturing stdout and stderr.
    """
    ok = rf.compare_fields(
        "repository",
        {"allow_auto_merge": True, "delete_branch_on_merge": True},
        {"allow_auto_merge": False},
        absent_not_verified=True,
    )

    assert not ok, "a present mismatch is a shortfall even beside an absent key"
    err = capsys.readouterr().err
    assert "repo-floor: shortfall: repository: allow_auto_merge: floor True, repository False" in err, err
    assert "repo-floor: not verified: repository: delete_branch_on_merge" in err, err


def test_compare_fields_present_null_against_a_non_null_floor_is_a_shortfall_when_flagged(
    capsys: pytest.CaptureFixture[str],
):
    """A live null is a value, not an absence.

    Args:
        capsys: The pytest fixture capturing stdout and stderr.
    """
    ok = rf.compare_fields(
        "repository", {"allow_auto_merge": True}, {"allow_auto_merge": None}, absent_not_verified=True
    )

    assert not ok, "a live null is a value, so it is a shortfall"
    err = capsys.readouterr().err
    assert "repo-floor: shortfall: repository: allow_auto_merge: floor True, repository None" in err, err
    assert "not verified" not in err, f"a present null must not be reported as absent: {err}"


def test_compare_fields_floor_mapping_against_a_live_non_mapping_is_a_shortfall_when_flagged(
    capsys: pytest.CaptureFixture[str],
):
    """Compare fields floor mapping against a live non mapping is a shortfall when flagged.

    Args:
        capsys: The pytest fixture capturing stdout and stderr.
    """
    ok = rf.compare_fields(
        "repository", {"security_and_analysis": {"a": 1}}, {"security_and_analysis": 5}, absent_not_verified=True
    )

    assert not ok, "a live non-mapping against a floor mapping is a shortfall"
    err = capsys.readouterr().err
    assert "repo-floor: shortfall: repository: security_and_analysis: floor {'a': 1}, repository 5" in err, err


def _settings_fake(repository_floor: dict | None, repository_reply: tuple[int, Message, str] | None):
    """Build a `FakeAPI` for the repository-settings comparison.

    A FakeAPI whose floor holds one rule-less `process-gates` ruleset (live matches it) plus the given `repository:`
    mapping, and whose GET /repos/{repo} replies `repository_reply`.

    Args:
        repository_floor: The floor's `repository:` mapping.
        repository_reply: The reply for GET /repos/{repo}: the status, the headers and the body text.

    Returns:
        The stand-in, with its floor, one live ruleset and the repository reply.
    """
    fake = FakeAPI()
    fake.floor = (200, _headers(), _contents_body(_floor_yaml(_ruleset(), repository=repository_floor)))
    fake.list_pages = [(200, _headers(), json.dumps([_list_entry(1001, "process-gates")]))]
    fake.details = {1001: (200, _headers(), _detail_body(1001, "process-gates"))}
    fake.repository = repository_reply
    return fake


def _repository_body(**settings: object):
    """Build the reply for GET /repos/{repo}.

    Args:
        **settings: The settings the repository reply carries.

    Returns:
        A 200 status, headers and a JSON body carrying the settings.
    """
    return (200, _headers(), json.dumps({"id": 1, "name": "wise-ci", **settings}))


def test_repository_settings_matching_the_floor_pass(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """Repository settings matching the floor pass.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = _settings_fake(
        {"allow_auto_merge": True, "security_and_analysis": {"secret_scanning": {"status": "enabled"}}},
        _repository_body(
            allow_auto_merge=True,
            delete_branch_on_merge=False,
            security_and_analysis={"secret_scanning": {"status": "enabled"}},
        ),
    )

    _expect_pass(monkeypatch, fake)

    captured = capsys.readouterr()
    assert "repo-floor: repository meets the floor" in captured.out, captured.out
    assert "shortfall" not in captured.err, captured.err
    assert "not verified: repository" not in captured.err, captured.err
    settings_calls = [i for i, url in enumerate(fake.calls) if url == _REPO_URL]
    assert len(settings_calls) == 1, f"expected exactly one GET {_REPO_URL}, saw calls {fake.calls}"
    detail_call = next(i for i, url in enumerate(fake.calls) if re.search(r"/rulesets/1001$", url))
    assert settings_calls[0] > detail_call, "the settings fetch comes after the rulesets comparison"


def test_repository_setting_shortfall_fails_the_run(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """Repository setting shortfall fails the run.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = _settings_fake(
        {"delete_branch_on_merge": True, "allow_auto_merge": True},
        _repository_body(delete_branch_on_merge=False),
    )

    code = _expect_fail(monkeypatch, fake)

    assert code == 1, "a settings shortfall exits 1"
    captured = capsys.readouterr()
    assert "repo-floor: shortfall: repository: delete_branch_on_merge: floor True, repository False" in captured.err, (
        captured.err
    )
    assert "repo-floor: not verified: repository: allow_auto_merge" in captured.err, captured.err
    assert "repo-floor: repository meets the floor" not in captured.out, captured.out


@pytest.mark.parametrize("live_value", [False, True], ids=["settings_short", "settings_met"])
def test_ruleset_shortfall_fails_the_run_whether_or_not_the_settings_fall_short(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], live_value: object
):
    """The settings comparison must neither overwrite nor mask the rulesets verdict.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
        live_value: The value the repository has.
    """
    fake = _settings_fake({"delete_branch_on_merge": True}, _repository_body(delete_branch_on_merge=live_value))
    fake.floor = (
        200,
        _headers(),
        _contents_body(_floor_yaml(_ruleset(enforcement="evaluate"), repository={"delete_branch_on_merge": True})),
    )

    code = _expect_fail(monkeypatch, fake)

    assert code == 1, "a rulesets shortfall exits 1 whatever the settings comparison returns"
    err = capsys.readouterr().err
    assert "repo-floor: shortfall: process-gates: enforcement: floor evaluate, repository active" in err, err
    settings_line = "repo-floor: shortfall: repository: delete_branch_on_merge: floor True, repository False"
    assert (settings_line in err) == (not live_value), err


def test_repository_nested_shortfall_names_the_full_key_path(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """Repository nested shortfall names the full key path.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = _settings_fake(
        {"security_and_analysis": {"secret_scanning": {"status": "enabled"}}},
        _repository_body(security_and_analysis={"secret_scanning": {"status": "disabled"}}),
    )

    code = _expect_fail(monkeypatch, fake)

    assert code == 1, "a nested settings shortfall exits 1"
    err = capsys.readouterr().err
    assert (
        "repo-floor: shortfall: repository: security_and_analysis.secret_scanning.status: "
        "floor enabled, repository disabled"
    ) in err, err


def test_floor_without_a_repository_key_makes_no_settings_fetch(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """FakeAPI raises on a settings fetch it was not given a reply for.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = _settings_fake(None, None)

    _expect_pass(monkeypatch, fake)

    assert "repo-floor: repository meets the floor" in capsys.readouterr().out
    assert _REPO_URL not in fake.calls, f"no settings fetch expected, saw {fake.calls}"


def test_floor_with_an_empty_repository_mapping_makes_no_settings_fetch(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """Floor with an empty repository mapping makes no settings fetch.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = _settings_fake({}, None)

    _expect_pass(monkeypatch, fake)

    assert "repo-floor: repository meets the floor" in capsys.readouterr().out
    assert _REPO_URL not in fake.calls, f"no settings fetch expected, saw {fake.calls}"


@pytest.mark.parametrize("repository", ["[a]", ""], ids=["list", "null"])
def test_floor_repository_key_not_a_mapping_is_broken_through_the_full_pipeline(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], repository: str
):
    """Floor repository key not a mapping is broken through the full pipeline.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
        repository: The YAML text after `repository:`.
    """
    fake = FakeAPI()
    fake.floor = (
        200,
        _headers(),
        _contents_body(f"rulesets:\n  - name: x\n    rules: []\nrepository: {repository}\n"),
    )

    code = _expect_fail(monkeypatch, fake)

    assert code == 1, "a non-mapping repository key breaks the run"
    captured = capsys.readouterr()
    assert "repo-floor: broken: floor's repository is not a mapping" in captured.err, captured.err
    assert "repo-floor: repository meets the floor" not in captured.out, captured.out


def test_repository_key_absent_live_is_not_verified_and_the_run_passes(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """Wiring: main() compares `repository:` with absent_not_verified set.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = _settings_fake({"allow_auto_merge": True}, _repository_body(delete_branch_on_merge=False))

    _expect_pass(monkeypatch, fake)

    captured = capsys.readouterr()
    assert "repo-floor: not verified: repository: allow_auto_merge" in captured.err, captured.err
    assert "shortfall" not in captured.err, captured.err
    assert "repo-floor: repository meets the floor" in captured.out, captured.out


@pytest.mark.parametrize("status", [403, 404, 500])
def test_repository_settings_fetch_http_error_is_broken(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], status: int
):
    """Repository settings fetch HTTP error is broken.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
        status: The HTTP status code.
    """
    fake = _settings_fake({"allow_auto_merge": True}, (status, _headers(), ""))

    code = _expect_fail(monkeypatch, fake)

    assert code == 1, f"a {status} on the settings fetch is broken"
    captured = capsys.readouterr()
    assert f"repo-floor: broken: repository fetch returned {status} for {_REPO_URL}" in captured.err, captured.err
    assert "shortfall" not in captured.err, captured.err
    assert "repo-floor: repository meets the floor" not in captured.out, captured.out


def test_repository_settings_non_json_body_is_broken(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """Repository settings non JSON body is broken.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = _settings_fake({"allow_auto_merge": True}, (200, _headers(), "not json at all"))

    code = _expect_fail(monkeypatch, fake)

    assert code == 1, "an undecodable settings body is broken"
    captured = capsys.readouterr()
    assert "repo-floor: broken: repository response could not be decoded:" in captured.err, captured.err
    assert "shortfall" not in captured.err, captured.err
    assert "repo-floor: repository meets the floor" not in captured.out, captured.out


# Floor ref selection: WisewareOrg/.github's own pull_request reads the PR head, every other case
# reads "main" -- keyed on the repository, not generically on the event name. Each case fails the
# floor fetch itself (a deliberate 404) after it is made, since only the requested URL matters.


@pytest.mark.parametrize(
    "repository,event_name,pr_head_sha,expected_ref",
    [
        (FLOOR_OWNER_REPO, "pull_request", "abc123sha", "abc123sha"),
        (FLOOR_OWNER_REPO, "push", None, "main"),
        (REPO, "pull_request", "abc123sha", "main"),
        ("WISEWAREORG/.GITHUB", "pull_request", "abc123sha", "abc123sha"),
    ],
)
def test_floor_ref_selection(
    monkeypatch: pytest.MonkeyPatch, repository: str, event_name: str, pr_head_sha: str | None, expected_ref: str
):
    """Floor ref selection.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        repository: The `GITHUB_REPOSITORY` value.
        event_name: The `GITHUB_EVENT_NAME` value.
        pr_head_sha: The `PR_HEAD_SHA` value.
        expected_ref: The ref the floor fetch must request.
    """
    fake = FakeAPI()
    fake.floor = (404, _headers(), "")

    _expect_fail(monkeypatch, fake, repository=repository, event_name=event_name, pr_head_sha=pr_head_sha)

    floor_calls = [url for url in fake.calls if "repository-floor.yml" in url]
    assert len(floor_calls) == 1
    assert f"ref={expected_ref}" in floor_calls[0]


# A repository's own contributing guide (PROC-020): the root, docs/ and .github/ listings, read at the pull
# request's head on a pull request and at the default branch otherwise; WisewareOrg/.github itself is exempt.


def _listing(directory: str, *entries: tuple[str, str]):
    """Build the reply for a contents listing.

    Args:
        directory: The listed directory, "" for the root.
        *entries: Each entry's name and type ("file" or "dir").

    Returns:
        A 200 status, headers and a JSON body listing the entries.
    """
    prefix = f"{directory}/" if directory else ""
    body = [{"name": name, "path": f"{prefix}{name}", "type": kind} for name, kind in entries]
    return (200, _headers(), json.dumps(body))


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
def test_own_contributing_guide_is_a_shortfall(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], directory: str, name: str, kind: str
):
    """A contributing guide of the repository's own, any extension, letter case or entry type, fails the run.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
        directory: The directory holding the guide.
        name: The guide's file name.
        kind: The guide's entry type.
    """
    fake = _settings_fake(None, None)
    fake.contents[directory] = _listing(directory, ("README.md", "file"), (name, kind))

    assert _expect_fail(monkeypatch, fake) == 1

    path = f"{directory}/{name}" if directory else name
    assert f"repo-floor: shortfall: contents: {path}:" in capsys.readouterr().err


def test_no_contributing_guide_passes(monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]):
    """Names that only resemble a guide, a directory named like one, and a `.github` that is a file, pass.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """
    fake = _settings_fake(None, None)
    fake.contents[""] = _listing(
        "",
        ("CONTRIBUTORS.md", "file"),
        ("contributing-notes.md", "file"),
        ("contributing", "dir"),
        ("README.md", "file"),
    )
    fake.contents["docs"] = (404, _headers(), "")
    fake.contents[".github"] = (200, _headers(), json.dumps({"name": ".github", "path": ".github", "type": "file"}))

    _expect_pass(monkeypatch, fake)

    captured = capsys.readouterr()
    assert "repo-floor: repository meets the floor" in captured.out
    assert "shortfall" not in captured.err


def test_floor_repository_is_exempt_from_the_contributing_check(monkeypatch: pytest.MonkeyPatch):
    """WisewareOrg/.github holds the organization guide, so its contents are never listed.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
    """
    fake = _settings_fake(None, None)
    fake.contents[""] = _listing("", ("CONTRIBUTING.md", "file"))

    _expect_pass(monkeypatch, fake, repository=FLOOR_OWNER_REPO)

    assert not [url for url in fake.calls if re.search(r"/contents/(docs|\.github)?(\?|$)", url)]


@pytest.mark.parametrize(
    "event_name,pr_head_sha,expected_query",
    [("pull_request", "abc123sha", "?ref=abc123sha"), ("push", None, "")],
)
def test_contents_ref_selection(
    monkeypatch: pytest.MonkeyPatch, event_name: str, pr_head_sha: str | None, expected_query: str
):
    """A pull request's listings read its head commit; any other event reads the default branch.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        event_name: The `GITHUB_EVENT_NAME` value.
        pr_head_sha: The `PR_HEAD_SHA` value.
        expected_query: The query each contents listing must carry.
    """
    fake = _settings_fake(None, None)

    _expect_pass(monkeypatch, fake, event_name=event_name, pr_head_sha=pr_head_sha)

    listings = [url for url in fake.calls if f"/repos/{REPO}/contents" in url]
    assert listings == [
        f"{API_URL}/repos/{REPO}/contents/{directory}{expected_query}" for directory in ("", "docs", ".github")
    ]


@pytest.mark.parametrize(
    "reply",
    [(404, _headers(), ""), (500, _headers(), ""), (200, _headers(), "not json")],
    ids=["root_404", "server_error", "non_json"],
)
def test_contents_read_failure_is_broken(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str], reply: tuple[int, Message, str]
):
    """A root listing that cannot be read fails the run as broken, never as a pass.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
        reply: The root listing's reply.
    """
    fake = _settings_fake(None, None)
    fake.contents[""] = reply

    assert _expect_fail(monkeypatch, fake) == 1

    err = capsys.readouterr().err
    assert "repo-floor: broken: contents" in err
    assert "shortfall" not in err


# api_get itself: its own branches, patching urllib.request.urlopen (not api_get).


class _FakeHTTPResponse:
    """A canned `urlopen` response."""

    def __init__(self, status: int, body_text: str, headers: Message | None = None):
        """Hold the status, the encoded body and the headers.

        Args:
            status: The HTTP status code.
            body_text: The response body.
            headers: The response headers.
        """
        self.status = status
        self.headers = headers if headers is not None else Message()
        self._body = body_text.encode()

    def read(self):
        """Read the body.

        Returns:
            The encoded body.
        """
        return self._body

    def __enter__(self):
        """Enter the response context.

        Returns:
            The response itself.
        """
        return self

    def __exit__(self, *exc_info: object):
        """Leave the response context without suppressing exceptions.

        Args:
            *exc_info: The exception details, as passed to `__exit__`.

        Returns:
            False, so no exception is suppressed.
        """
        return False


def test_api_get_200_returns_status_headers_and_the_raw_unparsed_body(monkeypatch: pytest.MonkeyPatch):
    """`api_get` 200 returns status headers and the raw unparsed body.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
    """

    def fake_urlopen(_request: urllib.request.Request):
        """Return a canned 200 response.

        Args:
            _request: The request, ignored.

        Returns:
            The canned response.
        """
        return _FakeHTTPResponse(200, '{"not": "parsed"}', headers=_headers(link='<x>; rel="next"'))

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    status, headers, body = rf.api_get("https://api.github.com/repos/x/y", "")

    assert status == 200
    assert body == '{"not": "parsed"}'  # api_get does not parse JSON; callers do
    assert headers.get("link") == '<x>; rel="next"'  # case-insensitive, like the real headers object


def test_api_get_http_error_returns_its_status_code(monkeypatch: pytest.MonkeyPatch):
    """`api_get` HTTP error returns its status code.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
    """

    def fake_urlopen(request: urllib.request.Request):
        """Raise an HTTP 404 error.

        Args:
            request: The request passed to `urlopen`.

        Raises:
            urllib.error.HTTPError: Always, to simulate an HTTP error status.
        """
        raise urllib.error.HTTPError(request.full_url, 404, "Not Found", Message(), None)

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    status, _headers_, _body = rf.api_get("https://api.github.com/repos/x/y", "")

    assert status == 404


def test_api_get_url_error_exits_broken_without_a_shortfall_tag(
    monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]
):
    """`api_get` URL error exits broken without a shortfall tag.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
        capsys: The pytest fixture capturing stdout and stderr.
    """

    def fake_urlopen(_request: urllib.request.Request):
        """Raise a URL error.

        Args:
            _request: The request, ignored.

        Raises:
            urllib.error.URLError: Always, to simulate an unreachable host.
        """
        raise urllib.error.URLError("boom")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(SystemExit) as exc_info:
        rf.api_get("https://api.github.com/repos/x/y", "")

    assert exc_info.value.code == 1
    captured = capsys.readouterr().err
    assert "repo-floor: broken:" in captured
    assert "cannot reach" in captured
    assert "shortfall" not in captured


def test_api_get_sends_authorization_only_with_a_token(monkeypatch: pytest.MonkeyPatch):
    """`api_get` sends authorization only with a token.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
    """
    requests_seen = []

    def fake_urlopen(request: urllib.request.Request):
        """Record the request and return a canned 200 response.

        Args:
            request: The request passed to `urlopen`.

        Returns:
            The canned response.
        """
        requests_seen.append(request)
        return _FakeHTTPResponse(200, "{}")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    rf.api_get("https://api.github.com/repos/x/y", "")
    rf.api_get("https://api.github.com/repos/x/y", TOKEN)

    assert "Authorization" not in requests_seen[0].headers
    assert requests_seen[1].headers.get("Authorization") == f"Bearer {TOKEN}"


# __main__ guard -- coverage for `sys.exit(main())`, without a pragma.


def test_dunder_main_guard_runs_main_and_exits(monkeypatch: pytest.MonkeyPatch):
    """Runs the script the way the action does.

    Every call fails at the transport level (URLError), so this needs no per-module `api_get` patch of its own
    freshly executed module instance.

    Args:
        monkeypatch: The pytest monkeypatch fixture.
    """
    _env(monkeypatch)

    def fake_urlopen(_request: urllib.request.Request):
        """Raise a URL error.

        Args:
            _request: The request, ignored.

        Raises:
            urllib.error.URLError: Always, to simulate an unreachable host.
        """
        raise urllib.error.URLError("boom")

    monkeypatch.setattr(urllib.request, "urlopen", fake_urlopen)

    with pytest.raises(SystemExit) as exc_info:
        runpy.run_path(str(SCRIPT), run_name="__main__")

    assert exc_info.value.code == 1
