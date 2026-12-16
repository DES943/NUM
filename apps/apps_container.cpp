#include "apps_container.h"
#include "labo/session.h"
#include "wireless/wireless_controller.h"
#include "usb/usb_connected_controller.h"
#include <apps/shared/link/module_info.h>
#include <apps/shared/link/notifications.h>
#include <apps/shared/link/presence.h>
#include "apps_container_storage.h"
#include "global_preferences.h"
#include <ion.h>
#include <poincare/init.h>
#include <poincare/exception_checkpoint.h>
#include <ion/backlight.h>
#include <poincare/preferences.h>

#include <algorithm>

extern "C" {
#include <assert.h>
}

using namespace Poincare;
using namespace Shared;

// We initialize g_appsContainerStorage by hand to be able to retrieve its
// address inside UserlandHeader
alignas(AppsContainerStorage) uint8_t g_appsContainerStorageRaw[sizeof(AppsContainerStorage)];

static AppsContainerStorage * g_appsContainerStorage = nullptr;

AppsContainer * AppsContainer::sharedAppsContainer() {
  if (!g_appsContainerStorage) {
    g_appsContainerStorage = new (g_appsContainerStorageRaw) AppsContainerStorage();
  }
  return g_appsContainerStorage;
}

AppsContainer::AppsContainer() :
  Container(),
  m_window(),
  m_emptyBatteryWindow(),
  m_globalContext(),
  m_variableBoxController(),
  m_promptController(k_promptMessages, k_promptFGColors, k_promptBGColors, k_promptNumberOfMessages),
  m_batteryTimer(),
  m_suspendTimer(),
  m_backlightDimmingTimer(),
  m_homeSnapshot(),
  m_onBoardingSnapshot(),
  m_hardwareTestSnapshot(),
  m_usbConnectedSnapshot(),
  m_startAppSnapshot()
{
  m_emptyBatteryWindow.setFrame(KDRect(0, 0, Ion::Display::Width, Ion::Display::Height), false);
// #if __EMSCRIPTEN__
  /* AppsContainer::poincareCircuitBreaker uses Ion::Keyboard::scan(), which
   * calls emscripten_sleep. If we set the poincare circuit breaker, we would
   * need to whitelist all the methods that might be in the call stack when
   * poincareCircuitBreaker is run. This means either whitelisting all Epsilon
   * (which makes bigger files to download and slower execution), or
   * whitelisting all the symbols (that's a big amount of symbols to find and
   * quite paint to maintain).
   * We just remove the circuit breaker for now.
   * TODO: Put the Poincare circuit breaker back on epsilon's web emulator */

  /*
   * This can be run in Omega, since it uses WebASM.
   */
// #else
  Poincare::Expression::SetCircuitBreaker(AppsContainer::poincareCircuitBreaker);
// #endif
  Ion::Storage::sharedStorage()->setDelegate(this);

  addTimer(&m_batteryTimer);
  addTimer(&m_suspendTimer);
  addTimer(&m_backlightDimmingTimer);
}

bool AppsContainer::poincareCircuitBreaker() {
  constexpr uint64_t minimalPressDuration = 20;
  static uint64_t beginningOfInterruption = 0;
  Ion::Keyboard::State state = Ion::Keyboard::scan();
  bool interrupt = state.keyDown(Ion::Keyboard::Key::Back) || state.keyDown(Ion::Keyboard::Key::Home) || state.keyDown(Ion::Keyboard::Key::OnOff);
  if (!interrupt) {
    beginningOfInterruption = 0;
    return false;
  }
  if (beginningOfInterruption == 0) {
    beginningOfInterruption = Ion::Timing::millis();
    return false;
  }
  if (Ion::Timing::millis() - beginningOfInterruption > minimalPressDuration) {
    beginningOfInterruption = 0;
    return true;
  }
  return false;
}

App::Snapshot * AppsContainer::hardwareTestAppSnapshot() {
  return &m_hardwareTestSnapshot;
}

App::Snapshot * AppsContainer::onBoardingAppSnapshot() {
  return &m_onBoardingSnapshot;
}

App::Snapshot * AppsContainer::usbConnectedAppSnapshot() {
  return &m_usbConnectedSnapshot;
}

