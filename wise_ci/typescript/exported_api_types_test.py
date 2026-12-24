"""Specifies the shipped ESLint rule that reports an exported signature naming a type its file declares and does not export.

ESLint runs with that rule alone over one directory of seeds, one file per shape, once for the class.
"""

import pytest

from wise_ci._testing import eslint_rule

RULE = eslint_rule.TYPESCRIPT / "eslint-rules" / "exported-api-types.mjs"
RULE_ID = "wise-ci/exported-api-types"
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
def reports() -> dict[str, list[str]]:
    """Run ESLint with the rule alone over one directory of seeds.

    Returns:
        The rule IDs ESLint reported for each seed file, by file name.
    """
    return eslint_rule.run_rule(RULE, RULE_ID, {**REPORTED, **NOT_REPORTED})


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
        assert reports[name] == [RULE_ID], f"{name} reported {reports[name]}"

    @pytest.mark.parametrize("name", NOT_REPORTED)
    def test_an_exported_or_imported_type_and_a_function_not_exported_are_not_reported(
        self, reports: dict[str, list[str]], name: str
    ) -> None:
        """The same signature with the type exported or imported, and one on a function that is not exported, pass.

        Args:
            reports: The one launch's findings.
            name: The seed file.
        """
        assert reports[name] == [], f"{name} reported {reports[name]}"
