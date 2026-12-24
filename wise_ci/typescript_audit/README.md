# typescript_audit

Judges that every npm project of the repository has a committed lock that is current, that every install uses `npm ci`,
and that no lock holds an advisory the repository has not recorded. A run is four parts under a `typescript_audit:
<name>` header, in this order: `committed`, `current`, `advisories`, `installs`; a clean part prints nothing. The verdict
is not judged if any part could not judge, else failed if any part failed. A repository tracking no `package.json` and no
`package-lock.json`, and holding no record of the npm ecosystem, has nothing to judge. Every tracked
`package-lock.json` is judged, whatever language sits beside it.

Every npm child runs under the Node wheel `wise-ci` ships, so no repository Node is needed to judge a lock, from a
temporary directory holding copies of the lock and of the `package.json` files of its workspace at their relative paths,
with an empty user configuration and an empty global one: no project, user or global `.npmrc` reaches it.

## The parts

- **`committed`** (TS-7): every tracked `package.json` that declares a dependency (`dependencies`, `devDependencies`,
  `optionalDependencies` or `peerDependencies`) has a tracked `package-lock.json` at the root of its npm workspace, the
  nearest `package.json` above it whose `workspaces` list names its directory, else its own directory:
  `<path>/package.json: <root>/package-lock.json is not tracked`. Each of these fails: a tracked lock in a directory with
  no `package.json`, `<lock>: belongs to no npm project`; a tracked `yarn.lock`, `pnpm-lock.yaml`, `bun.lockb` or
  `npm-shrinkwrap.json`, `<path>: a lock other than package-lock.json`; a lock entry that is not a workspace link and has
  neither a `version` nor a `resolved`, `<lock>: <entry key>: has neither version nor resolved`. A `package.json` or lock
  that is not valid JSON is `not judged: <path>: not valid JSON`.
- **`current`**: `npm ci --dry-run --ignore-scripts --offline` exits 0 when the lock is in step and 1 when it is not, and
  needs no network; `<lock>: npm ci --dry-run exited 1` fails, and any other non-zero exit is `not judged: <lock>: npm ci
  --dry-run exited <N>`. `npm ls --package-lock-only --json` then names a package the lock holds and no manifest
  declares, which `npm ci --dry-run` passes: `<lock>: <package>: in the lock and not declared`; no JSON is `not judged:
  <lock>: npm ls exited <N>`. npm's own text follows each line.
- **`advisories`** (TS-6, SEC-2): `npm audit --package-lock-only --json` per lock. Each advisory in a `via` object is a
  finding of its package, its ID the GHSA read from the advisory's `url`. A body with no `vulnerabilities` key (the
  registry unreachable exits 1 like findings) is `not judged: <lock>: npm audit printed no vulnerabilities report`,
  followed by npm's text. The check matches the findings of every lock against the repository's records once.
- **`installs`** (TS-7): a tracked recipe, workflow step, Dockerfile `RUN` line or shell file whose command is an
  `npm`, `yarn`, `pnpm` or `bun` install form other than `npm ci` fails, `<path>:<line>: <command>: installs without npm
  ci (TS-7)`. `npm install -g` is one; `echo "npm install"` is an `echo`. A body shfmt cannot read is `not
  judged: <path>:<line>: does not parse`.

## The record (SEC-2, LANG-2)

A repository records an advisory in its own `wise-ci.toml`, as `python_audit` does, with `ecosystem = "npm"`:

```toml
[[audit.not-exploitable]]
ecosystem = "npm"
id = "GHSA-xxxx-xxxx-xxxx"
package = "example"
reason = "The vulnerable parser is reached only with trusted input from the build."
```

A matched finding is printed on every run as `<lock>: <package> <id>: recorded, skipped: <reason>`; an unmatched one as
`<lock>: <package> <id>: not recorded`, which fails. A record at fault fails, one line per cause, `wise-ci.toml: npm
<package> <id>: <cause>`, and a record that matches no finding in any lock is stale. Whether a reason is adequate is held
by review.

## What this does not catch

An advisory the registry does not yet know, and whether a vulnerable path is reachable: `npm audit` does no
reachability analysis.
