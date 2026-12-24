"""Specifies `cpp`: the C and C++ sources are formatted, compiled warning-free, documented, plain and recorded.

The parts run in the order `toolchain`, `floor`, `format`, `warnings`, `docs`, `line length`, `utf-8`, `pragmas`,
`tidy`, `fpp`, `undefined`, each under a `cpp: <name>` header. The seed tree holds every seed that changes one file,
each with its own database entry, and is launched once after the project's own prepare has written the database; a row
that changes the environment, the declarations or the tracked set at the root has its own launch. Each row asserts its
marker under its own file and line, in its own part; a flight seed that another part also reports for its own reason
is asserted in the part the row names alone.
"""

import json
import shutil
import subprocess
import tomllib
from pathlib import Path
from typing import NamedTuple

import pytest

from wise_ci import _testing, _text
from wise_ci._runner import Verdict
from wise_ci._sarif import Review, SarifError, Scope
from wise_ci._testing import cpp_project, wiring
from wise_ci._testing.repo import FixtureRepo, Run, render_toml
from wise_ci.cpp import check, fixtures

CHECK = "cpp"
PARTS = (
    "toolchain",
    "floor",
    "format",
    "warnings",
    "docs",
    "line length",
    "utf-8",
    "pragmas",
    "tidy",
    "fpp",
    "undefined",
)
GROUND = cpp_project.DIRECTORY
DATABASE = cpp_project.DATABASE
SEEDS = f"{GROUND}/seeds"
FLIGHT = f"{GROUND}/fprime/Seeds"
STD17 = ("-std=c++17",)
STD14 = ("-std=c++14",)
FLIGHT_ARGS = ("-I{root}/" + f"{GROUND}/fprime", "-std=c++14")
RECORD = "-- the reason is stated here"
NOT_JUDGED = "not judged: "
UNDOCUMENTED = " is undocumented (CXX-5)"
LOCATIONLESS_CAPTURE = (
    Path(__file__).resolve().parent.parent / "_testing" / "captures" / "cpp" / "gcc-locationless-warning.sarif"
)
LOCATIONLESS_MESSAGE = "command-line option '[-fno-rtti](https://gcc.gnu.org/onlinedocs/gcc-15.2.0/gcc/C_002b_002b-Dialect-Options.html#index-fno-rtti)' is valid for C++/D/ObjC++ but not for C"


def lines(*rows: str) -> str:
    """Join rows into a file's text, one line per row, ending with a newline.

    Args:
        *rows: The file's lines.

    Returns:
        The file's text.
    """
    return "\n".join(rows) + "\n"


def header(guard: str, *rows: str) -> str:
    """Write a header of one include guard.

    Args:
        guard: The include guard's name.
        *rows: The lines inside the guard.

    Returns:
        The file's text.
    """
    return lines(f"#ifndef {guard}", f"#define {guard}", "", *rows, "", "#endif")


def flight(*rows: str) -> str:
    """Write a source built on the F´-shaped types.

    Args:
        *rows: The lines after the include.

    Returns:
        The file's text.
    """
    return lines("#include <Fw/FwTypes.hpp>", "", *rows)


def at(text: str, needle: str) -> int:
    """Find the line of a text that holds a needle.

    Args:
        text: The file's text.
        needle: What the line holds.

    Returns:
        The line's 1-based number.
    """
    return next(number for number, line in enumerate(text.splitlines(), start=1) if needle in line)


class Seed(NamedTuple):
    """One file that fails one rule, and what the failure is read as.

    Attributes:
        path: The file's path in the repository.
        text: The file's text.
        part: The part that prints the failure.
        marker: What the failure's line holds, beside the file's path and line; `""` for a failure that names only the
            file, None for a file no part names.
        needle: What the failing line holds, or `""` for a failure that names no line.
        arguments: The recorded compile's arguments before `-c`, or None for a file with no database entry.
        relative: Whether the entry is hand-written, a `command` string and a `file` relative to its directory.
        also: The other parts that name the file for a reason of their own.
    """

    path: str
    text: str
    part: str
    marker: str | None
    needle: str
    arguments: tuple[str, ...] | None = STD17
    relative: bool = False
    also: tuple[str, ...] = ()

    def identify(self) -> str:
        """Name the seed's row for a test id.

        Returns:
            The file's stem, the part and the needle.
        """
        return "-".join(
            word for word in (Path(self.path).stem, self.part, self.needle.split()[-1] if self.needle else "") if word
        )

    @property
    def line(self) -> int:
        """Find the failing line.

        Returns:
            The 1-based number of the first line holding the needle, or 0 for a failure naming no line.
        """
        return at(self.text, self.needle) if self.needle else 0


NARROW = lines("short seedConversion(int value) {", "    short narrow = value;", "    return narrow;", "}")
NARROW_HEADER = lines(
    "/** Narrow a value; its conversion is the warning. */",
    "inline short seedNarrow(int value) {",
    "    short narrow = value;",
    "    return narrow;",
    "}",
).rstrip("\n")


def user(include: str) -> str:
    """Write a source that includes one header and calls the function it declares.

    Args:
        include: The include with its brackets or quotes.

    Returns:
        The file's text.
    """
    return lines(f"#include {include}", "", "short seedUse() {", "    return seedNarrow(1);", "}")


FLIGHT_BODY = ("int seedFlightStandard() {", "    return 1;", "}")


WARNING_SEEDS = (
    Seed(
        f"{SEEDS}/unused_variable.cpp",
        lines("int seedUnusedVariable() {", "    int unused = 1;", "    return 0;", "}"),
        "warnings",
        "-Wunused-variable",
        "int unused",
    ),
    Seed(
        f"{SEEDS}/unused_parameter.cpp",
        lines("int seedUnusedParameter(int unused) {", "    return 0;", "}"),
        "warnings",
        "-Wunused-parameter",
        "int unused",
    ),
    Seed(f"{SEEDS}/conversion.cpp", NARROW, "warnings", "-Wconversion", "short narrow"),
    Seed(
        f"{SEEDS}/float_equal.cpp",
        lines("bool seedFloatEqual(double a, double b) {", "    return a == b;", "}"),
        "warnings",
        "-Wfloat-equal",
        "a == b",
    ),
    Seed(
        f"{SEEDS}/dup_cond.cpp",
        lines(
            "int seedDuplicatedCond(int a) {",
            "    if (a == 1) {",
            "        return 1;",
            "    } else if (a == 1) {",
            "        return 2;",
            "    }",
            "    return 0;",
            "}",
        ),
        "warnings",
        "-Wduplicated-cond",
        "else if",
    ),
    Seed(
        f"{SEEDS}/dup_branches.cpp",
        lines(
            "int seedDuplicatedBranches(int a) {",
            "    if (a == 1) {",
            "        return 1;",
            "    } else {",
            "        return 1;",
            "    }",
            "}",
        ),
        "warnings",
        "-Wduplicated-branches",
        "if (a",
    ),
    Seed(
        f"{SEEDS}/logical_op.cpp",
        lines("bool seedLogicalOp(int a) {", "    return a == 1 || a == 1;", "}"),
        "warnings",
        "-Wlogical-op",
        "a == 1 ||",
    ),
    Seed(
        f"{SEEDS}/vla.cpp",
        lines("int seedVla(int n) {", "    int values[n];", "    values[0] = 1;", "    return values[0];", "}"),
        "warnings",
        "-Wvla",
        "int values",
    ),
    Seed(
        f"{SEEDS}/int128.cpp",
        lines("int seedInt128() {", "    __int128 wide = 1;", "    return static_cast<int>(wide);", "}"),
        "warnings",
        "-Wpedantic",
        "__int128",
        STD14,
    ),
    Seed(
        f"{SEEDS}/recorded_off.cpp",
        NARROW,
        "warnings",
        "-Wconversion",
        "short narrow",
        ("-Wno-conversion", "-w", "-Werror", "-std=c++17"),
    ),
    Seed(
        f"{SEEDS}/depfile.cpp",
        lines("int seedDepfile() {", "    return 1;", "}"),
        "warnings",
        None,
        "",
        ("-MD", "-MF", "{root}/" + cpp_project.BUILD + "/seed.d", "-std=c++17"),
    ),
    Seed(
        f"{SEEDS}/sys/sys.hpp", header("SEEDS_SYS_HPP", NARROW_HEADER), "warnings", "-Wconversion", "short narrow", None
    ),
    Seed(
        f"{SEEDS}/uses_sys.cpp",
        user("<sys.hpp>"),
        "warnings",
        None,
        "",
        ("-isystem", "{root}/" + f"{SEEDS}/sys", "-std=c++17"),
    ),
    Seed(
        f"{SEEDS}/vendor/vendor.hpp",
        header("SEEDS_VENDOR_HPP", NARROW_HEADER),
        "warnings",
        "-Wconversion",
        "short narrow",
        None,
    ),
    Seed(
        f"{SEEDS}/uses_vendor.cpp",
        user("<vendor.hpp>"),
        "warnings",
        None,
        "",
        ("-I{root}/" + f"{SEEDS}/vendor", "-std=c++17"),
    ),
    Seed(
        f"{SEEDS}/alone.hpp",
        header("SEEDS_ALONE_HPP", NARROW_HEADER),
        "warnings",
        "-Wconversion",
        "short narrow",
        None,
    ),
    Seed(
        f"{SEEDS}/no_entry.cpp",
        lines("int seedNoEntry() {", "    return 1;", "}"),
        "warnings",
        "compile_commands.json",
        "",
        None,
    ),
    Seed(
        f"{SEEDS}/uses_loose.cpp", user("<loose.hpp>"), "warnings", None, "", ("-I{root}/" + f"{SEEDS}/loose", *STD17)
    ),
    Seed(f"{SEEDS}/no_std.cpp", lines("int seedNoStd() {", "    return 1;", "}"), "warnings", "", "", ()),
    Seed(
        f"{FLIGHT}/gnu17.cpp",
        flight(*FLIGHT_BODY),
        "warnings",
        "-std=gnu++17",
        "",
        ("-I{root}/" + f"{GROUND}/fprime", "-std=gnu++17"),
    ),
    Seed(
        f"{FLIGHT}/std17_test.cpp",
        flight(*FLIGHT_BODY),
        "warnings",
        "-std=c++17",
        "",
        ("-I{root}/" + f"{GROUND}/fprime", "-std=c++17"),
    ),
    Seed(f"{FLIGHT}/std14.cpp", flight(*FLIGHT_BODY), "warnings", None, "", FLIGHT_ARGS),
    Seed(
        f"{SEEDS}/relative.cpp",
        lines("int seedRelative() {", "    int unused = 1;", "    return 0;", "}"),
        "warnings",
        "-Wunused-variable",
        "int unused",
        STD17,
        True,
    ),
)
DTOR = flight("class Heavy {", "  public:", "    virtual int run() const { return 1; }", "    ~Heavy() {}", "};")
FLIGHT_FLAGS = (
    Seed(
        f"{FLIGHT}/old_cast.cpp",
        flight("int seedOldCast(F64 value) {", "    return (int)value;", "}"),
        "warnings",
        "-Wold-style-cast",
        "(int)",
        FLIGHT_ARGS,
    ),
    Seed(
        f"{FLIGHT}/override.cpp",
        flight(
            "class Base {",
            "  public:",
            "    virtual ~Base() = default;",
            "    virtual int value() const { return 1; }",
            "};",
            "",
            "class Derived : public Base {",
            "  public:",
            "    int value() const { return 2; }",
            "};",
        ),
        "warnings",
        "-Wsuggest-override",
        "int value() const { return 2; }",
        FLIGHT_ARGS,
    ),
    Seed(
        f"{FLIGHT}/dtor.cpp",
        DTOR,
        "warnings",
        "-Wnon-virtual-dtor",
        "class Heavy",
        FLIGHT_ARGS,
        also=("tidy",),
    ),
    Seed(
        f"{FLIGHT}/throw.cpp",
        flight(
            "int seedThrow(int value) {", "    if (value > 0) {", "        throw value;", "    }", "    return 0;", "}"
        ),
        "warnings",
        "exception handling disabled",
        "throw value",
        FLIGHT_ARGS,
    ),
    Seed(
        f"{FLIGHT}/typeid.cpp",
        lines(
            "#include <Fw/FwTypes.hpp>",
            "#include <typeinfo>",
            "",
            "const char* seedTypeid(int value) {",
            "    return typeid(value).name();",
            "}",
        ),
        "warnings",
        "typeid",
        "typeid(value)",
        FLIGHT_ARGS,
    ),
    Seed(
        f"{SEEDS}/plain_cast.cpp",
        lines("int seedPlainCast(double value) {", "    return (int)value;", "}"),
        "warnings",
        None,
        "",
    ),
)

