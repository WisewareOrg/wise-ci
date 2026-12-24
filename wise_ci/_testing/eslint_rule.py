"""ESLint run with one shipped rule alone over a directory of seed files; never shipped."""

import json
import os
import subprocess
import tempfile
from collections.abc import Mapping
from pathlib import Path

import wise_ci
from wise_ci import _npm

TYPESCRIPT = Path(wise_ci.__file__).resolve().parent / "typescript"
PLUGIN = "wise-ci"


def run_rule(rule_path: Path, rule_id: str, files: Mapping[str, str]) -> dict[str, list[str]]:
    """Run the shipped ESLint with one rule, registered as the shipped configuration registers it, over seed files.

    Args:
        rule_path: The rule's `.mjs` file, which default-exports the rule object.
        rule_id: The rule's ID, `wise-ci/<name>`.
        files: The seed files' text by name; the names end in `.ts`.

    Returns:
        The rule IDs ESLint reported for each seed file, in the order reported, by file name.
    """
    install = _npm.install(TYPESCRIPT)
    name = rule_id.removeprefix(f"{PLUGIN}/")
    config = f"""import tseslint from "typescript-eslint";
import rule from "{rule_path.as_uri()}";

export default [
  {{
    files: ["**/*.ts"],
    languageOptions: {{ parser: tseslint.parser }},
    plugins: {{ "{PLUGIN}": {{ rules: {{ "{name}": rule }} }} }},
    rules: {{ "{rule_id}": "error" }},
  }},
];
"""
    with tempfile.TemporaryDirectory() as scratch:
        directory = Path(scratch)
        (directory / "node_modules").symlink_to(install / "node_modules")
        (directory / "eslint.config.mjs").write_text(config)
        for file, text in files.items():
            (directory / file).write_text(text)
        wheel = Path(_npm.child_env()["PATH"].split(os.pathsep)[0])
        done = subprocess.run(
            [
                str(wheel / "node"),
                str(install / "node_modules" / "eslint" / "bin" / "eslint.js"),
                "--no-config-lookup",
                "-c",
                "eslint.config.mjs",
                "--format",
                "json",
                ".",
            ],
            cwd=directory,
            env=_npm.child_env(),
            capture_output=True,
            text=True,
            check=False,
        )
    results = json.loads(done.stdout)
    return {Path(result["filePath"]).name: [message["ruleId"] for message in result["messages"]] for result in results}
