"""Enforces PROCESS.md's PROC-011 and PROC-020; see README.md."""

import base64
import os
import re
import sys
from typing import Any, NoReturn, cast

import yaml

from wise_ci import _github
from wise_ci._runner import Verdict

GITHUB_API = True
NAME = __name__.split(".")[1]

FLOOR_OWNER_REPO = "WisewareOrg/.github"
FLOOR_PATH = "repository-floor.yml"

CONTRIBUTING_DIRS = ("", "docs", ".github")
CONTRIBUTING_RE = re.compile(r"contributing(\..*)?", re.IGNORECASE)

# Stands in for a key absent from the live side, so it never equals a floor null
# (README.md).
_ABSENT = object()


def broken(message: str) -> NoReturn:
    """Print a `repo_floor: broken:` line to stderr and exit not judged.

    Args:
        message: The text printed after the tag.
    """
    print(f"{NAME}: broken: {message}", file=sys.stderr)
    sys.exit(Verdict.NOT_JUDGED)


def shortfall(ruleset_name: str, message: str) -> None:
    """Print a `repo_floor: shortfall:` line to stderr.

    Args:
        ruleset_name: The floor ruleset's name.
        message: The text printed after the tag.
    """
    print(f"{NAME}: shortfall: {ruleset_name}: {message}", file=sys.stderr)


def not_verified(name: str, key_path: str) -> None:
    """Print a `repo_floor: not verified:` line to stderr.

    Args:
        name: The ruleset's name.
        key_path: The settings key's path.
    """
    print(f"{NAME}: not verified: {name}: {key_path}", file=sys.stderr)


def _canonicalize(value: object) -> tuple[str, object]:
    """Tag a value with its own type, recursively.

    A scalar then compares type-strict wherever it appears -- 1, True and 1.0 are each distinct, even
    nested in a list or dict -- and a dict or list that reaches here (a shape mismatch against the other side)
    canonicalizes to something no scalar's tag can equal. Dict key order never matters; list order never does
    either, so a list's own elements sort by their canonical form before comparing.

    Args:
        value: The value to tag.

    Returns:
        The canonical, type-tagged form.
    """
    if isinstance(value, dict):
        return ("dict", tuple(sorted((key, _canonicalize(v)) for key, v in value.items())))
    if isinstance(value, list):
        return ("list", tuple(sorted((_canonicalize(v) for v in value), key=repr)))
    return (type(value).__name__, value)


def values_equal(floor_value: object, live_value: object, key: str | None = None) -> bool:
    """Exact equality in canonical, type-tagged form, order-independent for lists.

    The one exception is the required_status_checks parameter's own list, which allows extra live entries: each
    floor entry (canonicalised whole, so an absent integration_id in the floor only matches a live entry that also
    omits it) need only be a member of the live set, not the whole list's equal.

    Args:
        floor_value: The value the floor states.
        live_value: The value the repository has.
        key: The field's own key, if the value belongs to one.

    Returns:
        True when the values are equal in canonical form.
    """
    if key == "required_status_checks" and isinstance(floor_value, list) and isinstance(live_value, list):
        live_canonical = {_canonicalize(entry) for entry in live_value}
        return all(_canonicalize(entry) in live_canonical for entry in floor_value)
    return _canonicalize(floor_value) == _canonicalize(live_value)


def validate_floor_shape(floor: object) -> None:
    """A floor file that is empty or malformed is broken, never a pass and never a shortfall.

    Args:
        floor: The parsed floor file.
    """
    if not isinstance(floor, dict):
        broken("floor is not a mapping")
    if "rulesets" not in floor:
        broken("floor has no rulesets key")
    rulesets = floor["rulesets"]
    if not isinstance(rulesets, list) or not rulesets:
        broken("floor's rulesets is empty or not a list")
    if "repository" in floor and not isinstance(floor["repository"], dict):
        broken("floor's repository is not a mapping")
    seen_names = set()
    for entry in rulesets:
        if not isinstance(entry, dict) or not isinstance(entry.get("name"), str):
            broken("a floor ruleset entry has no name")
        name = entry["name"]
        if name in seen_names:
            broken(f"floor has duplicate ruleset name {name}")
        seen_names.add(name)
        if "rules" in entry and not isinstance(entry["rules"], list):
            broken(f"floor ruleset {name}'s rules is not a list")
        seen_types = set()
        for rule in entry.get("rules", []):
            if not isinstance(rule, dict) or not isinstance(rule.get("type"), str):
                broken(f"a rule in floor ruleset {name} has no type")
            rule_type = rule["type"]
            if rule_type in seen_types:
                broken(f"floor ruleset {name} has duplicate rule type {rule_type}")
            seen_types.add(rule_type)
            parameters = rule.get("parameters")
            contexts = isinstance(parameters, dict) and parameters.get("required_status_checks")
            if contexts and (not isinstance(contexts, list) or not all(isinstance(c, dict) for c in contexts)):
                broken(f"floor ruleset {name}'s required_status_checks is malformed")