ALONE = header(
    "SEEDS_FLIGHT_ALONE_HPP",
    "#include <Fw/FwTypes.hpp>",
    "",
    "/** Cast a reading; its cast and its name are both faults. */",
    "inline int BadName(F64 value) {",
    "    return (int)value;",
    "}",
)
BY_COMPILE = (
    Seed(
        f"{SEEDS}/plain/plain.hpp",
        header(
            "SEEDS_PLAIN_HPP",
            "/** Cast a value; its cast is outside flight code. */",
            "inline int seedCast(double value) {",
            "    return (int)value;",
            "}",
        ),
        "warnings",
        None,
        "",
        None,
    ),
    Seed(
        f"{FLIGHT}/uses_plain.cpp",
        lines(
            "#include <Fw/FwTypes.hpp>",
            "#include <plain.hpp>",
            "",
            "int seedUsesPlain() {",
            "    return seedCast(1.0);",
            "}",
        ),
        "warnings",
        None,
        "",
        ("-I{root}/" + f"{SEEDS}/plain", *FLIGHT_ARGS),
    ),
    Seed(
        f"{FLIGHT}/Alone.hpp",
        ALONE,
        "warnings",
        "-Wold-style-cast",
        "(int)",
        None,
        also=("tidy",),
    ),
    Seed(
        f"{FLIGHT}/Alone.hpp",
        ALONE,
        "tidy",
        "readability-identifier-naming",
        "BadName",
        None,
        also=("warnings",),
    ),
)


def documented(name: str, guard: str, *rows: str) -> str:
    """Write a header whose file carries its own comment, so only the rows decide what is documented.

    Args:
        name: The header's base name.
        guard: The include guard's name.
        *rows: The lines inside the guard.

    Returns:
        The file's text.
    """
    return lines("/**", f" * \\file {name}", " * A seed header.", " */") + header(guard, *rows)


DOCS_DIR = f"{SEEDS}/docs"
FUNCTION = documented("function.hpp", "SEEDS_DOCS_FUNCTION_HPP", "int seedUndocumentedFunction(int value);")
PRIVATE = documented(
    "private.hpp",
    "SEEDS_DOCS_PRIVATE_HPP",
    "/** A class with a hidden member. */",
    "class SeedPrivate {",
    "  private:",
    "    int m_hidden;",
    "};",
)
TWO = documented("two.hpp", "SEEDS_DOCS_TWO_HPP", "int seedFirst(int value);", "int seedSecond(int value);")
DOCS = (
    Seed(
        f"{DOCS_DIR}/function.hpp",
        FUNCTION,
        "docs",
        f"seedUndocumentedFunction{UNDOCUMENTED}",
        "seedUndocumentedFunction",
        None,
    ),
    Seed(f"{DOCS_DIR}/private.hpp", PRIVATE, "docs", f"SeedPrivate::m_hidden{UNDOCUMENTED}", "m_hidden", None),
    Seed(
        f"{DOCS_DIR}/nofile.hpp",
        header("SEEDS_DOCS_NOFILE_HPP", "int seedNoFile(int value);"),
        "docs",
        f"seedNoFile{UNDOCUMENTED}",
        "seedNoFile",
        None,
    ),
    Seed(
        f"{DOCS_DIR}/empty.hpp",
        documented("empty.hpp", "SEEDS_DOCS_EMPTY_HPP", "class SeedEmpty {};"),
        "docs",
        f"SeedEmpty{UNDOCUMENTED}",
        "class SeedEmpty",
        None,
    ),
    Seed(
        f"{DOCS_DIR}/enumerator.hpp",
        documented(
            "enumerator.hpp",
            "SEEDS_DOCS_ENUMERATOR_HPP",
            "/** Colours. */",
            "enum SeedColor {",
            "    /** Red. */",
            "    SeedRed,",
            "    SeedGreen",
            "};",
        ),
        "docs",
        f"SeedColor::SeedGreen{UNDOCUMENTED}",
        "enum SeedColor",
        None,
    ),
    Seed(f"{DOCS_DIR}/two.hpp", TWO, "docs", f"seedFirst{UNDOCUMENTED}", "seedFirst", None),
    Seed(f"{DOCS_DIR}/two.hpp", TWO, "docs", f"seedSecond{UNDOCUMENTED}", "seedSecond", None),
    Seed(
        f"{DOCS_DIR}/param.hpp",
        documented(
            "param.hpp",
            "SEEDS_DOCS_PARAM_HPP",
            "/**",
            " * Add one.",
            " * \\param nothing Names no parameter.",
            " */",
            "int seedParam(int value);",
        ),
        "docs",
        "nothing",
        "",
        None,
    ),
    Seed(
        f"{DOCS_DIR}/extra.tcc",
        lines("/**", " * \\file extra.tcc", " * A seed header.", " */", "", "int seedTcc(int value);"),
        "docs",
        f"seedTcc{UNDOCUMENTED}",
        "seedTcc",
        None,
    ),
    Seed(
        f"{DOCS_DIR}/extra.hp",
        lines("/**", " * \\file extra.hp", " * A seed header.", " */", "", "int seedHp(int value);"),
        "docs",
        f"seedHp{UNDOCUMENTED}",
        "seedHp",
        None,
    ),
)

COLUMNS = lines(
    "int seedColumns(long long first, long long second, long long third, long long fourth,",
    "                long long fifth);",
)
FORMAT = (
    Seed(f"{SEEDS}/indent.cpp", lines("int seedIndent() {", "  return 1;", "}"), "format", "", ""),
    Seed(f"{SEEDS}/columns.cpp", COLUMNS, "format", "", ""),
    Seed(
        f"{SEEDS}/access.cpp",
        lines("class SeedAccess {", "public:", "    int value() const { return 1; }", "};"),
        "format",
        "",
        "",
    ),
    Seed(f"{SEEDS}/eof.cpp", lines("int seedEof() {", "    return 1;", "}").rstrip("\n"), "format", "", ""),
    Seed(f"{SEEDS}/based.cpp", lines("int *seedPointer(int *p) {", "    return p;", "}"), "format", "", ""),
)
HOST_DEPFILE = f"{cpp_project.BUILD}/host.d"
HOST = Seed(
    f"{FLIGHT}/host.cpp",
    flight(*FLIGHT_BODY),
    "warnings",
    None,
    "",
    (*FLIGHT_ARGS, "-MD", "-MF", "{root}/" + HOST_DEPFILE),
)
DEEP = "/".join(["d" * 19] * 6) + "/" + "h" * 19 + ".hpp"
INCLUDER = header("SEEDS_LONG_INCLUDER_HPP", f'#include "{DEEP}"  // deep')
LINE_LENGTH = (
    Seed(
        f"{SEEDS}/long/includer.hpp", INCLUDER, "line length", "longer than 120 characters (LANG-7)", "#include", None
    ),
    Seed(
        f"{SEEDS}/long/{DEEP}",
        documented("h" * 19 + ".hpp", "SEEDS_LONG_DEEP_HPP", "/** Deep. */", "int seedDeep();"),
        "line length",
        None,
        "",
        None,
    ),
    Seed(
        f"{SEEDS}/pragma.hpp",
        header("SEEDS_PRAGMA_HPP", "#pragma once"),
        "pragmas",
        "",
        "#pragma once",
        None,
    ),
)

