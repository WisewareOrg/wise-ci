"""Build the module-proxy tree beside this file: `python -m wise_ci._testing.go_proxy.build`; never shipped.

Each module is test data under its real path and version, trimmed to what a row needs; `golang.org/x/text` v0.3.7
holds one package with the one vulnerable function the advisory snapshot names, and no more of the real module. The
zips are deterministic: names sorted, one fixed time, one mode, so a re-run leaves the tree unchanged.
"""

import json
import zipfile
from pathlib import Path

from wise_ci._testing.go_proxy import ROOT

TIME = "2020-01-01T00:00:00Z"
ZIP_TIME = (2020, 1, 1, 0, 0, 0)
MODULES: dict[tuple[str, str], dict[str, str]] = {
    ("example.com/dep", "v1.0.0"): {
        "go.mod": "module example.com/dep\n\ngo 1.21\n",
        "dep.go": """// Package dep is a dependency the Go rows require from the module proxy directory.
package dep

// Greet greets a name.
func Greet(name string) string {
	return "hello " + name
}
""",
    },
    ("golang.org/x/text", "v0.3.7"): {
        "go.mod": "module golang.org/x/text\n\ngo 1.17\n",
        "language/language.go": """\
// Package language is a trimmed stand-in holding the one function the advisory snapshot names.
package language

// Tag identifies a language.
type Tag string

// ParseAcceptLanguage parses an Accept-Language header.
func ParseAcceptLanguage(s string) ([]Tag, []float32, error) {
	return []Tag{Tag(s)}, []float32{1}, nil
}
""",
    },
}


def build(out: Path) -> None:
    """Write every module's `list`, `.info`, `.mod` and `.zip` under `out`.

    Args:
        out: The directory that becomes the proxy's root.
    """
    for (path, version), files in MODULES.items():
        directory = out / path / "@v"
        directory.mkdir(parents=True, exist_ok=True)
        (directory / "list").write_text(f"{version}\n")
        (directory / f"{version}.info").write_text(json.dumps({"Version": version, "Time": TIME}) + "\n")
        (directory / f"{version}.mod").write_text(files["go.mod"])
        with zipfile.ZipFile(directory / f"{version}.zip", "w", zipfile.ZIP_DEFLATED) as archive:
            for name in sorted(files):
                member = zipfile.ZipInfo(f"{path}@{version}/{name}", ZIP_TIME)
                member.external_attr = 0o644 << 16
                member.compress_type = zipfile.ZIP_DEFLATED
                archive.writestr(member, files[name])


if __name__ == "__main__":
    build(ROOT)