def compare_fields(
    name: str, floor_dict: dict, live_dict: object, path: str = "", *, absent_not_verified: bool = False
) -> bool:
    """Every key floor_dict lists must equal the live value; a key it does not list is never compared.

    Recurses into a nested mapping both sides agree is a mapping, so a shortfall names the full key path (e.g.
    required_status_checks.strict_required_status_checks_policy); any other value, including a list, is compared as
    one unit by values_equal. With absent_not_verified, a floor key absent from the live mapping is reported by
    not_verified instead of failing the comparison.

    Args:
        name: The ruleset's name.
        floor_dict: The floor's fields to compare.
        live_dict: The live fields, or whatever the live side holds at this key.
        path: The key path leading to these fields.
        absent_not_verified: Report a floor key absent from the live mapping as not verified instead of failing.

    Returns:
        True when every floor key matches.
    """
    ok = True
    for key, floor_value in floor_dict.items():
        full_key = f"{path}.{key}" if path else key
        live_value = live_dict[key] if isinstance(live_dict, dict) and key in live_dict else _ABSENT
        if live_value is _ABSENT and absent_not_verified:
            not_verified(name, full_key)
        elif isinstance(floor_value, dict) and isinstance(live_value, dict):
            if not compare_fields(
                name, floor_value, live_value, path=full_key, absent_not_verified=absent_not_verified
            ):
                ok = False
        elif not values_equal(floor_value, live_value, key=key):
            rendered_live = "missing" if live_value is _ABSENT else live_value
            shortfall(name, f"{full_key}: floor {floor_value}, repository {rendered_live}")
            ok = False
    return ok


def compare_ruleset(name: str, floor_entry: dict, live: dict) -> bool:
    """Every field/rule the floor lists for this ruleset must equal the live value.

    Fields and rules the floor does not list are never compared. bypass_actors is never compared here -- it is
    reported separately, unconditionally. A rule's own keys other than type -- parameters included, as an ordinary
    key like any other -- compare the same way a ruleset's top-level fields do, so an unknown or misspelled key
    (e.g. a typo'd "paramters") is never silently skipped: it is simply absent from the live rule, and fails as a
    shortfall.

    Args:
        name: The ruleset's name.
        floor_entry: The floor's entry for the ruleset.
        live: The live ruleset's detail.

    Returns:
        True when nothing the floor lists is short.
    """
    fields = {k: v for k, v in floor_entry.items() if k not in ("name", "rules", "bypass_actors")}
    ok = compare_fields(name, fields, live)

    live_by_type = {}
    for live_rule in live.get("rules") or []:
        live_by_type.setdefault(live_rule.get("type"), []).append(live_rule)

    for rule in floor_entry.get("rules", []):
        rule_type = rule["type"]
        candidates = live_by_type.get(rule_type, [])
        if not candidates:
            shortfall(name, f"{rule_type}: missing")
            ok = False
            continue
        rule_fields = {k: v for k, v in rule.items() if k != "type"}
        if not compare_fields(name, rule_fields, candidates[0], path=rule_type):
            ok = False
    return ok


def own_contributing_guides(api_url: str, repo: str, ref: str | None) -> list[str]:
    """List the contributing guides a repository carries of its own (PROC-020).

    Args:
        api_url: The GitHub REST base URL.
        repo: The repository, as owner/name.
        ref: The commit to read, or None for the default branch.

    Returns:
        The path of each entry other than a directory (a file, symlink or submodule) named `CONTRIBUTING`, any
        extension and letter case, at the root or in `docs/` or `.github/`. A `docs` or `.github` that is itself a
        file lists as an object, not a list, and holds nothing.
    """
    found = []
    for directory in CONTRIBUTING_DIRS:
        url = f"{api_url}/repos/{repo}/contents/{directory}"
        if ref:
            url += f"?ref={ref}"
        status, _headers, entries = _github.request(url)
        if status == 404 and directory:
            continue
        if status != 200:
            broken(f"contents fetch returned {status} for {url}")
        if not isinstance(entries, list):
            continue
        found.extend(
            entry["path"]
            for entry in entries
            if entry.get("type") != "dir" and CONTRIBUTING_RE.fullmatch(entry.get("name", ""))
        )
    return found