TIDY_FILE = lines(
    "#include <Fw/FwTypes.hpp>",
    "#include <cstddef>",
    "",
    "#define SEED_LIMIT 4",
    "",
    "namespace Svc {",
    "",
    "class Plain {",
    "  public:",
    "    int m_value;",
    "};",
    "",
    "class Other {",
    "  public:",
    "    int m_other;",
    "};",
    "",
    "class Joined : public Plain, public Other {};",
    "",
    "class Implicit {",
    "  public:",
    "    Implicit(int value);",
    "",
    "  private:",
    "    int m_value;",
    "};",
    "",
    "int* nullPointer() {",
    "    int* pointer = NULL;",
    "    return pointer;",
    "}",
    "",
    "int uninitialised() {",
    "    int value;",
    "    value = 3;",
    "    return value;",
    "}",
    "",
    "long reinterpreted(int* pointer) {",
    "    return reinterpret_cast<long>(pointer);",
    "}",
    "",
    "int* constCast(const int* pointer) {",
    "    return const_cast<int*>(pointer);",
    "}",
    "",
    "}  // namespace Svc",
)
NAMING_FILE = lines(
    "#include <Fw/FwTypes.hpp>",
    "",
    "typedef unsigned int U32;",
    "",
    "#define badMacro 1",
    "const U32 badConstant = 3;",
    "enum EnumType { VALUE_OK, valueBad };",
    "enum class ScopedType { SCOPED_OK, scopedBad };",
    "U32 BadGlobal = 2;",
    "namespace lower_ns {}",
    "class lowerClass {};",
    "struct lowerStruct {};",
    "union lowerUnion {",
    "    U32 m_first;",
    "};",
    "enum lowerEnum { LOWER_OK };",
    "typedef U32 lowerTypedef;",
    "using lowerAlias = U32;",
    "",
    "void Bad_Function() {}",
    "",
    "class Naming {",
    "  public:",
    "    static constexpr U32 badClassConstant = 4;",
    "    static U32 badClassMember;",
    "    static U32 m_Bad_ClassMember;",
    "    U32 badMember;",
    "    U32 m_Bad_Member;",
    "    void Bad_Method() {}",
    "    U32 first(U32 Bad_Param) { return Bad_Param; }",
    "    U32 second(const U32 BadConstParam) { return BadConstParam; }",
    "    U32 run() {",
    "        constexpr U32 bufSize = 4;",
    "        static U32 Bad_StaticVariable = 0;",
    "        U32 Bad_Local = bufSize + Bad_StaticVariable;",
    "        const U32 BadLocalConstant = 2;",
    "        static const U32 badStaticLocal = 1;",
    "        return Bad_Local + BadLocalConstant + badStaticLocal;",
    "    }",
    "};",
)
FLOAT_FILE = lines(
    "#include <Fw/FwTypes.hpp>",
    "",
    "template <typename T, int N>",
    "struct Matrix {",
    "    T m_data[N];",
    "};",
    "typedef Matrix<double, 3> Vector3d;",
    "typedef double Real;",
    "",
    "struct Gnc {",
    "    F64 m_ok;",
    "    double m_bad;",
    "    const F32 m_okConst = 1.0F;",
    "    long double m_badLong;",
    "    double* m_badPtr;",
    "    Vector3d m_eigenLike;",
    "    Real m_projectTypedef;",
    "    bool m_flag;",
    "    F64& okReference(F64& value) { return value; }",
    "    F64 badParameter(double value) { return value; }",
    "    F64 badLocal() {",
    "        float local = 1.0F;",
    "        return local;",
    "    }",
    "    double badReturn(F32 value) { return value; }",
    "};",
)
STATIC_FILE = flight(
    "class Counter {",
    "  public:",
    "    static int total() { return 1; }",
    "};",
    "",
    "int seedStatic(const Counter& counter) {",
    "    return counter.total();",
    "}",
)
NAMING = "readability-identifier-naming"
NAMING_ROWS = (
    "badMacro",
    "badConstant",
    "valueBad",
    "scopedBad",
    "badClassConstant",
    "badStaticLocal",
    "BadGlobal",
    "Bad_Function",
    "Bad_Method",
    "Bad_Param",
    "BadConstParam",
    "Bad_StaticVariable",
    "Bad_Local",
    "BadLocalConstant",
    "m_Bad_Member",
    "m_Bad_ClassMember",
    "badMember",
    "badClassMember",
    "lower_ns",
    "lowerClass",
    "lowerStruct",
    "lowerUnion",
    "lowerEnum",
    "lowerTypedef",
    "lowerAlias",
)
FLOAT_ROWS = (
    "double m_bad;",
    "long double m_badLong",
    "double* m_badPtr",
    "Real m_projectTypedef",
    "double value",
    "float local",
)
FLOAT_PASSING = ("F64 m_ok;", "const F32 m_okConst", "F64& okReference", "bool m_flag", "Vector3d m_eigenLike")


def tidy_seed(name: str, text: str, marker: str | None, needle: str, also: tuple[str, ...] = ()) -> Seed:
    """Write a flight seed the `tidy` part judges.

    Args:
        name: The source's base name in the flight seed directory.
        text: The file's text.
        marker: What the failing line holds, or None for a file no part names.
        needle: What the failing line holds.
        also: The other parts that name the file for a reason of their own.

    Returns:
        The seed.
    """
    return Seed(f"{FLIGHT}/{name}", text, "tidy", marker, needle, FLIGHT_ARGS, False, also)


TIDY_CHECKS = (
    ("cppcoreguidelines-macro-usage", "#define SEED_LIMIT"),
    ("fuchsia-multiple-inheritance", "class Joined"),
    ("google-explicit-constructor", "Implicit(int value)"),
    ("modernize-use-nullptr", "NULL"),
    ("cppcoreguidelines-init-variables", "int value;"),
    ("cppcoreguidelines-pro-type-reinterpret-cast", "reinterpret_cast"),
    ("cppcoreguidelines-pro-type-const-cast", "const_cast"),
)
TIDY = (
    *(tidy_seed("Tidy.cpp", TIDY_FILE, check, needle) for check, needle in TIDY_CHECKS),
    tidy_seed("dtor.cpp", DTOR, "cppcoreguidelines-virtual-class-destructor", "class Heavy", ("warnings",)),
    tidy_seed("Static.cpp", STATIC_FILE, "readability-static-accessed-through-instance", "counter.total()"),
    *(tidy_seed("Naming.cpp", NAMING_FILE, NAMING, name) for name in NAMING_ROWS),
    *(tidy_seed("Float.cpp", FLOAT_FILE, "custom-bare-float", needle) for needle in FLOAT_ROWS),
    tidy_seed("Float.cpp", FLOAT_FILE, "custom-bare-float-return", "double badReturn"),
)

NULL_BODY = ("int* seedNull() {", "    int* pointer = NULL;", "    return pointer;", "}")
CSTDDEF = ("#include <Fw/FwTypes.hpp>", "#include <cstddef>", "")
NULL_HEADER = header(
    "SEEDS_FLIGHT_NULL_HPP",
    "#include <Fw/FwTypes.hpp>",
    "#include <cstddef>",
    "",
    "/** Give a null pointer. */",
    "inline int* seedNullHeader() {",
    "    int* pointer = NULL;",
    "    return pointer;",
    "}",
)
STALE = "suppresses no finding"
TWO_RECORD = f"    int* pointer = NULL;  // NOLINT(modernize-use-nullptr,cppcoreguidelines-init-variables) {RECORD}"
STALE_ROWS = (
    tidy_seed(
        "stale.cpp",
        lines(
            "#include <Fw/FwTypes.hpp>",
            "",
            "int seedStale() {",
            f"    return 1;  // NOLINT(modernize-use-nullptr) {RECORD}",
            "}",
        ),
        f"modernize-use-nullptr {STALE}",
        "NOLINT",
    ),
    tidy_seed(
        "two.cpp",
        lines(*CSTDDEF, "int* seedTwo() {", TWO_RECORD, "    return pointer;", "}"),
        f"cppcoreguidelines-init-variables {STALE}",
        "NOLINT",
    ),
    tidy_seed(
        "unenabled.cpp",
        lines(
            "#include <Fw/FwTypes.hpp>",
            "",
            "int seedUnenabled() {",
            f"    return 1;  // NOLINT(readability-magic-numbers) {RECORD}",
            "}",
        ),
        f"readability-magic-numbers {STALE}",
        "NOLINT",
    ),
)
TIDY_MORE = (
    tidy_seed("Null.hpp", NULL_HEADER, "modernize-use-nullptr", "= NULL"),
    tidy_seed(
        "uses_null.cpp",
        lines(
            "#include <Fw/FwTypes.hpp>",
            "#include <Seeds/Null.hpp>",
            "",
            "int* seedUsesNull() {",
            "    return seedNullHeader();",
            "}",
        ),
        None,
        "",
    ),
    tidy_seed("seed_test.cpp", lines(*CSTDDEF, *NULL_BODY), None, ""),
    tidy_seed(
        "vector.cpp",
        lines(
            "#include <Fw/FwTypes.hpp>",
            "#include <vector>",
            "",
            "int seedVector() {",
            "    std::vector<int> values;",
            "    return static_cast<int>(values.size());",
            "}",
        ),
        None,
        "",
    ),
    Seed(f"{FLIGHT}/flag_dup.cpp", flight(*FLIGHT_BODY), "tidy", None, "", (*FLIGHT_ARGS, "-Wduplicated-cond")),
    Seed(
        f"{FLIGHT}/flag_conv.cpp",
        flight("short seedConv(int value) {", "    short narrow = value;", "    return narrow;", "}"),
        "warnings",
        "-Wconversion",
        "short narrow",
        (*FLIGHT_ARGS, "-Wall", "-Wextra", "-Wconversion"),
    ),
    tidy_seed(
        "nolint_ok.cpp",
        lines(
            *CSTDDEF,
            "int* seedNolintOk() {",
            f"    int* pointer = NULL;  // NOLINT(modernize-use-nullptr) {RECORD}",
            "    return pointer;",
            "}",
        ),
        None,
        "",
    ),
    tidy_seed(
        "nolint_next.cpp",
        lines(
            *CSTDDEF,
            "int* seedNolintNext() {",
            f"    // NOLINTNEXTLINE(modernize-use-nullptr) {RECORD}",
            "    int* pointer = NULL;",
            "    return pointer;",
            "}",
        ),
        None,
        "",
    ),
    tidy_seed(
        "nolint_bare.cpp",
        lines(*CSTDDEF, "int* seedNolintBare() {", "    int* pointer = NULL;  // NOLINT", "    return pointer;", "}"),
        "",
        "// NOLINT",
    ),
    *STALE_ROWS,
)