void AppsContainer::reset() {
  // Empty storage (delete functions, variables, python scripts)
  Ion::Storage::sharedStorage()->destroyAllRecords();
  // Empty clipboard
  Clipboard::sharedClipboard()->reset();
  for (int i = 0; i < numberOfApps(); i++) {
    appSnapshotAtIndex(i)->reset();
  }
}

Poincare::Context * AppsContainer::globalContext() {
  return &m_globalContext;
}

MathToolbox * AppsContainer::mathToolbox() {
  return &m_mathToolbox;
}

MathVariableBoxController * AppsContainer::variableBoxController() {
  return &m_variableBoxController;
}

void AppsContainer::suspend(bool checkIfOnOffKeyReleased) {
  /* NUM : éteindre cache le Labo (il faudra refaire les 3 OK et le code).
   * Une app du Labo ouverte se ferme d'abord : on se réveille sur l'Accueil,
   * sans l'icône du Labo. */
  if (Labo::IsActivated()) {
    Labo::Deactivate();
    Labo::SetUnlocked(false);
    if (s_activeApp != nullptr
        && s_activeApp->snapshot()->descriptor()->homeVisibility() != App::Descriptor::HomeVisibility::Always) {
      switchTo(appSnapshotAtIndex(0));
    } else if (s_activeApp != nullptr && s_activeApp->snapshot() == appSnapshotAtIndex(0)) {
      /* L'Accueil reste affiché : sans recalcul, sa grille gardait l'icône du
       * Labo (visible mais inerte, puis disparue au défilement) */
      static_cast<Home::App *>(s_activeApp)->reloadGrid();
    }
  }
  resetShiftAlphaStatus();
  GlobalPreferences * globalPreferences = GlobalPreferences::sharedGlobalPreferences();
  // Display the prompt if it has a message to display
  if (promptController() != nullptr && s_activeApp->snapshot()!= onBoardingAppSnapshot() && s_activeApp->snapshot() != hardwareTestAppSnapshot() && globalPreferences->showPopUp()) {
    s_activeApp->displayModalViewController(promptController(), 0.f, 0.f);
  }
  Ion::Power::suspend(checkIfOnOffKeyReleased);
  /* Ion::Power::suspend() completely shuts down the LCD controller. Therefore
   * the frame memory is lost. That's why we need to force a window redraw
   * upon wakeup, otherwise the screen is filled with noise. */
  Ion::Backlight::setBrightness(globalPreferences->brightnessLevel());
  m_backlightDimmingTimer.reset();
  window()->redraw(true);
}

