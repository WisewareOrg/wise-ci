"""Specifies `typescript`: the Node toolchain is pinned once, one Prettier floor holds, shipped tools judge projects.

The parts run in the order `toolchain`, `floor`, `install`, `format`, `lint`, `types`, `svelte`, `line length`,
`utf-8` and `exports`, each under a `typescript: <name>` header. Every shipped tool runs once per project from the
project's directory under the shipped settings, so a tool's own finding is read by its marker (a rule ID, a diagnostic
code, a diff header) beside the file's path, and a line wise-ci prints is read whole. The seed tree holds every seed
that changes one file or one project, each in its own file or project, and is launched once; a row that changes the
environment, a repository file or the tracked set at the root has its own launch.
"""

import json
import re
import subprocess
from collections.abc import Callable, Mapping
from pathlib import Path
from typing import NamedTuple, cast

import pytest

from wise_ci import _testing
from wise_ci._runner import Verdict
from wise_ci._testing import typescript_project, wiring
from wise_ci._testing.repo import FixtureRepo, Run, Untracked
from wise_ci.typescript import check, fixtures

CHECK = "typescript"
PARTS = ("toolchain", "floor", "install", "format", "lint", "types", "svelte", "line length", "utf-8", "exports")
SRC = typescript_project.DIRECTORY
WORKFLOW = ".github/workflows/ci.yml"
NO_PIN_LINE = "no pin of core:node in a root mise file"
BASE_TSCONFIG = {
    "compilerOptions": {
        "target": "ES2022",
        "module": "ESNext",
        "moduleResolution": "bundler",
        "lib": ["ES2022", "DOM"],
        "strict": True,
        "skipLibCheck": True,
        "noEmit": True,
    },
    "include": ["src"],
}


def project(
    directory: str, files: Mapping[str, str | bytes], tsconfig: Mapping[str, object] | None = None
) -> dict[str, str | bytes]:
    """Write the files of one seed project: no dependency, an empty lock and a `tsconfig.json`.

    Args:
        directory: The project's directory under the repository root.
        files: The project's own files, by path under the directory.
        tsconfig: The project's `tsconfig.json` data, the shared one when None.

    Returns:
        Every file of the project by repository path.
    """
    name = directory.replace("/", "-")
    written = {
        f"{directory}/package.json": json.dumps({"name": name, "version": "0.0.0", "private": True}) + "\n",
        f"{directory}/package-lock.json": json.dumps(
            {
                "name": name,
                "version": "0.0.0",
                "lockfileVersion": 3,
                "requires": True,
                "packages": {"": {"name": name, "version": "0.0.0"}},
            }
        )
        + "\n",
        f"{directory}/tsconfig.json": json.dumps(tsconfig or BASE_TSCONFIG, indent=2) + "\n",
    }
    written.update({f"{directory}/{path}": text for path, text in files.items()})
    return written


def workflow(body: str) -> str:
    """Write an Actions workflow of one job whose steps hold what a row needs.

    Args:
        body: The workflow's lines after its `on:` key, at the top level.

    Returns:
        The file's text.
    """
    return f"name: ci\non: push\n{body}"


SETUP_NODE = workflow(
    "jobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: actions/setup-node@v4\n"
    '        with:\n          node-version: "24.0.0"\n'
)
TOOLCHAIN_ROWS = [
    pytest.param(".nvmrc", "24.0.0\n", ".nvmrc: .nvmrc 24.0.0: a second pin", id="a-nvmrc"),
    pytest.param(".node-version", "24.0.0\n", ".node-version: .node-version 24.0.0: a second pin", id="a-node-version"),
    pytest.param(".tool-versions", "node 24.0.0\n", ".tool-versions: node 24.0.0: a second pin", id="a-tool-versions"),
    pytest.param("Dockerfile", "FROM node:24\n", "Dockerfile: node 24: a second pin", id="a-from-node-line"),
    pytest.param(WORKFLOW, SETUP_NODE, f"{WORKFLOW}: node-version 24.0.0: a second pin", id="an-actions-setup-node"),
    pytest.param(
        "web/package.json",
        '{"name": "web", "volta": {"node": "24.0.0"}}\n',
        "web/package.json: volta.node 24.0.0: a second pin",
        id="a-volta-node-key",
    ),
]
HUNDRED = f"{SRC}/src/hundred.ts"
HUNDRED_TEXT = (
    "const hundred = [1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15, 16, 17, 18, 19, 20, 21, 22, 23, 24, 25, 26];\n"
)
EXPORTS_SEED_DIRECTORY = "seeds/unused"
EXPORTS_SEED = f"{EXPORTS_SEED_DIRECTORY}/src/unused.ts"
EXPORTS_SEED_TEXT = (
    "/** An exported constant the entry imports. */\nexport const USED = 1;\n\n"
    "/** An exported constant nothing imports. */\nexport const UNUSED = 1;\n\n"
    "/** An exported type nothing imports. */\nexport type Unused = string;\n"
)
EXPORTS_SEED_ENTRY = "import { USED } from './unused';\n\nconsole.log(USED);\nexport {};\n"


def section_lines(run: Run, part: str) -> list[str]:
    """Read one part's lines.

    Args:
        run: The run.
        part: The part's name.

    Returns:
        The lines the part printed, none for a part that printed nothing or has no header.
    """
    return _testing.sections(run.output, CHECK).get(part, "").strip("\n").splitlines()


def at(text: str, needle: str) -> int:
    """Find the line of a text that holds a needle.

    Args:
        text: The file's text.
        needle: What the line holds.

    Returns:
        The line's 1-based number.
    """
    return next(number for number, line in enumerate(text.splitlines(), start=1) if needle in line)


FILES = "seeds/files"
TYPE_ELSEWHERE = ("format", "svelte", "line length", "utf-8", "exports")


class Seed(NamedTuple):
    """One file that fails one rule, or passes one neighbour of it, and what the failure is read as.

    Attributes:
        rule: The standard the rule comes from.
        unit: The file's stem, unique in the tree.
        text: The file's text.
        part: The part that prints the finding.
        marker: What the finding holds, beside the file's path: a rule ID, a diagnostic code or a printed line.
        suffix: The file's suffix.
        fails: Whether the part reports the file; False for a neighbour that must pass.
        also: Other parts that print a finding of the same defect, since the defect is itself theirs.
        finding: The one JSON object the part's only line for the file holds after its leading timestamp, or None
            where the marker alone is read.
    """

    rule: str
    unit: str
    text: str | bytes
    part: str
    marker: str
    suffix: str = "ts"
    fails: bool = True
    also: tuple[str, ...] = ()
    finding: Mapping[str, object] | None = None

    @property
    def path(self) -> str:
        """Give the file's path in the repository.

        Returns:
            The path under the repository's root.
        """
        return f"{FILES}/src/{self.unit}.{self.suffix}"

    @property
    def local(self) -> str:
        """Give the file's path in its project, which the project's own tools print.

        Returns:
            The path under the project's directory.
        """
        return f"src/{self.unit}.{self.suffix}"


def src(*lines: str) -> str:
    """Join lines into a file's text.

    Args:
        *lines: The lines.

    Returns:
        The lines, each ending in a line feed.
    """
    return "\n".join(lines) + "\n"


def lint(
    rule: str,
    unit: str,
    text: str,
    marker: str,
    suffix: str = "ts",
    fails: bool = True,
    also: tuple[str, ...] = (),
) -> Seed:
    """Make a seed that `lint` reports under a marker, or passes.

    Args:
        rule: The standard.
        unit: The file's stem.
        text: The file's text.
        marker: The rule ID or printed line.
        suffix: The file's suffix.
        fails: Whether `lint` reports it.
        also: The other parts that report the same defect.

    Returns:
        The seed.
    """
    return Seed(rule, unit, text, "lint", marker, suffix, fails, also)


