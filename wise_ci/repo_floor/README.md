# repo_floor

Compares a repository's live rulesets and repository settings against the floor stated once in
[`WisewareOrg/.github`'s `repository-floor.yml`](https://github.com/WisewareOrg/.github/blob/main/repository-floor.yml)
(PROCESS.md PROC-011), and checks that the repository carries no contributing guide of its own
(PROC-020). **This restates no requirement** — this check is one of the gates that
enforces it.

Every ruleset the floor names must exist live under exactly that name, case-sensitive, among every
ruleset the repository's rulesets endpoint lists, organization rulesets included; two live rulesets
sharing a floor name are a shortfall ("ambiguous"). Every field and rule the floor lists for it must
match the live value exactly:

- **Type-strict at every depth** — `0`, `false` and `0.0` are three different values.
- **A list compares as a set** — order never matters, but an extra or missing element is a
  shortfall. The one exception is `required_status_checks`' own list of contexts: each floor entry
  must be present live, and extra live entries pass. An entry matches whole, on `context` and
  `integration_id` together, so a floor entry without `integration_id` matches only a live entry
  that also has none.
- **A floor `null` matches only an explicit live `null`**, never an absent key.
- **A key the floor lists for a ruleset that is absent live is a shortfall**, so a key misspelled
  in the floor fails rather than going unchecked.

A ruleset, rule, field or key the floor does not mention is never compared, so a repository may
carry any of those beyond the floor.

A value the floor lists is matched exactly, not as a minimum: a repository requiring one approving
review where the floor states `0`, or adding a `release/*` pattern to a floor ruleset's `include`,
falls short. A stricter setting belongs in a ruleset of the repository's own, which the floor never
compares.

**Repository settings.** A floor with a `repository:` mapping also states settings of the
repository itself, under the names `GET /repos/{owner}/{repo}` returns them. They compare exactly as rulesets' fields do
(type-strict, a nested mapping recurses, a shortfall names the full key path, a live `null` is a
value). A floor key the live response omits, at any depth, is reported "not verified" and never
counts as a shortfall or a pass. A floor without `repository:`, or with an empty one, makes no
settings fetch; a `repository:` that is not a mapping, a non-200 response are "broken": the check is not judged.

**Contributing guide.** The root, `docs/` and `.github/` listings must hold no entry other than a directory (a file, symlink or submodule) named
`CONTRIBUTING`, with any extension and in any letter case; each one found is a shortfall. On a pull
request the listings are read at its head commit, so a pull request adding one falls short; on any
other event, at the default branch. `WisewareOrg/.github` holds the organization's guide and is
never listed. A `docs/` or `.github/` that does not exist, or is a file, passes; any other failure to
read a listing is "broken": the check is not judged.

A required bypass actor list is never verifiable with a workflow token, so every floor-named ruleset
found live is reported "bypass not verified" regardless of who can actually bypass it. A read
failure — an unreachable host, a 200 reply that is not JSON (its cause printed by the client, not a
`repo_floor: broken:` line), a non-200 status, a 404, a rate limit, or a floor file that is empty or
malformed — leaves the check "not judged", never a shortfall and never a pass.

The floor's location (`WisewareOrg/.github`, `repository-floor.yml`, `main`) is fixed in
`check.py`, not an input: `WisewareOrg/.github`'s own pull requests are the one exception, reading the
floor at that pull request's head commit instead, so a floor change is tested against itself before
it merges.

`contents: read` is the only permission this needs. On a pull request the check reads the head commit
from the event payload at `GITHUB_EVENT_PATH`; any other event reads the default branch.

## Run locally

A repository's live rulesets are read through the GitHub API, so this check is CI-only; the command a
job runs is:

```sh
uv run --locked wise-ci repo_floor
```

## What this does not catch

**Bypass.** `bypass_actors` and `current_user_can_bypass` are both absent from the ruleset-detail
response under a workflow token, so repo_floor can never confirm who can bypass a floor-named
ruleset — only that the ruleset itself exists and matches. "Bypass not verified" is reported for
every floor ruleset found live, on every run, pass or fail.

**Repository settings under a workflow token.** Observed on wise-ci (a public repository) in
[probe run 47552293092](https://github.com/WisewareOrg/wise-ci/actions/runs/47552293092): under
`contents: read` the repository response omits every floor setting, and `contents: write` makes
the merge settings readable but not `security_and_analysis`, which no `GITHUB_TOKEN` permission
makes readable. So under the `contents: read` this check and its callers run with, no setting is
enforced — each is reported "not verified" — and a floor key misspelled under `repository:`
reads "not verified" on every run rather than failing. The check enforces every setting the
token it runs with can read, whatever token that is.

**A repository that never runs this check.** repo_floor only checks a repository that adopts it
as a gate; a repository short of the floor that never runs this check stays unnoticed.

**A required-status-check context satisfied by the wrong job.** This floor pins `integration_id`
alongside each context, so a context is not satisfied by just any check run sharing its name —
only by one from the same GitHub App. `integration_id` identifies GitHub Actions in general,
though, not wise-ci specifically: any GitHub Actions job in the calling repository named as the
context satisfies it, whether or not it is the job the floor intends.

**A caller's job not named for its context.** A required-status-check context is satisfied by a
top-level job literally named that in the calling repository's workflow — not by whatever the
step inside it that runs this check is called. A caller whose job wraps this check under a different
top-level name produces a different context than the floor names, and the live repository then falls
short of the floor repo_floor is itself checking.

**A GitHub response of the wrong shape.** A REST response that is valid JSON but the wrong shape
for its endpoint — an object where a list is expected, or the reverse — crashes repo_floor rather
than reporting it "broken": it is not judged (exit 1). The run still fails. Accepted: GitHub does not send a
200 response in that shape.
