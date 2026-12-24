/**
 * @name System numerical typedef away from an external interface
 * @description A declaration whose type is a numerical typedef from outside the repository, other than an exact-width
 *              <cstdint> type, that no external declaration forces (F´ CPP-3).
 * @kind problem
 * @id wise-ci/fprime/system-typedef
 * @problem.severity warning
 * @tags external/fprime/cpp-3
 */

import cpp

predicate external(Element e) { not exists(e.getFile().getRelativePath()) }

predicate exactWidth(TypedefType t) {
  t.getName() = ["int8_t", "int16_t", "int32_t", "int64_t", "uint8_t", "uint16_t", "uint32_t", "uint64_t"]
}

/** The typedef a declared type names, through cv-qualifiers, references, pointers and arrays. */
TypedefType named(Type t) {
  result = t and external(t) and not exactWidth(t) and t.getUnderlyingType() instanceof ArithmeticType
  or
  result = named(t.(SpecifiedType).getBaseType())
  or
  result = named(t.(DerivedType).getBaseType())
}

/** A function whose signature an external declaration fixes: it overrides one, or is passed to an external call. */
predicate forced(Function f) {
  exists(MemberFunction base | f.(MemberFunction).overrides+(base) and external(base))
  or
  exists(FunctionCall c, FunctionAccess a | external(c.getTarget()) and a = c.getAnArgument() and a.getTarget() = f)
}

from Declaration d, TypedefType t
where
  exists(d.getFile().getRelativePath()) and
  (
    t = named(d.(Variable).getType()) and
    not (d instanceof Parameter and forced(d.(Parameter).getFunction()))
    or
    t = named(d.(Function).getType()) and not forced(d)
  )
select d, d.getName() + " is declared with " + t.getName() + ", not an F´ fixed-size type."
