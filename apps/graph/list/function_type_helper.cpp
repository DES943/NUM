#include "function_type_helper.h"
#include <apps/shared/poincare_helpers.h>
#include <poincare/rational.h>
#include <poincare/serialization_helper.h>
#include <poincare/symbol.h>
#include <cmath>

using namespace Poincare;

namespace Graph {
namespace FunctionTypeHelper {

namespace {

// Familles de fonctions repérées dans l'expression réduite
enum Family : uint8_t {
  Trigonometric = 1,
  Exponential = 2,
  Logarithm = 4,
  SquareRoot = 8,
  Other = 16,
};

bool DependsOnVariable(const Expression e) {
  if (e.type() == ExpressionNode::Type::Symbol) {
    return static_cast<const Symbol &>(e).isSystemSymbol();
  }
  int n = e.numberOfChildren();
  for (int i = 0; i < n; i++) {
    if (DependsOnVariable(e.childAtIndex(i))) {
      return true;
    }
  }
  return false;
}

bool IsInteger(const Expression e) {
  return e.type() == ExpressionNode::Type::Rational && static_cast<const Rational &>(e).isInteger();
}

/* Fraction rationnelle en x : constantes, x, sommes, produits et puissances
 * entières (éventuellement négatives) de fractions rationnelles. */
bool IsRational(const Expression e) {
  if (!DependsOnVariable(e)) {
    return true;
  }
  switch (e.type()) {
    case ExpressionNode::Type::Symbol:
      return true;
    case ExpressionNode::Type::Addition:
    case ExpressionNode::Type::Multiplication:
    case ExpressionNode::Type::Division:
    case ExpressionNode::Type::Subtraction:
    case ExpressionNode::Type::Opposite:
    case ExpressionNode::Type::Parenthesis: {
      int n = e.numberOfChildren();
      for (int i = 0; i < n; i++) {
        if (!IsRational(e.childAtIndex(i))) {
          return false;
        }
      }
      return true;
    }
    case ExpressionNode::Type::Power:
      return IsInteger(e.childAtIndex(1)) && IsRational(e.childAtIndex(0));
    default:
      return false;
  }
}

/* Familles des sous-expressions non rationnelles qui dépendent de x. Les
 * parties rationnelles (x, x², 1/x…) ne changent pas la famille : x + sin(x)
 * reste trigonométrique. */
uint8_t Families(const Expression e) {
  if (IsRational(e)) {
    return 0;
  }
  switch (e.type()) {
    case ExpressionNode::Type::Sine:
    case ExpressionNode::Type::Cosine:
    case ExpressionNode::Type::Tangent:
    case ExpressionNode::Type::ArcSine:
    case ExpressionNode::Type::ArcCosine:
    case ExpressionNode::Type::ArcTangent:
      return Trigonometric | Families(e.childAtIndex(0));
    case ExpressionNode::Type::NaperianLogarithm:
    case ExpressionNode::Type::Logarithm:
      return Logarithm | Families(e.childAtIndex(0));
    case ExpressionNode::Type::SquareRoot:
      return SquareRoot | Families(e.childAtIndex(0));
    case ExpressionNode::Type::Power: {
      Expression base = e.childAtIndex(0);
      Expression exponent = e.childAtIndex(1);
      if (!DependsOnVariable(base)) {
        // a^x, dont e^x
        return Exponential | Families(exponent);
      }
      if (!DependsOnVariable(exponent) && exponent.type() == ExpressionNode::Type::Rational && static_cast<Rational &>(exponent).isHalf()) {
        return SquareRoot | Families(base);
      }
      return Other;
    }
    case ExpressionNode::Type::Addition:
    case ExpressionNode::Type::Multiplication:
    case ExpressionNode::Type::Division:
    case ExpressionNode::Type::Subtraction:
    case ExpressionNode::Type::Opposite:
    case ExpressionNode::Type::Parenthesis: {
      uint8_t result = 0;
      int n = e.numberOfChildren();
      for (int i = 0; i < n; i++) {
        result |= Families(e.childAtIndex(i));
      }
      return result;
    }
    default:
      return Other;
  }
}

}

I18n::Message Message(Shared::ContinuousFunction * f, Context * context) {
  switch (f->plotType()) {
    case Shared::ContinuousFunction::PlotType::Polar:
      return I18n::Message::PolarCurveType;
    case Shared::ContinuousFunction::PlotType::Parametric:
      return I18n::Message::ParametricCurveType;
    default:
      break;
  }
  if (f->isEmpty()) {
    return I18n::Message::Default;
  }
  Expression e = f->expressionReduced(context);
  if (e.isUninitialized() || e.isUndefined()) {
    return I18n::Message::Default;
  }
  constexpr int bufferSize = CodePoint::MaxCodePointCharLength + 1;
  char unknown[bufferSize];
  SerializationHelper::CodePoint(unknown, bufferSize, UCodePointUnknown);

  int degree = e.polynomialDegree(context, unknown);
  if (degree == 0) {
    return I18n::Message::ConstantFunctionType;
  }
  if (degree == 1) {
    // Linéaire si elle s'annule en 0
    double constant = Shared::PoincareHelpers::ApproximateWithValueForSymbol<double>(e, unknown, 0.0, context);
    return constant == 0.0 ? I18n::Message::LinearFunctionType : I18n::Message::AffineFunctionType;
  }
  if (degree == 2) {
    return I18n::Message::QuadraticFunctionType;
  }
  if (degree > 2) {
    return I18n::Message::PolynomialFunctionType;
  }
  if (IsRational(e)) {
    return I18n::Message::RationalFunctionType;
  }
  switch (Families(e)) {
    case Trigonometric:
      return I18n::Message::TrigonometricFunctionType;
    case Exponential:
      return I18n::Message::ExponentialFunctionType;
    case Logarithm:
      return I18n::Message::LogarithmFunctionType;
    case SquareRoot:
      return I18n::Message::SquareRootFunctionType;
    default:
      return I18n::Message::OtherFunctionType;
  }
}

}
}