COMPONENT = "<!-- @component A seed component. -->"
CORE = [
    lint("TS-1", "mutablelet", src("export let counter = 0;"), "no-restricted-syntax"),
    lint("TS-1", "mutablevar", src("export var total = 0;"), "no-restricted-syntax"),
    lint(
        "TS-1",
        "privatemember",
        src(
            "class Holder {",
            "  #secret = 1;",
            "",
            "  reveal(): number {",
            "    return this.#secret;",
            "  }",
            "}",
            "console.log(new Holder().reveal());",
            "export {};",
        ),
        "no-restricted-syntax",
    ),
    lint(
        "TS-1",
        "constenum",
        src("const enum Level {", "  LOW = 1,", "}", "console.log(Level.LOW);", "export {};"),
        "no-restricted-syntax",
    ),
    lint(
        "TS-1",
        "constenumcomponent",
        src(
            COMPONENT,
            '<script lang="ts">',
            "  const enum Level {",
            "    LOW = 1,",
            "  }",
            "  const level = Level.LOW;",
            "</script>",
            "",
            "<p>{level}</p>",
        ),
        "no-restricted-syntax",
        suffix="svelte",
    ),
    lint("TS-1", "novar", src("var counter = 1;", "console.log(counter);", "export {};"), "no-var"),
    lint("TS-1", "preferconst", src("let counter = 1;", "console.log(counter);", "export {};"), "prefer-const"),
    lint("TS-1", "onevar", src("const a = 1,", "  b = 2;", "console.log(a, b);", "export {};"), "one-var"),
    lint(
        "TS-1",
        "objectconstructor",
        src("const bag = new Object();", "console.log(bag);", "export {};"),
        "no-object-constructor",
    ),
    lint(
        "TS-1",
        "guardforin",
        src(
            "const record: Record<string, number> = { a: 1 };",
            "for (const key in record) {",
            "  console.log(key);",
            "}",
            "export {};",
        ),
        "guard-for-in",
    ),
    lint(
        "TS-1",
        "funcexpression",
        src(
            "const double = function (n: number): number {",
            "  return n * 2;",
            "};",
            "console.log(double(2));",
            "export {};",
        ),
        "func-style",
    ),
    lint(
        "TS-1",
        "funcarrow",
        src("const triple = (n: number): number => n * 3;", "console.log(triple(2));", "export {};"),
        "func-style",
        fails=False,
    ),
    lint(
        "TS-1",
        "invalidthis",
        src(
            "function whoAmI(): unknown {",
            "  return this;",
            "}",
            "console.log(whoAmI);",
            "export {};",
        ),
        "no-invalid-this",
        also=("types", "svelte"),
    ),
    lint(
        "TS-1",
        "restparams",
        src(
            "function count(): number {",
            "  return Array.from(arguments).length;",
            "}",
            "console.log(count());",
            "export {};",
        ),
        "prefer-rest-params",
    ),
    lint(
        "TS-1",
        "preferspread",
        src("const values = [1, 2];", "console.log(Math.max.apply(Math, values));", "export {};"),
        "prefer-spread",
    ),
    lint(
        "TS-1",
        "multistr",
        src("const text =", "  'line one \\", "line two';", "console.log(text);", "export {};"),
        "no-multi-str",
    ),
    lint(
        "TS-1",
        "implicitcoercion",
        src(
            "function toFlag(value: string): boolean {",
            "  return !!value;",
            "}",
            "console.log(toFlag('x'));",
            "export {};",
        ),
        "no-implicit-coercion",
    ),
    lint(
        "TS-1",
        "eqeqeq",
        src(
            "function same(a: number, b: number): boolean {",
            "  return a == b;",
            "}",
            "console.log(same(1, 2));",
            "export {};",
        ),
        "eqeqeq",
    ),
    lint(
        "TS-1",
        "defaultcase",
        src(
            "function name(n: number): string {",
            "  switch (n) {",
            "    case 1:",
            "      return 'one';",
            "  }",
            "  return 'many';",
            "}",
            "console.log(name(1));",
            "export {};",
        ),
        "default-case",
    ),
    lint(
        "TS-1",
        "defaultlast",
        src(
            "function name(n: number): string {",
            "  switch (n) {",
            "    default:",
            "      return 'many';",
            "    case 1:",
            "      return 'one';",
            "  }",
            "}",
            "console.log(name(1));",
            "export {};",
        ),
        "default-case-last",
    ),
    lint(
        "TS-1",
        "fallthrough",
        src(
            "function show(n: number): void {",
            "  switch (n) {",
            "    case 1:",
            "      console.log('one');",
            "    case 2:",
            "      console.log('two');",
            "      break;",
            "    default:",
            "      break;",
            "  }",
            "}",
            "show(1);",
            "export {};",
        ),
        "no-fallthrough",
        also=("types", "svelte"),
    ),
    lint(
        "TS-1",
        "emptyblock",
        src("const flag = Math.random() > 0.5;", "if (flag) {", "}", "export {};"),
        "no-empty",
    ),
    lint(
        "TS-1",
        "newwrappers",
        src("const text = new String('x');", "console.log(text);", "export {};"),
        "no-new-wrappers",
    ),
    lint("TS-1", "debuggerstatement", src("debugger;", "export {};"), "no-debugger"),
    lint("TS-1", "evalcall", src("eval('1 + 1');", "export {};"), "no-eval"),
    lint(
        "TS-1",
        "newfunction",
        src("const make = new Function('return 1');", "console.log(make);", "export {};"),
        "no-new-func",
    ),
    lint(
        "TS-1",
        "extendnative",
        src("Object.defineProperty(Array.prototype, 'shout', { value: 1 });", "export {};"),
        "no-extend-native",
    ),
    lint(
        "TS-1",
        "curlymulti",
        src(
            "const flag = Math.random() > 0.5;",
            "if (flag)",
            "  console.log(",
            "    'a message so long that it cannot stay on the line of the statement that prints it, "
            "so Prettier breaks it',",
            "  );",
            "export {};",
        ),
        "curly",
    ),
    lint(
        "TS-1",
        "curlyone",
        src("const flag = Math.random() > 0.5;", "if (flag) console.log('x');", "export {};"),
        "curly",
        fails=False,
    ),
    lint("TS-1", "radixmissing", src("console.log(parseInt('10'));", "export {};"), "radix"),
    lint(
        "TS-1",
        "arrowcallback",
        src("[1, 2].map(function (n) {", "  return n * 2;", "});", "export {};"),
        "prefer-arrow-callback",
    ),
]


