"""The valid repository `typescript` judges `passed`; never shipped."""

from wise_ci._testing.repo import FixtureRepo

LOCK = (
    '{"name": "valid", "version": "0.0.0", "lockfileVersion": 3, "requires": true,'
    ' "packages": {"": {"name": "valid", "version": "0.0.0"}}}\n'
)
TSCONFIG = (
    '{"compilerOptions": {"target": "ES2022", "module": "ESNext", "moduleResolution": "bundler", "noEmit": true},'
    ' "include": ["index.ts"]}\n'
)


def build_valid(repo: FixtureRepo) -> None:
    """Write a dependency-free TypeScript project with its lock.

    Args:
        repo: The repository to write into.
    """
    repo.write("package.json", '{"name": "valid", "version": "0.0.0", "private": true, "type": "module"}\n')
    repo.write("package-lock.json", LOCK)
    repo.write("tsconfig.json", TSCONFIG)
    repo.write(
        "index.ts",
        "/** Adds two numbers. */\nexport function add(a: number, b: number): number {\n  return a + b;\n}\n"
        "\n/** An annotation TS-11 requires on a call to a constructor. */\nexport const EPOCH: Date = new Date(0);\n"
        "\n/** An annotation TS-11 requires on an interpolated template. */\n"
        "export const SUM: string = `1 + 2 = ${String(add(1, 2))}`;\n",
    )