FPP_BAD = f"{SEEDS}/flat/Bad.fpp"
FPP_MOCK = f"{GROUND}/fsw/mock/Bad.fpp"
FPP_BAD_LINES = (
    f'{FPP_BAD}: component bad_module.wheel_spinner: "bad_module" is not Pascal case',
    f'{FPP_BAD}: component bad_module.wheel_spinner: "wheel_spinner" is not Pascal case',
    f"{FPP_BAD}: component bad_module.wheel_spinner is not in bad_module/wheel_spinner/",
    f'{FPP_BAD}: topology bad_module.Deployment: "bad_module" is not Pascal case',
    f"{FPP_BAD}: topology bad_module.Deployment is not in Top/",
    f'{FPP_BAD}: port bad_module.lowerPort: "bad_module" is not Pascal case',
    f'{FPP_BAD}: port bad_module.lowerPort: "lowerPort" is not Pascal case',
    f"{FPP_BAD}: port bad_module.lowerPort is not in bad_module/Ports/lowerPort/",
    f'{FPP_BAD}: type bad_module.sample_type: "bad_module" is not Pascal case',
    f'{FPP_BAD}: type bad_module.sample_type: "sample_type" is not Pascal case',
    f"{FPP_BAD}: type bad_module.sample_type is not in bad_module/Types/sample_type/",
)
FPP = (
    Seed(
        FPP_BAD,
        lines(
            "module bad_module {",
            "    port lowerPort",
            "    type sample_type",
            "    constant lower_constant = 1",
            "    state machine lower_machine",
            "    passive component wheel_spinner {",
            "    }",
            "    instance lower_instance: wheel_spinner base id 0x100",
            "    topology Deployment {",
            "        instance lower_instance",
            "    }",
            "}",
        ),
        "fpp",
        "",
        "",
        None,
    ),
    Seed(
        FPP_MOCK,
        lines("module Mock {", "    passive component lowerCase {", "    }", "}"),
        "fpp",
        None,
        "",
        None,
    ),
)

PAST_END = (
    "int seedPastEnd() {",
    "    int values[4] = {1, 2, 3, 4};",
    "    int sum = 0;",
    "    for (int i = 0; i <= 4; i++) {",
    "        sum += values[i];",
    "    }",
    "    return sum;",
    "}",
)
NULL_ON_PATH = (
    "int seedNullOnPath(const int* p) {",
    "    if (p == nullptr) {",
    "        return *p;",
    "    }",
    "    return 0;",
    "}",
)
PAST_END_FINDING = "arrayIndexOutOfBounds (CWE-788): Array 'values[4]' accessed at index 4, which is out of bounds."
NULL_FINDING = (
    "nullPointerRedundantCheck (CWE-476): Either the condition 'p==nullptr' is redundant "
    "or there is possible null pointer dereference: p."
)
UNDEFINED = (
    Seed(f"{SEEDS}/undefined/past_end.cpp", lines(*PAST_END), "undefined", PAST_END_FINDING, "values[i]"),
    Seed(f"{SEEDS}/undefined/null_on_path.cpp", lines(*NULL_ON_PATH), "undefined", NULL_FINDING, "return *p;"),
    Seed(
        f"{SEEDS}/undefined/suppressed.cpp",
        lines(*PAST_END[:4], "        // cppcheck-suppress arrayIndexOutOfBounds", *PAST_END[4:]),
        "undefined",
        PAST_END_FINDING,
        "values[i]",
    ),
    Seed(
        f"{SEEDS}/undefined/uninitialized_member.cpp",
        lines(
            "class SeedPlain {",
            "  public:",
            "    SeedPlain() {}",
            "    int get() const { return m_value; }",
            "",
            "  private:",
            "    int m_value;",
            "};",
            "int seedUsePlain() {",
            "    return 0;",
            "}",
        ),
        "undefined",
        None,
        "",
    ),
    Seed(
        f"{SEEDS}/undefined/uses_loose_defects.cpp",
        lines(
            "#include <loose_defects.hpp>",
            "",
            "int seedUseLoose() {",
            "    return seedLoosePastEnd() + seedLooseNull(nullptr);",
            "}",
        ),
        "undefined",
        None,
        "",
        ("-I{root}/" + f"{SEEDS}/loose", *STD17),
    ),
)

TREE = (
    HOST,
    *WARNING_SEEDS,
    *FORMAT,
    *FLIGHT_FLAGS,
    *BY_COMPILE,
    *DOCS,
    *LINE_LENGTH,
    *TIDY,
    *TIDY_MORE,
    *FPP,
    *UNDEFINED,
)
UNTRACKED = {
    f"{SEEDS}/loose/loose.hpp": header("SEEDS_LOOSE_HPP", NARROW_HEADER),
    f"{SEEDS}/loose/loose_defects.hpp": header(
        "SEEDS_LOOSE_DEFECTS_HPP",
        "inline int seedLoosePastEnd() {",
        *PAST_END[1:],
        "inline int seedLooseNull(const int* p) {",
        *NULL_ON_PATH[1:],
    ),
}

COMPILER = cpp_project.pin(cpp_project.COMPILER_PIN)
WORKFLOW = ".github/workflows/ci.yml"
NO_PIN = "no pin of clang, conda:clang, conda:clangxx, conda:gcc, conda:gxx, gcc in a root mise file"


def setup_step(action: str, key: str, value: str) -> str:
    """Write an Actions workflow whose one step runs a setup action with one input.

    Args:
        action: The action's name and ref.
        key: The input's key.
        value: The input's value, as the file writes it.

    Returns:
        The file's text.
    """
    return (
        f"name: ci\non: push\njobs:\n  build:\n    runs-on: ubuntu-latest\n    steps:\n      - uses: {action}\n"
        f"        with:\n          {key}: {value}\n"
    )


PRESET = '{"version": 3, "configurePresets": [{"name": "d", "cacheVariables": {"CMAKE_CXX_COMPILER": "g++"}}]}\n'
TOOLCHAIN_ROWS = [
    pytest.param(
        "mise.toml",
        f'[tools]\n"{cpp_project.COMPILER_PIN}" = "{COMPILER}"\n"conda:gcc" = "{COMPILER}"\n',
        f"mise.toml: conda:gcc {COMPILER}: a second pin",
        id="a-conda-gcc-beside-conda-gxx",
    ),
    pytest.param("Dockerfile", "FROM gcc:15.2.0\n", "Dockerfile: gcc 15.2.0: a second pin", id="a-from-gcc-line"),
    pytest.param(
        ".tool-versions", "gcc 15.2.0\n", ".tool-versions: gcc 15.2.0: a second pin", id="a-tool-versions-gcc"
    ),
    pytest.param(
        "tools/mise.toml",
        f'[tools]\n"conda:gcc" = "{COMPILER}"\n',
        f"tools/mise.toml: conda:gcc {COMPILER}: a second pin",
        id="a-compiler-pin-in-a-nested-mise-file",
    ),
    pytest.param(
        "CMakePresets.json",
        PRESET,
        "CMakePresets.json: CMAKE_CXX_COMPILER g++: a second pin",
        id="a-cmake-preset-compiler",
    ),
    pytest.param(
        WORKFLOW,
        setup_step("aminya/setup-cpp@v1", "compiler", "gcc"),
        f"{WORKFLOW}: compiler gcc: a second pin",
        id="setup-cpp-compiler",
    ),
    pytest.param(
        WORKFLOW,
        setup_step("aminya/setup-cpp@v1", "gcc", "15.2.0"),
        f"{WORKFLOW}: gcc 15.2.0: a second pin",
        id="setup-cpp-gcc",
    ),
    pytest.param(
        WORKFLOW,
        setup_step("aminya/setup-cpp@v1", "llvm", "18.1.8"),
        f"{WORKFLOW}: llvm 18.1.8: a second pin",
        id="setup-cpp-llvm",
    ),
    pytest.param(
        WORKFLOW,
        setup_step("aminya/setup-cpp@v1", "clang", "18.1.8"),
        f"{WORKFLOW}: clang 18.1.8: a second pin",
        id="setup-cpp-clang",
    ),
    pytest.param(
        WORKFLOW,
        setup_step("egor-tensin/setup-gcc@v1", "version", "15.2.0"),
        f"{WORKFLOW}: version 15.2.0: a second pin",
        id="setup-gcc-version",
    ),
]


def section_lines(run: Run, part: str) -> list[str]:
    """Read one part's lines.

    Args:
        run: The run.
        part: The part's name.

    Returns:
        The lines the part printed, none for a part that printed nothing or has no header.
    """
    return _testing.sections(run.output, CHECK).get(part, "").strip("\n").splitlines()


def lines_under(run: Run, part: str, path: str, marker: str, line: int = 0) -> list[str]:
    """Find the lines of one part that name a file's path, and its line when given, and hold a marker.

    Args:
        run: The run.
        part: The part's name.
        path: The file's repository path.
        marker: What the line holds.
        line: The 1-based line the finding is located on, or 0 for any.

    Returns:
        The matching lines.
    """
    prefix = f"{path}:{line}:" if line else f"{path}:"
    return [found for found in section_lines(run, part) if prefix in found and marker in found]


def launch_seeds(repo: FixtureRepo, seeds: tuple[Seed, ...], untracked: dict[str, str] | None = None) -> Run:
    """Track the seeds, commit, prepare, add the seeds' own entries and launch `cpp`.

    Args:
        repo: The repository holding the valid project.
        seeds: The seeds to write.
        untracked: Files written after the commit, never tracked, by path.

    Returns:
        The run.
    """
    return cpp_project.Compiled(repo).launch(
        CHECK,
        {seed.path: seed.text for seed in seeds},
        {seed.path: seed.arguments for seed in seeds if seed.arguments is not None},
        {seed.path for seed in seeds if seed.relative},
        untracked,
    )


