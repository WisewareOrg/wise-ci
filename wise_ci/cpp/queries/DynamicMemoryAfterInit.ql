/**
 * @name Dynamic memory after initialization
 * @description new, delete or a malloc-family call reachable from an F´ handler (F´ CPP-1).
 * @kind problem
 * @id wise-ci/fprime/dynamic-memory-after-init
 * @problem.severity warning
 * @tags external/fprime/cpp-1
 */

import cpp

/** A handler: an override of a virtual member of a class whose name ends `ComponentBase`, other than `preamble`, a constructor or a destructor. */
predicate handler(MemberFunction f) {
  exists(MemberFunction base |
    f.overrides+(base) and base.getDeclaringType().getName().matches("%ComponentBase")
  ) and
  not f.getName() = "preamble" and
  not f instanceof Constructor and
  not f instanceof Destructor
}

/** An allocation or release, direct or by name. */
predicate allocates(Expr e) {
  e instanceof NewOrNewArrayExpr or
  e instanceof DeleteOrDeleteArrayExpr or
  e.(FunctionCall).getTarget().getName() =
    ["malloc", "calloc", "realloc", "free", "operator new", "operator new[]", "operator delete",
        "operator delete[]", "aligned_alloc", "posix_memalign"]
}

predicate reachesAllocation(Function f) {
  exists(Expr e | allocates(e) and e.getEnclosingFunction() = f)
  or
  exists(FunctionCall c | c.getEnclosingFunction() = f and reachesAllocation(c.getTarget()))
}

predicate afterInit(Function f) {
  handler(f)
  or
  exists(Function caller | afterInit(caller) and caller.calls(f))
}

from Expr e, Function f
where
  afterInit(f) and
  e.getEnclosingFunction() = f and
  (allocates(e) or reachesAllocation(e.(FunctionCall).getTarget()))
select e, "Dynamic memory after initialization: reached from a handler through " + f.getQualifiedName() + "."
