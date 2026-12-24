/**
 * @name Instance member referred to without this->
 * @description F´ style guide: refer to an instance member through this->.
 * @kind problem
 * @id wise-ci/fprime/implicit-this
 * @problem.severity warning
 * @tags external/fprime/style-guide
 */

import cpp

from Expr access, string name
where
  (
    access instanceof ImplicitThisFieldAccess and name = access.(FieldAccess).getTarget().getName()
    or
    exists(FunctionCall c |
      c = access and
      c.getQualifier().(ThisExpr).isCompilerGenerated() and
      not c.getTarget().isStatic() and
      name = c.getTarget().getName()
    )
  ) and
  not access.isCompilerGenerated() and
  not access.isInMacroExpansion()
select access, name + " is an instance member referred to without this->."
