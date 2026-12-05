# check-adrs

One console script, one Actions step, three stages. `check_adr_index` fails unless
`docs/decisions/` and its index table in `docs/decisions/README.md` agree; `check_adr_revs` fails
unless every citation of an ADR, anywhere in the tracked tree, pins that ADR's current rev;
`check_adr_release` fails if an ADR is more than one rev past its rev on the repository's default
branch. Every stage runs every time, each preceded by its own `check-adrs: <stage>` header; the
script exits 1 if any found a problem, and prints nothing of its own beyond each stage's own output.

Run from the root of the repository it checks. It takes no inputs: `docs/decisions/` and the
tracked tree are the only paths the first two stages read by name, and `check_adr_release` adds
`docs/decisions/` on the default branch of `origin`.

## Stages, in order

### `check_adr_index` ([`check_adrs/check_adr_index.py`](check_adrs/check_adr_index.py))

Read from `docs/decisions/`'s own directory listing, not git's tracked set — an ADR file the
listing reports is judged whether or not it has been `git add`ed. `README.md` and `TEMPLATE.md` are
skipped by name; every other `.md` entry is judged:

- a `.md` entry not named `NNNN-<slug>.md`;
- an entry named like an ADR that is a directory or a dangling symlink, so it carries no readable
  file;
- two files carrying one number;
- an ADR file with no row in `docs/decisions/README.md`'s index table, and a row naming no ADR
  file;
- two rows for one number, and a row linking the wrong filename for its number;
- numbering not contiguous from `0001`.

A row's link target may carry a title, be angle-bracketed, lead with `./`, or end in a `#anchor`;
none of that is part of the filename the row claims. Only `docs/decisions/README.md` is read — a
row-shaped line in another file, or one indented so it no longer opens the line, is not a row at
all.

On success it prints the ADR count. A git call is never made. A missing `docs/decisions/`
directory is the empty ADR set — it prints `0 ADR(s), contiguous from 0001` and is not a crash. A
present directory missing its own `docs/decisions/README.md` still is: the exception propagates
out of the script uncaught, the same traceback Python prints for one left to crash on its own,
naming the missing path.

### `check_adr_revs` ([`check_adrs/check_adr_revs.py`](check_adrs/check_adr_revs.py))

The ADR set is read from `docs/decisions/` directly, the same as the index check, so an uncommitted
ADR is judged; the citation scan reads the tracked set instead (`git ls-files`), and fails outright
on any untracked, non-ignored path — it is outside what the scan can read, and is reported rather
than silently unscanned. Every other finding accumulates into one run:

- an ADR entry not named `NNNN-<lowercase-slug>.md`, one that is a directory or dangling symlink, or
  one with no `**Rev:** N` head line (or more than one);
- an ADR's title line naming a different number than its filename, or no title line at all;
- two files carrying one number — the citation of a colliding number is then left unjudged, since no
  one file owns its rev; the run still fails, on the collision itself;
- an ADR's *Revisions* section not declaring exactly one line per rev from 1 to its head's rev;
- the index table's rev column disagreeing with an ADR's head, naming no row for an ADR, or holding
  a non-numeric rev cell;
- a prose citation (`ADR NNNN`) with no `rev M`, or pinning a rev that is not current;
- a markdown link to an ADR file whose title cannot be read as `ADR NNNN rev M`, or whose title names
  a different ADR than the link targets;
- an ADR cited as a reference-style link or a raw `<a href>`, neither of which can carry a title to
  pin a rev to;
- a citation spelled with a plural, a hyphen, an underscore, a hash, a doubled space, the wrong
  case, or too few digits — recognised wider than the one accepted form, so each is
  reported rather than passed over.

**A changelog line is exempt from currency, not from form.** A line in a *Revisions* section
matching `- **rev N** — `, and an indented line continuing it, may cite a rev that is no longer
current — recording what a rev did at the moment it did it — but must still be spelled canonically
and still carry a rev. An ordinary, unindented sentence in a *Revisions* section gets no exemption.
An index row's own leading self-link is dropped before scanning; its *Decision* cell is free prose
and is judged like any other.

A tracked file this cannot decode as text is named and skipped, not failed on by itself. On success
it prints the ADR count and the citation count, split by whether each was judged a prose or a link
citation — and fails if either count is zero, since a scan that stops recognising a whole citation
form would otherwise report the smaller population it can still see as complete.

A missing `docs/decisions/` directory is the empty ADR set here too, judged the same way the index
check treats it: every citation fails `not an ADR` rather than going unjudged, and the zero-count
and `no ADR declared a rev` guards do not fire for a directory that is not there. A present
directory missing its own `docs/decisions/README.md` still crashes in the index check, before the
revs check is ever called. A present directory holding only its `README.md` — present, but
declaring no ADR at all — instead reports `no ADR declared a rev`, and leaves every citation
unjudged exactly as before.

