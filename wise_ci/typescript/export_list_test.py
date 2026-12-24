"""Specifies the shipped ESLint rule that reports a name exported only through a list when its declaration has no JSDoc.

ESLint runs with that rule alone over one directory of seeds, one file per export form, once for the class.
"""

import pytest

from wise_ci._testing import eslint_rule

RULE = eslint_rule.TYPESCRIPT / "eslint-rules" / "export-list-jsdoc.mjs"
RULE_ID = "wise-ci/export-list-jsdoc"
REPORTED = {
    "variable.ts": "const v = 1;\nexport { v };\n",
    "type.ts": "interface I {\n  a: number;\n}\nexport type { I };\n",
    "enum.ts": "enum E {\n  A,\n}\nexport { E };\n",
    "declared.ts": "declare function d(): void;\nexport { d };\n",
    "function.ts": "function f(): void {}\nexport { f };\n",
    "class.ts": "class C {}\nexport { C };\n",
    "alias.ts": "type T = number;\nexport type { T };\n",
}
NOT_REPORTED = {
    "documented.ts": "/** A value. */\nconst v = 1;\nexport { v };\n",
    "renamed.ts": "/** A value. */\nconst v = 1;\nexport { v as w };\n",
    "reexported.ts": 'export { x } from "./other";\n',
    "imported.ts": 'import { x } from "./other";\nexport { x };\n',
}


@pytest.fixture(scope="class")
def reports() -> dict[str, list[str]]:
    """Run ESLint with the rule alone over one directory of seeds.

    Returns:
        The rule IDs ESLint reported for each seed file, by file name.
    """
    return eslint_rule.run_rule(RULE, RULE_ID, {**REPORTED, **NOT_REPORTED})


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
        assert reports[name] == [RULE_ID], f"{name} reported {reports[name]}"

    @pytest.mark.parametrize("name", NOT_REPORTED)
    def test_a_documented_renamed_reexported_or_imported_name_is_not_reported(
        self, reports: dict[str, list[str]], name: str
    ) -> None:
        """A documented local declaration, a renamed one, a re-export with a source and an import binding pass.

        Args:
            reports: The one launch's findings.
            name: The seed file.
        """
        assert reports[name] == [], f"{name} reported {reports[name]}"
