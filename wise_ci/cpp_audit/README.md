# cpp_audit

Judges that no git clone or vendored copy of a C or C++ dependency holds an advisory the repository has not recorded. A
run is one part, `advisories`, under a `cpp_audit: advisories` header; a clean part prints nothing. The verdict is not
judged if osv-scanner could not judge, else failed if a finding is unrecorded or a record is at fault. A repository with
no tracked C or C++ file and no record of the `GIT` ecosystem has nothing to judge; a C or C++ file is
[`cpp`](../cpp/README.md)'s.

## The part

- **`advisories`** (SEC-2, CXX-6): osv-scanner 2.8.1 runs once from the root, after the repository's own `[environment]
  prepare`, so a dependency the prepare clones is on disk: `scan source -r --no-ignore --include-git-root
  --x-no-default-plugins --x-plugins vcs/gitrepo --x-plugins filesystem/vendored --format json`. `vcs/gitrepo` reads the
  commit of each nested git clone, a gitignored one included; `filesystem/vendored` hashes a copy without `.git` under a
  directory named as osv-scalibr's vendored list names (`third_party/zlib`, not the same copy under `lib/`). The default
  plugins are off, so a fetched clone's `requirements.txt` is `python_audit`'s concern and not this check's. It always
  asks `api.osv.dev`, since offline matching finds no git commit and would pass falsely.
  Each vulnerability of a result whose ecosystem is `GIT` is a finding at the source's directory, relative to the root
  and less `/.git`: `<dir>: <dir> <ID>: not recorded`. A status other than 0 and 1 (127 for an error, 128 for nothing to
  scan) is `not judged: osv-scanner exited <N>`, followed by osv-scanner's last standard-error line; a status 1 whose
  report cannot be read is `not judged: osv-scanner wrote no readable report`, followed by the same line. A sparse clone
  (`extensions.worktreeConfig`) is not read by osv-scanner and so is not judged.

## The record

A repository records an advisory in its own `wise-ci.toml`, with `ecosystem = "GIT"`, the advisory's `id` (or an alias),
the `package` (the clone's or the vendored copy's directory relative to the root, `lib/zlib`) and a `reason`. A record
that matches no finding fails as stale, in a repository with no C or C++ as in any other. A dependency copied without its
`.git` under a directory name the vendored list does not hold is not found and stays with review.
