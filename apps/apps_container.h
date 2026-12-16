#ifndef APPS_CONTAINER_H
#define APPS_CONTAINER_H

#include "home/app.h"
#include "on_boarding/app.h"
#include "hardware_test/app.h"
#include "usb/app.h"
#include "apps_window.h"
#include "empty_battery_window.h"
#include "math_toolbox.h"
#include "math_variable_box_controller.h"
#include "battery_timer.h"
#include "suspend_timer.h"
#include "global_preferences.h"
#include "backlight_dimming_timer.h"
#include "shared/global_context.h"
#include "on_boarding/prompt_controller.h"
#include "xnt_loop.h"
#include "shared/charge_indicator.h"

#include <ion/events.h>

class AppsContainer : public Container, Ion::StorageDelegate {
public:
  static AppsContainer * sharedAppsContainer();
  // NUM : titre de la barre du haut quand une app ouvre un autre écran d'entrée (Son dans Connexions)
  void setTitle(I18n::Message title) { m_window.setTitle(title); }
  AppsContainer();
  static bool poincareCircuitBreaker();
  virtual int numberOfApps() = 0;
  virtual App::Snapshot * appSnapshotAtIndex(int index) = 0;
  virtual int appIndexFromSnapshot(App::Snapshot * snapshot) = 0;
  App::Snapshot * initialAppSnapshot();
  App::Snapshot * hardwareTestAppSnapshot();
  App::Snapshot * onBoardingAppSnapshot();
  App::Snapshot * usbConnectedAppSnapshot();
  // NUM : le Labo (HomeVisibility::LaboEntry), nullptr s'il n'est pas compilé
  App::Snapshot * laboAppSnapshot();
  // Labo > Flash : mode mise à jour (DFU) à la demande ; faux si impossible
  /* expectedSize non nul : mise à jour pilotée par le module (taille de
   * l'image, pour la barre de progression du mode DFU) */
  bool enterFlashMode(uint32_t expectedSize = 0);
  /* NUM : ouvre l'app de la dernière notification (Maj + OK dans le Labo
   * et ses apps) ; faux s'il n'y en a pas */
  bool openLastNotice() { return openNotice(0); }
  bool openNotice(int index);   // 0 : la plus récente
  void reset();
  Poincare::Context * globalContext();
  MathToolbox * mathToolbox();
  MathVariableBoxController * variableBoxController();
  void suspend(bool checkIfOnOffKeyReleased = false);
  bool dispatchEvent(Ion::Events::Event event) override;
  bool switchTo(App::Snapshot * snapshot) override;
  void run() override;
  bool updateBatteryState();
  void refreshPreferences();
  void reloadTitleBarView();
  void shutdownDueToLowBattery();
  void setShiftAlphaStatus(Ion::Events::ShiftAlphaStatus newStatus);
  CodePoint XNT(CodePoint defaultXNT, bool * shouldRemoveLastCharacter) { return m_XNTLoop.XNT(defaultXNT, shouldRemoveLastCharacter); }
  void resetXNT() { m_XNTLoop.reset(); }
  OnBoarding::PromptController * promptController();
  void redrawWindow(bool force = false);
  /* NUM : l'app dessine tout l'écran pour un temps (Banc de test : vidéo,
   * jeux) : barre du haut et icônes du Labo cachées, sinon elles se
   * redessinent par-dessus l'image (carré jaune). Remis à faux par switchTo. */
  void setTemporaryFullScreen(bool on);
  // NUM : icônes du module et bandeau de notification (barre du haut) ; vrai si à redessiner
  bool updateNumStatus();
  // Ion::StorageDelegate
  void storageDidChangeForRecord(const Ion::Storage::Record record) override;
  void storageIsFull() override;
  #ifdef EPSILON_GETOPT
  void setStartApp(App::Snapshot * snapshot) { m_startAppSnapshot = snapshot; }
  #endif
protected:
  Home::App::Snapshot * homeAppSnapshot() { return &m_homeSnapshot; }
private:
  Window * window() override;
  bool processEvent(Ion::Events::Event event);
  void resetShiftAlphaStatus();
  bool updateAlphaLock();

  static I18n::Message k_promptMessages[];
  static KDColor k_promptFGColors[];
  static KDColor k_promptBGColors[];
  static int k_promptNumberOfMessages;
  int m_currentAppIndex; // Home isn't included after the second app switching
  int m_lastAppIndex;
  AppsWindow m_window;
  bool m_temporaryFullScreen = false;
  EmptyBatteryWindow m_emptyBatteryWindow;
  Shared::GlobalContext m_globalContext;
  MathToolbox m_mathToolbox;
  MathVariableBoxController m_variableBoxController;
  OnBoarding::PromptController m_promptController;
  BatteryTimer m_batteryTimer;
  SuspendTimer m_suspendTimer;
  BacklightDimmingTimer m_backlightDimmingTimer;
  Shared::ChargeIndicator m_chargeIndicator;
  void updateChargeLED(bool plugged, bool charging);
  Home::App::Snapshot m_homeSnapshot;
  OnBoarding::App::Snapshot m_onBoardingSnapshot;
  HardwareTest::App::Snapshot m_hardwareTestSnapshot;
  USB::App::Snapshot m_usbConnectedSnapshot;
  XNTLoop m_XNTLoop;
  #ifdef EPSILON_GETOPT
  App::Snapshot * m_startAppSnapshot;
  #endif
};

#endif
