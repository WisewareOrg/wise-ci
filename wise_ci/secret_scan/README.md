# secret_scan

Runs gitleaks' default rules over the commit range the event names. A run is three parts under a `secret_scan: <name>`
header, in this order: `configuration`, `history`, `records`; a clean part prints nothing, `history` over a named range excepted. The verdict is not judged if
any part could not judge, else failed if any part failed. A repository always has history, so this check never has
nothing to judge. gitleaks 8.30.0 comes from the shipped tools through `_mise`, and it needs no token or licence.

## The parts

- **`configuration`**: gitleaks is run with the shipped [`gitleaks.toml`](gitleaks.toml) (`--config`), which extends the
  default rules and default allowlist, so no repository file or variable configures it (`GITLEAKS_CONFIG`,
  `GITLEAKS_CONFIG_TOML` and a `.gitleaks.toml` are never read). A tracked `.gitleaks.toml` fails, `.gitleaks.toml is
  tracked: secret_scan runs gitleaks' default rules and never reads it (LANG-2); remove it`. A `.gitleaksignore` at the
  root that exists on disk and is not tracked is `not judged: .gitleaksignore is not tracked: gitleaks reads it from the
  working tree, so this run would be more lenient than CI's; track it or remove it`, and stops the check: gitleaks reads
  that file whenever it exists, and no flag stops it. A staged file is tracked.
- **`history`** (SEC-1): `gitleaks git` over the range of commits the event names, read from `GITHUB_EVENT_NAME` and
  the payload at `GITHUB_EVENT_PATH`. A `pull_request` is `<base.sha>..<head.sha>`, a `merge_group` its `base_sha` to its
  `head_sha`, a `push` `<before>..<after>`; every other event, a push to a new ref (`before` all zeros) and a local run
  scan the whole history. A payload that lacks a key its range needs is `not judged: <event name> payload has no <key>`
  and gitleaks does not run. A range whose base or head the clone does not hold, a shallow clone or a force-push, is `not
  judged: commit <sha> is not in this clone`; the `wise-ci` job's checkout takes `fetch-depth: 0` for it. A range holding no commit (`git rev-list --count` is 0) is `not judged: <base>..<head> holds no commit` and gitleaks does not run; a passing range prints `<base>..<head>: <N> commits scanned`. Each finding is
  printed redacted, `<file>:<line>: <rule> in <commit>`, so no secret text reaches either stream. Any status other than
  0 and 1 is `not judged: gitleaks exited <N>`, and status 1 with no readable report is `not judged: gitleaks wrote no
  readable report`; the tool's text follows either line.
- **`records`** (COD-3, LANG-11): a finding is recorded where it occurs by gitleaks' allow comment or a fingerprint in a
  tracked `.gitleaksignore`, and each needs its reason. The comment is the form LANG-11's records table spells, and
  any line naming it is a record; a comment is `<file>:<line>: <the form> has no reason` unless
  ` -- <reason>` follows it; a fingerprint is `.gitleaksignore:<line>: fingerprint has no reason` unless the line directly
  above it is a `#` line with words after the `#`. A record that suppresses no finding fails, `<file>:<line>: suppresses
  no finding` for a comment and `.gitleaksignore:<line>: <rule> suppresses no finding` for a fingerprint: `gitleaks dir
  --ignore-gitleaks-allow` reruns over the files holding a comment, and each fingerprint's file at its commit (the working
  tree's for one with no commit) goes to `gitleaks stdin` and must hold a finding of its rule on its line. A rerun that
  exits with another status than 0 and 1 is `not judged: gitleaks exited <N> over the rerun without allow comments`, or
  `over <file>'s text at <commit>`. A fingerprint whose commit the clone does not hold is `not judged: commit <sha> is not in this clone`; one whose file is absent at a present commit, or from the working tree when it names no commit, is no gitleaks run and so suppresses no finding. A fingerprint with a trailing comment is no entry, since gitleaks folds the comment into
  the fingerprint, so the finding it names is still reported by `history`.
