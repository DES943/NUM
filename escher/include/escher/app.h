#ifndef ESCHER_APP_H
#define ESCHER_APP_H

#include <escher/modal_view_controller.h>
#include <escher/image.h>
#include <escher/i18n.h>
#include <escher/responder.h>
#include <escher/timer.h>
#include <escher/view_controller.h>
#include <escher/warning_controller.h>
#include <ion/storage.h>
#include <poincare/context.h>
#include <escher/telemetry.h>

/* An app is fed events and outputs drawing calls.
 *
 * To achieve this, it uses a View hierarchy, and modifies it according to the
 * events received. The View hierarchy keeps a memory of the area that needs to
 * be redrawn depending on how it's been modified.
 *
 * Multiple App can exist at once.
 * */

class Container;

class App : public Responder {
public:
  class Descriptor {
  public:
    virtual I18n::Message name() { return (I18n::Message)0; }
    virtual I18n::Message upperName() { return (I18n::Message)0; }
    virtual const Image * icon() { return nullptr; }
    // NUM : pas de barre de titre (l'application dessine tout l'écran)
    virtual bool fullScreen() { return false; }
    /* NUM : répétition des touches tenues deux fois plus lente (apps NUM :
     * Labo et ses apps ; les apps d'origine d'Upsilon gardent 50 ms) */
    virtual bool slowKeyRepeat() { return false; }
    /* NUM (chauffe) : l'écran reste allumé tant que la liaison parle, même
     * sans touche (on regarde : Vidéo, Jeux du Pi ; Pong lit le clavier sans
     * événement). Ailleurs, la liaison n'empêche plus l'atténuation. */
    virtual bool keepsScreenLitOnLink() { return false; }
    /* NUM : où l'application est visible.
     * Always : Accueil et raccourcis ; LaboOnly : seulement depuis le menu
     * du Labo (Discussion, Fichiers, Pong, Vidéo) ; LaboEntry : le Labo
     * lui-même, sur l'Accueil une fois activé et hors mode examen. */
    enum class HomeVisibility : uint8_t { Always, LaboOnly, LaboEntry };
    virtual HomeVisibility homeVisibility() { return HomeVisibility::Always; }
  };
  class Snapshot {
  public:
    virtual App * unpack(Container * container) = 0;
    virtual void pack(App * app);
    /* reset all instances to their initial values */
    virtual void reset() {}
    virtual void storageDidChangeForRecord(Ion::Storage::Record) {}
    virtual Descriptor * descriptor() = 0;
#if EPSILON_GETOPT
    virtual void setOpt(const char * name, const char * value) {}
#endif
    /* tidy clean all dynamically-allocated data */
    virtual void tidy() {}
  };
  /* The destructor has to be virtual. Otherwise calling a destructor on an
   * App * pointing to a Derived App would have undefined behaviour. */
  virtual ~App() = default;
  Snapshot * snapshot() const { return m_snapshot; }
  void setFirstResponder(Responder * responder);
  Responder * firstResponder() { return m_firstResponder; }
  virtual bool processEvent(Ion::Events::Event event);
  /* prepareForExit returns true if the app can be switched off in the current
   * runloop step, else it prepares for a switch off and returns false. */
  virtual bool prepareForExit() { return true; }
  void displayModalViewController(ViewController * vc, float verticalAlignment, float horizontalAlignment,
    KDCoordinate topMargin = 0, KDCoordinate leftMargin = 0, KDCoordinate bottomMargin = 0, KDCoordinate rightMargin = 0);
  void dismissModalViewController(bool willExitApp = false);
  void displayWarning(I18n::Message warningMessage1, I18n::Message warningMessage2 = (I18n::Message) 0, bool specialExitKeys = false);

  virtual void didBecomeActive(Window * window);
  virtual void willBecomeInactive();
  View * modalView();
  virtual Poincare::Context * localContext() { return nullptr; }
protected:
  App(Snapshot * snapshot, ViewController * rootViewController, I18n::Message warningMessage = (I18n::Message)0) :
    Responder(nullptr),
    m_modalViewController(this, rootViewController),
    m_firstResponder(nullptr),
    m_snapshot(snapshot),
    m_warningController(this, warningMessage)
  {}
  ModalViewController m_modalViewController;
private:
  Responder * m_firstResponder;
  Snapshot * m_snapshot;
  WarningController m_warningController;
};

#endif