bool AppsContainer::dispatchEvent(Ion::Events::Event event) {
  bool alphaLockWantsRedraw = updateAlphaLock();
  bool didProcessEvent = false;

  if (event == Ion::Events::USBEnumeration || event == Ion::Events::USBPlug || event == Ion::Events::BatteryCharging) {
    if (updateBatteryState()) {
      m_window.redraw();
    }
  }
  if (event == Ion::Events::USBEnumeration) {
    if (Ion::USB::isPlugged()) {
      App::Snapshot * activeSnapshot = (s_activeApp == nullptr ? appSnapshotAtIndex(0) : s_activeApp->snapshot());
      /* Just after a software update, the battery timer does not have time to
       * fire before the calculator enters DFU mode. As the DFU mode blocks the
       * event loop, we update the battery state "manually" here.
       * We do it before switching to USB application to redraw the battery
       * pictogram. */
      updateBatteryState();
      if (Ion::USB::Link::isActive()) {
        // Une application a ouvert NUM Link : elle gère l'USB, pas de mode DFU
        didProcessEvent = true;
      } else if (!NUM_USB_AUTO_DFU) {
        /* NUM : brancher un PC n'ouvre plus le mode DFU (Labo > Flash le
         * fait à la demande). L'USB reste déconnecté, la calculatrice charge. */
        Ion::USB::clearEnumerationInterrupt();
        Ion::USB::disable();
        didProcessEvent = true;
      } else if (switchTo(usbConnectedAppSnapshot())) {
        Ion::USB::DFU(true);
        // Update LED when exiting DFU mode
        updateBatteryState();
        bool switched = switchTo(activeSnapshot);
        assert(switched);
        (void) switched; // Silence compilation warning about unused variable.
        didProcessEvent = true;
      } else {
        /* We could not switch apps, which means that the current app needs
         * another event loop to prepare for being switched off.
         * Discard the current enumeration interruption.
         * The USB host tries a few times in a row to enumerate the device, so
         * hopefully the device will get another enumeration event soon and this
         * time the device will be ready to go in DFU mode. Otherwise, the user
         * needs to re-plug the device to go into DFU mode. */
        Ion::USB::clearEnumerationInterrupt();
      }
    } else {
      /* Sometimes, the device gets an ENUMDNE interrupts when being unplugged
       * from a non-USB communicating host (e.g. a USB charger). The interrupt
       * must me cleared: if not the next enumeration attempts will not be
       * detected. */
      Ion::USB::clearEnumerationInterrupt();
    }
  } else {
    if (KDIonContext::sharedContext()->zoomEnabled) {
      bool changedZoom = true;

      if (event == Ion::Events::ShiftOne) {
        KDIonContext::sharedContext()->zoomPosition = 0;
      } else if (event == Ion::Events::ShiftTwo) {
        KDIonContext::sharedContext()->zoomPosition = 1;
      } else if (event == Ion::Events::ShiftThree) {
        KDIonContext::sharedContext()->zoomPosition = 2;
      } else if (event == Ion::Events::ShiftFour) {
        KDIonContext::sharedContext()->zoomPosition = 3;
      } else if (event == Ion::Events::ShiftFive) {
        KDIonContext::sharedContext()->zoomPosition = 4;
      } else if (event == Ion::Events::ShiftSix) {
        KDIonContext::sharedContext()->zoomPosition = 5;
      } else if (event == Ion::Events::ShiftSeven) {
        KDIonContext::sharedContext()->zoomPosition = 6;
      } else if (event == Ion::Events::ShiftEight) {
        KDIonContext::sharedContext()->zoomPosition = 7;
      } else if (event == Ion::Events::ShiftNine) {
        KDIonContext::sharedContext()->zoomPosition = 8;
      } else {
        changedZoom = false;
      }
      if (changedZoom) {
        KDIonContext::sharedContext()->updatePostProcessingEffects();
        redrawWindow(true);
        return true;
      }
    }
    /* NUM : Maj + OK ouvre l'app de la dernière notification, seulement
     * dans le Labo et ses apps (ailleurs, Maj + OK garde son sens) */
    if (event == Ion::Events::ShiftOK && s_activeApp != nullptr
        && s_activeApp->snapshot()->descriptor()->homeVisibility() != App::Descriptor::HomeVisibility::Always
        && openLastNotice()) {
      /* Comme une ouverture depuis le menu (Container::dispatchEvent) : la
       * nouvelle app est dessinée tout de suite, barre du haut comprise.
       * Sans ce redraw, Discussion restait sur l'ancien écran jusqu'à la
       * touche suivante (il fallait repasser par le menu). */
      updateNumStatus();
      window()->redraw();
      return true;
    }
    didProcessEvent = Container::dispatchEvent(event);
  }

  if (!didProcessEvent) {
    didProcessEvent = processEvent(event);
  }
  /* Container::dispatchEvent a déjà redessiné : sans ce redraw, la barre du
   * haut restait en retard d'un évènement (bandeau encore visible sur
   * l'accueil après avoir quitté le Labo) */
  if (updateNumStatus()) {
    didProcessEvent = true;
    window()->redraw();
  }
  /* NUM Link : un PC ou un Pi qui dialogue (vidéo, partie de Pong) compte
   * comme une activité, sinon la calculatrice s'éteindrait en plein flux */
  if (event.isKeyboardEvent()) {
    m_backlightDimmingTimer.reset();
    m_suspendTimer.reset();
    Ion::Backlight::setBrightness(GlobalPreferences::sharedGlobalPreferences()->brightnessLevel());
  } else if (event == Ion::Events::LinkData && Ion::USB::Link::hostIsConnected()) {
    /* La liaison empêche toujours l'extinction (elle fermerait l'app en
     * plein échange), mais l'atténuation de l'écran seulement dans les apps
     * qu'on regarde sans toucher au clavier (chauffe, autonomie) */
    App::Snapshot * active = s_activeApp != nullptr ? s_activeApp->snapshot() : nullptr;
    if (active != nullptr && active->descriptor()->keepsScreenLitOnLink()) {
      m_backlightDimmingTimer.reset();
    }
    m_suspendTimer.reset();
  }
  if (!didProcessEvent && alphaLockWantsRedraw) {
    window()->redraw();
    return true;
  }
  return didProcessEvent || alphaLockWantsRedraw;
}

