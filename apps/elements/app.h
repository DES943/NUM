#ifndef ELEMENTS_APP_H
#define ELEMENTS_APP_H

#include <escher.h>
#include "../shared/shared_app.h"
#include "../shared/poincare_local_pool.h"
#include "data_field.h"
#include "main_controller.h"

namespace Elements {

class App : public ::App {
public:
  class Descriptor : public ::App::Descriptor {
  public:
    I18n::Message name() override;
    I18n::Message upperName() override;
    const Image * icon() override;
  };
  /* Le snapshot garde l'élément sélectionné et le mode de couleur quand on
   * quitte l'application. */
  class Snapshot : public ::SharedApp::Snapshot {
  public:
    Snapshot();
    App * unpack(Container * container) override;
    Descriptor * descriptor() override;
    AtomicNumber selectedElement() const { return m_selectedElement; }
    // k_noElement : le bouton « … » est sélectionné
    void setSelectedElement(AtomicNumber z);
    AtomicNumber previousElement() const { return m_previousElement; }
    Field field() const { return m_field; }
    void setField(Field field) { m_field = field; }
  private:
    AtomicNumber m_selectedElement;
    AtomicNumber m_previousElement;
    Field m_field;
  };
  static App * app() {
    return static_cast<App *>(Container::activeApp());
  }
  Snapshot * snapshot() const {
    return static_cast<Snapshot *>(::App::snapshot());
  }
private:
  App(Snapshot * snapshot);
  Shared::PoincareLocalPool m_poincarePool;
  MainController m_mainController;
  StackViewController m_stackViewController;
};

}

#endif
