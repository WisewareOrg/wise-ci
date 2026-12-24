"""The valid repository `cpp` judges `passed`; never shipped."""

from wise_ci._testing.repo import FixtureRepo

_DATABASE = (
    '[{{"directory": "{root}", "command": "g++ -c flight/valid.cpp", "file": "flight/valid.cpp"}},'
    ' {{"directory": "{root}", "command": "g++ -c valid_test.cpp", "file": "valid_test.cpp"}}]\n'
)


def build_valid(repo: FixtureRepo) -> None:
    """Write a documented header, its source and its test, and the keys that build and run them.

    Args:
        repo: The repository to write into.
    """
    repo.write(
        "flight/valid.hpp",
        "/** @file valid.hpp\n *  @brief Integer addition.\n */\n#ifndef VALID_HPP\n#define VALID_HPP\n\n"
        "/** @brief Adds two integers.\n *  @param a The first addend.\n *  @param b The second addend.\n"
        " *  @return The sum.\n */\nint add(int a, int b);\n\n#endif\n",
    )
    repo.write("flight/valid.cpp", '#include "valid.hpp"\n\nint add(int a, int b) {\n    return a + b;\n}\n')
    repo.write(
        "valid_test.cpp",
        '#include <cstdlib>\n\n#include "flight/valid.hpp"\n\nint main() {\n    return add(1, 2) == 3 ? EXIT_SUCCESS : '
        "EXIT_FAILURE;\n}\n",
    )
    repo.write("compile_commands.json", _DATABASE.format(root=repo.root))
    repo.write(".git/info/exclude", "valid_test\n*.gc*\n", tracked=False)
    repo.write(
        "wise-ci.toml",
        '[cpp]\ntest = ["bash", "-c", "g++ $CXXFLAGS $LDFLAGS -o valid_test flight/valid.cpp valid_test.cpp && ./valid_test"]\n'
        'compile-commands = ["compile_commands.json"]\nflight = ["flight"]\n',
    )
