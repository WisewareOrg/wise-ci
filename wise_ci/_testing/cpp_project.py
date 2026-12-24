"""The one valid C and C++ project every C and C++ check's valid repository starts from; never shipped.

`build` writes `cppsrc/`, a CMake project whose build tree is ignored, and the root `.clang-format` equal to the shipped
floor. The project has presets and `CMAKE_EXPORT_COMPILE_COMMANDS`, a `-std=` on every target, one `.c` and one `.cpp`
source, documented headers each with a file comment and include guards, an inline function a test reaches, tests
registered by plain `add_test` reaching every line and branch, a `push_back` whose throw branch is untaken and a
120-character line. It holds an F´-shaped `fprime/` directory with one flight unit built on it at `-std=c++14`, a
`test/foo_test.cpp` test unit, a binding unit including a mock `Python.h`, a template product code instantiates and one
only `foo_test.cpp` instantiates, and documentation on every compound, member and enumerator. It uses no test
framework. It declares `[environment] prepare`, `[cpp] compile-commands`, `[cpp] test`, `[cpp] junit`, the
`conda:gxx` pin and `cppsrc/system/`. `assert_toolchain` checks the machine runs what the root `mise.toml` pins.
"""

import json
import shutil
import subprocess
import tomllib
from pathlib import Path

from wise_ci._testing.repo import FixtureRepo

ROOT = Path(__file__).resolve().parents[2]
ROOT_MISE = ROOT / "mise.toml"
FLOOR = ROOT / "wise_ci" / "cpp" / "clang-format-floor.yml"
COMPILER_PIN = "conda:gxx"
CMAKE_PIN = "cmake"
DIRECTORY = "cppsrc"
SYSTEM_TESTS = f"{DIRECTORY}/system"
BUILD = f"{DIRECTORY}/build"
DATABASE = f"{BUILD}/compile_commands.json"
JUNIT = f"{BUILD}/junit.xml"
PREPARE = ["cmake", "-S", DIRECTORY, "--preset", "default"]
TEST = ["cmake", "-E", "chdir", DIRECTORY, "cmake", "--workflow", "--preset", "ci"]
LONG_LINE = ("// a comment that runs to exactly one hundred and twenty characters, which every C and C++ tool allows. " + "x" * 120)[:120]
    "// "
    + "a comment that runs to exactly one hundred and twenty characters, which every C and C++ tool allows. "
    + "x" * 9
)
FLIGHT_UNIT = f"{DIRECTORY}/fprime/Svc/Flight/Flight.cpp"
FPRIME_HEADER = f"{DIRECTORY}/fprime/Fw/FwTypes.hpp"