def _read_floor(api_url: str, ref: str | None) -> dict[str, Any]:
    """Fetch the floor file and parse it.

    Args:
        api_url: The GitHub REST base URL.
        ref: The commit or branch to read the floor at.

    Returns:
        The parsed floor file, once `validate_floor_shape` has accepted it.
    """
    floor_url = f"{api_url}/repos/{FLOOR_OWNER_REPO}/contents/{FLOOR_PATH}?ref={ref}"
    status, _headers, body = _github.request(floor_url)
    if status != 200:
        broken(f"floor fetch returned {status} for {floor_url}")
    try:
        content = base64.b64decode(cast("dict[str, Any]", body)["content"]).decode()
    except (TypeError, KeyError, ValueError) as e:
        broken(f"floor response could not be decoded: {e}")
    try:
        floor = yaml.safe_load(content)
    except yaml.YAMLError as e:
        broken(f"floor is not valid YAML: {e}")
    validate_floor_shape(floor)
    return cast("dict[str, Any]", floor)


def main() -> Verdict:
    """Fetch the floor and the live rulesets, compare them, and report.

    Returns:
        FAILED on a shortfall, else PASSED; a broken floor or reply exits NOT_JUDGED.
    """
    repo = os.environ.get("GITHUB_REPOSITORY", "")
    api_url = os.environ.get("GITHUB_API_URL") or "https://api.github.com"
    pull = _github.pull_request()
    pr_head_sha = pull.head_sha if pull else None

    # .github's own pull requests read the floor at their head commit, so a floor change is
    # tested against itself before it merges; every other case reads main.
    ref = pr_head_sha if pull and repo.lower() == FLOOR_OWNER_REPO.lower() else "main"

    floor = _read_floor(api_url, ref)

    live_entries = []
    url = f"{api_url}/repos/{repo}/rulesets?per_page=100"
    while url:
        status, headers, page = _github.request(url)
        if status != 200:
            broken(f"rulesets list fetch returned {status} for {url}")
        live_entries.extend(cast("list[dict[str, Any]]", page))
        url = _github.next_page(headers)

    any_shortfall = False
    for entry in floor["rulesets"]:
        name = entry["name"]
        matches = [live for live in live_entries if live.get("name") == name]
        if not matches:
            shortfall(name, "repository missing")
            any_shortfall = True
            continue
        if len(matches) > 1:
            shortfall(name, "ambiguous")
            any_shortfall = True
            continue

        detail_url = f"{api_url}/repos/{repo}/rulesets/{matches[0]['id']}"
        status, _headers, live = _github.request(detail_url)
        if status != 200:
            broken(f"ruleset detail fetch returned {status} for {detail_url}")

        if not compare_ruleset(name, entry, cast("dict[str, Any]", live)):
            any_shortfall = True
        # Bypass is never verifiable with a workflow token, so every floor ruleset found live
        # is reported this way regardless of how it compared.
        print(f"{NAME}: bypass not verified: {name}", file=sys.stderr)

    if floor.get("repository"):
        settings_url = f"{api_url}/repos/{repo}"
        status, _headers, live_settings = _github.request(settings_url)
        if status != 200:
            broken(f"repository fetch returned {status} for {settings_url}")
        if not compare_fields("repository", floor["repository"], live_settings, absent_not_verified=True):
            any_shortfall = True

    if repo.lower() != FLOOR_OWNER_REPO.lower():
        contents_ref = pr_head_sha
        for path in own_contributing_guides(api_url, repo, contents_ref):
            shortfall("contents", f"{path}: a repository carries no contributing guide of its own (PROC-020)")
            any_shortfall = True

    if any_shortfall:
        return Verdict.FAILED
    print(f"{NAME}: repository meets the floor")
    return Verdict.PASSED
