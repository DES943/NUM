#ifndef WIRELESS_WIRELESS_CONTROLLER_H
#define WIRELESS_WIRELESS_CONTROLLER_H

#include <escher.h>
#include <apps/shared/link/session.h>
#include "protocol.h"

namespace Wireless {

// Écran ouvert depuis le Labo (onglet Sans-fil)
enum class StartScreen : uint8_t { Home = 0, Modules = 1, Bluetooth = 2, PiState = 3 };
void SetStartScreen(StartScreen screen);

/* Écran en lignes : chaque ligne a son texte et son style ; seule une ligne
 * qui change est redessinée, chaque pixel une fois. */
class LinesView : public View {
public:
  static constexpr int k_lines = 12;
  static constexpr int k_lineLength = 64;
  static constexpr int k_columns = 44;       // glyphes de 7 px sur 320 px, marges comprises
  enum class Style : uint8_t { Title, Text, Dim, Item, Selected, Error, Input };
  LinesView();
  void drawRect(KDContext * ctx, KDRect rect) const override;
  void setLine(int line, const char * text, Style style = Style::Text);
  void reloadAll() { markRectAsDirty(bounds()); }
private:
  static constexpr KDCoordinate k_top = 3;
  static constexpr KDCoordinate k_lineHeight = 18;
  KDRect lineRect(int line) const { return KDRect(0, k_top + line * k_lineHeight, bounds().width(), k_lineHeight); }
  char m_text[k_lines][k_lineLength];
  Style m_style[k_lines];
};

/* Sans-fil (Labo > Sans-fil) : état du Wi-Fi du Pi, réseaux, réseau du Pi,
 * modules NUM voisins, Bluetooth. Tout passe par le service du port 6
 * (protocol.h) ; le mot de passe tapé part au Pi puis est effacé. */
class WirelessController : public ViewController, public Timer, private Link::PairingHandler {
public:
  WirelessController(Responder * parentResponder, Link::Session * session);
  ~WirelessController();
  View * view() override { return &m_view; }
  bool handleEvent(Ion::Events::Event event) override;
  void viewWillAppear() override;
  void viewDidDisappear() override;

private:
  enum class Mode : uint8_t { Home, List, Password, Code, Message, Busy, PiState, Confirm, Shutdown };
  enum class Item : uint8_t { Connect, Create, Stop, Forget, Modules, Unlink, Bluetooth, PiState,
                              RestartWifi, RebootPi, PowerOffPi, Refresh };
  static constexpr int k_maxEntries = 24;
  static constexpr int k_maxItems = 12;
  static constexpr uint64_t k_piStatePeriodMs = 2000;   // état du Pi redemandé
  static constexpr int k_listRows = 8;
  static constexpr int k_messageLines = 8;
  static constexpr uint64_t k_shortTimeoutMs = 15000;
  static constexpr uint64_t k_longTimeoutMs = 80000;
  static constexpr uint64_t k_codeTimeoutMs = 130000;
  static constexpr uint64_t k_restartTimeoutMs = 250000;   // quatre étapes de réparation au plus

  bool fire() override;
  bool pairingNoticeReceived(const uint8_t * data, size_t length) override;
  void update();
  void receive();
  void handleMessage(const uint8_t * data, size_t length);
  bool send(const uint8_t * data, size_t length, uint64_t timeoutMs);
  bool sendSimple(uint8_t request, uint64_t timeoutMs = k_shortTimeoutMs);
  void startList(ListKind kind);
  void choose();
  void chooseEntry();
  void sendPassword();
  void sendCode();
  void wipeInput();
  void wipeDeferred();
  void showMessage(I18n::Message title, const char * text, bool error);
  void setMode(Mode mode);
  int items(Item * out) const;
  void render();
  void renderHome();
  void renderList();
  void renderInput();
  void renderMessage();
  void renderPiState();
  void renderConfirm();
  void renderShutdown();
  void confirm();
  void askPiState();
  int wrap(const char * text, int firstLine, int maxLines, LinesView::Style style);

  LinesView m_view;
  Link::Session * m_session;
  Mode m_mode;
  Mode m_previousMode;               // avant un message d'appairage
  Status m_status;
  ListKind m_listKind;
  Entry m_entries[k_maxEntries];
  int m_entryCount;
  bool m_listDone;
  char m_listError[k_textSize];
  int m_selection;
  int m_scroll;
  char m_target[k_nameSize];         // réseau ou module choisi
  bool m_targetSecured;
  char m_input[k_passwordSize];      // mot de passe ou code : effacé dès l'envoi
  int m_inputLength;
  I18n::Message m_messageTitle;
  bool m_messageError;
  char m_message[k_textSize + 2 * k_nameSize + k_passwordSize];
  uint8_t m_waitingFor;              // demande sans réponse (0 : aucune)
  uint8_t m_deferred[k_maxMessage];  // demande faite avant la connexion : partira à la connexion
  size_t m_deferredLength;
  uint64_t m_waitingSince;
  uint64_t m_timeoutMs;
  uint64_t m_connectedSince;
  bool m_wasConnected;
  bool m_noAnswer;
  StartScreen m_start;
  PiState m_piState;
  uint64_t m_piStateAskedAt;
  Item m_confirmItem;                // action à confirmer (Wi-Fi, redémarrage, arrêt du Pi)
  bool m_shutdownLost;               // arrêt du Pi : liaison perdue, on peut débrancher
};

}

#endif