// List of keys that are used to switch between apps, in order of app to go (eg. 0 : First App, 1 : Second App, 2 : Third App, ...)
static constexpr Ion::Events::Event switch_events[] = {
    Ion::Events::ShiftSeven, Ion::Events::ShiftEight, Ion::Events::ShiftNine,
    Ion::Events::ShiftFour, Ion::Events::ShiftFive, Ion::Events::ShiftSix,
    Ion::Events::ShiftOne, Ion::Events::ShiftTwo, Ion::Events::ShiftThree,
    Ion::Events::ShiftZero, Ion::Events::ShiftDot, Ion::Events::ShiftEE
};

bool AppsContainer::processEvent(Ion::Events::Event event) {
  // Warning: if the window is dirtied, you need to call window()->redraw()
  if (event == Ion::Events::USBPlug) {
    if (Ion::USB::isPlugged()) {
      if (NUM_USB_AUTO_DFU) {
        Ion::USB::enable();
      }
      // Update brightness when USB is plugged
      Ion::Backlight::setBrightness(GlobalPreferences::sharedGlobalPreferences()->brightnessLevel());
    } else {
      // If the USB isn't plugged in USBPlug event, we disable USB
      Ion::USB::disable();
    }
    return true;
  }
  /* NUM : Retour dans une app du Labo ramène au menu du Labo, sans
   * redemander le code ; Home ramène à l'Accueil (le code sera redemandé) */
  if (event == Ion::Events::Back && s_activeApp != nullptr
      && s_activeApp->snapshot()->descriptor()->homeVisibility() == App::Descriptor::HomeVisibility::LaboOnly) {
    App::Snapshot * labo = laboAppSnapshot();
    if (labo != nullptr) {
      Labo::RequestMenuOnNextOpen();
      switchTo(labo);
      return true;
    }
  }
  // If key home or key back is pressed, we switch to the home app.
  if (event == Ion::Events::Home || event == Ion::Events::Back) {
    switchTo(appSnapshotAtIndex(0));
    return true;
  }
  // If shift + Home are pressed, we switch to the first app.
  if (event == Ion::Events::ShiftHome) {
    switchTo(appSnapshotAtIndex(1));
    return true;
  }

  // Iterate through the switch events to find the one that matches the event, if one match, switch to the app at the index of the switch event.
  /* NUM : jamais vers une app du Labo (le code serait contourné), ni vers
   * le Labo caché */
  for(int i = 0; i < std::min((int) (sizeof(switch_events) / sizeof(Ion::Events::Event)), APPS_CONTAINER_SNAPSHOT_COUNT); i++) {
    if (event == switch_events[i]) {
      App::Snapshot * target = appSnapshotAtIndex(i+1);
      if (!Labo::OpenableByShortcut(target->descriptor())) {
        return true;
      }
      m_window.redraw(true);
      switchTo(target);
      return true;
    }
  }

  // EE : Paramètres (cherchés par leur nom : l'index dépend de EPSILON_APPS)
  if (event == Ion::Events::EE) {
    for (int i = 1; i < numberOfApps(); i++) {
      if (appSnapshotAtIndex(i)->descriptor()->name() == I18n::Message::SettingsApp) {
        switchTo(appSnapshotAtIndex(i));
        break;
      }
    }
    return true;
  }

  // Add Shift + Ans shortcut to go to the previous app
  if (event == Ion::Events::ShiftAns) {
    App::Snapshot * previous = appSnapshotAtIndex(m_lastAppIndex);
    if (Labo::OpenableByShortcut(previous->descriptor())) {
      switchTo(previous);
    }
    return true;
  }

  // If the event is the OnOff key, we suspend the calculator.
  if (event == Ion::Events::OnOff) {
    /* NUM Link : on quitte d'abord l'application qui tient la liaison (BYE,
     * liaison fermée), pour ne pas s'endormir avec l'USB en mode NUM Link */
    if (Ion::USB::Link::isActive()) {
      switchTo(appSnapshotAtIndex(0));
    }
    suspend(true);
    return true;
  }
  // If the event is a brightness event, we update the brightness according to the event.
  if (event == Ion::Events::BrightnessPlus || event == Ion::Events::BrightnessMinus) {
      int delta = Ion::Backlight::MaxBrightness/GlobalPreferences::NumberOfBrightnessStates;
      int NumberOfStepsPerShortcut = GlobalPreferences::sharedGlobalPreferences()->brightnessShortcut();
      int direction = (event == Ion::Events::BrightnessPlus) ? NumberOfStepsPerShortcut*delta : -delta*NumberOfStepsPerShortcut;
      GlobalPreferences::sharedGlobalPreferences()->setBrightnessLevel(GlobalPreferences::sharedGlobalPreferences()->brightnessLevel()+direction);
  }
  // Else, the event was not processed.
  return false;
}