def rewrite_cpp(repo: FixtureRepo, **keys: list[str] | None) -> None:
    """Write `wise-ci.toml` again with the given `[cpp]` keys set or dropped, every other key kept.

    Args:
        repo: The repository.
        **keys: Each `[cpp]` key and its list of strings, or None to drop it.
    """
    tables = tomllib.loads((repo.root / "wise-ci.toml").read_text(encoding="utf-8"))
    merged = {**tables["cpp"], **keys}
    tables["cpp"] = {key: value for key, value in merged.items() if value is not None}
    repo.write("wise-ci.toml", render_toml(tables))


class TestSeedTree:
    """One launch over the valid project and every seed of the tree, each with its own database entry."""

    @pytest.fixture(scope="class")
    def repo(self, tmp_path_factory: pytest.TempPathFactory) -> FixtureRepo:
        """Build the valid project, which the run then holds the seeds beside.

        Args:
            tmp_path_factory: The session's temporary directory factory.

        Returns:
            The repository.
        """
        repo = FixtureRepo(tmp_path_factory.mktemp("cpp-seeds") / "repo")
        fixtures.build_valid(repo)
        return repo

    @pytest.fixture(scope="class")
    def run(self, repo: FixtureRepo) -> Run:
        """Launch `cpp` once over the valid project and every seed.

        Args:
            repo: The repository.

        Returns:
            The run.
        """
        return launch_seeds(repo, TREE, UNTRACKED)

    def test_the_run_ends_failed_with_the_eleven_parts_in_order(self, run: Run) -> None:
        """Every seed fails, so the run is `failed`, and the headers are the eleven parts' in order.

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
        named = [
            line
            for line in run.output.splitlines()
            if line.startswith(f"{GROUND}/") and "/seeds/" not in line and not line.startswith(f"{FLIGHT}/")
        ]

        assert named == [], f"the valid project's files were reported: {named!r}"

    @pytest.mark.parametrize("seed", [seed for seed in TREE if seed.marker is not None], ids=Seed.identify)
    def test_a_seed_fails_its_part_naming_its_file_line_and_marker(self, run: Run, seed: Seed) -> None:
        """The seed's file has a line of its part at the failing line holding its marker, and no other part names it.

        Args:
            run: The run.
            seed: The seed.
        """
        found = lines_under(run, seed.part, seed.path, seed.marker or "", seed.line)
        elsewhere = [
            part
            for part, text in _testing.sections(run.output, CHECK).items()
            if part != seed.part and part not in seed.also and seed.path in text
        ]

        assert found, f"{seed.part} held no {seed.marker} line at {seed.path}:{seed.line}:\n{run.output}"
        assert elsewhere == [], f"{seed.path} was also named in {elsewhere!r}"

    @pytest.mark.parametrize("seed", [seed for seed in TREE if seed.marker is None], ids=Seed.identify)
    def test_a_seed_that_passes_is_named_by_no_part(self, run: Run, seed: Seed) -> None:
        """The flag, include and standard shapes that must pass leave no line naming the source, in any part.

        Args:
            run: The run.
            seed: The seed.
        """
        named = [line for line in run.output.splitlines() if seed.path in line]

        assert named == [], f"{seed.path} was named: {named!r}"

    def test_a_warning_in_an_untracked_header_is_named_by_no_part(self, run: Run) -> None:
        """A framework clone or fetched header is outside the population, even where a tracked source's use triggers it.

        Args:
            run: The run.
        """
        named = [line for line in run.output.splitlines() if "loose.hpp" in line]

        assert named == [], f"the untracked header was named: {named!r}"

    def test_a_defect_in_an_untracked_header_is_named_by_no_part(self, run: Run) -> None:
        """A tracked source's use of an untracked header's defects is outside the population `undefined` reads.

        Args:
            run: The run.
        """
        named = [line for line in run.output.splitlines() if "loose_defects.hpp" in line]

        assert named == [], f"the untracked header was named: {named!r}"

    def test_the_fpp_part_prints_exactly_the_eleven_lines_of_the_flat_file_in_the_tools_order(self, run: Run) -> None:
        """Seven names and four layouts, each definition's names before its layout; nothing else, mock file included.

        Args:
            run: The run.
        """
        printed = section_lines(run, "fpp")

        assert printed == list(FPP_BAD_LINES), f"fpp printed {printed!r}"

    def test_the_undefined_part_prints_exactly_the_three_findings_each_as_one_whole_line(self, run: Run) -> None:
        """The two defects and the suppressed one; the CWE-398 line, the untracked header and the valid files are none.

        Args:
            run: The run.
        """
        expected = [f"{seed.path}:{seed.line}: {seed.marker}" for seed in UNDEFINED if seed.marker is not None]

        printed = section_lines(run, "undefined")

        assert sorted(printed) == sorted(expected), f"undefined printed {printed!r}"

    def test_the_docs_part_prints_exactly_the_undocumented_declarations_each_as_one_whole_line(self, run: Run) -> None:
        """Each undocumented seed is one line of file, line and name; no other declaration, guard or namespace is.

        Args:
            run: The run.
        """
        expected = sorted({f"{seed.path}:{seed.line}: {seed.marker}" for seed in DOCS if seed.needle})
        printed = sorted(line for line in section_lines(run, "docs") if UNDOCUMENTED in line)

        assert printed == expected, f"docs printed {printed!r}; output:\n{run.output}"

    def test_the_line_length_part_prints_the_long_include_with_its_trailing_comment_as_one_whole_line(
        self, run: Run
    ) -> None:
        """The include clang-format cannot break, a word of comment after its path, is LANG-7's one finding of the tree.

        Args:
            run: The run.
        """
        path = f"{SEEDS}/long/includer.hpp"

        assert section_lines(run, "line length") == [_text.long_line(path, at(INCLUDER, "#include"))], (
            f"line length was:\n{run.output}"
        )

    def test_a_flight_header_unit_leaves_the_hosting_entrys_dependency_file_unwritten(
        self, repo: FixtureRepo, run: Run
    ) -> None:
        """The entry hosting `Alone.hpp`'s unit records `-MD -MF` in the build tree: the unit's own `-MF` wins.

        Args:
            repo: The repository.
            run: The run.
        """
        written = repo.root / HOST_DEPFILE

        assert not written.exists(), f"a recompile wrote {written}; output:\n{run.output}"

    @pytest.mark.parametrize("row", STALE_ROWS, ids=Seed.identify)
    def test_a_record_that_suppresses_nothing_prints_its_file_line_and_check_whole(self, run: Run, row: Seed) -> None:
        """The stale-record line is `<path>:<line>: <check> suppresses no finding`, the record's own line.

        Args:
            run: The run.
            row: The seed.
        """
        assert f"{row.path}:{row.line}: {row.marker}" in section_lines(run, "tidy"), f"tidy was:\n{run.output}"

    def test_a_record_naming_two_checks_names_only_the_one_that_suppresses_nothing(self, run: Run) -> None:
        """`two.cpp`'s record covers the nullptr finding, so it is stale for the other check alone.

        Args:
            run: The run.
        """
        path = f"{FLIGHT}/two.cpp"
        wrong = [line for line in section_lines(run, "tidy") if path in line and "modernize-use-nullptr" in line]

        assert wrong == [], f"the record's matched check was also named: {wrong!r}"

    @pytest.mark.parametrize("needle", FLOAT_PASSING)
    def test_a_floating_type_that_passes_is_named_by_no_tidy_finding(self, run: Run, needle: str) -> None:
        """`F64`, `const F32`, `F64&`, `bool` and a template argument draw no custom finding at their line.

        Args:
            run: The run.
            needle: What the passing line holds.
        """
        path = f"{FLIGHT}/Float.cpp"
        line = at(FLOAT_FILE, needle)

        assert lines_under(run, "tidy", path, "", line) == [], f"tidy named {path}:{line}:\n{run.output}"

    def test_a_constexpr_local_named_in_camel_back_passes_the_naming_check(self, run: Run) -> None:
        """`constexpr U32 bufSize` keeps its case: `ConstexprVariableCase` is unset, so the local-constant rule decides.

        Args:
            run: The run.
        """
        path = f"{FLIGHT}/Naming.cpp"
        line = at(NAMING_FILE, "bufSize = 4")

        assert lines_under(run, "tidy", path, "", line) == [], f"tidy named {path}:{line}:\n{run.output}"

    def test_a_recorded_dependency_file_in_the_build_tree_is_never_written(self, repo: FixtureRepo, run: Run) -> None:
        """An entry with `-MD -MF <build tree path>` leaves nothing there: the recompile writes its list elsewhere.

        Args:
            repo: The repository.
            run: The run.
        """
        written = repo.root / cpp_project.BUILD / "seed.d"

        assert not written.exists(), f"the recompile wrote {written}; output:\n{run.output}"


class TestOwnLaunches:
    """Rows that change the environment, a declaration or the tracked set: each its own launch."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Build and commit the valid project and run its prepare, which each case then changes.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(self.repo)
        cpp_project.assert_toolchain()
        self.repo.commit()
        self.project = cpp_project.Compiled(self.repo)
        self.project.prepare()
        self.directory = tmp_path

    def compiler(self, body: str) -> str:
        """Write a compiler that answers as the real one except where the body decides.

        Args:
            body: Shell lines run before the real compiler gets the arguments.

        Returns:
            The compiler's absolute path.
        """
        real = shutil.which("g++")
        assert real is not None, "g++ is not on PATH"
        path = self.directory / "compiler.sh"
        path.write_text(f'#!/bin/sh\n{body}\nexec {real} "$@"\n', encoding="utf-8")
        path.chmod(0o755)
        return str(path)

    def launch_entries(
        self,
        files: dict[str, str],
        entries: list[tuple[str, tuple[str, ...], str | None]],
        untracked: dict[str, str] | None = None,
    ) -> Run:
        """Stage the files, add each entry with the compiler it names, and launch `cpp`.

        Args:
            files: The tracked files to write, by path.
            entries: Each entry's source, its arguments and the compiler it runs, None for the real one.
            untracked: Files written after the commit, never tracked, by path.

        Returns:
            The run.
        """
        self.project.stage(files, untracked)
        made = [self.project.entry(path, arguments, compiler=compiler) for path, arguments, compiler in entries]
        self.project.extend(made)
        return self.repo.launch(CHECK)

    def test_the_valid_project_passes_with_every_part_run(self) -> None:
        """The shared project: `passed`, the eleven parts in order, and no finding naming any of its files."""
        run = self.repo.launch(CHECK)

        named = [line for line in run.output.splitlines() if line.startswith(f"{GROUND}/")]
        assert run.verdict == "passed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert list(_testing.sections(run.output, CHECK)) == list(PARTS), f"parts were {run.output!r}"
        assert named == [], f"a finding named the valid project's files: {named!r}"

    def test_a_root_clang_format_that_differs_from_the_floor_fails_floor(self) -> None:
        """A root `.clang-format` with `IndentWidth: 2` is not the shipped floor: `floor` names the file."""
        self.repo.seed(
            {".clang-format": cpp_project.FLOOR.read_text(encoding="utf-8").replace("IndentWidth: 4", "IndentWidth: 2")}
        )
        self.repo.commit()

        run = self.repo.launch(CHECK)

        assert run.verdict == "failed", f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"
        assert any(".clang-format" in line for line in section_lines(run, "floor")), f"floor was:\n{run.output}"

    def assert_verdict(self, run: Run, verdict: str) -> None:
        """Assert the run ended with a verdict.

        Args:
            run: The run.
            verdict: The expected verdict words.
        """
        assert run.verdict == verdict, f"verdict was {run.verdict!r}; output:\n{run.output}\n{run.stderr}"

    @pytest.mark.parametrize(("path", "text", "line"), TOOLCHAIN_ROWS)
    def test_a_second_compiler_pin_fails_toolchain_naming_the_file_the_name_and_the_value(
        self, path: str, text: str, line: str
    ) -> None:
        """Each reader of a second compiler pin, through its wiring row, prints the pin's line whole and nothing else.

        Args:
            path: The file that holds the second pin.
            text: Its text.
            line: The one line `toolchain` prints.
        """
        self.repo.seed({path: text})
        self.repo.run("git", "commit", "-q", "-m", "seed")

        run = self.repo.launch(CHECK)

        self.assert_verdict(run, "failed")
        assert section_lines(run, "toolchain") == [line], f"toolchain was {section_lines(run, 'toolchain')!r}"

    def test_no_root_pin_fails_toolchain_naming_the_compiler_entries_it_looked_for(self) -> None:
        """With no root mise file `toolchain` prints the no-pin line, naming the six entries sorted."""
        self.repo.remove("mise.toml")

        run = self.repo.launch(CHECK)

        self.assert_verdict(run, "failed")
        assert section_lines(run, "toolchain") == [NO_PIN], f"toolchain was {section_lines(run, 'toolchain')!r}"

    def test_a_source_formatted_to_a_nested_clang_format_still_fails_format_and_the_file_fails_floor(self) -> None:
        """The floor governs every source: the nested file's style does not, and the nested file is itself named."""
        nested = f"{SEEDS}/nested/.clang-format"
        path = f"{SEEDS}/nested/two.cpp"
        style = cpp_project.FLOOR.read_text(encoding="utf-8").replace("IndentWidth: 4", "IndentWidth: 2")

        run = self.project.launch(
            CHECK, {nested: style, path: lines("int seedTwo() {", "  return 1;", "}")}, {path: STD17}
        )

        self.assert_verdict(run, "failed")
        assert any(path in line for line in section_lines(run, "format")), f"format:\n{run.output}"
        assert any(nested in line for line in section_lines(run, "floor")), f"floor:\n{run.output}"

    def test_a_tracked_header_that_does_not_preprocess_alone_is_not_judged_naming_it(self) -> None:
        """A header including a file nowhere in the tree, in no entry's dependency list: not judged, named."""
        path = f"{FLIGHT}/Dependent.hpp"

        run = self.launch_entries({path: header("SEEDS_DEPENDENT_HPP", '#include "absent.hpp"')}, [])

        self.assert_verdict(run, "not judged")
        assert any(NOT_JUDGED in line and path in line for line in run.output.splitlines()), f"output:\n{run.output}"

    def test_a_flight_source_under_a_product_code_location_named_mock_is_flight_code_and_its_null_fails_tidy(
        self,
    ) -> None:
        """`[tests] product-code` names a `mock` directory: its F´ source is judged as flight code, not as test code."""
        path = f"{GROUND}/fprime_mock/Mock.cpp"
        text = lines(
            "#include <Fw/FwTypes.hpp>",
            "#include <cstddef>",
            "",
            "int* seedMockNull() {",
            "    int* pointer = NULL;",
            "    return pointer;",
            "}",
        )
        self.repo.declare_key("tests", "product-code", [f"{GROUND}/fprime_mock"])

        run = self.launch_entries({path: text}, [(path, FLIGHT_ARGS, None)])

        self.assert_verdict(run, "failed")
        assert lines_under(run, "tidy", path, "modernize-use-nullptr", at(text, "NULL")), f"tidy:\n{run.output}"

    def test_a_repository_doxyfile_setting_extract_private_off_governs_nothing(self) -> None:
        """The shipped settings are the only ones: a private member is still undocumented beside such a `Doxyfile`."""
        path = f"{DOCS_DIR}/private.hpp"

        run = self.project.launch(CHECK, {"Doxyfile": "EXTRACT_PRIVATE = NO\n", path: PRIVATE}, {})

        expected = f"{path}:{at(PRIVATE, 'm_hidden')}: SeedPrivate::m_hidden{UNDOCUMENTED}"
        self.assert_verdict(run, "failed")
        assert expected in section_lines(run, "docs"), f"docs was:\n{run.output}"

    def test_a_file_that_is_not_utf_8_fails_utf_8_naming_it_and_no_other_part_holds_the_marker(self) -> None:
        """A tracked source whose bytes do not decode: `utf-8` prints its line whole."""
        path = f"{SEEDS}/undecodable.cpp"

        run = self.project.launch(CHECK, {path: b"// a byte that is not UTF-8: \xff\nint seedUndecodable() {}\n"}, {})

        others = [
            part for part, text in _testing.sections(run.output, CHECK).items() if part != "utf-8" and "LANG-10" in text
        ]
        self.assert_verdict(run, "failed")
        assert section_lines(run, "utf-8") == [_text.not_utf8(path)], f"utf-8 was:\n{run.output}"
        assert others == [], f"the not-UTF-8 line was also in {others!r}"

    def test_a_repository_whose_only_file_is_not_utf_8_has_nothing_for_format_docs_or_fpp_to_read(
        self, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> None:
        """One tracked C source holding a byte that is not UTF-8, no header and no `.fpp`: the three parts run no tool.

        Args:
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor.
        """
        bare = FixtureRepo(self.directory / "bare" / "repo")
        bare.seed({"only.c": b"// a byte that is not UTF-8: \xff\nint only(void) { return 0; }\n"})
        bare.commit()
        monkeypatch.chdir(bare.root)
        _testing.set_environ(monkeypatch, bare.env)
        children = _testing.record_children(monkeypatch, run=True)

        check.main()

        parts = _testing.sections(capfd.readouterr().out, CHECK)
        started = sorted(
            {Path(child.args[0]).name for child in children} & {"clang-format", "doxygen", "fpp-locate-defs"}
        )
        assert {part: parts.get(part) for part in ("format", "docs", "fpp")} == {
            "format": "\n",
            "docs": "\n",
            "fpp": "\n",
        }, f"parts were {parts!r}"
        assert started == [], f"tools started: {started!r}"

    def test_a_repository_clang_tidy_of_no_checks_leaves_every_seed_reported(self) -> None:
        """A root `.clang-tidy` holding `Checks: "-*"` governs nothing: the shipped configuration is passed by file."""
        path = f"{FLIGHT}/Tidy.cpp"
        text = lines(*CSTDDEF, *NULL_BODY)

        run = self.project.launch(CHECK, {".clang-tidy": 'Checks: "-*"\n', path: text}, {path: FLIGHT_ARGS})

        self.assert_verdict(run, "failed")
        assert lines_under(run, "tidy", path, "modernize-use-nullptr", at(text, "NULL")), f"tidy:\n{run.output}"

    def test_a_flight_unit_gcc_compiles_and_clangs_front_end_cannot_is_not_judged_naming_it(self) -> None:
        """A GCC-only builtin: the unit compiles for `warnings`, and `tidy` names it as not judged."""
        path = f"{FLIGHT}/gcc_only.cpp"
        text = flight("int seedGccOnly() {", "    return __builtin_speculation_safe_value(1);", "}")

        run = self.project.launch(CHECK, {path: text}, {path: FLIGHT_ARGS})

        found = section_lines(run, "tidy")
        self.assert_verdict(run, "not judged")
        assert found[-1:] == [f"{NOT_JUDGED}clang-tidy exited 1: {path}"], f"tidy:\n{run.output}"
        assert len(found) > 1, f"clang-tidy's own text did not come before the line:\n{run.output}"

    def test_a_misspelt_custom_matcher_in_the_shipped_configuration_makes_tidy_not_judged_printing_clang_tidys_line(
        self, monkeypatch: pytest.MonkeyPatch, capfd: pytest.CaptureFixture[str]
    ) -> None:
        """A copy of `clang-tidy.yml` with a misspelt matcher stands in for the shipped one: its error line is printed.

        Args:
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor.
        """
        original = check.TIDY_SETTINGS.read_text(encoding="utf-8")
        configuration = self.directory / "clang-tidy.yml"
        configuration.write_text(original.replace("realFloatingPointType", "realFloatingPointTypo"), encoding="utf-8")
        assert configuration.read_text(encoding="utf-8") != original, "the shipped matcher was not found to misspell"
        monkeypatch.setattr(check, "TIDY_SETTINGS", configuration)
        monkeypatch.chdir(self.repo.root)
        _testing.set_environ(monkeypatch, self.repo.env)

        verdict = check.main()

        printed = capfd.readouterr().out
        tidy = _testing.sections(printed, CHECK).get("tidy", "").strip("\n").splitlines()
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}; output:\n{printed}"
        assert any(line.endswith("[clang-tidy-config]") for line in tidy), f"tidy:\n{printed}"

    def test_a_source_in_the_first_database_only_fails_for_the_second_naming_it_and_the_database(self) -> None:
        """Two declared databases, the second the first less one entry: the dropped source fails for the second."""
        second = f"{cpp_project.BUILD}/second.json"
        dropped = f"{GROUND}/src/clean.cpp"
        entries = json.loads((self.repo.root / DATABASE).read_text(encoding="utf-8"))
        kept = [entry for entry in entries if not str(entry["file"]).endswith(dropped)]
        assert len(kept) == len(entries) - 1, f"the entry of {dropped} was not found once in {len(entries)} entries"
        self.repo.write(second, json.dumps(kept), tracked=False)
        rewrite_cpp(self.repo, **{"compile-commands": [DATABASE, second]})

        run = self.repo.launch(CHECK)

        found = [line for line in section_lines(run, "warnings") if dropped in line and "second.json" in line]
        self.assert_verdict(run, "failed")
        assert found, f"warnings held no line naming {dropped} and second.json:\n{run.output}"

    def test_a_compile_error_in_a_tracked_file_fails_naming_it_and_its_warnings_are_still_failed(self) -> None:
        """An entry that does not compile, its error in a tracked file: failed, error and warning both located."""
        path = f"{SEEDS}/broken.cpp"
        text = lines("int seedBroken() {", "    int unused = 1;", "    return undeclared;", "}")

        run = self.launch_entries({path: text}, [(path, STD17, None)])

        self.assert_verdict(run, "failed")
        assert lines_under(run, "warnings", path, "undeclared", at(text, "undeclared")), f"warnings:\n{run.output}"
        assert lines_under(run, "warnings", path, "-Wunused-variable", at(text, "int unused")), (
            f"warnings:\n{run.output}"
        )

    def test_an_error_only_in_an_untracked_header_is_not_judged_naming_the_first_error(self) -> None:
        """A tracked source including an untracked header holding `#error`: the entry does not compile, not judged."""
        path = f"{SEEDS}/uses_broken.cpp"
        header_path = f"{SEEDS}/broken/broken.hpp"

        run = self.launch_entries(
            {path: lines("#include <broken.hpp>")},
            [(path, ("-I{root}/" + f"{SEEDS}/broken", *STD17), None)],
            {header_path: lines("#error seeded failure")},
        )

        self.assert_verdict(run, "not judged")
        assert any("seeded failure" in line for line in section_lines(run, "warnings")), f"warnings:\n{run.output}"

    def test_a_compiler_that_cannot_start_is_not_judged_naming_the_entry(self) -> None:
        """An entry whose compiler path does not exist: not judged, a line naming the entry's source and the header.

        The header beside it has that entry for its host, so it does not preprocess alone.
        """
        path = f"{SEEDS}/unstarted.cpp"
        unit_header = f"{SEEDS}/unstarted.hpp"

        run = self.launch_entries(
            {
                path: lines("int seedUnstarted() {", "    return 1;", "}"),
                unit_header: header("SEEDS_UNSTARTED_HPP", "int seedUnstartedHeader();"),
            },
            [(path, STD17, "/nonexistent/compiler/g++")],
        )

        warnings = section_lines(run, "warnings")
        self.assert_verdict(run, "not judged")
        assert any(path in line for line in warnings), f"warnings:\n{run.output}"
        assert f"{NOT_JUDGED}{unit_header}: does not preprocess alone" in warnings, f"warnings:\n{run.output}"

    def test_a_test_code_header_that_does_not_preprocess_alone_is_named_by_no_preprocessing_line(self) -> None:
        """`cppsrc/test/helper.hpp` includes a header that is absent: only a product header is preprocessed alone."""
        path = f"{GROUND}/test/helper.hpp"

        run = self.launch_entries({path: header("TEST_HELPER_HPP", '#include "absent.hpp"')}, [])

        named = [
            line for line in section_lines(run, "warnings") if path in line and "does not preprocess alone" in line
        ]
        assert named == [], f"warnings:\n{run.output}"

    def test_a_missing_database_is_not_judged_for_the_part_and_every_part_is_still_printed(self) -> None:
        """The declared database absent: `warnings` names its path as not judged and the eleven parts still print."""
        (self.repo.root / DATABASE).unlink()

        run = self.repo.launch(CHECK)

        self.assert_verdict(run, "not judged")
        assert any(NOT_JUDGED in line and DATABASE in line for line in section_lines(run, "warnings")), (
            f"warnings:\n{run.output}"
        )
        assert list(_testing.sections(run.output, CHECK)) == list(PARTS), f"parts were {run.output!r}"

    def test_no_compile_commands_key_is_not_judged_for_warnings_while_a_format_seed_is_still_reported(self) -> None:
        """Without `[cpp] compile-commands`, `warnings` prints the key's absence; `format` still fails a seed."""
        path = f"{SEEDS}/misformatted.cpp"
        self.project.stage({path: lines("int  seedMisformatted(){return 1;}")})
        rewrite_cpp(self.repo, **{"compile-commands": None})

        run = self.repo.launch(CHECK)

        self.assert_verdict(run, "not judged")
        assert section_lines(run, "warnings") == [f"{NOT_JUDGED}wise-ci.toml has no [cpp] compile-commands"], (
            f"warnings:\n{run.output}"
        )
        assert any(path in line for line in section_lines(run, "format")), f"format:\n{run.output}"

    def test_a_database_naming_no_tracked_file_makes_warnings_not_judged_naming_each_header_once(self) -> None:
        """Every entry names an untracked generated source: each tracked header, test code too, is named once, in `warnings`."""
        test_header = f"{GROUND}/test/support.h"
        self.project.keep_only_an_untracked_source({test_header: header("TEST_SUPPORT_H", "int supportValue();")})

        run = self.repo.launch(CHECK)

        expected = [
            f"{NOT_JUDGED}{path}: {cpp_project.NO_ENTRY_CAUSE}" for path in sorted([*cpp_project.HEADERS, test_header])
        ]
        assert [line for line in section_lines(run, "warnings") if cpp_project.NO_ENTRY_CAUSE in line] == expected, (
            f"warnings:\n{run.output}"
        )
        assert run.output.count(cpp_project.NO_ENTRY_CAUSE) == len(expected), f"output:\n{run.output}"

    def test_a_header_that_compiles_under_no_entry_is_not_judged_naming_it(self) -> None:
        """A tracked header holding `#error`, in no entry's dependency list: compiled alone it fails, not judged."""
        path = f"{SEEDS}/refuses.hpp"

        run = self.launch_entries({path: header("SEEDS_REFUSES_HPP", "#error seeded failure")}, [])

        self.assert_verdict(run, "not judged")
        assert any(NOT_JUDGED in line and path in line for line in section_lines(run, "warnings")), (
            f"warnings:\n{run.output}"
        )

    @pytest.mark.parametrize(
        ("capture", "verdict", "line"),
        [
            pytest.param(
                None,
                "not judged",
                "not judged: {path}: no readable SARIF report, the compiler exited 0",
                id="no-report-written",
            ),
            pytest.param(
                LOCATIONLESS_CAPTURE, "failed", "{path}: " + LOCATIONLESS_MESSAGE + " [warning]", id="locationless"
            ),
        ],
    )
    def test_a_compiler_exiting_0_judges_the_entry_by_the_report_it_wrote(
        self, capture: Path | None, verdict: str, line: str
    ) -> None:
        """No report is not judged naming the entry; GCC's report of a result with no location fails naming the entry.

        Args:
            capture: The report the compiler writes at its `sarif:file=` option, none for no report.
            verdict: The run's verdict.
            line: The one line `warnings` prints, `{path}` standing for the entry's source.
        """
        path = f"{SEEDS}/reported.cpp"
        copy = f'cp "{capture}" "${{a#*file=}}"; ' if capture is not None else ""
        wrapper = self.compiler(
            f'for a in "$@"; do case "$a" in -fdiagnostics-add-output=sarif:file=*) {copy}exit 0 ;; esac; done'
        )

        run = self.launch_entries({path: lines("int seedReported() {", "    return 1;", "}")}, [(path, STD17, wrapper)])

        self.assert_verdict(run, verdict)
        assert section_lines(run, "warnings") == [line.format(path=path)], f"warnings:\n{run.output}"

    def test_a_compiler_defining_clang_is_not_judged_since_the_warning_set_is_gccs(self) -> None:
        """A wrapper whose predefined macros hold `__clang__`: the entry is not judged, with the set's reason."""
        path = f"{SEEDS}/wrapped.cpp"
        real = shutil.which("g++")
        assert real is not None, "g++ is not on PATH"
        wrapper = self.compiler(f'case "$*" in *-dM*) {real} "$@"; echo "#define __clang__ 1"; exit 0 ;; esac')

        run = self.launch_entries({path: lines("int seedWrapped() {", "    return 1;", "}")}, [(path, STD17, wrapper)])

        self.assert_verdict(run, "not judged")
        assert any("(the standard's warning set is GCC's)" in line for line in section_lines(run, "warnings")), (
            f"warnings:\n{run.output}"
        )

    def test_a_compiler_of_another_version_than_the_pin_fails_naming_the_compiler_and_both_versions(self) -> None:
        """A compiler whose `-dumpfullversion` prints 15.3.0 against the pin: failed, naming it and both versions."""
        path = f"{SEEDS}/other_version.cpp"
        pin = cpp_project.pin(cpp_project.COMPILER_PIN)
        wrapper = self.compiler('case "$1" in -dumpfullversion) echo 15.3.0; exit 0 ;; esac')

        run = self.launch_entries(
            {path: lines("int seedOtherVersion() {", "    return 1;", "}")}, [(path, STD17, wrapper)]
        )

        found = [
            line for line in section_lines(run, "warnings") if wrapper in line and "15.3.0" in line and pin in line
        ]
        self.assert_verdict(run, "failed")
        assert found, f"warnings held no line naming {wrapper}, 15.3.0 and {pin}:\n{run.output}"


