# reqs

Gates a [Doorstop](https://doorstop.readthedocs.io/) requirements tree shaped as three documents —
`sys`, `srs`, `tst` — each `SYS`/`SRS`/`TST` item one YAML file. It is the shared implementation of
the gate a repository runs over its own Doorstop requirements tree, and — through `check_citations`
— over every citation of that tree anywhere in the repository's tracked Markdown, YAML and JSON.

## Inputs

None. The requirements root is the fixed `docs/requirements/`, and the check has nothing to judge
when no file is tracked under it. A git failure listing the tracked files — outside a working copy,
say — is not judged.

## Stages, in order

Nine stages run in a fixed order, every one of them every run, each preceded by its own
`reqs: <stage>` header. The check fails if any stage failed. A stage that raises a Doorstop error
prints it and counts as failed. A stage whose precondition failed
prints `not judged — <reason>` instead of running it, and still fails the run:

- `doorstop` is not judged when `check_unreviewed` itself failed — Doorstop writes review stamps,
  so running it over a tree `check_unreviewed` has not cleared would stamp a review nobody
  performed.
- `check_suspect_links`, `check_text_citations`, `check_headers` and `check_citations` are not
  judged when the requirements tree did not load — each calls `doorstop.build()` directly, which
  crashes on a missing or empty document the same way `check_unreviewed` itself reports as a
  finding.

The requirements root is `docs/requirements/`, the directory holding `sys`/`srs`/`tst`; the
Doorstop project root is always the working directory (see
[The project root](#the-project-root) below).

### `check_skip_marker`

Fails unless `.claude/.doorstop.skip-all` is a file at the working directory. Doorstop walks the
whole working directory, so a git worktree nested under it — an agent's worktree under
`.claude/worktrees/`, for one — holds a second copy of `docs/requirements`, and the first stage
that builds the tree fails with `multiple root documents`. Doorstop skips any directory holding a
`.doorstop.skip-all` file, so the marker in `.claude/` takes every worktree nested there out of the
walk. The check is presence only, by the same `is_file()` test Doorstop applies — it follows
symlinks, a directory of that name does not count, and whether git tracks the file is not checked:
a CI checkout holds only tracked files, so CI enforces that. A missing marker gates no other stage.
The fix, printed on stderr when it is missing:

```sh
mkdir -p .claude && touch .claude/.doorstop.skip-all && git add .claude/.doorstop.skip-all
```

### `check_unreviewed`

Runs before any Doorstop stage because Doorstop writes. The first time it validates a tree, Doorstop
stamps a review fingerprint into any item whose `reviewed` value is absent, and into any link
carrying no stamp — whether or not a person looked, and `--no-reformat` does not stop it. An item
authored in one commit would otherwise read as reviewed by whoever next ran the gate, which is the
one thing the fingerprint exists to prove. This stage's own failure leaves `doorstop` not judged, so
Doorstop's own validation never runs over a tree this has not cleared. `reviewed: true` is the same
defect declared by hand: Doorstop reads it as "matching, hash to follow" and fills the hash in
unprompted the next time it validates. Clear either by reading the item against its parent and
running `doorstop review <uid>`, deliberately, never by re-running the gate.

A link counts as unreviewed when its own stamp is absent, or when the item holding it is: a stamp is
a digest of the parent's content, so nothing reading the tree tells a copied one from an earned one.
Every document under the requirements root is checked — found by walking for `.doorstop.yml` — and each must yield
at least one item; a tier that yields nothing produces no finding, which reads exactly like a tier
whose every item is reviewed.

### `check_suspect_links`

Doorstop flags a link suspect when the parent's fingerprint no longer matches the stamp the child
was reviewed against — but it skips inactive items entirely, and every `TST` item in a
decomposition-pending tree sits inactive until its verification exists. This stage restores the
comparison for the items Doorstop's own validation skips, inactive items included, and also reports
an inactive link naming a parent no document holds. An active item's own suspect link is
`doorstop --error-all`'s to report; a link carrying no stamp at all is `check_unreviewed`'s, which
runs before any Doorstop stage.

### `doorstop --error-all --no-reformat`

Doorstop's own validation: every `SYS` need has a child `SRS`, every `SRS` has a child `TST`, no
`SRS`/`TST` is orphaned, and — through the `tst` document's `item_validator` extension
([`req_sha_item_validator.py`](req_sha_item_validator.py)) — every active `TST` item's
`references` resolve and no referenced file has changed since the item was reviewed. `--error-all`
promotes Doorstop's own suspect/unreviewed/orphan/unresolved-reference warnings to errors, so the
run actually blocks; plain `doorstop` only warns. `--no-reformat` stops Doorstop rewriting item
files on a passing run — it does not stop it writing a missing stamp, which is why
`check_unreviewed` runs before it and `doorstop` is not judged when that stage fails.

### `check_method_consistency`

`verification-method` ranks by mechanical decidability: `test` > `analysis` > `inspection` >
`demonstration`. This is deliberately not the classical V&V rigor ordering, which would rank
`demonstration` above `inspection` — ranked that way, "move to the stronger method" would push an
item onto physical hardware or a wall clock instead of into continuous integration.

Two rules: an item sits at the most decidable method it honestly supports, and a parent's method
equals the least decidable method among its children — the parent's obligation is the conjunction of
theirs, so it can be no more decidable than the least. The two directions are not symmetric.
**Overstating** — a parent above its least-decidable child — claims a machine settles what one of
its own obligations leaves to a human, and is never excusable. **Understating** — a parent below
every child — is permitted only where the parent holds a residual obligation no child carries, and
only with a written `verification-justification` arguing why the residue exists; without one it is
treated the same as overstating. `verification-justification` is also required on every normative
item on its own: it argues why the item is verified the way it is — why this method, and why that
method is sound for this item, which below `test` includes what blocks a mechanical check. An item
with no justification would otherwise satisfy the rule by having nothing to argue. What the item's
verification settles, and what it leaves unproven, belongs in its `rationale`, not here. A
`normative: false` item obliges nothing, so it is exempt from both rules and carries an empty method
and no justification.

An unrecognised `verification-method` — a typo, a capitalised token, or the attribute missing —
ranks nowhere in the decidability order, so it is reported directly rather than silently skipped by
the rank comparison, which would otherwise exempt the item from judgment while reporting the tree
consistent.

### `check_text_citations`

An item's `text` must be understandable without a lookup — ISO/IEC/IEEE 29148's *complete* and
*singular* characteristics. An identifier inside it defeats both: the reader cannot tell what is
required without fetching the item it names, and a renumber rewrites `links:` while leaving the
sentence pointing at whatever now occupies the number. Only `text` is scanned, case-insensitively,
for an `SYS`/`SRS`/`TST` identifier — `rationale` and `verification-justification` are exempt from
this rule alone; a citation inside either is `check_citations`' to judge, not free of every rule.

### `check_headers`

Every item's header must be non-empty, drawn from an allowlist (`A-Z a-z 0-9` space `, . ' ( ) & :
; -`), and not a case-insensitive prefix of another item's header. The allowlist is deliberately a
list of characters to *admit* rather than to reject: a header carrying `|` would split a table and
one carrying `-->` would close an HTML comment, and a denylist fails open on whichever metacharacter
nobody thought of. Prefix-freeness is the reader's constraint rather than the checker's — two
headers that begin alike are told apart only by reading to the end of both.

### `check_citations`

Every `SYS`/`SRS`/`TST` identifier cited anywhere in tracked Markdown, YAML (`*.yaml`, `*.yml`) or
JSON, outside `.claude/`, or in an item's `rationale` or `verification-justification`, must name a
real item and carry that item's header verbatim, in an HTML comment closed up to it:

```
SRS015<!-- One schema, all boundary value classes -->
```

No whitespace at the junction — a space there survives into the rendered page as a gap before the
following punctuation — and the comment must close. A citation of an item's own filename, such as

```
See SYS001.yml for the source.
```

is exempt from the header pair: it names the file rather than cites the item.

A mis-cased identifier is reported directly, by its own rule, before the header is ever
checked. A comment opening a line that continues a paragraph is reported too, whether or not its
own header is correct — bind it to the sentence it follows, or leave a blank line before it. A
fenced code block is blanked before either rule runs, so an illustrative, unreal identifier inside
one is never read as a citation; a fence that never closes blanks everything below it, reported
once rather than silently.

The population is fixed by format, with no input naming paths: an opt-in list of files drifts the
way the blind spot it would close did, and source code is left out (§ Known gaps).

A tracked YAML or JSON file is read as raw text and judged by the same rules, less the two
Markdown-only ones above — fence blanking and the paragraph-interrupting comment — so a bare
citation there fails as "carries no header comment". A gloss wrapped across lines inside a YAML
scalar is compared with its line breaks and indentation as whitespace. The requirements tree's own
files are not read this way: every item file and every loaded document's `.doorstop.yml` — their
`links:` hold bare identifiers by design, and an item's `rationale` and
`verification-justification` are judged once, as item fields.

Untracked Markdown, YAML or JSON, outside `.claude/`, fails the run — it is outside what
`git ls-files` can read, not silently excused. `.claude/` itself is exempt throughout: agent
instructions cite the tree to describe how to work on it, and are not part of the documentation
set.

### `report_proposed`

Prints the `proposed`-item backlog per tier and always exits 0 — this stage reports, it never gates.
Two refusals, both of the kind where a wrong answer would read as a clean one: every tier prints,
zero included, so a line that disappears at a zero count cannot be told from a report that never
ran; and a status outside `proposed` | `accepted` is listed rather than silently counted as
baselined, so a mis-spelled status cannot deflate the very count this exists to surface.

## What this gate proves, and what it leaves to the consumer

Together these stages assert that, under the requirements root:

- no item carries a review fingerprint nobody wrote;
- every document yields at least one item to check;
- every parent link resolves and no item is orphaned or left suspect, inactive items included;
- every active `TST` item's `references` resolve, and no referenced file has changed since the item
  was reviewed;
- every item carries a `verification-justification`;
- no item claims a verification method its own children do not support;
- no item's `text` names another item;
- every header is non-empty, within the permitted set, and prefix-free.

And, over the whole repository, not only the requirements root:

- every `SYS`/`SRS`/`TST` identifier cited in tracked Markdown, YAML or JSON, outside `.claude/`, or
  in an item's `rationale` or `verification-justification`, names a real item and carries its
  header.

It does not prove that a referenced check itself passes — only that a `TST` item points at a real
file. A consumer's own gate runs the checks the tree references.

## Known gaps

- `check_skip_marker` covers `.claude/` only: a git worktree nested anywhere else under the working
  directory is still walked, and the stages that call `doorstop.build()` fail with `multiple
  root documents`, the error printed.
- A quoted, non-empty `reviewed:` string spelling falsehood passes `check_unreviewed` — it tests only
  that the value is a non-empty string, not that it is a real digest. The same gap swallows a pasted
  stamp copied from a genuinely reviewed item onto another: both are correct-looking strings for
  their own content, invisible either way. A forged item still fails the next real validation on
  content mismatch.
- Malformed item YAML raises a traceback rather than a diagnostic; the run still exits non-zero, so
  it fails closed.
- A `TST` item's *own* fingerprint is checked for presence by `check_unreviewed`, never for
  correctness by anything that reaches inactive items: `doorstop --error-all` skips inactive items
  entirely, and `check_suspect_links` scopes itself to link staleness. A stale stamp on an inactive
  item's own text or attributes passes every stage here.
- `report_proposed` prints `0 of 0` for a tier with no items, and exits 0 — indistinguishable on its
  own from a tier that is healthy and simply has nothing proposed. Nothing gates it on
  `check_unreviewed`, which fails that same state (`yielded no item`) in the same run, so the
  ambiguity is `report_proposed`'s own, not a hidden one.
- `check_unreviewed`, `check_method_consistency`, and `report_proposed` read only the requirements root; the
  `doorstop` stage and the Doorstop-library stages (`check_suspect_links`, `check_text_citations`,
  `check_headers`, `check_citations`) read every document under the working directory. A document
  outside the requirements root is invisible to the first three — its review freshness, verification-justification
  coverage, and backlog count are never checked — even though its links, headers and citations
  still are, by every one of the other stages, since every stage runs regardless of an earlier
  one's result.
- A mis-spelled status is listed by `report_proposed` as outside the vocabulary; nothing here gates
  it, for any tier.
- An item-field citation's reported line number is off by one for a short `rationale` or
  `verification-justification` Doorstop dumps as a plain scalar on the key's own line: the formula
  assumes the content starts the line after the key, which holds for a block scalar but not a
  short, plain one, whose value sits on the key's own line.
- A citation names a `SYS`/`SRS`/`TST` identifier, never a repository; a citation of another
  repository's item is judged against this one's tree, and a coincidental match is judged as if it
  named the local item.
- `check_citations`' fence blanking and paragraph-interrupting-comment rule apply to Markdown
  only: an item's `rationale` or `verification-justification` carries neither exemption, so a
  fenced example inside either is read as a real citation, and a comment splitting a paragraph
  there is not reported as one.
- Requirement citations in source code (Go, TypeScript, Svelte, Python) are not read: the population
  is Markdown, YAML and JSON.
- A YAML or JSON file is compared as written, without unescaping. A header character that a JSON
  string spells as a `\uXXXX` escape, or a single-quoted YAML scalar spells as `''` for an
  apostrophe, reads as a mismatch; write the gloss with its characters literal (a plain, block or
  double-quoted YAML scalar, or a JSON string without the escape).
- A tracked YAML or JSON file that is not decodable text, or is tracked but deleted from the working
  copy, raises a traceback and fails the run, as a Markdown file does.
- An identifier-shaped fragment in machine-written JSON, such as a hash or a lockfile entry, is
  judged as a citation, as it would be in Markdown.

## The project root

The requirements root resolves against the working directory (`Path.cwd() / "docs/requirements"`). The
Doorstop project root is always the working directory, never that directory —
`references[].path` and `Item._hash_reference` resolve against it — so a consumer runs `wise-ci reqs`
from its repository root, exactly as it would run bare `doorstop` there.

## Run locally

Install the distribution as [`../../README.md`](../../README.md) § Consuming the checks describes. This
check owns the Doorstop pin; a consumer takes Doorstop from it and pins no second copy. Run it from
the repository root, with the `.claude/.doorstop.skip-all` marker committed (see
[`check_skip_marker`](#check_skip_marker)):

```sh
uv run --locked wise-ci reqs
```

The `tst` document's `item_validator` extension stays a one-line shim at
`docs/requirements/tst/.req_sha_item_validator.py`, importing the shared hook:

```python
"""The item validator Doorstop loads."""

from wise_ci.reqs.req_sha_item_validator import item_validator

__all__ = ["item_validator"]
```

The shim is tracked Python that decides which validator the gate runs, so `python_coverage` measures it as product
code (it has no test name and no test word in its path) and a test must reach it. Beside it, in
`docs/requirements/tst/req_sha_item_validator_test.py` (no leading dot, so pytest collects it), one test loads the shim
through Doorstop's own loader and holds that it is the shared hook:

```python
"""The shim loads the shared item validator."""

from pathlib import Path

from doorstop.common import import_path_as_module

from wise_ci.reqs import req_sha_item_validator


def test_the_shim_loads_the_shared_item_validator() -> None:
    """Doorstop's own loader gives the shim's `item_validator` as the shared one."""
    module = import_path_as_module(Path(__file__).with_name(".req_sha_item_validator.py"))
    assert module.item_validator is req_sha_item_validator.item_validator
```

and the document's `.doorstop.yml` keeps both extensions:

```yaml
extensions:
  item_sha_required: true
  item_validator: .req_sha_item_validator.py
```