bool AppsContainer::updateNumStatus() {
  NumStatus status = {false, false, 0, Link::k_moduleUnknownSignal, nullptr, Link::NoticeSerial(), 0, 0};
  if (s_activeApp != nullptr) {
    App::Descriptor * descriptor = s_activeApp->snapshot()->descriptor();
    App::Descriptor::HomeVisibility visibility = descriptor->homeVisibility();
    status.visible = visibility != App::Descriptor::HomeVisibility::Always
      && (visibility != App::Descriptor::HomeVisibility::LaboEntry || Labo::Unlocked())
      && !descriptor->fullScreen() && !m_temporaryFullScreen && Link::CablePlugged();
  }
  if (status.visible) {
    status.session = Link::SessionConnected();
    Link::ModuleState state = Link::LastModuleState();
    status.flags = state.flags;
    status.signal = state.signal;
    uint64_t now = Ion::Timing::millis();
    const Link::Notice * notice = Link::BannerNotice(now);
    status.banner = notice != nullptr ? notice->text : nullptr;
    status.kind = notice != nullptr ? static_cast<uint8_t>(notice->kind) : 0;
    status.reveal = Link::BannerReveal(now, Metric::TitleBarHeight);
  }
  return m_window.setNumStatus(status);
}

bool AppsContainer::openNotice(int index) {
  const Link::Notice * notice = Link::NoticeAt(index);
  if (notice == nullptr) {
    return false;
  }
  I18n::Message app = I18n::Message::WirelessApp;
  switch (notice->kind) {
    case Link::NoticeKind::Message:
    case Link::NoticeKind::PeerJoined:
      app = I18n::Message::ChatApp;
      break;
    case Link::NoticeKind::Headset:
    case Link::NoticeKind::HeadsetLost:
      Wireless::SetStartScreen(Wireless::StartScreen::Audio);
      break;
    case Link::NoticeKind::PairRequest:
      Wireless::SetStartScreen(Wireless::StartScreen::Pairing);
      break;
    case Link::NoticeKind::PongInvite:
      app = I18n::Message::PongApp;
      break;
    default:
      Wireless::SetStartScreen(Wireless::StartScreen::Home);
      break;
  }
  Link::DismissBanner();
  for (int i = 1; i < numberOfApps(); i++) {
    App::Snapshot * snapshot = appSnapshotAtIndex(i);
    if (snapshot->descriptor()->name() == app) {
      if (s_activeApp == nullptr || s_activeApp->snapshot() != snapshot) {
        switchTo(snapshot);
      }
      return true;
    }
  }
  return false;
}

App::Snapshot * AppsContainer::laboAppSnapshot() {
  for (int i = 1; i < numberOfApps(); i++) {
    if (appSnapshotAtIndex(i)->descriptor()->homeVisibility() == App::Descriptor::HomeVisibility::LaboEntry) {
      return appSnapshotAtIndex(i);
    }
  }
  return nullptr;
}

bool AppsContainer::switchTo(App::Snapshot * snapshot) {
  // Get app index of the snapshot
  int m_appIndexToSwitch = appIndexFromSnapshot(snapshot);
  // If the app is home, skip app index saving
  if (m_appIndexToSwitch != 0) {
    // Save last app index
    m_lastAppIndex = m_currentAppIndex;
    // Save current app index
    m_currentAppIndex = m_appIndexToSwitch;
  }
  if (s_activeApp && snapshot != s_activeApp->snapshot()) {
    resetShiftAlphaStatus();
  }
  if (snapshot == hardwareTestAppSnapshot() || snapshot == onBoardingAppSnapshot()
      || (snapshot != nullptr && snapshot->descriptor()->fullScreen())) {
    m_window.hideTitleBarView(true);
  } else {
    m_window.hideTitleBarView(false);
  }
  if (snapshot) {
    m_window.setTitle(snapshot->descriptor()->upperName());
  }
  m_temporaryFullScreen = false;
  bool switched = Container::switchTo(snapshot);
  // NUM : répétition des flèches propre à l'application active (A2)
  App::Snapshot * active = s_activeApp != nullptr ? s_activeApp->snapshot() : nullptr;
  Ion::Events::setKeyRepeatInterval(active != nullptr && active->descriptor()->slowKeyRepeat()
                                    ? Ion::Events::k_slowKeyRepeatIntervalMs
                                    : Ion::Events::k_defaultKeyRepeatIntervalMs);
  return switched;
}