TSE = "@typescript-eslint/"
TYPED = [
    lint(
        "TS-1",
        "arrayconstructor",
        src("const items = new Array('a', 'b');", "console.log(items);", "export {};"),
        f"{TSE}no-array-constructor",
    ),
    lint(
        "TS-1",
        "throwliteral",
        src("function fail(): never {", "  throw 'oops';", "}", "console.log(fail);", "export {};"),
        f"{TSE}only-throw-error",
    ),
    lint(
        "TS-1",
        "publicmember",
        src("class Box {", "  public size = 1;", "}", "console.log(new Box());", "export {};"),
        f"{TSE}explicit-member-accessibility",
    ),
    lint(
        "TS-1",
        "parameterproperty",
        src(
            "class Box {",
            "  constructor(private readonly size: number) {}",
            "",
            "  read(): number {",
            "    return this.size;",
            "  }",
            "}",
            "console.log(new Box(1).read());",
            "export {};",
        ),
        f"{TSE}parameter-properties",
    ),
    lint(
        "TS-1",
        "extraneousclass",
        src(
            "class Util {",
            "  static one(): number {",
            "    return 1;",
            "  }",
            "}",
            "console.log(Util.one());",
            "export {};",
        ),
        f"{TSE}no-extraneous-class",
    ),
    lint(
        "TS-1",
        "namespacedecl",
        src("namespace Shapes {", "  export const SIDES = 4;", "}", "console.log(Shapes.SIDES);", "export {};"),
        f"{TSE}no-namespace",
    ),
    lint(
        "TS-1",
        "uselessconstructor",
        src("class Box {", "  constructor() {}", "}", "console.log(new Box());", "export {};"),
        f"{TSE}no-useless-constructor",
    ),
    lint(
        "TS-1",
        "typedefinition",
        src(
            "type Point = {",
            "  x: number;",
            "};",
            "const point: Point = { x: 1 };",
            "console.log(point);",
            "export {};",
        ),
        f"{TSE}consistent-type-definitions",
    ),
    lint(
        "TS-1",
        "inferrable",
        src("const count: number = 1;", "console.log(count);", "export {};"),
        f"{TSE}no-inferrable-types",
    ),
    lint(
        "TS-1",
        "explicitany",
        src("const loose: any = 1;", "console.log(loose);", "export {};"),
        f"{TSE}no-explicit-any",
    ),
    lint(
        "TS-1",
        "objectassertion",
        src("const point = { x: 1 } as { x: number };", "console.log(point);", "export {};"),
        f"{TSE}consistent-type-assertions",
    ),
    lint("TS-1", "tsignore", src("// @ts-ignore", "console.log(1);", "export {};"), f"{TSE}ban-ts-comment"),
    lint(
        "TS-1",
        "tsexpecterror",
        src("// @ts-expect-error", "const text: string = 1;", "console.log(text);", "export {};"),
        f"{TSE}ban-ts-comment",
    ),
    lint("TS-1", "tsnocheck", src("// @ts-nocheck", "console.log(1);", "export {};"), f"{TSE}ban-ts-comment"),
    lint(
        "TS-1",
        "lonelytypeparameter",
        src(
            "function first<T>(values: T[]): number {",
            "  return values.length;",
            "}",
            "console.log(first([1]));",
            "export {};",
        ),
        f"{TSE}no-unnecessary-type-parameters",
    ),
    lint(
        "TS-1",
        "nonnull",
        src(
            "function length(text: string | undefined): number {",
            "  return text!.length;",
            "}",
            "console.log(length('x'));",
            "export {};",
        ),
        f"{TSE}no-non-null-assertion",
        fails=False,
    ),
]
NAMING_RULE = f"{TSE}naming-convention"
NAMING = [
    lint("TS-1", "snakevariable", src("const bad_name = 1;", "console.log(bad_name);", "export {};"), NAMING_RULE),
    lint(
        "TS-1",
        "strictacronym",
        src("function loadHTTPURL(): number {", "  return 1;", "}", "console.log(loadHTTPURL());", "export {};"),
        NAMING_RULE,
    ),
    lint("TS-1", "leadingunderscore", src("const _fooBar = 1;", "console.log(_fooBar);", "export {};"), NAMING_RULE),
    lint("TS-1", "trailingunderscore", src("const fooBar_ = 1;", "console.log(fooBar_);", "export {};"), NAMING_RULE),
    lint("TS-1", "pascalconst", src("const Foo = 1;", "console.log(Foo);", "export {};"), NAMING_RULE),
    lint(
        "TS-1",
        "localconstant",
        src(
            "function run(): number {",
            "  const LOCAL_CONST = 1;",
            "  return LOCAL_CONST;",
            "}",
            "console.log(run());",
            "export {};",
        ),
        NAMING_RULE,
    ),
    lint(
        "TS-1",
        "usedunderscore",
        src(
            "function twice(_used: number): number {",
            "  return _used * 2;",
            "}",
            "console.log(twice(1));",
            "export {};",
        ),
        NAMING_RULE,
    ),
    lint(
        "TS-1",
        "mixedstatic",
        src(
            "class Holder {", "  static readonly Mixed_Case = 1;", "}", "console.log(Holder.Mixed_Case);", "export {};"
        ),
        NAMING_RULE,
    ),
    lint(
        "TS-1",
        "enummember",
        src("enum Colour {", "  Red = 1,", "}", "console.log(Colour.Red);", "export {};"),
        NAMING_RULE,
    ),
    lint(
        "TS-1",
        "acronymclass",
        src("class HTTPClient {", "  value = 1;", "}", "console.log(new HTTPClient());", "export {};"),
        NAMING_RULE,
    ),
    lint(
        "TS-1",
        "lowertypealias",
        src("type lowerAlias = string;", "const text: lowerAlias = 'x';", "console.log(text);", "export {};"),
        NAMING_RULE,
    ),
    lint(
        "TS-1",
        "lowertypeparameter",
        src("function wrap<t>(value: t): t[] {", "  return [value];", "}", "console.log(wrap(1));", "export {};"),
        NAMING_RULE,
    ),
    lint(
        "TS-1",
        "iinterface",
        src(
            "interface IServer {",
            "  port: number;",
            "}",
            "const server: IServer = { port: 1 };",
            "console.log(server);",
            "export {};",
        ),
        NAMING_RULE,
    ),
    lint(
        "TS-1",
        "pascalnamespace",
        src("import * as PascalNs from './lib';", "", "console.log(PascalNs.LIB_ONE);"),
        NAMING_RULE,
    ),
    lint("TS-1", "nonascii", src("const café = 1;", "console.log(café);", "export {};"), NAMING_RULE),
    lint(
        "TS-1",
        "snakecomponent",
        src(
            COMPONENT,
            '<script lang="ts">',
            "  const Bad_name = 1;",
            "</script>",
            "",
            "<p>{Bad_name}</p>",
        ),
        NAMING_RULE,
        suffix="svelte",
    ),
    lint(
        "TS-1",
        "badobjectkey",
        src("const config = { Bad_Key: 1 };", "console.log(config);", "export {};"),
        NAMING_RULE,
    ),
    lint(
        "TS-1",
        "badtypekey",
        src(
            "interface Shape {",
            "  Bad_Key: number;",
            "}",
            "const shape: Shape = { Bad_Key: 1 };",
            "console.log(shape);",
            "export {};",
        ),
        NAMING_RULE,
    ),
    lint(
        "TS-1",
        "destructuredvariable",
        src(
            "const record = { some_prop: 1 };", "const { some_prop } = record;", "console.log(some_prop);", "export {};"
        ),
        NAMING_RULE,
        fails=False,
    ),
    lint(
        "TS-1",
        "destructuredprops",
        src(
            COMPONENT,
            '<script lang="ts">',
            "  const { some_prop }: { some_prop: string } = $props();",
            "</script>",
            "",
            "<p>{some_prop}</p>",
        ),
        NAMING_RULE,
        suffix="svelte",
        fails=False,
    ),
    lint(
        "TS-1",
        "destructuredparameter",
        src(
            "function pick({ some_prop }: { some_prop: number }): number {",
            "  return some_prop;",
            "}",
            "console.log(pick({ some_prop: 1 }));",
            "export {};",
        ),
        NAMING_RULE,
        fails=False,
    ),
    lint(
        "TS-1",
        "quotedkey",
        src("const headers = { 'Content-Type': 'text/plain' };", "console.log(headers);", "export {};"),
        NAMING_RULE,
        fails=False,
    ),
    lint(
        "TS-1",
        "overridemember",
        src(
            "class Clock extends Date {",
            "  override getUTCHours(): number {",
            "    return 1;",
            "  }",
            "}",
            "console.log(new Clock().getUTCHours());",
            "export {};",
        ),
        NAMING_RULE,
        fails=False,
    ),
    lint(
        "TS-1",
        "importnames",
        src(
            "import Mixed_default from './directdefault';",
            "import { LIB_ONE as lib_one } from './lib';",
            "",
            "console.log(Mixed_default, lib_one);",
        ),
        NAMING_RULE,
        fails=False,
    ),
    lint(
        "TS-1",
        "namespacefilter",
        src(
            "import * as $ from './lib';",
            "import * as THREE from './lib';",
            "",
            "console.log($.LIB_ONE, THREE.LIB_ONE);",
        ),
        NAMING_RULE,
        fails=False,
    ),
    lint(
        "TS-1",
        "unusedunderscore",
        src(
            "function second(_: number, kept: number): number {",
            "  return kept;",
            "}",
            "console.log(second(1, 2));",
            "export {};",
        ),
        NAMING_RULE,
        fails=False,
    ),
]
LIB_TEXT = src("/** One, used by the seeds that import it. */", "export const LIB_ONE = 1;")
UNICORN_JSDOC = [
    lint(
        "TS-1",
        "callbackreference",
        src(
            "function double(n: number): number {",
            "  return n * 2;",
            "}",
            "console.log([1, 2].map(double));",
            "export {};",
        ),
        "unicorn/no-array-callback-reference",
    ),
    lint(
        "TS-1",
        "literalcase",
        src("const hex = 0xab;", "console.log(hex);", "export {};"),
        "unicorn/number-literal-case",
    ),
]
for _tag in ("implements Foo", "enum {string}", "private", "protected", "public", "override"):
    UNICORN_JSDOC.append(
        lint(
            "TS-1",
            f"tag{_tag.split()[0]}",
            src(
                "/**",
                " * Does a thing.",
                f" * @{_tag}",
                " */",
                "function thing(): void {",
                "  console.log(1);",
                "}",
                "thing();",
                "export {};",
            ),
            "jsdoc/check-tag-names",
        )
    )