FILES = {
    f"{DIRECTORY}/.gitignore": "build/\n",
    f"{DIRECTORY}/CMakeLists.txt": """cmake_minimum_required(VERSION 3.25)
project(cppsrc C CXX)
set(CMAKE_EXPORT_COMPILE_COMMANDS ON)
set(CMAKE_C_STANDARD 11)
set(CMAKE_C_EXTENSIONS OFF)
set(CMAKE_CXX_STANDARD 17)
set(CMAKE_CXX_EXTENSIONS OFF)
enable_testing()
add_library(cppsrc src/clean.c src/clean.cpp binding/binding.cpp)
target_include_directories(cppsrc PUBLIC include binding)
add_library(flight fprime/Svc/Flight/Flight.cpp)
target_include_directories(flight PUBLIC fprime)
set_target_properties(flight PROPERTIES CXX_STANDARD 14 CXX_EXTENSIONS OFF)
add_executable(clean_test test/clean_test.cpp)
target_link_libraries(clean_test cppsrc flight)
add_test(NAME clean_test COMMAND clean_test)
add_executable(foo_test test/foo_test.cpp)
target_link_libraries(foo_test cppsrc)
add_test(NAME foo_test COMMAND foo_test)
""",
    f"{DIRECTORY}/CMakePresets.json": json.dumps(
        {
            "version": 6,
            "configurePresets": [
                {
                    "name": "default",
                    "binaryDir": "${sourceDir}/build",
                    "cacheVariables": {
                        "CMAKE_EXPORT_COMPILE_COMMANDS": "ON",
                        "CMAKE_BUILD_TYPE": "Debug",
                        "CMAKE_C_FLAGS": "--coverage -O0 -fkeep-inline-functions",
                        "CMAKE_CXX_FLAGS": "--coverage -O0 -fkeep-inline-functions",
                    },
                }
            ],
            "buildPresets": [{"name": "default", "configurePreset": "default"}],
            "testPresets": [
                {
                    "name": "default",
                    "configurePreset": "default",
                    "output": {"outputJUnitFile": "${sourceDir}/build/junit.xml"},
                }
            ],
            "workflowPresets": [
                {
                    "name": "ci",
                    "steps": [
                        {"type": "configure", "name": "default"},
                        {"type": "build", "name": "default"},
                        {"type": "test", "name": "default"},
                    ],
                }
            ],
        },
        indent=2,
    )
    + "\n",
    f"{DIRECTORY}/include/cppsrc/clean.h": """/**
 * \\file clean.h
 * The functions every C and C++ tool passes.
 */
#ifndef CPPSRC_CLEAN_H
#define CPPSRC_CLEAN_H

#ifdef __cplusplus
extern "C" {
#endif

/** Add two numbers. */
int clean_add(int a, int b);

#ifdef __cplusplus
}

#include <vector>

namespace cppsrc {

/** A kind of sum. */
enum class Kind {
    /** Add the values. */
    ADD,
    /** Count the values. */
    COUNT
};

/** Collects numbers and sums them. */
class Collector {
  public:
    /** Add a number to the collection. */
    void push(int value);

    /** Sum the collection by a kind. */
    int total(Kind kind) const;

    /** The twice of a number, inline so that a test reaches it from a header. */
    static int twice(int value) {
        return value * 2;
    }

  private:
    /** The numbers collected. */
    std::vector<int> m_values;
};

/** Give a value back, instantiated by product code. */
template <typename T>
T same(T value) {
    return value;
}

/** Give a value back, instantiated only by a test. */
template <typename T>
T echo(T value) {
    return value;
}

}  // namespace cppsrc
#endif

#endif
""",
    f"{DIRECTORY}/src/clean.c": '#include "cppsrc/clean.h"\n\n'
    + LONG_LINE
    + "\nint clean_add(int a, int b) {\n    return a + b;\n}\n",
    f"{DIRECTORY}/src/clean.cpp": """#include "cppsrc/clean.h"

namespace cppsrc {

void Collector::push(int value) {
    m_values.push_back(value);
}

int Collector::total(Kind kind) const {
    if (kind == Kind::COUNT) {
        return static_cast<int>(m_values.size());
    }
    int sum = 0;
    for (int value : m_values) {
        sum += value;
    }
    return sum;
}

int sameOfFour() {
    return same(4);
}

}  // namespace cppsrc
""",
    f"{DIRECTORY}/binding/Python.h": "/**\n * \\file Python.h\n * A mock of the interpreter header the binding unit includes.\n */\n#ifndef CPPSRC_MOCK_PYTHON_H\n#define CPPSRC_MOCK_PYTHON_H\n\n/** The mock interpreter's object. */\ntypedef struct PyObject PyObject;\n\n#endif\n",
    f"{DIRECTORY}/binding/binding.cpp": "#include <Python.h>\n\n/** A binding function that takes no interpreter object. */\nint bindingValue() {\n    return 3;\n}\n",
    f"{DIRECTORY}/fprime/cmake/FPrime.cmake": "# The marker of an F´ checkout.\n",
    FPRIME_HEADER: """/**
 * \\file FwTypes.hpp
 * The F´-shaped types flight code is built on.
 */
#ifndef FW_FWTYPES_HPP
#define FW_FWTYPES_HPP

/** A 64-bit floating-point number. */
typedef double F64;
/** A 32-bit floating-point number. */
typedef float F32;

#endif
""",
    f"{DIRECTORY}/fprime/Svc/Flight/Flight.hpp": """/**
 * \\file Flight.hpp
 * A flight unit built on the F´-shaped types.
 */
#ifndef SVC_FLIGHT_HPP
#define SVC_FLIGHT_HPP

#include <Fw/FwTypes.hpp>

namespace Svc {

/** Scales a reading. */
class Flight {
  public:
    /** Build with a gain. */
    explicit Flight(F64 gain);

    /** Release the unit. */
    virtual ~Flight() = default;

    /** Scale a reading by the gain. */
    F64 scale(F64 reading) const;

  private:
    /** The gain. */
    F64 m_gain;
};

}  // namespace Svc

#endif
""",
    FLIGHT_UNIT: """#include <Svc/Flight/Flight.hpp>

namespace Svc {

Flight::Flight(F64 gain) : m_gain(gain) {}

F64 Flight::scale(F64 reading) const {
    return reading * m_gain;
}

}  // namespace Svc
""",
    f"{DIRECTORY}/test/clean_test.cpp": """#include <Svc/Flight/Flight.hpp>
#include <cppsrc/clean.h>

int main() {
    cppsrc::Collector collector;
    collector.push(1);
    collector.push(2);
    const Svc::Flight flight(2.0);
    const bool allReached = clean_add(1, 2) == 3 && cppsrc::Collector::twice(2) == 4 &&
                            collector.total(cppsrc::Kind::ADD) == 3 && collector.total(cppsrc::Kind::COUNT) == 2 &&
                            cppsrc::same(1) == 1 && flight.scale(1.5) == 3.0;
    return allReached ? 0 : 1;
}
""",
    f"{DIRECTORY}/test/foo_test.cpp": """#include <cppsrc/clean.h>

int main() {
    return cppsrc::echo(0);
}
""",
    f"{SYSTEM_TESTS}/system_test.cpp": """int main() {
    return 0;
}
""",
}


