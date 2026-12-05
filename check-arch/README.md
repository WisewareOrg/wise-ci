# check-arch

Pins the LikeC4 CLI centrally, so every repository that checks an architecture model runs the same
version. The distribution ships `check_arch/package.json` and its `package-lock.json`, with `likec4`
at an exact version; Renovate bumps both the way it bumps every other pin in this repository.

## The `likec4` passthrough

One console script, `likec4`. It installs the pinned CLI on first use, then replaces itself with it
(`os.execvpe`, with the allowlisted environment of [The install cache](#the-install-cache)):
arguments pass through unchanged, LikeC4's own output and exit code are the script's,
and Ctrl-C and SIGTERM reach LikeC4 directly. The script prints nothing of its own, so
`uv run --locked likec4 start docs/architecture/model` is `likec4 start docs/architecture/model` at
the pinned version.

Any LikeC4 subcommand works, including ones this package never calls itself (`start`,
`codegen webcomponent`).

## The install cache

The first call runs `npm ci --ignore-scripts` from the frozen lock into
`$XDG_CACHE_HOME/wise-ci/check-arch/<key>/` (`~/.cache/wise-ci/check-arch/<key>/` when
`XDG_CACHE_HOME` is unset or empty). Every later call finds it and installs nothing. `<key>` is the
lock's SHA-256, `sys.platform` and the machine architecture: the lock carries per-platform optional
bindings (`@rolldown/binding-*`, `lightningcss-*`) and `npm ci` installs only the current platform's.
libc is not in the key. Delete the directory to reinstall.

The install is staged in a temporary directory beside the final one and renamed into place only when
`npm ci` succeeds, so a failed install leaves no half-installed key. `npm ci`'s own output goes to
stderr, which leaves stdout to LikeC4. Both `npm ci` and LikeC4 run with an allowlisted environment
(`ENV_KEYS` in `check_arch/likec4.py`), so `GITHUB_TOKEN` never reaches them; the lock's exact pin,
installed with `--ignore-scripts`, covers the rest. No other variable the caller set reaches them
either: proxy variables, `NODE_OPTIONS`, `NO_COLOR` and LikeC4 settings are dropped. npm still
reads `$HOME/.npmrc`, so a registry behind a proxy installs when the proxy is set there
(`proxy=`, `https-proxy=`), not in the environment.

Node and npm must be on `PATH`, checked on every call. A missing one exits 1 with
`check-arch: <node|npm> not found on PATH; check-arch needs Node and npm (the consumer's own runtime,
not pinned here)`. A failed `npm ci` exits 1 with `check-arch: npm ci failed (exit N) installing
LikeC4 into <path>; needs the npm registry on first use`.

## The model half

`check-arch` (the console script, run from the repository root) runs the model stage under a
`check-arch: check_arch_model` header, then the trace stage ([The trace half](#the-trace-half)) under
a `check-arch: check_arch_trace` header. Every stage runs every run, and the command exits 1 if any
stage failed. The model stage's steps run in this order and stop at the first failure:

1. `likec4 validate docs/architecture/model`.
2. Remove `docs/architecture/generated/`, so `codegen`, which never prunes, cannot leave an orphan.
3. `likec4 codegen mermaid` the model into `docs/architecture/generated/`.
4. Splice each generated diagram into `docs/ARCHITECTURE.md`, between a pair of
   `<!-- arch-export:begin NAME -->` and `<!-- arch-export:end NAME -->` markers, where `NAME` is a
   path under `docs/architecture/`. The document is written only when its text changes. The splice
   fails on: no markers; an odd number of markers; a pair that is not a begin followed by an end of
   one name; a name that escapes `docs/architecture/`, names no file, resolves outside it through a
   symlink or is not a regular file; and an artifact containing a line that opens a fence. A missing
   `docs/ARCHITECTURE.md` fails too.
5. `git add --intent-to-add -- docs/architecture/`, so an untracked artifact shows in the diff.
6. `git diff --exit-code HEAD -- docs/architecture/ docs/ARCHITECTURE.md`.

The last step fails a stale or hand-edited artifact, an orphan, an uncommitted artifact and a stale
spliced document: each is a difference between the worktree and `HEAD`. Running `check-arch`
locally rewrites `generated/` and the spliced document in the worktree; commit what it wrote. The
repository must be a git checkout with a commit.

**Which stream.** LikeC4's diagnostics are LikeC4's own. Every line `check-arch` itself prints
carries the prefix `check-arch:`; its failure lines go to stderr and its success lines to stdout.

## The trace half

The architecture model and the requirements tree name each other completely, in both directions, and
each path link in the model points to a real path inside the repository. The
stage runs `likec4 validate`, then `likec4 export json`, and judges the export against the files
under `docs/requirements/{sys,srs,tst}`. It reads the export LikeC4 resolves, not the `.likec4`
source. The `validate` runs first because `export json` also succeeds on a broken model, emitting a
degraded document whose tags have silently gone missing, which would read as a model that tags
nothing.

**The tree.** An item is a `*.yml` or `*.yaml` file at any depth under `sys/`, `srs/` or `tst/`; its
id is the file stem and its tier is the top-level directory name upper-cased. Dot-stem files are not
read, and a subdirectory holding its own `.doorstop.yml` (an embedded document) is not entered.
Unlike Doorstop, a file whose stem is not a valid requirement identifier is read as an item, not
skipped. The top-level keys read are `active`, `status` and `header`; no Doorstop is imported. A
missing `tst/` is not an error. An unparseable file, an empty file or one that is not a mapping, and
an `active` that is not a YAML boolean each exit 1 with `check-arch: <path>: not valid YAML`, `not a YAML
mapping` or `active is not true or false`.

**Tags to tree.** A tag counts when it is applied to an element, a relationship, a deployment
element or a deployment relationship (the export keeps the deployment model apart). Every tag the
model declares or applies is checked, in sorted order, against these arms: not a requirement
identifier (`SYS`, `SRS` or `TST` and three digits); mis-cased; declared and applied to nothing; no
such item in the requirements tree; the item is retired; the item is not accepted. A tag that
resolves to an accepted, active item passes, whatever its tier.

**Tree to tags.** The population is every accepted, active item in an obliging tier, `SYS` or `SRS`.
Each must be tagged somewhere in the model. `TST` says how an obligation is settled, so it is
outside the population. A `proposed` item is outside it, since a tag resolves only to an accepted
item and a rule reaching it would be unsatisfiable. A retired item (`active: false`) is outside it.
An item whose status is neither `accepted` nor `proposed` is reported as one this rule cannot place,
so a mis-spelled status is never read as not accepted and dropped. The status is judged before
`active`.

**Guards.** Five guards each print their message and exit the stage on the spot, discarding any
tag problem collected: the export names no element; the model names no requirement (neither declares
nor applies a tag); the tree loaded no item; no item read from `sys/` or `srs/`; no item is accepted
and active. Past them, the tag problems, the items this rule cannot place, the unbound items and the
dangling links are reported in full, in that order, so one failing direction does not hide the other.

**Links.** Each path link in the model points to a real path inside the repository. A link counts
when LikeC4's export marks it as a path (it carries a `relative` key); a URL link such as `https://`
is not a path and is never fetched. Links are read from elements, relationships, deployment elements,
deployment relationships and views: view links are judged, although view tags are not. A path link
resolves against `docs/architecture/model`, or is absolute when it leaves that directory. It fails
when its target does not exist (`<where>: link <url> does not exist (<path>)`) or when the target's
realpath, symlinks followed, is outside the repository (`... resolves outside the repository
(<realpath>)`). A file and a directory both pass. The failures print under
`check-arch: N link(s) do not resolve:`, one per line.

On success the stage prints three lines: the tag applications, the subjects they sit on and the
identifiers they name; the population size against the tree's, with the proposed, retired and
verification counts outside it; and the number of path links that resolve. The last prints even
when that number is 0.

## Decisions

- **One check, not two.** The model half and the trace half are stages of one command,
  `check-arch`, with one action.
- **No path inputs.** The paths (`docs/architecture/model`, `docs/architecture/generated`,
  `docs/ARCHITECTURE.md`, `docs/requirements`) are built in.
- **Consumed in the format of WisewareOrg/wise-ci issue 73, "Document the consumption format and
  package every check that has a local form".** The marker pairs and the `generated/` layout are the
  ones WiseKiosk carries.
- **`likec4 codegen webcomponent` is not run.** Its output is gitignored and never gated; reach it
  through the passthrough.
- **No separate regenerate command.** The `check-arch` run is the regeneration.
- **Every line `check-arch` prints carries the prefix `check-arch:`.**
- **The runner installs LikeC4 on first use**, so no separate install step exists.
- **An item with no `status` key fails.** It reads as `unset`, which is outside the vocabulary, where
  Doorstop applied `attributes.defaults` and read it as `proposed`. A non-bool `active` fails at
  load, where Doorstop coerced it. An absent `active` means active (Doorstop's format default) and an
  absent `header` reads as empty. `.doorstop.yml` is not read.
- **No fourth tier is read.** With `sys`, `srs` and `tst` built in, no tier is neither obliging nor
  verification, so the stage has no arm for one.

## Run locally

Install the distribution as described in [`../README.md`](../README.md) § Consuming a check, then:

```sh
uv run --locked likec4 --version
uv run --locked check-arch
```

## Gaps

- **On a case-insensitive filesystem a mis-cased link passes.** The check asks the host whether the
  path exists; CI is Linux.
- **The consumer's local Node runtime is not pinned.** CI sets up the Node version this repository
  pins; a local run uses whichever `node` is on `PATH`.
- **The cache key omits libc** (see above). A cache directory shared between a glibc and a musl host
  of one architecture holds one libc's bindings.
- **A concurrent first install on a cold cache can fail one of the runs with a traceback.** Both
  stage an install and rename it into place; the loser's rename fails. Re-run it.
- **A local run can be green while the index diverges from the worktree.** The final diff compares
  the worktree with `HEAD`, so staged content that differs from the worktree is not seen. In CI the
  index equals the commit, so the gap is local only.
- **A tag on a view is not read.** A view is a projection of the model, not a subject in it, and a
  requirement binds to an element or a relationship. A tag applied only to a view is reported as
  declared and applied to nothing.
- **Whether a tagged element is the one its requirement obliges is left to review.** So is whether
  the item's tier suits the level of the element. The stage checks resolution and completeness only.
- **Only `elements` is asserted non-empty.** Relationships and the deployment groups may be empty.
- **A tag naming an accepted, active `TST` item passes tags to tree.** `TST` is outside the
  population for tree to tags only.
- **The export's `instanceOf` entries are assumed to carry no inherited tags.** The check reads each
  subject's own `tags`. Re-run it when the LikeC4 pin moves.
- **`imports` is empty in a single-project setup.** The check reads none.
- **A consumer's local PyYAML can differ from CI's.** `check-arch` declares `pyyaml` unpinned, as
  `check-reqs` does; CI's lock pins one version, and a local YAML read can use another.
- **A model with no views fails the model stage with a traceback, and the trace stage does not
  run.** `likec4 codegen mermaid` exits 1 with `Error: no views found`, `likec4.run` raises
  `CalledProcessError`, and the run exits 1 before the trace stage starts.