for _tag in ("public", "beta", "alias thing"):
    UNICORN_JSDOC.append(
        lint(
            "TS-1",
            f"restricted{_tag.split()[0]}",
            src(
                "/**",
                " * Does a thing.",
                f" * @{_tag}",
                " */",
                "function thing(): void {",
                "  console.log(1);",
                "}",
                "thing();",
                "export {};",
            ),
            "jsdoc/no-restricted-syntax",
        )
    )


def sixteen() -> str:
    """Write a function of cyclomatic complexity 16.

    Returns:
        The file's text.
    """
    branches = [f"  if (n === {number}) {{\n    return {number};\n  }}" for number in range(1, 16)]
    return src(
        "function classify(n: number): number {",
        *branches,
        "  return 0;",
        "}",
        "console.log(classify(1));",
        "export {};",
    )


MAIN = [
    lint(
        "TS-1",
        "arraytype",
        src("const names: Array<string> = [];", "console.log(names);", "export {};"),
        f"{TSE}array-type",
    ),
    lint(
        "TS-4",
        "floatingpromise",
        src("function load(): Promise<void> {", "  return Promise.resolve();", "}", "load();", "export {};"),
        f"{TSE}no-floating-promises",
    ),
    lint(
        "TS-4",
        "nullishcoalescing",
        src(
            "function pick(value: string | null): string {",
            "  return value || 'x';",
            "}",
            "console.log(pick(null));",
            "export {};",
        ),
        f"{TSE}prefer-nullish-coalescing",
    ),
    lint(
        "TS-4",
        "selfassign",
        src("const box = { size: 1 };", "box.size = box.size;", "console.log(box);", "export {};"),
        "no-self-assign",
    ),
    lint(
        "TS-4",
        "eachkey",
        src(
            COMPONENT,
            '<script lang="ts">',
            "  const items: string[] = ['a', 'b'];",
            "</script>",
            "",
            "{#each items as item}",
            "  <p>{item}</p>",
            "{/each}",
        ),
        "svelte/require-each-key",
        suffix="svelte",
    ),
    lint("LANG-6", "complexity", sixteen(), "complexity"),
    lint(
        "TS-6",
        "innerhtml",
        src("document.body.innerHTML = location.hash;", "export {};"),
        "no-unsanitized/property",
    ),
    lint(
        "TS-6",
        "insertadjacent",
        src("document.body.insertAdjacentHTML('beforeend', location.hash);", "export {};"),
        "no-unsanitized/method",
    ),
    lint(
        "TS-6",
        "athtml",
        src(COMPONENT, '<script lang="ts">', "  const html = '<b>x</b>';", "</script>", "", "<p>{@html html}</p>"),
        "svelte/no-at-html-tags",
        suffix="svelte",
    ),
]
UNDOCUMENTED = [
    lint(
        "TS-5",
        "undocfunction",
        src("export function add(a: number, b: number): number {", "  return a + b;", "}"),
        "jsdoc/require-jsdoc",
    ),
    lint(
        "TS-5",
        "undocarrow",
        src("export const double = (n: number): number => n * 2;"),
        "jsdoc/require-jsdoc",
    ),
    lint(
        "TS-5",
        "undocclass",
        src("export class Box {", "  size = 1;", "}"),
        "jsdoc/require-jsdoc",
    ),
    lint(
        "TS-5",
        "undocinterface",
        src("export interface Point {", "  x: number;", "}"),
        "jsdoc/require-jsdoc",
    ),
    lint(
        "TS-5",
        "undoctype",
        src("export type Label = string;"),
        "jsdoc/require-jsdoc",
    ),
    lint(
        "TS-5",
        "undocenum",
        src("export enum Colour {", "  CALM = 'calm',", "}"),
        "jsdoc/require-jsdoc",
    ),
    lint(
        "TS-5",
        "undocvariable",
        src("export const MAX_SEEDS = 3;"),
        "jsdoc/require-jsdoc",
    ),
    lint(
        "TS-5",
        "undocdeclare",
        src("export declare function external(n: number): number;"),
        "jsdoc/require-jsdoc",
    ),
    lint(
        "TS-5",
        "jsdoctype",
        src(
            "/**",
            " * Add two numbers.",
            " * @param {number} a The first number.",
            " * @param {number} b The second number.",
            " * @returns {number} The sum.",
            " */",
            "export function plus(a: number, b: number): number {",
            "  return a + b;",
            "}",
        ),
        "jsdoc/no-types",
    ),
    lint(
        "TS-5",
        "nocomponentcomment",
        src('<script lang="ts">', "  const label = 'x';", "</script>", "", "<p>{label}</p>"),
        "no-restricted-syntax",
        suffix="svelte",
    ),
]
HINTS = [
    lint(
        "LANG-5",
        "istanbulhint",
        src("/* istanbul ignore next */", "console.log(1);", "export {};"),
        "no-warning-comments",
    ),
    lint("LANG-5", "v8hint", src("/* v8 ignore next */", "console.log(1);", "export {};"), "no-warning-comments"),
    lint("LANG-5", "c8hint", src("/* c8 ignore next */", "console.log(1);", "export {};"), "no-warning-comments"),
    lint(
        "LANG-5",
        "scripthint",
        src(
            COMPONENT,
            '<script lang="ts">',
            "  /* istanbul ignore next */",
            "  const label = 'x';",
            "</script>",
            "",
            "<p>{label}</p>",
        ),
        "no-warning-comments",
        suffix="svelte",
    ),
    lint(
        "LANG-5",
        "templatehint",
        src(
            COMPONENT,
            '<script lang="ts">',
            "  const label = 'x';",
            "</script>",
            "",
            "<p>{/* istanbul ignore next */ label}</p>",
        ),
        "no-warning-comments",
        suffix="svelte",
    ),
    lint(
        "TS-5",
        "exportlist",
        src("const value = 1;", "", "export { value };"),
        "wise-ci/export-list-jsdoc",
    ),
]
DEFAULTS = [
    lint(
        "TS-10",
        "directdefault",
        src("const value = 1;", "", "export default value;"),
        "no-restricted-exports",
    ),
    lint(
        "TS-10",
        "namedasdefault",
        src("const value = 1;", "", "export { value as default };"),
        "no-restricted-exports",
    ),
    lint(
        "TS-10",
        "defaultfrom",
        src("export { default } from './directdefault';"),
        "no-restricted-exports",
    ),
    lint(
        "TS-10",
        "namedfrom",
        src("export { LIB_ONE as default } from './lib';"),
        "no-restricted-exports",
    ),
    lint(
        "TS-10",
        "namespacefrom",
        src("export * as default from './lib';"),
        "no-restricted-exports",
    ),
    lint(
        "TS-10",
        "typedefault",
        src("type Label = string;", "", "export type { Label as default };"),
        "no-restricted-exports",
    ),
    lint(
        "TS-10",
        "vite.config",
        src("export default { name: 'vite' };"),
        "no-restricted-exports",
        fails=False,
    ),
    lint(
        "TS-10",
        "sub-vite.config",
        src("export default { name: 'sub' };"),
        "no-restricted-exports",
        suffix="mts",
        fails=False,
    ),
    lint("TS-10", "x.config", src("export default { name: 'x' };"), "no-restricted-exports", suffix="cts", fails=False),
]
SUPPRESSIONS = [
    lint(
        "COD-3",
        "disablewithoutreason",
        src("// eslint-disable-next-line no-var", "var counter = 1;", "console.log(counter);", "export {};"),
        "@eslint-community/eslint-comments/require-description",
    ),
    lint(
        "COD-3",
        "disablenorule",
        src(
            "/* eslint-disable -- the whole file is exempt */",
            "var counter = 1;",
            "console.log(counter);",
            "export {};",
        ),
        "@eslint-community/eslint-comments/no-unlimited-disable",
    ),
    lint(
        "LANG-11",
        "staledisable",
        src(
            "// eslint-disable-next-line no-var -- the line holds no var",
            "const counter = 1;",
            "console.log(counter);",
            "export {};",
        ),
        "Unused eslint-disable directive",
    ),
    lint("TS-4", "unreadable", "const = ;\n", "Parsing error", also=("format", "types", "svelte")),
]


