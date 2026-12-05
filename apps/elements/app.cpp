#include "app.h"
#include "elements_icon.h"
#include <apps/i18n.h>

namespace Elements {

I18n::Message App::Descriptor::name() {
  return I18n::Message::ElementsApp;
}

I18n::Message App::Descriptor::upperName() {
  return I18n::Message::ElementsAppCapital;
}

const Image * App::Descriptor::icon() {
  return ImageStore::ElementsIcon;
}

App::Snapshot::Snapshot() :
  m_selectedElement(1),
  m_previousElement(1),
  m_field(Field::Group)
{
}

void App::Snapshot::setSelectedElement(AtomicNumber z) {
  if (z != m_selectedElement) {
    m_previousElement = m_selectedElement;
    m_selectedElement = z;
  }
}

App * App::Snapshot::unpack(Container * container) {
  return new (container->currentAppBuffer()) App(this);
}

App::Descriptor * App::Snapshot::descriptor() {
  static Descriptor descriptor;
  return &descriptor;
}

App::App(Snapshot * snapshot) :
  ::App(snapshot, &m_stackViewController, I18n::Message::Warning),
  m_mainController(&m_stackViewController),
  m_stackViewController(&m_modalViewController, &m_mainController)
{
}

}
