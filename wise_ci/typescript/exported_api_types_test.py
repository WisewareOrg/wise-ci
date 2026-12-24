"""Specifies the shipped ESLint rule that reports an exported signature naming a type its file declares and does not export.

ESLint runs with that rule alone over one directory of seeds, one file per shape, once for the class.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

import wise_ci
from wise_ci import _npm

TYPESCRIPT = Path(wise_ci.__file__).resolve().parent / "typescript"
RULE = TYPESCRIPT / "eslint-rules" / "exported-api-types.mjs"
RULE_ID = "wise-ci/exported-api-types"
CONFIG = f"""import tseslint from "typescript-eslint";
import rule from "{RULE.as_uri()}";

export default [
  {{
    files: ["**/*.ts"],
    languageOptions: {{ parser: tseslint.parser }},
    plugins: {{ "wise-ci": {{ rules: {{ "exported-api-types": rule }} }} }},
    rules: {{ "{RULE_ID}": "error" }},
  }},
];
"""
REPORTED = {
    "parameter.ts": "interface Options {\n  a: number;\n}\nexport function f(o: Options): void {}\n",
    "return.ts": "interface Result {\n  a: number;\n}\nexport function f(): Result {\n  return { a: 1 };\n}\n",
    "property.ts": "interface Inner {\n  a: number;\n}\nexport interface Outer {\n  inner: Inner;\n}\n",
}
NOT_REPORTED = {
    "exported.ts": "export interface Options {\n  a: number;\n}\nexport function f(o: Options): void {}\n",
    "imported.ts": 'import type { Options } from "./other";\nexport function f(o: Options): void {}\n',
    "private.ts": "interface Options {\n  a: number;\n}\nfunction f(o: Options): void {}\n",
}


@pytest.fixture(scope="class")
def reports(tmp_path_factory: pytest.TempPathFactory) -> dict[str, list[str]]:
    """Run ESLint with the rule alone over one directory of seeds.

    Args:
        tmp_path_factory: The session's temporary directory factory.

    Returns:
        The rule IDs ESLint reported for each seed file, by file name.
    """
    install = _npm.install(TYPESCRIPT)
    directory = tmp_path_factory.mktemp("exported-api-types")
    (directory / "node_modules").symlink_to(install / "node_modules")
    (directory / "eslint.config.mjs").write_text(CONFIG)
    for name, text in {**REPORTED, **NOT_REPORTED}.items():
        (directory / name).write_text(text)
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


class TestExportedApiTypes:
    """One launch over the signatures the rule reports and the ones it does not."""

    @pytest.mark.parametrize("name", REPORTED)
    def test_an_exported_signature_naming_an_unexported_local_type_is_reported(
        self, reports: dict[str, list[str]], name: str
    ) -> None:
        """A parameter, a return and a property type declared in the file and not exported are reported.

        Args:
            reports: The one launch's findings.
            name: The seed file.
        """
        assert RULE_ID in reports[name], f"{name} reported {reports[name]}"

    @pytest.mark.parametrize("name", NOT_REPORTED)
    def test_an_exported_or_imported_type_and_a_function_not_exported_are_not_reported(
        self, reports: dict[str, list[str]], name: str
    ) -> None:
        """The same signature with the type exported or imported, and one on a function that is not exported, pass.

        Args:
            reports: The one launch's findings.
            name: The seed file.
        """
        assert RULE_ID not in reports[name], f"{name} reported {reports[name]}"
