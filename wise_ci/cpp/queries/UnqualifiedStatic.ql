/**
 * @name Static member referred to without its class name
 * @description F´ style guide: refer to a static member through its enclosing class's name.
 * @kind problem
 * @id wise-ci/fprime/unqualified-static
 * @problem.severity warning
 * @tags external/fprime/style-guide
 */

import cpp

from Expr access, Declaration member
where
  (
    member = access.(VariableAccess).getTarget().(MemberVariable) and member.(MemberVariable).isStatic()
    or
    member = access.(FunctionCall).getTarget().(MemberFunction) and member.(MemberFunction).isStatic()
  ) and
  not exists(access.(VariableAccess).getQualifier()) and
  not exists(access.(FunctionCall).getQualifier()) and
  not exists(NameQualifier q | q.getQualifiedElement() = access) and
  not access.isCompilerGenerated() and
  not access.isInMacroExpansion()
select access, member.getName() + " is a static member referred to without its class name."