def pin(tool: str) -> str:
    """Read a tool's pin from wise-ci's root `mise.toml`, never retyped.

    Args:
        tool: The tool's key, `cmake` or `conda:gxx`.

    Returns:
        The pinned version.
    """
    tools = tomllib.loads(ROOT_MISE.read_text(encoding="utf-8")).get("tools", {})
    assert tool in tools, f"wise-ci's root mise.toml pins no {tool}, which the C and C++ fixture reads"
    return str(tools[tool])


def build(repo: FixtureRepo) -> None:
    """Write the valid C and C++ project into `cppsrc/`, the root `.clang-format` and every declaration.

    Args:
        repo: The repository to write into.
    """
    repo.declare_pin(COMPILER_PIN, pin(COMPILER_PIN))
    repo.declare_system(SYSTEM_TESTS)
    repo.declare_key("environment", "prepare", PREPARE)
    repo.declare_key("cpp", "compile-commands", [DATABASE])
    repo.declare_key("cpp", "test", TEST)
    repo.declare_key("cpp", "junit", [JUNIT])
    repo.write(".clang-format", FLOOR.read_text(encoding="utf-8"))
    for path, text in FILES.items():
        repo.write(path, text)


def assert_toolchain() -> None:
    """Assert the machine runs the compiler, CMake and clang-tidy the roots pin.

    Raises:
        AssertionError: In one sentence naming the tool, the version expected and the version found.
    """
    gxx = shutil.which("g++")
    assert gxx is not None, f"g++: expected {pin(COMPILER_PIN)} from the root mise.toml, found none on PATH"
    found = subprocess.run([gxx, "-dumpfullversion"], capture_output=True, text=True, check=False).stdout.strip()
    assert found == pin(COMPILER_PIN), f"g++: expected {pin(COMPILER_PIN)} from the root mise.toml, found {found}"
    assert shutil.which("gcov") is not None or shutil.which("x86_64-conda-linux-gnu-gcov") is not None, (
        "gcov: expected beside the pinned compiler, found none on PATH"
    )
    cmake = shutil.which("cmake")
    assert cmake is not None, f"cmake: expected {pin(CMAKE_PIN)} from the root mise.toml, found none on PATH"
    version = subprocess.run([cmake, "--version"], capture_output=True, text=True, check=False).stdout.split()
    assert version[2:3] == [pin(CMAKE_PIN)], (
        f"cmake: expected {pin(CMAKE_PIN)} from the root mise.toml, found {version[2:3]}"
    )
    tidy = shutil.which("clang-tidy")
    assert tidy is not None, "clang-tidy: expected 23.1.8, found none on PATH"
    named = subprocess.run([tidy, "--version"], capture_output=True, text=True, check=False).stdout
    assert "23.1.8" in named, f"clang-tidy: expected 23.1.8, found {named.strip()!r}"