void AppsContainer::run() {
  KDRect screenRect = KDRect(0, 0, Ion::Display::Width, Ion::Display::Height);
  window()->setFrame(screenRect, false);
  Ion::Display::pushRectUniform(screenRect, KDColorWhite);
  refreshPreferences();

  /* ExceptionCheckpoint stores the value of the stack pointer when setjump is
   * called. During a longjump, the stack pointer is set to this stored stack
   * pointer value, so the method where we call setjump must remain in the call
   * tree for the jump to work. */
  Poincare::ExceptionCheckpoint ecp(false);

  if (ExceptionRun(ecp)) {
    /* Normal execution. The exception checkpoint must be created before
     * switching to the first app, because the first app might create nodes on
     * the pool. */
    bool switched;
    /* NUM : démarrage qui suit un flash lancé depuis le Labo (le code DFU a
     * relancé le slot A sans passer par le bootloader). Le Labo, qui était
     * ouvert et déverrouillé, se rouvre sur « Mise à jour terminée » : sa
     * liaison laisse le module vérifier la nouvelle version. */
    if (Ion::USB::takeUpdateBootFlag() && laboAppSnapshot() != nullptr) {
      Labo::Activate();
      Labo::RequestUpdateDone();
      m_startAppSnapshot = laboAppSnapshot();
    }
    if (m_startAppSnapshot != nullptr) {
      switched = switchTo(m_startAppSnapshot);
    } else {
      switched = switchTo(initialAppSnapshot());
    }

    assert(switched);
    (void) switched; // Silence compilation warning about unused variable.
  } else {
    // Exception
    if (s_activeApp != nullptr) {
      /* The app models can reference layouts or expressions that have been
       * destroyed from the pool. To avoid using them before packing the app
       * (in App::willBecomeInactive for instance), we tidy them early on. */
      s_activeApp->snapshot()->tidy();
      /* When an app encountered an exception due to a full pool, the next time
       * the user enters the app, the same exception could happen again which
       * would prevent from reopening the app. To avoid being stuck outside the
       * app causing the issue, we reset its snapshot when leaving it due to
       * exception. For instance, the calculation app can encounter an
       * exception when displaying too many huge layouts, if we don't clean the
       * history here, we will be stuck outside the calculation app. */
      s_activeApp->snapshot()->reset();
    }
    bool switched = switchTo(appSnapshotAtIndex(0));
    assert(switched);
    (void) switched; // Silence compilation warning about unused variable.
    Poincare::Tidy();
    s_activeApp->displayWarning(I18n::Message::PoolMemoryFull1, I18n::Message::PoolMemoryFull2, true);
  }
  Container::run();
  switchTo(nullptr);
}

void AppsContainer::updateChargeLED(bool plugged, bool charging) {
  Ion::LED::setColor(plugged ? (charging ? KDColorOrange : KDColorGreen) : KDColorBlack);
}

bool AppsContainer::updateBatteryState() {
  /* NUM : état filtré (Shared::ChargeIndicator) : batterie pleine avec le Pi
   * branché, la recharge d'entretien ne fait plus clignoter l'icône ni la LED */
  bool plugged = Ion::USB::isPlugged();
  bool charging = m_chargeIndicator.update(plugged, Ion::Battery::isCharging(), Ion::Timing::millis());
  Ion::Battery::Charge level = plugged && m_chargeIndicator.showsFull() ? Ion::Battery::Charge::FULL : Ion::Battery::level();
  updateChargeLED(plugged, charging);
  bool batteryLevelUpdated = m_window.updateBatteryLevel(level);
  bool pluggedStateUpdated = m_window.updatePluggedState();
  bool chargingStateUpdated = m_window.updateIsChargingState(charging);
  if (batteryLevelUpdated || pluggedStateUpdated || chargingStateUpdated) {
    return true;
  }
  return false;
}

