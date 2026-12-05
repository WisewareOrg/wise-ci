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

## Run locally

Install the distribution as described in [`../README.md`](../README.md) § Consuming a check, then:

```sh
uv run --locked likec4 --version
```

## Gaps

- **The consumer's local Node runtime is not pinned.** CI sets up the Node version this repository
  pins; a local run uses whichever `node` is on `PATH`.
- **The cache key omits libc** (see above). A cache directory shared between a glibc and a musl host
  of one architecture holds one libc's bindings.
- **A concurrent first install on a cold cache can fail one of the runs with a traceback.** Both
  stage an install and rename it into place; the loser's rename fails. Re-run it.
