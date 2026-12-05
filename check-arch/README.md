# check-arch

Pins the LikeC4 CLI centrally, so every repository that checks an architecture model runs the same
version. The distribution ships `check_arch/package.json` and its `package-lock.json`, with `likec4`
at an exact version; Renovate bumps both the way it bumps every other pin in this repository.

## The `likec4` passthrough

One console script, `likec4`. It installs the pinned CLI on first use, then replaces itself with it
(`os.execvp`): arguments pass through unchanged, LikeC4's own output and exit code are the script's,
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
stderr, which leaves stdout to LikeC4. Both `npm ci` and LikeC4 run with the caller's environment
unchanged; their trust posture is the lock's exact pin, installed with `--ignore-scripts`.

Node and npm must be on `PATH`, checked on every call. A missing one exits 1 with
`check-arch: <node|npm> not found on PATH; check-arch needs Node and npm (the consumer's own runtime,
not pinned here)`. A failed `npm ci` exits 1 with `check-arch: npm ci failed (exit N) installing
LikeC4 into <path>; needs the npm registry on first use`.

## The model half

`check-arch` (the console script, run from the repository root) runs the model stage under a
`check-arch: check_arch_model` header, and exits 1 if any stage failed. Its steps run in this order
and stop at the first failure:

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
locally rewrites `generated/` and the spliced document in the worktree, as WiseKiosk's
`just check-arch` recipe does; commit what it wrote. The repository must be a git checkout with a commit.

**Which stream.** LikeC4's diagnostics are LikeC4's own. Every line `check-arch` itself prints
carries the prefix `check-arch:`; its failure lines go to stderr and its success lines to stdout.

## Decided by default

- **One check, not two.** The model half and the trace half are stages of one command,
  `check-arch`, with one action.
- **No path inputs.** The paths (`docs/architecture/model`, `docs/architecture/generated`,
  `docs/ARCHITECTURE.md`, `docs/requirements`) are built in.
- **Consumed in the format of WisewareOrg/wise-ci issue 73, "Document the consumption format and
  package every check that has a local form".** The marker pairs and the `generated/` layout are the ones
  WiseKiosk carries.

## Decisions

- **`likec4 codegen webcomponent` is not run.** Its output is gitignored and never gated; reach it
  through the passthrough.
- **No separate regenerate command.** The `check-arch` run is the regeneration.
- **Every line `check-arch` prints carries the prefix `check-arch:`**, in place of the
  `splice-arch-diagrams:` WiseKiosk's `scripts/splice-arch-diagrams.py` printed.
- **The `arch-install` arm is dropped.** WiseKiosk's script told the caller to run `just arch-install` when
  LikeC4 was absent; the runner's first-use install replaces it.

## Run locally

Install the distribution as described in [`../README.md`](../README.md) § Consuming a check, then:

```sh
uv run --locked likec4 --version
uv run --locked check-arch
```

## Gaps

- **The consumer's local Node runtime is not pinned.** CI sets up the Node version this repository
  pins; a local run uses whichever `node` is on `PATH`.
- **The cache key omits libc** (see above). A cache directory shared between a glibc and a musl host
  of one architecture holds one libc's bindings.
- **A concurrent first install on a cold cache can fail one of the runs with a traceback.** Both
  stage an install and rename it into place; the loser's rename fails. Re-run it.
- **A local run can be green while the index diverges from the worktree.** The final diff compares
  the worktree with `HEAD`, so staged content that differs from the worktree is not seen. In CI the
  index equals the commit, so the gap is local only.
