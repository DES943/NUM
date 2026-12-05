#include "elements_data_base.h"
#include <assert.h>
#include <math.h>

namespace Elements {

namespace {

constexpr float k_unknown = NAN;
constexpr float k_unstable = INFINITY;
constexpr uint16_t k_AUnknown = ElementsDataBase::k_AUnknown;
typedef ElementData::Group G;
typedef ElementData::State S;
typedef ElementData::Block B;

const ElementData k_elements[ElementsDataBase::k_numberOfElements] = {
#include "elements_data.inc"
};

}

const ElementData & ElementsDataBase::Data(AtomicNumber z) {
  assert(IsElement(z));
  return k_elements[z - 1];
}

}