class TypeSeed(NamedTuple):
    """One project whose code fails one TS-3 option, and the diagnostic that says so.

    Attributes:
        rule: The option, named as `tsconfig.json` names it.
        text: The project's one source file, `src/<rule>.ts`.
        code: The diagnostic's code.
        off: Whether the project's own `tsconfig.json` turns the option off, for a member of `strict`.
        fails: Whether `types` reports the file.
    """

    rule: str
    text: str
    code: str
    off: bool = False
    fails: bool = True

    @property
    def directory(self) -> str:
        """Give the project's directory.

        Returns:
            The directory under the repository root.
        """
        return f"seeds/types-{self.rule}"

    @property
    def path(self) -> str:
        """Give the source file's path in the repository.

        Returns:
            The path under the repository root.
        """
        return f"{self.directory}/src/{self.rule}.ts"

    @property
    def local(self) -> str:
        """Give the source file's path in its project.

        Returns:
            The path under the project's directory.
        """
        return f"src/{self.rule}.ts"


TYPES = [
    TypeSeed(
        "noUncheckedIndexedAccess",
        src("const names: string[] = ['a'];", "const first: string = names[0];", "console.log(first);", "export {};"),
        "TS2322",
    ),
    TypeSeed(
        "exactOptionalPropertyTypes",
        src(
            "interface Opt {",
            "  a?: number;",
            "}",
            "const opt: Opt = { a: undefined };",
            "console.log(opt);",
            "export {};",
        ),
        "TS2375",
    ),
    TypeSeed(
        "noImplicitReturns",
        src(
            "function maybe(n: number): number | undefined {",
            "  if (n > 0) {",
            "    return n;",
            "  }",
            "}",
            "console.log(maybe(1));",
            "export {};",
        ),
        "TS7030",
    ),
    TypeSeed(
        "noFallthroughCasesInSwitch",
        src(
            "function show(n: number): void {",
            "  switch (n) {",
            "    case 1:",
            "      console.log('one');",
            "    case 2:",
            "      console.log('two');",
            "      break;",
            "  }",
            "}",
            "show(1);",
            "export {};",
        ),
        "TS7029",
    ),
    TypeSeed(
        "noImplicitOverride",
        src(
            "class Base {",
            "  name(): string {",
            "    return 'base';",
            "  }",
            "}",
            "class Child extends Base {",
            "  name(): string {",
            "    return 'child';",
            "  }",
            "}",
            "console.log(new Child().name());",
            "export {};",
        ),
        "TS4114",
    ),
    TypeSeed(
        "noPropertyAccessFromIndexSignature",
        src("const record: Record<string, number> = { a: 1 };", "console.log(record.a);", "export {};"),
        "TS4111",
    ),
    TypeSeed(
        "noUnusedLocals",
        src("function run(): void {", "  const unused = 1;", "}", "run();", "export {};"),
        "TS6133",
    ),
    TypeSeed(
        "noUnusedParameters",
        src("function run(unused: number): void {}", "run(1);", "export {};"),
        "TS6133",
    ),
    TypeSeed(
        "allowUnreachableCode",
        src(
            "function run(): number {",
            "  return 1;",
            "  console.log('never');",
            "}",
            "console.log(run());",
            "export {};",
        ),
        "TS7027",
    ),
    TypeSeed(
        "allowUnusedLabels",
        src("function run(): void {", "  label: console.log('x');", "}", "run();", "export {};"),
        "TS7028",
    ),
    TypeSeed(
        "strictNullChecks",
        src("const name: string = null;", "console.log(name);", "export {};"),
        "TS2322",
        off=True,
    ),
    TypeSeed(
        "noImplicitAny",
        src("function echo(value) {", "  return value;", "}", "console.log(echo(1));", "export {};"),
        "TS7006",
        off=True,
    ),
    TypeSeed(
        "strictFunctionTypes",
        src(
            "const handler: (value: string | number) => void = (value: string) => {",
            "  console.log(value);",
            "};",
            "handler('x');",
            "export {};",
        ),
        "TS2322",
        off=True,
    ),
    TypeSeed(
        "strictBindCallApply",
        src(
            "function twice(n: number): number {",
            "  return n * 2;",
            "}",
            "console.log(twice.call(undefined, 'x'));",
            "export {};",
        ),
        "TS2345",
        off=True,
    ),
    TypeSeed(
        "strictPropertyInitialization",
        src("class Box {", "  size: number;", "}", "console.log(new Box());", "export {};"),
        "TS2564",
        off=True,
    ),
    TypeSeed(
        "noImplicitThis",
        src("function read(): number {", "  return this.size;", "}", "console.log(read);", "export {};"),
        "TS2683",
        off=True,
    ),
    TypeSeed(
        "useUnknownInCatchVariables",
        src("try {", "  console.log(1);", "} catch (error) {", "  console.log(error.message);", "}", "export {};"),
        "TS18046",
        off=True,
    ),
    TypeSeed(
        "alwaysStrict",
        src("var arguments = 1;"),
        "TS1100",
        off=True,
    ),
    TypeSeed(
        "strictBuiltinIteratorReturn",
        src("const first: number = [1].values().next().value;", "console.log(first);", "export {};"),
        "TS2322",
        off=True,
    ),
    TypeSeed(
        "isolatedDeclarations",
        src("export function answer(a: number) {", "  return a + 1;", "}"),
        "TS9013",
    ),
]


TYPES.append(TypeSeed("vite.config", src("export default { name: 'vite' };"), "TS9037", fails=False))


def svelte_finding(
    kind: str, unit: str, start: tuple[int, int], end: tuple[int, int], message: str, code: int | str, source: str
) -> Mapping[str, object]:
    """Write the object svelte-check's `machine-verbose` output holds for one finding, every key.

    Args:
        kind: `ERROR` or `WARNING`.
        unit: The component's stem.
        start: The line and character the finding starts at.
        end: The line and character it ends at.
        message: The message.
        code: The diagnostic code.
        source: The tool that found it.

    Returns:
        The object.
    """
    found: dict[str, object] = {
        "type": kind,
        "filename": f"src/{unit}.svelte",
        "start": {"line": start[0], "character": start[1]},
        "end": {"line": end[0], "character": end[1]},
        "message": message,
        "code": code,
    }
    if source == "svelte":
        found["codeDescription"] = {"href": f"https://svelte.dev/docs/svelte/compiler-warnings#{code}"}
    found["source"] = source
    return found


SVELTE = [
    Seed(
        "TS-4",
        "svelteerror",
        src(COMPONENT, '<script lang="ts">', "  const label: string = 1;", "</script>", "", "<p>{label}</p>"),
        "svelte",
        "src/svelteerror.svelte",
        "svelte",
        finding=svelte_finding(
            "ERROR", "svelteerror", (2, 8), (2, 13), "Type 'number' is not assignable to type 'string'.", 2322, "ts"
        ),
    ),
    Seed(
        "TS-4",
        "sveltewarning",
        src(
            COMPONENT,
            '<script lang="ts">',
            "  const label = 'x';",
            "</script>",
            "",
            '<img src="x.png" />',
            "<p>{label}</p>",
        ),
        "svelte",
        "src/sveltewarning.svelte",
        "svelte",
        also=("lint",),
        finding=svelte_finding(
            "WARNING",
            "sveltewarning",
            (5, 0),
            (5, 19),
            "`<img>` element should have an alt attribute\nhttps://svelte.dev/e/a11y_missing_attribute",
            "a11y_missing_attribute",
            "svelte",
        ),
    ),
    Seed(
        "TS-3",
        "sveltestrict",
        src(
            COMPONENT,
            '<script lang="ts">',
            "  const names: string[] = ['a'];",
            "  const first: string = names[0];",
            "</script>",
            "",
            "<p>{first}</p>",
        ),
        "svelte",
        "src/sveltestrict.svelte",
        "svelte",
        finding=svelte_finding(
            "ERROR",
            "sveltestrict",
            (3, 8),
            (3, 13),
            "Type 'string | undefined' is not assignable to type 'string'.\n"
            "  Type 'undefined' is not assignable to type 'string'.",
            2322,
            "ts",
        ),
    ),
]
LONG_LINE_TEXT = src("// " + "a" * 117 + " b", "export {};")
LONG_LINE = Seed(
    "LANG-7",
    "longline",
    LONG_LINE_TEXT,
    "line length",
    "longer than 120 characters (LANG-7)",
)


