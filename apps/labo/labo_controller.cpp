#include "labo_controller.h"
#include "labo_code.h"
#include <apps/shared/link/module_info.h>
#include <apps/shared/link/presence.h>
#include <apps/shared/link/notifications.h>
#include "session.h"
#include "../apps_container.h"
#include "../wireless/wireless_controller.h"
#include "../global_preferences.h"
#include "apps/i18n.h"
#include <apps/shared/link/session.h>
#include <ion.h>
#include <ion/usb.h>
#include <string.h>

namespace Labo {

static const struct {
  Ion::Events::Event event;
  char digit;
} k_digits[] = {
  {Ion::Events::Zero, '0'}, {Ion::Events::One, '1'}, {Ion::Events::Two, '2'},
  {Ion::Events::Three, '3'}, {Ion::Events::Four, '4'}, {Ion::Events::Five, '5'},
  {Ion::Events::Six, '6'}, {Ion::Events::Seven, '7'}, {Ion::Events::Eight, '8'},
  {Ion::Events::Nine, '9'},
};

LaboController::LaboController(Responder * parentResponder, Link::Session * session, Lockout * lockout, Menu * menu, bool openMenu) :
  ViewController(parentResponder),
  Timer(1),
  m_screen(),
  m_pad(),
  m_session(session),
  m_noticeSerial(0),
  m_lockout(lockout),
  m_menu(menu),
  m_view(&m_screen),
  m_revealing(false)
{
  m_screen.mode = openMenu ? HomeMode() : Screen::Mode::Code;
  m_screen.noModuleRow = 0;
  m_screen.phase = 0;
  m_screen.noticeRow = 0;
  m_screen.info = Screen::Info::None;
  m_screen.pad = &m_pad;
  m_screen.menu = m_menu;
  m_screen.now = Ion::Timing::millis();
  updateLock(false);
}

void LaboController::viewWillAppear() {
  ViewController::viewWillAppear();
  setNext(nullptr);              // voir ChatController::viewWillAppear
  AppsContainer::sharedAppsContainer()->addTimer(this);
  m_view.reloadAll();
}

void LaboController::viewDidDisappear() {
  AppsContainer::sharedAppsContainer()->removeTimer(this);
  ViewController::viewDidDisappear();
}

Screen::Mode LaboController::HomeMode() {
  /* Le Pi est alimenté par la calculatrice et la relie en USB : sans câble
   * (VBUS), pas de module. Un chargeur seul compte comme branché ; les apps
   * montrent alors leur écran d'attente. */
  return Link::CablePlugged() ? Screen::Mode::Menu : Screen::Mode::NoModule;
}

void LaboController::setMode(Screen::Mode mode) {
  m_screen.mode = mode;
  SetUnlocked(mode != Screen::Mode::Code);
  if (mode == Screen::Mode::Diagnostic) {
    updateDiagnostic(false);
  }
  m_view.reloadAll();
}

bool LaboController::handleEvent(Ion::Events::Event event) {
  m_screen.now = Ion::Timing::millis();
  if (event == Ion::Events::LinkData) {
    updateLink();
    return true;
  }
  switch (m_screen.mode) {
    case Screen::Mode::Code:
      return handleCodeEvent(event);
    case Screen::Mode::Menu:
      return handleMenuEvent(event);
    case Screen::Mode::ConfirmHide:
      if (event == Ion::Events::OK || event == Ion::Events::EXE) {
        Deactivate();
        AppsContainer * container = AppsContainer::sharedAppsContainer();
        container->switchTo(container->appSnapshotAtIndex(0));
        return true;
      }
      if (event == Ion::Events::Back) {
        setMode(HomeMode());
        return true;
      }
      return false;
    case Screen::Mode::NoModule:
      return handleNoModuleEvent(event);
    case Screen::Mode::Notices:
      return handleNoticesEvent(event);
    case Screen::Mode::FlashCable:
      /* Câble branché : événement USBPlug (pas la minuterie, dont la boucle
       * suivrait encore ce contrôleur détruit par le changement d'app) */
      if (event == Ion::Events::USBPlug && Ion::USB::isPlugged()) {
        AppsContainer::sharedAppsContainer()->enterFlashMode();
        return true;
      }
      if (event == Ion::Events::Back) {
        setMode(HomeMode());
        return true;
      }
      return event.isKeyboardEvent() && event != Ion::Events::OnOff && event != Ion::Events::Home;
    case Screen::Mode::Diagnostic:
      if (event == Ion::Events::Back || event == Ion::Events::OK || event == Ion::Events::EXE) {
        setMode(HomeMode());
        return true;
      }
      return false;
  }
  return false;
}

bool LaboController::handleCodeEvent(Ion::Events::Event event) {
  // Retour : annule et revient à l'Accueil (géré par le conteneur)
  if (event == Ion::Events::Back || event == Ion::Events::Home) {
    return false;
  }
  if (m_lockout->locked(m_screen.now)) {
    return true;                 // touches ignorées pendant le blocage
  }
  if (event == Ion::Events::Backspace) {
    if (m_pad.backspace()) {
      m_view.reloadCode();
    }
    return true;
  }
  for (const auto & d : k_digits) {
    if (event != d.event) {
      continue;
    }
    if (!m_pad.add(d.digit, m_screen.now)) {
      return true;
    }
    if (m_screen.info != Screen::Info::None) {
      m_screen.info = Screen::Info::None;
      m_view.reloadInfo();
    }
    if (!m_pad.complete()) {
      m_revealing = true;
      m_view.reloadCode();
      return true;
    }
    // 4 chiffres : vérification tout de suite
    if (m_pad.hash() == k_laboCodeHash) {
      m_lockout->succeed();
      m_pad.clear();
      m_menu->reset();
      setMode(HomeMode());
      return true;
    }
    m_pad.clear();
    m_revealing = false;
    if (m_lockout->fail(m_screen.now)) {
      updateLock(false);
    } else {
      m_screen.info = Screen::Info::Wrong;
      m_screen.attemptsLeft = m_lockout->attemptsLeft();
    }
    m_view.reloadCode();
    m_view.reloadInfo();
    return true;
  }
  // OK, flèches… : rien à faire ici, mais pas de sortie involontaire
  return event.isKeyboardEvent() && event != Ion::Events::OnOff && event != Ion::Events::Home;
}

bool LaboController::handleNoModuleEvent(Ion::Events::Event event) {
  if (event == Ion::Events::USBPlug) {
    if (Link::CablePlugged()) {
      setMode(Screen::Mode::Menu);
    }
    return true;
  }
  if (event == Ion::Events::Up || event == Ion::Events::Down) {
    int row = m_screen.noModuleRow + (event == Ion::Events::Down ? 1 : -1);
    if (row >= 0 && row < k_numberOfEntriesWithoutModule) {
      m_screen.noModuleRow = row;
      m_view.reloadNoModuleRows();
    }
    return true;
  }
  if (event == Ion::Events::OK || event == Ion::Events::EXE) {
    open(k_entriesWithoutModule[m_screen.noModuleRow]);
    return true;
  }
  return false;                  // Retour, Home : l'Accueil
}

bool LaboController::handleNoticesEvent(Ion::Events::Event event) {
  if (event == Ion::Events::Up || event == Ion::Events::Down) {
    int row = m_screen.noticeRow + (event == Ion::Events::Down ? 1 : -1);
    if (row >= 0 && row < Link::NoticeCount()) {
      m_screen.noticeRow = row;
      m_view.reloadNotices();
    }
    return true;
  }
  if (event == Ion::Events::OK || event == Ion::Events::EXE) {
    openNotice(m_screen.noticeRow);
    return true;
  }
  if (event == Ion::Events::Back) {
    setMode(HomeMode());
    return true;
  }
  return false;
}

void LaboController::openNotice(int index) {
  if (index < Link::NoticeCount()) {
    AppsContainer::sharedAppsContainer()->openNotice(index);
  }
}

/* Liaison du menu : seulement avec le câble (sans lui, rien à attendre).
 * Les messages du canal 2 ne sont pas pour le menu : jetés ; MODULE et
 * NOTIFY sont traités par la session elle-même. */
void LaboController::updateLink() {
  if (m_screen.mode == Screen::Mode::FlashCable || m_screen.mode == Screen::Mode::Code || !Link::CablePlugged()) {
    return;
  }
  m_session->update(m_screen.now);
  uint8_t port;
  uint8_t buffer[64];
  size_t length;
  while (m_session->receiveNormal(&port, buffer, sizeof(buffer), &length)) {
  }
  if (m_screen.mode == Screen::Mode::Notices && Link::NoticeSerial() != m_noticeSerial) {
    m_noticeSerial = Link::NoticeSerial();
    if (m_screen.noticeRow >= Link::NoticeCount()) {
      m_screen.noticeRow = 0;
    }
    m_view.reloadNotices();
  }
}

bool LaboController::handleMenuEvent(Ion::Events::Event event) {
  if (event == Ion::Events::USBPlug) {
    if (!Link::CablePlugged()) {
      setMode(Screen::Mode::NoModule);
    }
    return true;
  }
  if (event == Ion::Events::Left || event == Ion::Events::Right) {
    m_menu->nextTab(event == Ion::Events::Right ? 1 : -1);
    m_view.reloadTabs();
    return true;
  }
  if (event == Ion::Events::Up || event == Ion::Events::Down) {
    int before = m_menu->row();
    if (m_menu->moveRow(event == Ion::Events::Down ? 1 : -1)) {
      m_view.reloadRows(before, m_menu->row());
    }
    return true;
  }
  if (event == Ion::Events::OK || event == Ion::Events::EXE) {
    open(m_menu->selected());
    return true;
  }
  return false;                  // Retour, Home : l'Accueil
}

static ::App::Snapshot * SnapshotNamed(I18n::Message name) {
  AppsContainer * container = AppsContainer::sharedAppsContainer();
  for (int i = 1; i < container->numberOfApps(); i++) {
    ::App::Snapshot * snapshot = container->appSnapshotAtIndex(i);
    if (snapshot->descriptor()->name() == name) {
      return snapshot;
    }
  }
  return nullptr;
}

void LaboController::open(Entry entry) {
  if (NeedsModule(entry) && !Link::CablePlugged()) {
    setMode(Screen::Mode::NoModule);
    return;
  }
  I18n::Message app = I18n::Message::Default;
  switch (entry) {
    case Entry::Chat: app = I18n::Message::ChatApp; break;
    case Entry::Files: app = I18n::Message::FilesApp; break;
    case Entry::Strates: app = I18n::Message::StratesApp; break;
    case Entry::Pong: app = I18n::Message::PongApp; break;
    case Entry::Video: app = I18n::Message::VideoApp; break;
    case Entry::Testbench: app = I18n::Message::TestbenchApp; break;
    case Entry::WirelessNetworks:
    case Entry::WirelessModules:
    case Entry::WirelessBluetooth:
    case Entry::WirelessPiState:
    case Entry::WirelessAudio:
      Wireless::SetStartScreen(entry == Entry::WirelessModules ? Wireless::StartScreen::Modules
                               : (entry == Entry::WirelessAudio ? Wireless::StartScreen::Audio
                               : (entry == Entry::WirelessPiState || entry == Entry::WirelessBluetooth
                                  ? Wireless::StartScreen::Module : Wireless::StartScreen::Home)));
      app = I18n::Message::WirelessApp;
      break;
    case Entry::Diagnostic:
      setMode(Screen::Mode::Diagnostic);
      return;
    case Entry::Hide:
      setMode(Screen::Mode::ConfirmHide);
      return;
    case Entry::Notices:
      m_screen.noticeRow = 0;
      m_noticeSerial = Link::NoticeSerial();
      setMode(Screen::Mode::Notices);
      return;
    case Entry::Flash:
      /* Câble branché : mode mise à jour tout de suite (le conteneur ferme le
       * Labo, ce contrôleur n'existe plus au retour). Sinon, on attend le
       * câble (événement USBPlug). */
      // La liaison du menu se ferme d'abord : le mode DFU a besoin de l'USB
      m_session->close();
      Ion::USB::Link::stop();
      if (!AppsContainer::sharedAppsContainer()->enterFlashMode()) {
        setMode(Screen::Mode::FlashCable);
      }
      return;
    default:
      return;                    // prévues, pas encore visibles
  }
  ::App::Snapshot * snapshot = SnapshotNamed(app);
  if (snapshot != nullptr) {
    AppsContainer::sharedAppsContainer()->switchTo(snapshot);
  }
}

void LaboController::updateLock(bool redraw) {
  uint64_t now = m_screen.now;
  if (m_lockout->locked(now)) {
    int seconds = m_lockout->remainingSeconds(now);
    if (m_screen.info != Screen::Info::Locked || m_screen.lockSeconds != seconds) {
      m_screen.info = Screen::Info::Locked;
      m_screen.lockSeconds = seconds;
      if (redraw) {
        m_view.reloadInfo();
        m_view.reloadCode();
      }
    }
  } else if (m_screen.info == Screen::Info::Locked) {
    m_screen.info = Screen::Info::Unlocked;
    if (redraw) {
      m_view.reloadInfo();
      m_view.reloadCode();
    }
  }
}

// Pas de printf : nombres composés à la main
static void Append(char * buffer, const char * text) {
  strlcat(buffer, text, Screen::k_lineLength);
}

static void AppendNumber(char * buffer, uint32_t value) {
  char digits[11];
  int n = 0;
  do {
    digits[n++] = '0' + value % 10;
    value /= 10;
  } while (value > 0 && n < 10);
  char text[11];
  for (int i = 0; i < n; i++) {
    text[i] = digits[n - 1 - i];
  }
  text[n] = 0;
  Append(buffer, text);
}

void LaboController::updateDiagnostic(bool redraw) {
  char lines[Screen::k_diagnosticLines][Screen::k_lineLength];
  for (int i = 0; i < Screen::k_diagnosticLines; i++) {
    lines[i][0] = 0;
  }
  // Câble USB
  Append(lines[0], I18n::translate(I18n::Message::LaboUsbCable));
  Append(lines[0], I18n::translate(Link::CablePlugged() ? I18n::Message::LaboUsbPlugged : I18n::Message::LaboUsbUnplugged));
  // NUM Link : ouverte seulement dans les apps du Labo
  Append(lines[1], I18n::translate(I18n::Message::LaboLinkLabel));
  Append(lines[1], I18n::translate(Ion::USB::Link::isActive() ? I18n::Message::LaboLinkOpen : I18n::Message::LaboLinkClosed));
  // Version de NUM et son commit, comme dans Réglages > À propos
  Append(lines[2], I18n::translate(I18n::Message::LaboVersionLabel));
  Append(lines[2], "NUM " NUM_VERSION " (");
  Append(lines[2], Ion::patchLevel());
  Append(lines[2], ")");
  // Mémoire libre (stockage des scripts et données)
  Append(lines[3], I18n::translate(I18n::Message::LaboMemoryLabel));
  AppendNumber(lines[3], Ion::Storage::sharedStorage()->availableSize() / 1024);
  Append(lines[3], I18n::translate(I18n::Message::LaboMemoryOf));
  AppendNumber(lines[3], Ion::Storage::k_storageSize / 1024);
  Append(lines[3], I18n::translate(I18n::Message::LaboKilobytes));
  // Dernier banc reçu de pi-sim depuis le démarrage
  const Link::LastBench & bench = Link::lastBench();
  Append(lines[4], I18n::translate(I18n::Message::LaboBenchLabel));
  if (!bench.valid) {
    Append(lines[4], I18n::translate(I18n::Message::LaboBenchNone));
  } else {
    AppendNumber(lines[4], bench.bytes / 1024);
    Append(lines[4], I18n::translate(bench.sent ? I18n::Message::LaboBenchSent : I18n::Message::LaboBenchReceived));
    if (!bench.sent) {
      Append(lines[4], ", ");
      AppendNumber(lines[4], bench.lost);
      Append(lines[4], I18n::translate(I18n::Message::LaboBenchLost));
    }
  }
  // Module NUM (nom donné par le Pi, message MODULE)
  Append(lines[5], I18n::translate(I18n::Message::LaboModuleLabel));
  if (Link::ModuleName()[0] == 0) {
    Append(lines[5], I18n::translate(I18n::Message::LaboModuleNone));
  } else {
    Append(lines[5], Link::ModuleName());
  }
  for (int i = 0; i < Screen::k_diagnosticLines; i++) {
    if (strcmp(lines[i], m_screen.diagnostic[i]) != 0) {
      strlcpy(m_screen.diagnostic[i], lines[i], Screen::k_lineLength);
      if (redraw) {
        m_view.reloadDiagnosticLine(i);
      }
    }
  }
}

bool LaboController::fire() {
  m_screen.now = Ion::Timing::millis();
  updateLink();
  if (m_screen.mode == Screen::Mode::Code) {
    // Le dernier chiffre se masque
    if (m_revealing && !m_pad.revealing(m_screen.now)) {
      m_revealing = false;
      m_view.reloadCode();
    }
    updateLock(true);
  } else if (m_screen.mode == Screen::Mode::Diagnostic) {
    updateDiagnostic(true);
  } else if (m_screen.mode == Screen::Mode::NoModule) {
    if (Link::CablePlugged()) {
      setMode(Screen::Mode::Menu);   // filet si USBPlug a été manqué
    } else {
      m_screen.phase = (m_screen.phase + 4) % 12;
      m_view.reloadScene();
    }
  } else if (m_screen.mode == Screen::Mode::Menu && !Link::CablePlugged()) {
    setMode(Screen::Mode::NoModule);
  }
  /* Vrai : escher redessine ; sans zone salie, Window::redraw ne fait rien
   * (pas même l'attente de l'écran) */
  return true;
}

}
