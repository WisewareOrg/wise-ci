# secret_scan

Runs `gitleaks git` over every commit reachable from `HEAD`, with [`gitleaks.toml`](gitleaks.toml) (the default rules,
and no repository configuration read). gitleaks's exit status is the verdict; the repository's `.gitleaksignore` and
`gitleaks:allow` markers are gitleaks's own. A shallow clone scans only the commits it holds, so CI checks out the full
history.

```sh
uv run --locked wise-ci secret_scan
```