def width_line(length: int) -> str:
    """Write a breakable statement of exactly `length` characters.

    Args:
        length: The statement's length, at least 90.

    Returns:
        The statement.
    """
    head = "const widths = ['aaaaaaaaaaaaaaaaaaaa', 'bbbbbbbbbbbbbbbbbbbb', 'cccccccccccccccccccc', '"
    tail = "'];"
    return head + "d" * (length - len(head) - len(tail)) + tail


def format_seed(
    unit: str,
    text: str | bytes,
    suffix: str = "ts",
    marker: str = "[warn]",
    fails: bool = True,
    also: tuple[str, ...] = (),
) -> Seed:
    """Make a seed that `format` reports.

    Args:
        unit: The file's stem.
        text: The file's text.
        suffix: The file's suffix.
        marker: What the finding holds.
        fails: Whether the part reports the file.
        also: Other parts that print a finding of the same defect.

    Returns:
        The seed.
    """
    return Seed("TS-2", unit, text, "format", marker, suffix, fails=fails, also=also)


FORMAT = [
    format_seed("widthover", src(width_line(121), "console.log(widths);", "export {};")),
    format_seed("widthfit", src(width_line(120), "console.log(widths);", "export {};"), fails=False),
    format_seed("doublequote", src('const text = "x";', "console.log(text);", "export {};")),
    format_seed("nosemicolon", src("const text = 'x'", "console.log(text)", "export {}")),
    format_seed("tabindent", src("function run(): void {", "\tconsole.log(1);", "}", "run();", "export {};")),
    format_seed("fourspaces", src("function run(): void {", "    console.log(1);", "}", "run();", "export {};")),
    format_seed(
        "unformattedcomponent",
        src(COMPONENT, '<script lang="ts">', "    const label = 'x';", "</script>", "", "<p>{label}</p>"),
        "svelte",
    ),
    format_seed(
        "sveltesyntax",
        src(COMPONENT, '<script lang="ts">', "  const label = 'x';", "</script>", "", "<p>{label</p>"),
        "svelte",
        "",
        also=("lint", "svelte"),
    ),
    format_seed("prettierignored", src('const text = "x";', "console.log(text);", "export {};")),
    format_seed("gitignored", src('const text = "x";', "console.log(text);", "export {};")),
]
API_TYPES = lint(
    "TS-1",
    "apitypes",
    src(
        "interface Hidden {",
        "  size: number;",
        "}",
        "",
        "/**",
        " * Read a hidden value.",
        " * @param value The value.",
        " * @returns Its size.",
        " */",
        "export function sizeOf(value: Hidden): number {",
        "  return value.size;",
        "}",
    ),
    "wise-ci/exported-api-types",
)
UNDECODABLE = Seed(
    "LANG-10",
    "undecodable",
    b"<!-- @component A seed component. -->\n<p>\xff</p>\n",
    "utf-8",
    "not UTF-8 (LANG-10)",
    "svelte",
    also=("lint", "format", "svelte"),
)
ORPHAN = "loose/orphan.ts"
SEEDS = (
    *CORE,
    *TYPED,
    *NAMING,
    *UNICORN_JSDOC,
    *MAIN,
    *UNDOCUMENTED,
    *HINTS,
    *DEFAULTS,
    *SUPPRESSIONS,
    API_TYPES,
    *SVELTE,
    LONG_LINE,
    UNDECODABLE,
    *FORMAT,
)


EXPORTS = "seeds/exports"
EXPORTS_FILES = {
    "src/index.ts": src(
        "import { USED } from './consts';",
        "import { GEN } from './generated';",
        "import './internal';",
        "import * as ns from './ns';",
        "",
        "console.log(USED, GEN, ns.used);",
        "export {};",
    ),
    "src/consts.ts": src(
        "/** An exported constant something imports. */",
        "export const USED = 1;",
        "",
        "/** An exported constant nothing imports. */",
        "export const UNUSED = 2;",
        "",
        "/** An exported type nothing imports. */",
        "export type Unused = string;",
    ),
    "src/ns.ts": src(
        "/** A member of a module imported only as a namespace, which is read. */",
        "export const used = 1;",
        "",
        "/** A member of that module which nothing reads. */",
        "export const unusedMember = 2;",
        "",
        "/** A type of that module which nothing reads. */",
        "export type UnusedNsType = string;",
    ),
    "src/internal.ts": src("/**", " * An export tagged internal.", " * @internal", " */", "export const INTERNAL = 1;"),
    "src/orphan.ts": src("/** An export of a file nothing imports. */", "export const ORPHAN = 1;"),
}
GENERATED = src(
    "/** A generated export the project imports. */",
    "export const GEN = 1;",
    "",
    "/** A generated export nothing imports. */",
    "export const GEN_UNUSED = 2;",
)


def tree_files() -> dict[str, str | bytes | Untracked]:
    """Write every file of the seed tree: the seed projects, each seed in its own file or project.

    Returns:
        Each file's repository path and what it becomes.
    """
    files: dict[str, str | bytes | Untracked] = {}
    own = {seed.local: seed.text for seed in SEEDS}
    own.update({"src/lib.ts": LIB_TEXT, ".prettierignore": "src/prettierignored.ts\n"})
    files.update(project(FILES, own))
    files[f"{FILES}/.gitignore"] = "src/gitignored.ts\n"
    for seed in TYPES:
        tsconfig = json.loads(json.dumps(BASE_TSCONFIG))
        if seed.off:
            tsconfig["compilerOptions"][seed.rule] = False
        files.update(project(seed.directory, {seed.local: seed.text}, tsconfig))
    files.update(project(EXPORTS, EXPORTS_FILES))
    files[f"{EXPORTS}/src/generated.ts"] = Untracked(GENERATED)
    files[ORPHAN] = src("/** A file under no project. */", "export const LOOSE = 1;")
    return files


def findings(run: Run, part: str, local: str) -> list[str]:
    """Collect the lines of one part that belong to one file: its own lines and the lines a header above them leads.

    A tool prints either one line per finding that names the file, or a header that is the file's path with its
    findings indented below it.

    Args:
        run: The run.
        part: The part's name.
        local: The file's path in its project, which ends the path a header names.

    Returns:
        The lines.
    """
    found: list[str] = []
    led = False
    for line in section_lines(run, part):
        if not line.startswith((" ", "\t")):
            led = line.rstrip().endswith(local)
            if local in line:
                found.append(line)
        elif led:
            found.append(line)
    return found


