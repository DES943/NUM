#include "data_field.h"
#include <assert.h>
#include <cmath>
#include <string.h>
#include <poincare/code_point_layout.h>
#include <poincare/horizontal_layout.h>
#include <poincare/integer.h>
#include <poincare/layout_helper.h>
#include <poincare/number.h>
#include <poincare/print_float.h>
#include <poincare/vertical_offset_layout.h>

using namespace Poincare;

namespace Elements {

namespace {

/* Couleurs reprises de l'app Elements d'Epsilon : {texte, fond}. */
constexpr KDColor k_blueDark = KDColor::RGB24(0x0055bb), k_blueLight = KDColor::RGB24(0xcce3fd);
constexpr KDColor k_celadonDark = KDColor::RGB24(0x157f6d), k_celadonLight = KDColor::RGB24(0xd6fdf6);
constexpr KDColor k_grassDark = KDColor::RGB24(0x354a38), k_grassLight = KDColor::RGB24(0xc7ffc8);
constexpr KDColor k_greenDark = KDColor::RGB24(0x405937), k_greenLight = KDColor::RGB24(0xd1f5d0);
constexpr KDColor k_grayDark = KDColor::RGB24(0x5b5b5b), k_grayLight = KDColor::RGB24(0xe5e5e5);
constexpr KDColor k_orangeDark = KDColor::RGB24(0xb06f00), k_orangeLight = KDColor::RGB24(0xffe4b6);
constexpr KDColor k_pinkDark = KDColor::RGB24(0x6e3c5d), k_pinkLight = KDColor::RGB24(0xf9d1ec);
constexpr KDColor k_purpleDark = KDColor::RGB24(0x402d81), k_purpleLight = KDColor::RGB24(0xecdcfd);
constexpr KDColor k_redDark = KDColor::RGB24(0xb70000), k_redLight = KDColor::RGB24(0xffc9c9);
constexpr KDColor k_turquoiseDark = KDColor::RGB24(0x006d80), k_turquoiseLight = KDColor::RGB24(0xc9f7ff);
constexpr KDColor k_yellowDark = KDColor::RGB24(0x907a02), k_yellowLight = KDColor::RGB24(0xfff7cf);

const ColorPair k_unknownColors = {k_grayDark, k_grayLight};

ColorPair GroupColors(ElementData::Group group) {
  static const ColorPair k_colors[] = {
    {k_orangeDark, k_orangeLight},        // Alcalins
    {k_celadonDark, k_celadonLight},      // Alcalino-terreux
    {k_blueDark, k_blueLight},            // Métaux de transition
    {k_yellowDark, k_yellowLight},        // Métaux pauvres
    {k_pinkDark, k_pinkLight},            // Lanthanides
    {k_greenDark, k_greenLight},          // Actinides
    {k_turquoiseDark, k_turquoiseLight},  // Métalloïdes
    {k_redDark, k_redLight},              // Non-métaux
    {k_grassDark, k_grassLight},          // Halogènes
    {k_purpleDark, k_purpleLight},        // Gaz nobles
    {k_grayDark, k_grayLight},            // Non identifiés
  };
  return k_colors[static_cast<uint8_t>(group)];
}

ColorPair BlockColors(ElementData::Block block) {
  static const ColorPair k_colors[] = {
    {k_redDark, k_redLight},        // s
    {k_blueDark, k_blueLight},      // p
    {k_orangeDark, k_orangeLight},  // d
    {k_greenDark, k_greenLight},    // f
  };
  return k_colors[static_cast<uint8_t>(block)];
}

ColorPair MetalColors(AtomicNumber z) {
  ElementData::Group group = ElementsDataBase::Data(z).group;
  if (group == ElementData::Group::Unidentified) {
    return GroupColors(group);
  }
  if (group == ElementData::Group::Metalloid) {
    return {KDColor::RGB24(0x8c2c54), KDColor::RGB24(0xfbbbbb)};
  }
  if (!ElementsDataBase::IsMetal(z)) {
    return {k_orangeDark, k_orangeLight};
  }
  static const ColorPair k_colors[] = {
    {KDColor::RGB24(0x1f2030), KDColor::RGB24(0x48aae3)},
    {KDColor::RGB24(0x0a2124), KDColor::RGB24(0x50bbcb)},
    {KDColor::RGB24(0x171437), KDColor::RGB24(0x64dfdf)},
    {KDColor::RGB24(0x111348), KDColor::RGB24(0x72efdd)},
    {KDColor::RGB24(0x1c1e44), KDColor::RGB24(0x80ffdb)},
    {KDColor::RGB24(0x1f1f1f), KDColor::RGB24(0x80ffbf)},
  };
  return k_colors[static_cast<uint8_t>(group)];
}

// Dégradés des propriétés numériques : {min, max}
void ScaleColors(Field field, ColorPair * min, ColorPair * max) {
  switch (field) {
    case Field::Mass:
      *min = {KDColor::RGB24(0x009adb), KDColor::RGB24(0xd0e7ff)};
      *max = {KDColor::RGB24(0x011b2c), KDColor::RGB24(0x3a79ff)};
      return;
    case Field::Electronegativity:
      *min = {KDColor::RGB24(0xfa9740), KDColor::RGB24(0xfff7e9)};
      *max = {KDColor::RGB24(0x7e4d00), KDColor::RGB24(0xffa500)};
      return;
    case Field::Radius:
      *min = {KDColor::RGB24(0x1dac04), KDColor::RGB24(0xccf5b4)};
      *max = {KDColor::RGB24(0x0a4c1a), KDColor::RGB24(0x6bcc25)};
      return;
    case Field::MeltingPoint:
      *min = {KDColor::RGB24(0xa86ee3), KDColor::RGB24(0xefdfff)};
      *max = {KDColor::RGB24(0x300f45), KDColor::RGB24(0x8d1ffe)};
      return;
    case Field::BoilingPoint:
      *min = {KDColor::RGB24(0xe77f12), KDColor::RGB24(0xfde2af)};
      *max = {KDColor::RGB24(0x6c1303), KDColor::RGB24(0xf31a29)};
      return;
    default:
      // Masse volumique
      *min = {KDColor::RGB24(0x009adb), KDColor::RGB24(0xd0e7ff)};
      *max = {KDColor::RGB24(0x300f45), KDColor::RGB24(0x8d1ffe)};
      return;
  }
}

float Value(Field field, AtomicNumber z) {
  const ElementData & d = ElementsDataBase::Data(z);
  switch (field) {
    case Field::Mass: return d.molarMass;
    case Field::Electronegativity: return d.electronegativity;
    case Field::Radius: return d.radius;
    case Field::MeltingPoint: return d.meltingPoint;
    case Field::BoilingPoint: return d.boilingPoint;
    case Field::Density: return d.density;
    case Field::Affinity: return d.affinity;
    case Field::Ionization: return d.ionization;
    default:
      assert(false);
      return NAN;
  }
}

/* Police des valeurs : grande dans la fiche détaillée, petite dans le
 * bandeau. Réglée au début de DataField::ValueLayout. */
const KDFont * s_valueFont = KDFont::LargeFont;

Layout StringLayout(const char * text, const KDFont * font = nullptr) {
  return LayoutHelper::String(text, strlen(text), font != nullptr ? font : s_valueFont);
}

Layout UnknownLayout() {
  return StringLayout(I18n::translate(I18n::Message::ElementsUnknownValue));
}

Layout IntegerLayout(int value) {
  char buffer[8];
  Integer(value).serialize(buffer, sizeof(buffer));
  return StringLayout(buffer);
}

/* Nombre suivi de son unité. Si unitExponent n'est pas nul, il est écrit en
 * exposant après l'unité (ex. g/cm³). */
constexpr int k_significantDigits = 5;

Layout ValueWithUnit(float value, const char * unit, const char * unitExponent = nullptr, int significantDigits = k_significantDigits) {
  if (!std::isfinite(value)) {
    return UnknownLayout();
  }
  constexpr int k_bufferSize = 40;
  char buffer[k_bufferSize];
  int length = Number::FloatNumber(value).serialize(buffer, k_bufferSize, Preferences::PrintFloatMode::Decimal, significantDigits);
  if (unit[0] != 0 && length < k_bufferSize - 1) {
    buffer[length++] = ' ';
    strlcpy(buffer + length, unit, k_bufferSize - length);
  }
  Layout result = StringLayout(buffer);
  if (unitExponent != nullptr) {
    result = HorizontalLayout::Builder(result, VerticalOffsetLayout::Builder(StringLayout(unitExponent, KDFont::SmallFont), VerticalOffsetLayoutNode::Position::Superscript));
  }
  return result;
}

// Configuration électronique, ex. [Rn]7s¹ (algorithme repris d'Epsilon)
int MaxPopulation(int l) { return 2 * (2 * l + 1); }

void NextSubshell(int * n, int * l) {
  // Les sous-couches se remplissent par n+l croissant, puis n croissant
  if (*l > 0) {
    *l = *l - 1;
    *n = *n + 1;
  } else {
    *l = *n / 2;
    *n = *n + 1 - *l;
  }
}

// Exceptions à la règle de Klechkowski
int DisplacedElectrons(AtomicNumber z, int * n, int * l) {
  switch (z) {
    case 24: case 28: case 29:
      *n = 4; *l = 0; break;  // 4s
    case 41: case 42: case 44: case 45: case 46: case 47:
      *n = 5; *l = 0; break;  // 5s
    case 57: case 58: case 64:
      *n = 4; *l = 3; break;  // 4f
    case 78: case 79:
      *n = 6; *l = 0; break;  // 6s
    case 89: case 90: case 91: case 92: case 93: case 96:
      *n = 5; *l = 3; break;  // 5f
    case 103:
      *n = 6; *l = 2; break;  // 6d
    default:
      return 0;
  }
  return z == 46 || z == 90 ? 2 : 1;
}

Layout ConfigurationLayout(AtomicNumber z) {
  constexpr int k_nMax = 7;
  constexpr int k_lMax = 4;
  constexpr char k_lSymbols[k_lMax] = {'s', 'p', 'd', 'f'};
  constexpr AtomicNumber k_nobles[] = {10, 18, 36, 54, 86};
  constexpr int k_numberOfNobles = sizeof(k_nobles) / sizeof(k_nobles[0]);

  int conf[k_nMax * k_lMax] = {};
  int previousNoble = -1;
  for (int g = k_numberOfNobles - 1; g >= 0; g--) {
    if (k_nobles[g] < z) {
      previousNoble = g;
      break;
    }
  }

  HorizontalLayout result = HorizontalLayout::Builder();
  int electrons = z;
  int n = 1, l = 0;
  if (previousNoble >= 0) {
    electrons -= k_nobles[previousNoble];
    n = previousNoble + 3;
    char core[5] = "[";
    strlcat(core, ElementsDataBase::Data(k_nobles[previousNoble]).symbol, sizeof(core));
    strlcat(core, "]", sizeof(core));
    result.addOrMergeChildAtIndex(StringLayout(core), result.numberOfChildren(), false);
  }
  while (electrons > 0) {
    int population = MaxPopulation(l) > electrons ? electrons : MaxPopulation(l);
    electrons -= population;
    conf[(n - 1) * k_lMax + l] = population;
    NextSubshell(&n, &l);
  }

  int nD = -1, lD = -1;
  int displaced = DisplacedElectrons(z, &nD, &lD);
  if (displaced > 0) {
    int fromIndex = (nD - 1) * k_lMax + lD;
    int toIndex;
    do {
      NextSubshell(&nD, &lD);
      toIndex = (nD - 1) * k_lMax + lD;
    } while (conf[toIndex] == MaxPopulation(lD));
    conf[fromIndex] -= displaced;
    conf[toIndex] += displaced;
  }

  // Affichage par n croissant, puis l croissant
  for (n = 1; n <= k_nMax; n++) {
    for (l = 0; l < k_lMax && l < n; l++) {
      int population = conf[(n - 1) * k_lMax + l];
      if (population == 0) {
        continue;
      }
      char subshell[3] = {static_cast<char>('0' + n), k_lSymbols[l], 0};
      char exponent[3];
      Integer(population).serialize(exponent, sizeof(exponent));
      result.addOrMergeChildAtIndex(StringLayout(subshell), result.numberOfChildren(), false);
      result.addOrMergeChildAtIndex(VerticalOffsetLayout::Builder(StringLayout(exponent, KDFont::SmallFont), VerticalOffsetLayoutNode::Position::Superscript), result.numberOfChildren(), false);
    }
  }
  return result;
}

}

namespace DataField {

I18n::Message Legend(Field field) {
  switch (field) {
    case Field::Z: return I18n::Message::ElementsZLegend;
    case Field::A: return I18n::Message::ElementsALegend;
    case Field::Mass: return I18n::Message::ElementsMassLegend;
    case Field::Configuration: return I18n::Message::ElementsConfigurationLegend;
    case Field::Electronegativity: return I18n::Message::ElementsElectronegativityLegend;
    case Field::Group: return I18n::Message::ElementsGroupLegend;
    case Field::Radius: return I18n::Message::ElementsRadiusLegend;
    case Field::State: return I18n::Message::ElementsStateLegend;
    case Field::MeltingPoint: return I18n::Message::ElementsMeltingPointLegend;
    case Field::BoilingPoint: return I18n::Message::ElementsBoilingPointLegend;
    case Field::Density: return I18n::Message::ElementsDensityLegend;
    case Field::Affinity: return I18n::Message::ElementsAffinityLegend;
    case Field::Ionization: return I18n::Message::ElementsIonizationLegend;
    case Field::Block: return I18n::Message::ElementsBlockLegend;
    case Field::Metal: return I18n::Message::ElementsMetalLegend;
  }
  return I18n::Message::Default;
}

Layout SymbolLayout(Field field) {
  const char * symbol = nullptr;
  const char * subscript = nullptr;
  switch (field) {
    case Field::Z: symbol = "Z"; break;
    case Field::A: symbol = "A"; break;
    case Field::Mass: symbol = "M"; break;
    case Field::Configuration: symbol = "CE"; break;
    case Field::Electronegativity: symbol = "χ"; break;
    case Field::Group: symbol = I18n::translate(I18n::Message::ElementsGroupSymbol); break;
    case Field::Radius: symbol = "R"; break;
    case Field::State: symbol = I18n::translate(I18n::Message::ElementsStateSymbol); break;
    case Field::MeltingPoint: symbol = "T"; subscript = "fus"; break;
    case Field::BoilingPoint: symbol = "T"; subscript = "ebu"; break;
    case Field::Density: symbol = "ρ"; break;
    case Field::Affinity: symbol = "E"; subscript = "ea"; break;
    case Field::Ionization: symbol = "E"; subscript = "i"; break;
    default:
      return Layout();
  }
  Layout result = StringLayout(symbol, KDFont::LargeFont);
  if (subscript != nullptr) {
    result = HorizontalLayout::Builder(result, VerticalOffsetLayout::Builder(StringLayout(subscript, KDFont::SmallFont), VerticalOffsetLayoutNode::Position::Subscript));
  }
  return result;
}

Layout ValueLayout(Field field, AtomicNumber z, const KDFont * font) {
  s_valueFont = font;
  const ElementData & d = ElementsDataBase::Data(z);
  switch (field) {
    case Field::Z:
      return IntegerLayout(z);
    case Field::A:
      return d.numberOfMass == ElementsDataBase::k_AUnknown ? UnknownLayout() : IntegerLayout(d.numberOfMass);
    case Field::Mass:
      return ValueWithUnit(d.molarMass, "g/mol", nullptr, PrintFloat::k_numberOfPrintedSignificantDigits);
    case Field::Configuration:
      return ConfigurationLayout(z);
    case Field::Electronegativity:
      return ValueWithUnit(d.electronegativity, "");
    case Field::Radius:
      return ValueWithUnit(d.radius, "pm");
    case Field::MeltingPoint:
      return ValueWithUnit(d.meltingPoint, "°C");
    case Field::BoilingPoint:
      return ValueWithUnit(d.boilingPoint, "°C");
    case Field::Density:
      return ValueWithUnit(d.density, "g/cm", "3");
    case Field::Affinity:
      if (std::isinf(d.affinity)) {
        return StringLayout(I18n::translate(I18n::Message::ElementsAffinityUnstable));
      }
      return ValueWithUnit(d.affinity, "kJ/mol");
    case Field::Ionization:
      return ValueWithUnit(d.ionization, "kJ/mol");
    default: {
      I18n::Message message = ValueMessage(field, z);
      assert(message != I18n::Message::Default);
      return StringLayout(I18n::translate(message));
    }
  }
}

I18n::Message ValueMessage(Field field, AtomicNumber z) {
  const ElementData & d = ElementsDataBase::Data(z);
  static const I18n::Message k_groups[] = {
    I18n::Message::ElementsGroupAlkali,
    I18n::Message::ElementsGroupAlkalineEarth,
    I18n::Message::ElementsGroupTransitionMetal,
    I18n::Message::ElementsGroupPostTransitionMetal,
    I18n::Message::ElementsGroupLanthanide,
    I18n::Message::ElementsGroupActinide,
    I18n::Message::ElementsGroupMetalloid,
    I18n::Message::ElementsGroupNonmetal,
    I18n::Message::ElementsGroupHalogen,
    I18n::Message::ElementsGroupNobleGas,
    I18n::Message::ElementsGroupUnidentified,
  };
  switch (field) {
    case Field::Group:
      return k_groups[static_cast<uint8_t>(d.group)];
    case Field::Block: {
      static const I18n::Message k_blocks[] = {
        I18n::Message::ElementsBlockS,
        I18n::Message::ElementsBlockP,
        I18n::Message::ElementsBlockD,
        I18n::Message::ElementsBlockF,
      };
      return k_blocks[static_cast<uint8_t>(d.block)];
    }
    case Field::Metal:
      if (ElementsDataBase::IsMetal(z) || d.group == ElementData::Group::Metalloid || d.group == ElementData::Group::Unidentified) {
        return k_groups[static_cast<uint8_t>(d.group)];
      }
      return I18n::Message::ElementsGroupNonmetal;
    case Field::State: {
      static const I18n::Message k_states[] = {
        I18n::Message::ElementsStateSolid,
        I18n::Message::ElementsStateLiquid,
        I18n::Message::ElementsStateGas,
      };
      return k_states[static_cast<uint8_t>(d.state)];
    }
    default:
      return I18n::Message::Default;
  }
}

ColorPair Colors(Field field, AtomicNumber z) {
  const ElementData & d = ElementsDataBase::Data(z);
  switch (field) {
    case Field::Block:
      return BlockColors(d.block);
    case Field::Metal:
      return MetalColors(z);
    default:
      break;
  }
  if (!IsContinuous(field)) {
    return GroupColors(d.group);
  }
  float value = Value(field, z);
  if (!std::isfinite(value)) {
    return k_unknownColors;
  }
  /* La couleur dépend du rang de l'élément parmi tous les éléments, comme
   * dans Epsilon : l'échelle reste lisible même avec des valeurs extrêmes. */
  int numberOfLowerValues = 0;
  for (AtomicNumber z2 = 1; z2 <= ElementsDataBase::k_numberOfElements; z2++) {
    if (Value(field, z2) < value) {
      numberOfLowerValues++;
    }
  }
  uint8_t alpha = static_cast<uint8_t>(numberOfLowerValues * 255.f / (ElementsDataBase::k_numberOfElements - 1));
  ColorPair min, max;
  ScaleColors(field, &min, &max);
  return {KDColor::blend(max.fg, min.fg, alpha), KDColor::blend(max.bg, min.bg, alpha)};
}

bool IsContinuous(Field field) {
  switch (field) {
    case Field::Mass:
    case Field::Electronegativity:
    case Field::Radius:
    case Field::MeltingPoint:
    case Field::BoilingPoint:
    case Field::Density:
      return true;
    default:
      return false;
  }
}

bool HasValue(Field field, AtomicNumber z) {
  return IsContinuous(field) && std::isfinite(Value(field, z));
}

}

}
