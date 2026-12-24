"""Specifies the shipped ESLint rule that reports a name exported only through a list when its declaration has no JSDoc.

ESLint runs with that rule alone over one directory of seeds, one file per export form, once for the class.
"""

import json
import os
import subprocess
from pathlib import Path

import pytest

import wise_ci
from wise_ci import _npm

TYPESCRIPT = Path(wise_ci.__file__).resolve().parent / "typescript"
RULE = TYPESCRIPT / "eslint-rules" / "export-list-jsdoc.mjs"
RULE_ID = "wise-ci/export-list-jsdoc"
CONFIG = f"""import tseslint from "typescript-eslint";
import rule from "{RULE.as_uri()}";

export default [
  {{
    files: ["**/*.ts"],
    languageOptions: {{ parser: tseslint.parser }},
    plugins: {{ "wise-ci": {{ rules: {{ "export-list-jsdoc": rule }} }} }},
    rules: {{ "{RULE_ID}": "error" }},
  }},
];
"""
REPORTED = {
    "variable.ts": "const v = 1;\nexport { v };\n",
    "type.ts": "interface I {\n  a: number;\n}\nexport type { I };\n",
    "enum.ts": "enum E {\n  A,\n}\nexport { E };\n",
    "declared.ts": "declare function d(): void;\nexport { d };\n",
    "function.ts": "function f(): void {}\nexport { f };\n",
}
NOT_REPORTED = {
    "documented.ts": "/** A value. */\nconst v = 1;\nexport { v };\n",
    "renamed.ts": "/** A value. */\nconst v = 1;\nexport { v as w };\n",
    "reexported.ts": 'export { x } from "./other";\n',
    "imported.ts": 'import { x } from "./other";\nexport { x };\n',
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
    directory = tmp_path_factory.mktemp("export-list")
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


class TestExportListJsdoc:
    """One launch over the export forms the rule reports and the ones it does not."""

    @pytest.mark.parametrize("name", REPORTED)
    def test_a_name_exported_by_list_whose_declaration_has_no_jsdoc_is_reported(
        self, reports: dict[str, list[str]], name: str
    ) -> None:
        """Each export-list form measured failing is reported by the rule.

        Args:
            reports: The one launch's findings.
            name: The seed file.
        """
        assert RULE_ID in reports[name], f"{name} reported {reports[name]}"

    @pytest.mark.parametrize("name", NOT_REPORTED)
    def test_a_documented_renamed_reexported_or_imported_name_is_not_reported(
        self, reports: dict[str, list[str]], name: str
    ) -> None:
        """A documented local declaration, a renamed one, a re-export with a source and an import binding pass.

        Args:
            reports: The one launch's findings.
            name: The seed file.
        """
        assert RULE_ID not in reports[name], f"{name} reported {reports[name]}"