RERUN_UNIT = f"{FLIGHT}/rerun.cpp"
RERUN_TEXT = lines(
    *CSTDDEF,
    "int* seedRerun() {",
    f"    int* pointer = NULL;  // NOLINT(modernize-use-nullptr) {RECORD}",
    "    return pointer;",
    "}",
)


class TestStatusTable:
    """A tool's error status is not judged, never a pass: the tool's answer is mocked, everything else real.

    The project holds one flight unit with a record, so `tidy` reruns it to find the records that suppress nothing.
    """

    @pytest.mark.parametrize(
        ("tool", "part", "status", "arguments", "answer", "words", "consecutive", "closes"),
        [
            pytest.param(
                "clang-format", "format", 2, (), ("", ""), ("clang-format", "2"), (), False, id="clang-format-exits-2"
            ),
            pytest.param("doxygen", "docs", 2, (), ("", ""), ("doxygen", "2"), (), False, id="doxygen-exits-2"),
            pytest.param(
                "clang-tidy",
                "tidy",
                1,
                ("--vfsoverlay",),
                ("", ""),
                ("clang-tidy",),
                (f"not judged: clang-tidy exited 1: {RERUN_UNIT}",),
                False,
                id="the-stale-record-rerun-exits-1",
            ),
            pytest.param(
                "fpp-locate-defs",
                "fpp",
                1,
                (),
                ("", "first\nsecond\n"),
                ("fpp-locate-defs", "1"),
                ("not judged: fpp-locate-defs exited 1", "second"),
                False,
                id="fpp-locate-defs-exits-1-and-its-last-error-line-follows",
            ),
            pytest.param(
                "fpp-syntax",
                "fpp",
                1,
                (),
                ("", "first\nsecond\n"),
                ("fpp-syntax", "1"),
                ("not judged: fpp-syntax exited 1", "second"),
                False,
                id="fpp-syntax-exits-1-and-its-last-error-line-follows",
            ),
            pytest.param(
                "fpp-locate-defs",
                "fpp",
                1,
                (),
                ("", ""),
                ("fpp-locate-defs", "1"),
                ("not judged: fpp-locate-defs exited 1",),
                True,
                id="fpp-locate-defs-exits-1-with-no-error-line",
            ),
            pytest.param(
                "fpp-locate-defs",
                "fpp",
                0,
                (),
                ("garbage\n", ""),
                ("fpp-locate-defs", "garbage"),
                (),
                False,
                id="fpp-locate-defs-prints-a-line-of-another-shape",
            ),
            pytest.param(
                "cppcheck",
                "undefined",
                1,
                (),
                ("", ""),
                ("cppcheck", "1"),
                (f"not judged: cppcheck exited 1: {DATABASE}",),
                True,
                id="cppcheck-exits-1-and-writes-nothing",
            ),
        ],
    )
    def test_a_status_the_table_does_not_read_makes_its_part_not_judged_naming_the_tool(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
        capfd: pytest.CaptureFixture[str],
        tool: str,
        part: str,
        status: int,
        arguments: tuple[str, ...],
        answer: tuple[str, str],
        words: tuple[str, ...],
        consecutive: tuple[str, ...],
        closes: bool,
    ) -> None:
        """The tool exits as the row says (the stale-record rerun, 1): the part prints a not-judged line, no pass.

        Args:
            tmp_path: The case's temporary directory.
            monkeypatch: The case's patcher.
            capfd: Captures what the check prints, at the descriptor.
            tool: The tool whose answer is mocked.
            part: The part that runs it.
            status: The status the mocked call answers.
            arguments: A word the call to mock holds, none for every call of the tool.
            answer: The standard output and standard error the mocked call answers.
            words: What the part's not-judged line holds, lower-cased.
            consecutive: The lines the part prints consecutively, none where the tool's words are its own.
            closes: Whether the part's lines end after them, the next line being the next part's header or none.
        """
        repo = FixtureRepo(tmp_path / "repo")
        fixtures.build_valid(repo)
        compiled = cpp_project.Compiled(repo)
        compiled.stage({RERUN_UNIT: RERUN_TEXT})
        compiled.extend([compiled.entry(RERUN_UNIT, FLIGHT_ARGS)])
        monkeypatch.chdir(repo.root)
        _testing.set_environ(monkeypatch, repo.env)
        _testing.answer_one(
            monkeypatch,
            lambda args: (
                Path(str(args[0])).name == tool
                and all(any(word.startswith(argument) for word in args) for argument in arguments)
            ),
            lambda args, _real: subprocess.CompletedProcess(args, status, *answer),
        )

        verdict = check.main()

        printed = capfd.readouterr().out.splitlines()
        not_judged = [text for text in printed if text.startswith(NOT_JUDGED)]
        start = next(
            (at for at in range(len(printed)) if tuple(printed[at : at + len(consecutive)]) == consecutive), None
        )
        following = (
            printed[start + len(consecutive)] if start is not None and start + len(consecutive) < len(printed) else None
        )
        assert verdict == Verdict.NOT_JUDGED, f"verdict was {verdict!r}; output:\n{printed}"
        assert any(all(word in text.lower() for word in words) for text in not_judged), f"{part} printed {printed}"
        assert start is not None, f"{part} printed {printed}, not {consecutive}"
        assert not closes or following is None or following.startswith(f"{CHECK}: "), f"{part} printed {printed}"
        assert not any("passed" in text for text in printed), f"a pass was printed: {printed}"