class TestSeedTree:
    """One launch over the valid project and every seed: each row reads its own file's findings in its own part."""

    @pytest.fixture(scope="class")
    def run(self, tmp_path_factory: pytest.TempPathFactory) -> Run:
        """Build the valid project beside every seed project, commit and launch `typescript` once.

        Args:
            tmp_path_factory: The session's temporary directory factory.

        Returns:
            The run.
        """
        repo = FixtureRepo(tmp_path_factory.mktemp("typescript-seed-tree") / "repo")
        fixtures.build_valid(repo)
        typescript_project.assert_toolchain()
        repo.seed(tree_files())
        repo.commit()
        return repo.launch(CHECK)

    def test_the_run_ends_failed_with_the_ten_parts_in_order(self, run: Run) -> None:
        """Every seed fails, the run is `failed`, and the headers are the ten parts' in order.

        Args:
            run: The run.
        """
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(_testing.sections(run.output, CHECK)) == list(PARTS), f"parts were {run.output!r}"

    def test_the_valid_projects_files_are_in_no_finding(self, run: Run) -> None:
        """No line of any part names a file of the valid project, so no shape it holds is loosened into a finding.

        Args:
            run: The run.
        """
        names = ("clean.ts", "clean.test.ts", "Card.svelte", "Card.test.ts", "system.spec.ts", "vitest.config.ts")
        named = [
            line for line in run.output.splitlines() if SRC in line or any(f"src/{name}" in line for name in names)
        ]

        assert named == [], f"the valid project's files were reported: {named!r}"

    @pytest.mark.parametrize("seed", SEEDS, ids=lambda seed: f"{seed.rule}-{seed.unit}")
    def test_a_seed_is_reported_with_its_marker_in_its_own_part_and_in_no_other(self, run: Run, seed: Seed) -> None:
        """The seed's file has a line holding its marker in its part (none for a neighbour), and no other part names it.

        Args:
            run: The run.
            seed: The seed.
        """
        found = findings(run, seed.part, seed.local)
        holding = [line for line in found if seed.marker in line]
        elsewhere = [
            part for part in PARTS[3:] if part not in (seed.part, *seed.also) and findings(run, part, seed.local)
        ]

        if seed.fails:
            assert holding, f"{seed.part} held no {seed.marker!r} line for {seed.local}:\n{run.output}"
            if seed.finding is not None:
                kept = [json.loads(re.sub(r"^\d+ ", "", line, count=1)) for line in found]
                assert kept == [seed.finding], f"{seed.part} held {kept!r} for {seed.local}"
        else:
            assert holding == [], f"{seed.part} reported {seed.local}: {holding!r}"
        assert elsewhere == [], f"{seed.local} was also named in {elsewhere!r}"

    @pytest.mark.parametrize("seed", TYPES, ids=lambda seed: seed.rule)
    def test_a_type_seed_fails_types_with_its_diagnostic_in_its_own_project_only(
        self, run: Run, seed: TypeSeed
    ) -> None:
        """The project whose code breaks one option has an error of its code under its file in `types` and nowhere else.

        Args:
            run: The run.
            seed: The seed.
        """
        found = [line for line in findings(run, "types", seed.local) if f"error {seed.code}" in line]
        elsewhere = [part for part in TYPE_ELSEWHERE if findings(run, part, seed.local)]

        if seed.fails:
            assert found, f"types held no {seed.code} line for {seed.local}:\n{run.output}"
        else:
            assert found == [], f"types reported {seed.local}: {found!r}"
        assert elsewhere == [], f"{seed.local} was also named in {elsewhere!r}"

    def test_a_ts_file_under_no_project_fails_lint_naming_it(self, run: Run) -> None:
        """A tracked `.ts` with no `package.json` above it is named under `lint`, whole.

        Args:
            run: The run.
        """
        assert f"{ORPHAN}: not in a TypeScript project" in section_lines(run, "lint"), f"lint was:\n{run.output}"

    def test_an_undecodable_component_fails_utf_8_with_its_line_whole(self, run: Run) -> None:
        """The `.svelte` whose bytes are not UTF-8 prints its line, whole, under `utf-8` only.

        Args:
            run: The run.
        """
        line = f"{UNDECODABLE.path}: not UTF-8 (LANG-10)"

        assert line in section_lines(run, "utf-8"), f"utf-8 was:\n{run.output}"

    def test_a_121_character_line_fails_line_length_with_its_line_whole(self, run: Run) -> None:
        """The comment of 121 characters prints `<path>:<line>: longer than 120 characters (LANG-7)`, whole.

        Args:
            run: The run.
        """
        line = f"{LONG_LINE.path}:{at(LONG_LINE_TEXT, 'aaaa')}: longer than 120 characters (LANG-7)"

        assert line in section_lines(run, "line length"), f"line length was:\n{run.output}"

    @pytest.mark.parametrize(
        ("path", "needle", "name"),
        [
            pytest.param("src/consts.ts", "UNUSED", "UNUSED", id="an-unused-exported-constant"),
            pytest.param("src/consts.ts", "type Unused", "Unused", id="an-unused-exported-type"),
            pytest.param("src/ns.ts", "unusedMember", "unusedMember", id="an-unused-member-of-a-namespace-import"),
            pytest.param("src/ns.ts", "UnusedNsType", "UnusedNsType", id="an-unused-type-of-a-namespace-import"),
            pytest.param("src/internal.ts", "INTERNAL", "INTERNAL", id="an-internal-export"),
        ],
    )
    def test_an_export_nothing_uses_fails_exports_with_its_file_line_and_name_whole(
        self, run: Run, path: str, needle: str, name: str
    ) -> None:
        """Each unused export prints `<file>:<line>: <name> is exported and no other module uses it`.

        Args:
            run: The run.
            path: The file in the project.
            needle: What the export's line holds.
            name: The export's name.
        """
        line = f"{EXPORTS}/{path}:{at(EXPORTS_FILES[path], needle)}: {name} is exported and no other module uses it"

        assert line in section_lines(run, "exports"), f"exports was:\n{run.output}"

    def test_an_unimported_file_is_not_reported_under_exports(self, run: Run) -> None:
        """A file nothing imports holds no export use, which is `typescript_coverage`'s: no line names it.

        Args:
            run: The run.
        """
        named = [line for line in section_lines(run, "exports") if "orphan.ts" in line]

        assert named == [], f"exports named a file it does not judge: {named!r}"

    def test_a_finding_in_an_untracked_generated_file_is_not_counted(self, run: Run) -> None:
        """A generated file the project imports and git does not track is not the repository's: no line names it.

        Args:
            run: The run.
        """
        named = [line for line in section_lines(run, "exports") if "generated.ts" in line]

        assert named == [], f"exports counted a finding in an untracked file: {named!r}"


INSPECT_COMPONENT = src(
    COMPONENT,
    '<script lang="ts">',
    "  const label = $state('x');",
    "  $inspect(label);",
    "</script>",
    "",
    "<p>{label}</p>",
)


