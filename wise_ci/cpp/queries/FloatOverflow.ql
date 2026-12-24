/**
 * @name Floating-point overflow
 * @description A floating-point add, subtract, multiply or divide whose operands' ranges allow a result beyond the
 *              type's largest finite value (JSF AV Rule 203).
 * @kind problem
 * @id wise-ci/cpp/float-overflow
 * @problem.severity warning
 * @tags external/jsf/av-rule-203
 */

import cpp
import semmle.code.cpp.rangeanalysis.SimpleRangeAnalysis

/** The largest finite value of `t`, for `float` and `double`. */
float largestFinite(FloatingPointType t) {
  t.getSize() = 4 and result = 3.4028234663852886 * 10.0.pow(38.0)
  or
  t.getSize() = 8 and result = 1.7976931348623157 * 10.0.pow(308.0)
}

/** The largest magnitude `e` can take. */
float largest(Expr e) { result = lowerBound(e).abs().maximum(upperBound(e).abs()) }

/** The smallest magnitude `e` can take: 0 when its range holds 0. */
float smallest(Expr e) {
  if lowerBound(e) > 0
  then result = lowerBound(e)
  else
    if upperBound(e) < 0
    then result = -upperBound(e)
    else result = 0
}

/** The largest magnitude `e`'s result can take, from its operands' ranges. */
float reach(BinaryArithmeticOperation e) {
  (e instanceof AddExpr or e instanceof SubExpr) and
  result = largest(e.getLeftOperand()) + largest(e.getRightOperand())
  or
  e instanceof MulExpr and result = largest(e.getLeftOperand()) * largest(e.getRightOperand())
  or
  e instanceof DivExpr and
  (
    if smallest(e.getRightOperand()) = 0
    then result = 1.0 / 0.0
    else result = largest(e.getLeftOperand()) / smallest(e.getRightOperand())
  )
}

from BinaryArithmeticOperation e, FloatingPointType t
where
  t = e.getUnspecifiedType() and
  reach(e) > largestFinite(t) and
  not e.isInMacroExpansion()
select e, "This " + t.getName() + " expression may overflow: its operands' ranges allow a result beyond the type's largest finite value."
