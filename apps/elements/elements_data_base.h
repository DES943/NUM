#ifndef ELEMENTS_ELEMENTS_DATA_BASE_H
#define ELEMENTS_ELEMENTS_DATA_BASE_H

#include <apps/i18n.h>
#include <stdint.h>

namespace Elements {

typedef uint8_t AtomicNumber;

/* Données d'un élément. Les valeurs inconnues valent NAN ; une affinité
 * électronique « instable » vaut INFINITY. */
struct ElementData {
  enum class Group : uint8_t {
    Alkali,
    AlkalineEarth,
    TransitionMetal,
    PostTransitionMetal,
    Lanthanide,
    Actinide,
    // Les groupes au-dessus de Metalloid sont des métaux
    Metalloid,
    Nonmetal,
    Halogen,
    NobleGas,
    Unidentified,
  };
  enum class State : uint8_t { Solid, Liquid, Gas };
  enum class Block : uint8_t { S, P, D, F };

  const char * symbol;
  I18n::Message name;
  uint16_t numberOfMass;     // A
  float molarMass;           // M, en g/mol
  float electronegativity;   // χ (Pauling)
  float radius;              // rayon atomique, en pm
  float meltingPoint;        // température de fusion, en °C
  float boilingPoint;        // température d'ébullition, en °C
  float density;             // ρ, en g/cm³
  float affinity;            // affinité électronique, en kJ/mol
  float ionization;          // énergie de première ionisation, en kJ/mol
  Group group;
  State state;
  Block block;
};

class ElementsDataBase {
public:
  constexpr static AtomicNumber k_numberOfElements = 118;
  constexpr static AtomicNumber k_noElement = 0;
  constexpr static uint16_t k_AUnknown = 0xFFFF;

  static bool IsElement(AtomicNumber z) { return z > k_noElement && z <= k_numberOfElements; }
  static const ElementData & Data(AtomicNumber z);
  static bool IsMetal(AtomicNumber z) { return Data(z).group < ElementData::Group::Metalloid; }
};

}

#endif
