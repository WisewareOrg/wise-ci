# workflow_audit

Runs `zizmor --offline --no-config --strict-collection --persona=pedantic` and `actionlint` (with ShellCheck on the
steps' scripts) over every tracked file under `.github/workflows`. Each tool's exit status is the verdict. The tools are
pinned in [`../_tools/mise.toml`](../_tools/mise.toml). A repository tracking no workflow has nothing to judge.

`--offline` leaves out the audits that read the GitHub API, so a verdict moves only when a workflow does.
`actionlint` runs no `pyflakes`.

```sh
uv run --locked wise-ci workflow_audit
```