class TestOwnLaunches:
    """Rows that change the environment, a repository file or the tracked set: each its own launch."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid project, which each case then changes.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        typescript_project.assert_toolchain()
        self.repo.commit()

    def launch(self, files: dict[str, str | bytes | None], **env: str) -> Run:
        """Seed the files over the valid project, commit and launch `typescript`.

        Args:
            files: The files to write, or None to remove.
            **env: Variables set over the repository's environment.

        Returns:
            The run.
        """
        self.repo.seed(files)
        self.repo.commit()
        return self.repo.launch(CHECK, **env)

    def test_the_valid_project_passes_with_every_part_run_and_no_finding_naming_its_files(self) -> None:
        """The shared project: `passed`, the ten parts in order, and no line naming any of its files."""
        run = self.repo.launch(CHECK)

        named = [line for line in run.output.splitlines() if SRC in line]
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(_testing.sections(run.output, CHECK)) == list(PARTS), f"parts were {run.output!r}"
        assert named == [], f"a line named the valid project's files: {named!r}"

    def test_a_warning_alone_fails_lint_because_warnings_are_counted(self) -> None:
        """`--max-warnings 0`: `$inspect`, which `svelte/no-inspect` warns of and nothing else reports, fails the run."""
        run = self.launch({f"{SRC}/src/atinspect.svelte": INSPECT_COMPONENT})

        printed = [part for part in ("types", "svelte", "line length", "utf-8", "exports") if section_lines(run, part)]
        expected = "  4:3  warning  Do not use $inspect directive  svelte/no-inspect"
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert printed == [], f"parts that printed: {printed!r}"
        assert [line for line in section_lines(run, "format") if "[warn]" in line] == [], f"format was:\n{run.output}"
        assert expected in section_lines(run, "lint"), f"lint was:\n{run.output}"

    @pytest.mark.parametrize(("path", "text", "line"), TOOLCHAIN_ROWS)
    def test_a_second_node_pin_fails_toolchain_naming_the_file_the_name_and_the_value(
        self, path: str, text: str, line: str
    ) -> None:
        """Each reader of a second pin, through its one wiring row, prints the pin's line whole and nothing else.

        Args:
            path: The file that holds the second pin.
            text: Its text.
            line: The one line `toolchain` prints.
        """
        run = self.launch({path: text})

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "toolchain") == [line], f"toolchain was {section_lines(run, 'toolchain')!r}"

    def test_no_root_pin_fails_toolchain_naming_the_backend_it_looked_for(self) -> None:
        """With no root mise file `toolchain` prints the no-pin line, naming `core:node`."""
        self.repo.remove("mise.toml")

        run = self.repo.launch(CHECK)

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "toolchain") == [NO_PIN_LINE], f"toolchain was {section_lines(run, 'toolchain')!r}"

    def test_a_root_prettier_configuration_of_another_width_fails_floor_while_format_passes_a_longer_line(self) -> None:
        """`floor` fails the root file, and `format` judges by the shipped floor: a 100-character line passes it."""
        root = json.loads((self.repo.root / ".prettierrc.json").read_text(encoding="utf-8"))

        run = self.launch({".prettierrc.json": json.dumps({**root, "printWidth": 80}), HUNDRED: HUNDRED_TEXT})

        formatted = [line for line in section_lines(run, "format") if "hundred" in line]
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert section_lines(run, "floor") == [".prettierrc.json: differs from the shipped Prettier floor"], (
            f"floor was {section_lines(run, 'floor')!r}"
        )
        assert formatted == [], f"format named the 100-character line: {formatted!r}"

    def test_a_lock_out_of_step_with_package_json_is_not_judged_and_no_later_part_prints(self) -> None:
        """`npm ci` of a `package.json` the lock does not match fails: `install` ends the check, with npm's status."""
        package = json.loads((self.repo.root / typescript_project.PACKAGE_JSON).read_text(encoding="utf-8"))
        package["devDependencies"]["left-pad"] = "1.3.0"

        run = self.launch({typescript_project.PACKAGE_JSON: json.dumps(package, indent=2) + "\n"})

        last = section_lines(run, "install")[-1:]
        assert run.verdict == "not judged", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert [bool(re.fullmatch(r"not judged: npm ci exited [1-9][0-9]*", line)) for line in last] == [True], (
            f"the last install line was {last!r}"
        )
        assert list(_testing.sections(run.output, CHECK)) == ["toolchain", "floor", "install"], (
            f"parts were {run.output!r}"
        )

    def test_an_editorconfig_with_another_indent_changes_nothing(self) -> None:
        """`--no-editorconfig`: a root `.editorconfig` asking for four-space indents leaves the project passing."""
        run = self.launch({".editorconfig": "root = true\n\n[*]\nindent_style = space\nindent_size = 4\n"})

        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    def test_a_repository_eslint_config_disabling_a_rule_leaves_its_seed_reported(self) -> None:
        """The repository's own `eslint.config.js` governs nothing under `--no-config-lookup -c`: the finding stays."""
        off = "export default [{ rules: { '@typescript-eslint/array-type': 'off' } }];\n"
        seed = f"{SRC}/src/arraytype.ts"

        run = self.launch(
            {
                seed: "const names: Array<string> = [];\nvoid names;\n",
                "eslint.config.js": off,
                f"{SRC}/eslint.config.js": off,
            }
        )

        found = [line for line in section_lines(run, "lint") if "@typescript-eslint/array-type" in line]
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert found, f"lint held no array-type finding:\n{run.output}"

    def test_a_project_knip_json_ignoring_a_file_leaves_both_its_findings_reported(self) -> None:
        """`--config` the shipped file: a project `knip.json` ignoring the seed's file hides neither export finding."""
        files: dict[str, str | bytes | None] = dict(
            project(EXPORTS_SEED_DIRECTORY, {"src/unused.ts": EXPORTS_SEED_TEXT, "src/index.ts": EXPORTS_SEED_ENTRY})
        )
        files[f"{EXPORTS_SEED_DIRECTORY}/knip.json"] = json.dumps({"ignore": ["src/unused.ts"]})

        run = self.launch(files)

        expected = [
            f"{EXPORTS_SEED}:{at(EXPORTS_SEED_TEXT, 'UNUSED')}: UNUSED is exported and no other module uses it",
            f"{EXPORTS_SEED}:{at(EXPORTS_SEED_TEXT, 'Unused')}: Unused is exported and no other module uses it",
        ]
        reported = [line for line in section_lines(run, "exports") if line in expected]
        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert reported == expected, f"exports was {section_lines(run, 'exports')!r}"


class TestStatusTable:
    """A tool's error status is not judged, never a pass: the tool's answer is mocked, everything else real."""

    @pytest.mark.parametrize(
        ("package", "status", "stdout", "stderr", "line"),
        [
            pytest.param("eslint", 2, "", "", f"not judged: {SRC}: eslint exited 2", id="eslint-exits-2"),
            pytest.param("@typescript/native", 1, "", "", f"not judged: {SRC}: tsc exited 1", id="tsc-exits-1"),
            pytest.param("prettier", 2, "", "", f"not judged: {SRC}: prettier exited 2", id="prettier-exits-2"),
            pytest.param(
                "prettier",
                2,
                "",
                "[error] outside/other.ts: SyntaxError: Unexpected token (1:1)\n",
                f"not judged: {SRC}: prettier exited 2",
                id="prettier-exits-2-naming-a-file-outside-the-set",
            ),
            pytest.param(
                "svelte-check",
                1,
                "1 START\n",
                "",
                f"not judged: {SRC}: svelte-check printed no COMPLETED line",
                id="svelte-check-prints-no-completed-line",
            ),
            pytest.param("knip", 2, "", "", f"not judged: {SRC}: knip exited 2", id="knip-exits-2"),
            pytest.param(
                "knip",
                1,
                "this is not a report",
                "",
                f"not judged: {SRC}: knip printed a report that does not parse",
                id="knip-exits-1-with-a-report-that-does-not-parse",
            ),
        ],
    )
    def test_a_tool_status_that_is_no_verdict_of_the_tool_makes_the_check_not_judged_naming_it(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        package: str,
        status: int,
        stdout: str,
        stderr: str,
        line: str,
    ) -> None:
        """One tool's call over the valid project answers a status: the check ends not judged with the tool's line.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor, since npm streams its output.
            package: The npm package that holds the tool's entry file.
            status: The status the tool answers.
            stdout: What the tool prints.
            stderr: What the tool prints on standard error.
            line: The one line the part prints for it.
        """
        repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(repo)
        typescript_project.assert_toolchain()
        repo.commit()
        monkeypatch.chdir(repo.root)
        _testing.set_environ(monkeypatch, repo.env)
        real = cast("Callable[..., subprocess.CompletedProcess[str]]", subprocess.run)

        def answer(args: list[str], **kwargs: object) -> subprocess.CompletedProcess[str]:
            """Answer the status for the one tool under test; pass every other call through.

            Args:
                args: The command.
                **kwargs: The call's keyword arguments.

            Returns:
                The completed process.
            """
            if len(args) > 1 and f"node_modules/{package}/" in str(args[1]):
                return subprocess.CompletedProcess(args, status, stdout, stderr)
            return real(args, **kwargs)

        monkeypatch.setattr(subprocess, "run", answer)

        verdict = check.main()

        printed = capfd.readouterr().out.splitlines()
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}; output:\n{printed}"
        assert line in printed, f"standard output was {printed}"


class TestWiring(wiring.NothingToJudge, wiring.ToolchainWiring):
    """The shapes every TypeScript check carries, instantiated for `typescript`.

    Attributes:
        CHECK: The check's name.
        PARTS: The check's parts, in the order its output prints them.
        PRINTED: The sections a run with an unreadable mise file prints.
        NOTHING_LINE: The line printed with nothing to judge, none for this check.
        build_valid: The check's builder of its valid repository.
    """

    CHECK = CHECK
    PARTS = PARTS
    PRINTED = ("toolchain", "floor", "install")
    NOTHING_LINE = None
    build_valid = staticmethod(fixtures.build_valid)
