# cpp

Runs the org C and C++ standard over every tracked file with a suffix GCC's manual gives for C or C++: `clang-format
--dry-run --Werror` with [`clang-format.yml`](clang-format.yml), `osv-scanner scan source --allow-no-lockfiles` over the repository
(vendored directories and git clones included), then a `git grep` that fails on a `#pragma` or `_Pragma` and on a
`git grep` error. Each tool's exit status is the verdict. The tools are pinned in
[`../_tools/mise.toml`](../_tools/mise.toml). A repository tracking no such file has nothing to judge.

Not decided by a tool's exit status, and so not run: everything that needs the repository's compile commands (the
GCC warning set, clang-tidy, cppcheck, the Doxygen pass, the language-version read), the sanitizers and gcov
coverage, which need the measured test run, and the line-length count.

```sh
uv run --locked wise-ci cpp
```