void AppsContainer::refreshPreferences() {
  m_suspendTimer.reset(GlobalPreferences::sharedGlobalPreferences()->idleBeforeSuspendSeconds()*1000/Timer::TickDuration);
  m_backlightDimmingTimer.reset(GlobalPreferences::sharedGlobalPreferences()->idleBeforeDimmingSeconds()*1000/Timer::TickDuration);
  m_window.refreshPreferences();
}

void AppsContainer::reloadTitleBarView() {
  m_window.reloadTitleBarView();
}

void AppsContainer::shutdownDueToLowBattery() {
  if (Ion::Battery::level() != Ion::Battery::Charge::EMPTY) {
  /* We early escape here. When the battery switches from LOW to EMPTY, it
   * oscillates a few times before stabilizing to EMPTY. So we might call
   * 'shutdownDueToLowBattery' but the battery level still answers LOW instead
   * of EMPTY. We want to avoid uselessly redrawing the whole window in that
   * case. */
    return;
  }
  while (Ion::Battery::level() == Ion::Battery::Charge::EMPTY && !Ion::USB::isPlugged()) {
    Ion::Backlight::setBrightness(0);
    /* If the low battery event happened during the Power-On Self-Test, a
     * LED might have stayed lit up. */
    Ion::LED::setColor(KDColorBlack);
    m_emptyBatteryWindow.redraw(true);
    Ion::Timing::msleep(3000);
    Ion::Power::suspend();
  }
  window()->redraw(true);
}

void AppsContainer::setShiftAlphaStatus(Ion::Events::ShiftAlphaStatus newStatus) {
  Ion::Events::setShiftAlphaStatus(newStatus);
  updateAlphaLock();
}

bool AppsContainer::updateAlphaLock() {
  return m_window.updateAlphaLock();
}

OnBoarding::PromptController * AppsContainer::promptController() {
  if (k_promptNumberOfMessages == 0) {
    return nullptr;
  }
  return &m_promptController;
}

void AppsContainer::redrawWindow(bool force) {
  m_window.redraw(force);
}

void AppsContainer::setTemporaryFullScreen(bool on) {
  if (on == m_temporaryFullScreen) {
    return;
  }
  m_temporaryFullScreen = on;
  bool appFullScreen = s_activeApp != nullptr && s_activeApp->snapshot()->descriptor()->fullScreen();
  m_window.hideTitleBarView(on || appFullScreen);
  updateNumStatus();
}

bool AppsContainer::enterFlashMode(uint32_t expectedSize) {
  /* Labo > Outils > Flash : même écran et même mode DFU qu'au branchement
   * dans Upsilon, mais seulement à la demande. */
  if (!Ion::USB::isPlugged() || Ion::USB::Link::isActive()) {
    return false;
  }
  updateBatteryState();
  USB::SetModuleUpdate(expectedSize != 0);
  if (!switchTo(usbConnectedAppSnapshot())) {
    return false;
  }
  window()->redraw(true);
  Ion::USB::enable();
  /* Bloque jusqu'à Retour, débranchement ou fin du flash. Après un flash
   * réussi, on n'en revient pas : le nouveau NUM démarre (Device::leave). */
  Ion::USB::UpdateInfo info = {expectedSize};
  Ion::USB::DFU(true, expectedSize != 0 ? &info : nullptr);
#if !NUM_USB_AUTO_DFU
  Ion::USB::disable();
#endif
  updateBatteryState();
  // Retour au menu du Labo, sans redemander le code
  App::Snapshot * labo = laboAppSnapshot();
  Labo::RequestMenuOnNextOpen();
  switchTo(labo != nullptr ? labo : appSnapshotAtIndex(0));
  return true;
}

void AppsContainer::storageDidChangeForRecord(const Ion::Storage::Record record) {
  if (s_activeApp) {
    s_activeApp->snapshot()->storageDidChangeForRecord(record);
  }
}

void AppsContainer::storageIsFull() {
  if (s_activeApp) {
    s_activeApp->displayWarning(I18n::Message::StorageMemoryFull1, I18n::Message::StorageMemoryFull2, true);
  }
}

Window * AppsContainer::window() {
  return &m_window;
}

void AppsContainer::resetShiftAlphaStatus() {
  Ion::Events::setShiftAlphaStatus(Ion::Events::ShiftAlphaStatus::Default);
  updateAlphaLock();
}