**A citation wrapped across a line break right after `ADR` is reported, not invisible.** `ADR`
ending a line, with the next line opening in digits — a blockquote marker or indentation
continuing it included — is read across the break and reported malformed on the line it opens,
with the same template any other spelling this cannot pin gets, the two lines joined by the
literal break between them. A wrap right after `rev` was never a blind spot: the rev group is
optional, so a split there already failed as a citation carrying no rev. Any 1-4 digit number
opening the next line is read as the wrapped number, so a numbered-list item, a count and a year
are all documented false positives (a test pins the year). There is no fence
blanking here (see Known rejections above), so this paragraph names the rule without spelling a
real wrap: this check reads its own README too.

### `check_adr_release` ([`check_adrs/check_adr_release.py`](check_adrs/check_adr_release.py))

Runs last, so a failure to reach `origin` cannot keep the other two stages from reporting. The rule
is [`../docs/decisions/README.md`](../docs/decisions/README.md)'s: a rev is burned once it reaches
the default branch, so an ADR's head rev may be at most one past the head rev of the same number on
the default branch, and 0 when that number has none there. It is judged against the default branch
whatever the pull request's base is, so a pull request into an integration branch is held to what has
been released rather than to what its base holds.

**Ruling: the stage fetches the default branch from `origin` itself.** It runs
`git fetch -q origin HEAD`, which the remote resolves to its default branch, with no `--depth`, so
the clone's own history is untouched and a shallow clone downloads the default-branch history it
lacks. The action keeps no inputs and no environment variables. Rejected: the GitHub API, which
needs a token input and makes the local run token-gated.

- The stage fetches `origin`'s `HEAD`, which the remote resolves to its default branch, and reads
  `docs/decisions/` from `FETCH_HEAD`. The fetch passes no `--depth`, so a shallow clone is
  not truncated further. It runs on every run, with or without an ADR in the tree.
- The working-tree side is the ADR set `check_adr_revs` reads, so an uncommitted ADR is judged. A
  working-tree ADR that stage cannot read (no head rev, more than one, or a number two files carry,
  whether or not either has a head rev) is left unjudged here; the run still fails on that stage's
  report.
- On the default-branch side only a blob named like an ADR is read. A number whose file has no head
  rev or more than one, a number two files carry, and an entry named like an ADR that is not a blob
  have no rev there, so the working-tree ADR is judged against 0, which can only reject.
- A failed fetch is not skipped: git's own message is written to stderr and the run crashes with the
  traceback.

On success it prints the number of ADR files read from the default branch. On failure it prints
`check_adr_release: N problem(s):` to stderr, then one indented line per ADR naming its path, its
rev, and the default branch's rev, or that no rev of it is readable there.

## Known rejections

Legal input each check refuses. Each fails closed, so none lets a defect through:

| Check | Input | Reported as |
|---|---|---|
| index | a row inside a fenced code block | a real row — there is no fence blanking, so `docs/decisions/README.md` may not carry a fenced example table |
| revs | an illustrative example spelling a live ADR number | a stale citation — write an example as `NNNN`, never a real number |
| release | a repository with no `origin` remote, even one with no ADR in its tree | a crashed run, with git's own message |
| release | a clone whose `origin` is a stale fork | judged against that fork's default branch |
| release | a private repository whose checkout left no credential | a crashed run: the fetch cannot authenticate |

## What this does not catch

**The index check's `.md` match is case-sensitive.** An ADR file named with an uppercase extension
is invisible to the directory scan rather than rejected by the naming rule. The revs check's own
naming pattern is equally case-sensitive but carries no such exemption, so the same file still fails
the run overall, just on the revs check's report rather than the index check's.

**Only ADRs, the index and the template may live in `docs/decisions/`.** The revs check reports
every other entry — a subdirectory, a non-Markdown asset, a dotfile — as unreadable-numbered, which
narrows what the directory may hold; the index check reports only entries matching the ADR naming
pattern, so a stray without that shape passes it unseen (but still fails the run overall, on the
revs check's report). An untracked stray fails the revs check's untracked guard either way.

**An H1 indented up to three spaces is legal CommonMark and is rejected.** The revs check matches an
ADR's title from the first character of the first non-blank line; an indented opening line is read
as carrying no title at all.

**A title number is read as a token, not a number.** The revs check takes the first
whitespace-delimited token after `# ` as the title's number; a title running the number into its
text is reported as titling itself that whole token, not as separately malformed.

**A citation names an ADR in this repository, never another's.** The revs check reads
`docs/decisions/` from the working directory; a citation of another repository's ADR number is
judged against this one's set, and a coincidental match is judged as if it named the local ADR.

**The release stage judges only a rev ahead of the default branch.** Left unjudged: an ADR behind
the default branch (merging it is a text conflict); a released rev amended without a bump; a new
document under a number the default branch holds, which may reach one rev past that number's; an ADR
present on the default branch and deleted in the tree; and `docs/decisions/README.md`'s own
`**Rev:**`, which is skipped by name like every other rule's.

## Run locally

Install the distribution as described in [`../README.md`](../README.md) § Consuming a check, then
run it from the root of the repository it checks:

```sh
uv run --locked check-adrs
```

No arguments and no environment variables. The run must reach `origin`.