class TestSarifReview:
    """`sarif_review(root, sarif)`: the hook the runner gives the analysis's SARIF, over the captured seed run."""

    @pytest.fixture(autouse=True)
    def setup(self, tmp_path: Path) -> None:
        """Make the repository of the extracted files, which a case adds to.

        Args:
            tmp_path: The case's temporary directory.
        """
        self.tmp_path = tmp_path
        self.repo = FixtureRepo(tmp_path / "repo")
        for path in fixtures.listed(fixtures.seeds(), fixtures.EXTRACTED):
            self.repo.write(path, "")

    def prepared(self, monkeypatch: pytest.MonkeyPatch, files: dict[str, str] | None = None) -> Path:
        """Build the C and C++ project, add the files, run its prepare and work from its root.

        Args:
            monkeypatch: The case's patcher.
            files: The tracked files to add to the project, by path.

        Returns:
            The repository's root.
        """
        repo = FixtureRepo(self.tmp_path / "prepared")
        fixtures.build_valid(repo)
        cpp_project.assert_toolchain()
        repo.commit()
        cpp_project.Compiled(repo).stage(files or {})
        monkeypatch.chdir(repo.root)
        _testing.set_environ(monkeypatch, repo.env)
        return repo.root

    def test_no_extracted_list_is_refused_with_no_path(self) -> None:
        """Without the `successfully-extracted-files` diagnostics every file would read as not analysed."""
        document = fixtures.without_notifications(fixtures.seeds(), fixtures.EXTRACTED)

        with pytest.raises(SarifError) as raised:
            check.sarif_review(self.repo.root, document)

        assert (raised.value.path, raised.value.cause) == (None, fixtures.NO_DIAGNOSTICS), f"raised {raised.value!r}"

    @pytest.mark.parametrize("fprime_result", [True, False], ids=["a-result-of-an-fprime-rule", "no-such-result"])
    def test_a_repository_naming_no_compile_commands_refuses_a_result_of_an_fprime_rule_and_otherwise_has_no_scope(
        self, fprime_result: bool
    ) -> None:
        """Flight code cannot be told without `[cpp] compile-commands`: an F´ result refuses, none leaves no scope.

        Args:
            fprime_result: Whether the SARIF holds a result of a `wise-ci/fprime/` rule.
        """
        self.repo.write(fixtures.LACKING, "")
        document = fixtures.seeds() if fprime_result else fixtures.without_fprime_results(fixtures.seeds())

        if fprime_result:
            with pytest.raises(SarifError) as raised:
                check.sarif_review(self.repo.root, document)
            assert (raised.value.path, raised.value.cause) == (None, fixtures.NO_COMPILE_COMMANDS), (
                f"raised {raised.value!r}"
            )
        else:
            review = check.sarif_review(self.repo.root, document)
            assert review == Review(None, (fixtures.not_extracted(fixtures.LACKING),)), f"the review was {review!r}"

    def test_over_the_prepared_builder_the_scope_is_the_fprime_prefix_and_the_builders_flight_files(
        self, monkeypatch: pytest.MonkeyPatch
    ) -> None:
        """The flight files are `deps.flight`'s over the project's compile database, which `FLIGHT_FILES` names once.

        Args:
            monkeypatch: The case's patcher.
        """
        root = self.prepared(monkeypatch)

        review = check.sarif_review(root, fixtures.seeds())

        assert review.scope == Scope(fixtures.FPRIME, cpp_project.FLIGHT_FILES), f"the review was {review!r}"

    @pytest.mark.parametrize("fprime_result", [True, False], ids=["a-result-of-an-fprime-rule", "no-such-result"])
    def test_a_header_that_does_not_preprocess_alone_refuses_a_result_of_an_fprime_rule_and_otherwise_raises_nothing(
        self, monkeypatch: pytest.MonkeyPatch, fprime_result: bool
    ) -> None:
        """Flight code cannot be told while a header fails to preprocess: an F´ result is refused, the rest is read.

        Args:
            monkeypatch: The case's patcher.
            fprime_result: Whether the SARIF holds a result of a `wise-ci/fprime/` rule.
        """
        path = f"{FLIGHT}/Dependent.hpp"
        root = self.prepared(monkeypatch, {path: header("SEEDS_DEPENDENT_HPP", '#include "absent.hpp"')})
        document = fixtures.seeds() if fprime_result else fixtures.without_fprime_results(fixtures.seeds())

        if fprime_result:
            with pytest.raises(SarifError) as raised:
                check.sarif_review(root, document)
            assert (raised.value.path, raised.value.cause) == (
                None,
                f"results of F´ rules cannot be scoped to flight code: {path}: does not preprocess alone",
            ), f"raised {raised.value!r}"
        else:
            review = check.sarif_review(root, document)
            assert isinstance(review, Review), f"the review was {review!r}"


class TestWiring(wiring.ConfigWiring, wiring.MiseWiring, wiring.NothingToJudge, wiring.ToolchainWiring):
    """The shapes every language check carries, instantiated for `cpp`.

    Attributes:
        CHECK: The check's name.
        PARTS: The check's parts, in the order its output prints them.
        NOTHING_LINE: The line printed with nothing to judge, none for this check.
        build_valid: The check's builder of its valid repository.
    """

    CHECK = CHECK
    PARTS = PARTS
    NOTHING_LINE = None
    build_valid = staticmethod(fixtures.build_valid)
