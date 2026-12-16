#ifndef WIRELESS_WIRELESS_CONTROLLER_H
#define WIRELESS_WIRELESS_CONTROLLER_H

#include <escher.h>
#include <apps/shared/link/waiting_view.h>
#include <apps/shared/link/session.h>
#include "protocol.h"
#include <apps/shared/link/num_icons.h>

namespace Wireless {

// Écran ouvert depuis le Labo (onglet Connexions)
enum class StartScreen : uint8_t { Home = 0, Modules = 1, Audio = 2, Module = 3, PiState = 4, Pairing = 5 };
void SetStartScreen(StartScreen screen);

/* Écran en lignes : chaque ligne a son texte et son style ; seule une ligne
 * qui change est redessinée, chaque pixel une fois. */
class LinesView : public View {
public:
  static constexpr int k_lines = 12;
  static constexpr int k_lineLength = 64;
  static constexpr int k_columns = 44;       // glyphes de 7 px sur 320 px, marges comprises
  /* Title : grand titre ; Card : bande d'état (fond pâle, icône en couleur) ;
   * Section : petit intertitre ; Item / Selected : actions et listes */
  enum class Style : uint8_t { Title, Text, Dim, Item, Selected, Error, Input, Card, Section, Good };
  using Icon = NumIcons::Icon;
  LinesView();
  void drawRect(KDContext * ctx, KDRect rect) const override;
  /* signal : % (barres à droite, 255 : aucune) ; chevron : « › » à droite ;
   * right : texte court aligné à droite (titre : nom du module) */
  void setLine(int line, const char * text, Style style = Style::Text, Icon icon = Icon::None,
               uint8_t signal = 255, bool chevron = false, const char * right = nullptr);
  void reloadAll() { markRectAsDirty(bounds()); }
  /* Panneau qui remplace les lignes first à last (calibrage du son) : sombre,
   * ou éclairé au moment du bip, avec le numéro du bip (0 : aucun) ;
   * first < 0 : aucun */
  void setPanel(int first, int last, bool lit, uint8_t number = 0);
  /* Anneau d'activité (NumIcons::DrawActivity) à la place des lignes first
   * à last, autour de l'icône de l'action ; first < 0 : aucun. La phase
   * ne salit que le carré de l'anneau. */
  void setActivity(int first, int last, Icon icon);
  void setActivityPhase(int phase);
  bool hasActivity() const { return m_activityFirst >= 0; }
private:
  static constexpr KDCoordinate k_top = 3;
  static constexpr KDCoordinate k_lineHeight = 18;
  static constexpr int k_rightLength = 20;
  KDRect lineRect(int line) const { return KDRect(0, k_top + line * k_lineHeight, bounds().width(), k_lineHeight); }
  void drawLine(KDContext * ctx, int line) const;
  bool inPanel(int line) const { return m_panelFirst >= 0 && line >= m_panelFirst && line <= m_panelLast; }
  bool inActivity(int line) const { return m_activityFirst >= 0 && line >= m_activityFirst && line <= m_activityLast; }
  KDRect activityArea() const;
  int m_activityFirst = -1;
  int m_activityLast = -1;
  Icon m_activityIcon = Icon::None;
  int m_activityPhase = 0;
  int m_panelFirst = -1;
  int m_panelLast = -1;
  bool m_panelLit = false;
  uint8_t m_panelNumber = 0;
  char m_text[k_lines][k_lineLength];
  char m_right[k_lines][k_rightLength];
  Style m_style[k_lines];
  Icon m_icon[k_lines];
  uint8_t m_signal[k_lines];
  bool m_chevron[k_lines];
};

/* Connexions (Labo > Connexions) : état du module (USB, Wi-Fi, appareil
 * relié, casque), puis les actions : se connecter à un module ou à un
 * réseau, partager le réseau du module, casque audio, réglages du module.
 * Tout passe par le service du port 6 (protocol.h) ; le mot de passe tapé
 * part au Pi puis est effacé. */
class WirelessController : public ViewController, public Timer, private Link::PairingHandler {
public:
  WirelessController(Responder * parentResponder, Link::Session * session);
  ~WirelessController();
  View * view() override { return &m_frame; }
  bool handleEvent(Ion::Events::Event event) override;
  void viewWillAppear() override;
  void viewDidDisappear() override;

private:
  /* Son (Labo > Médias > Son) : Audio ; « Ajouter un casque » : AddIntro
   * (consigne), List (casques trouvés), Busy (appairage), AddTest (son
   * d'essai), Calibrate, puis un message ; « Casques connus » : List, puis
   * HeadsetMenu (choisir, recalibrer, oublier) */
  enum class Mode : uint8_t { Home, ModuleMenu, Audio, List, Password, Code, Message, Busy, PiState, Confirm, Shutdown,
                              Calibrate, AddIntro, AddTest, HeadsetMenu };
  enum class Item : uint8_t { Connect, Create, Stop, Forget, Modules, Unlink, Bluetooth, PiState,
                              RestartWifi, RebootPi, PowerOffPi, Refresh, Audio, ModuleMenu,
                              AudioSearch, AudioReconnect, AudioDisconnect, AudioForget, AudioVolume,
                              AudioOffset, NewPassword, AudioCalibrate,
                              AudioAdd, AudioKnown, HeadsetChoose, HeadsetCalibrate, HeadsetForget,
                              TestHeard, TestReplay };
  static constexpr int k_maxEntries = 24;
  static constexpr int k_maxItems = 12;
  static constexpr uint64_t k_piStatePeriodMs = 2000;   // état du Pi redemandé
  static constexpr uint64_t k_scanPeriodMs = 2000;      // liste des réseaux rafraîchie
  static constexpr int k_listRows = 8;
  static constexpr int k_messageLines = 8;
  static constexpr uint64_t k_shortTimeoutMs = 15000;
  static constexpr uint64_t k_longTimeoutMs = 80000;
  static constexpr uint64_t k_codeTimeoutMs = 130000;
  static constexpr uint64_t k_restartTimeoutMs = 250000;   // quatre étapes de réparation au plus
  static constexpr int k_volumeStep = 10;
  static constexpr int k_offsetStep = 10;
  static constexpr uint64_t k_flashMs = 100;            // éclair du calibrage
  /* Calibrage sans aucun éclair passé ce délai : le module n'arrive pas à
   * jouer le son (il envoie aussi son erreur après 6 s) */
  static constexpr uint64_t k_calibrationSilentMs = 9000;
  static constexpr int k_addSteps = 5;                  // « Ajouter un casque » : étapes numérotées
  static constexpr int k_panelFirst = 3;                // calibrage : pavé des lignes 3 à 7
  static constexpr int k_panelLast = 7;

  int m_activityFirst = -1;    // anneau d'activité de l'écran en cours de rendu
  int m_activityLast = -1;
  NumIcons::Icon m_activityIcon = NumIcons::Icon::None;
  bool fire() override;
  bool pairingNoticeReceived(const uint8_t * data, size_t length) override;
  void update();
  void receive();
  void handleMessage(const uint8_t * data, size_t length);
  bool send(const uint8_t * data, size_t length, uint64_t timeoutMs);
  bool sendSimple(uint8_t request, uint64_t timeoutMs = k_shortTimeoutMs);
  void startList(ListKind kind, bool refresh = false);
  int listRows() const;
  bool listHasRefreshRow() const;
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
  void renderScreen();
  bool loading() const;
  void renderLoading(int first, NumIcons::Icon icon);
  void showActivity(int first, int last, NumIcons::Icon icon);
  void renderHome();
  void renderModuleMenu();
  void renderAudio();
  void renderItems(int firstLine, int lastLine);
  void renderStatusCard(int firstLine);
  void askAudio();
  void sendAudioSettings();
  bool adjustItem(Item item, int direction);
  void renderList();
  void renderInput();
  void renderMessage();
  void renderPiState();
  void renderConfirm();
  void renderShutdown();
  void renderCalibrate();
  void renderAddIntro();
  void renderAddTest();
  void renderHeadsetMenu();
  void startCalibration(bool fromAnnouncedDelay);
  void validateCalibration();
  void cancelCalibration();
  void requestTestTone();
  void stepTitle(char * buffer, size_t size, int step, I18n::Message title) const;
  int calibratedDelay() const;
  void stopCalibration();
  void confirm();
  void askPiState();
  int wrap(const char * text, int firstLine, int maxLines, LinesView::Style style);

  LinesView m_view;
  Link::WaitingView m_waiting;
  Link::WaitingFrame m_frame;
  Link::Session * m_session;
  Mode m_mode;
  Mode m_previousMode;               // avant un message d'appairage
  Mode m_returnTo;                   // écran où revenir après la réponse à une demande
  Status m_status;
  AudioStatus m_audio;
  uint64_t m_listDoneAt;             // réseaux : fin du dernier scan (rafraîchi toutes les 2 s)
  ListKind m_listKind;
  Entry m_entries[k_maxEntries];
  int m_entryCount;
  bool m_listDone;
  bool m_listRefreshing;             // nouvelle recherche : l'ancienne liste reste affichée jusqu'à FIN
  bool m_listHosting;                // le Pi héberge son réseau : pas de recherche possible
  int m_listIncoming;                // entrées reçues pendant le rafraîchissement
  char m_listKeep[k_nameSize];       // entrée sélectionnée avant le rafraîchissement
  char m_listError[k_textSize];
  int m_selection;
  int m_scroll;
  char m_target[k_nameSize];         // réseau ou module choisi
  bool m_targetSecured;
  bool m_linkAfterConnect;           // réseau NUM-xxxx d'un module rejoint : RELIER ensuite
  char m_input[k_passwordSize];      // mot de passe ou code : effacé dès l'envoi
  /* Saisie d'un mot de passe : pour rejoindre un réseau, ou celui du réseau
   * du Pi, tapé deux fois (le premier gardé le temps de la confirmation) */
  enum class PasswordFor : uint8_t { Network, ApNew, ApConfirm };
  PasswordFor m_passwordFor = PasswordFor::Network;
  char m_apFirst[k_passwordSize];
  void wipeApFirst();
  int m_inputLength;
  I18n::Message m_messageTitle;
  bool m_messageError;
  // Avis d'appairage avec un code (pas un résultat) : Retour le refuse
  bool m_pairingPending;
  /* Demande d'appairage arrivée sans qu'on l'ait ouverte : gardée (accusée),
   * montrée seulement par Maj + OK sur sa notification (StartScreen::Pairing) */
  bool m_showPairing = false;
  uint8_t m_deferredPairingLength = 0;
  uint8_t m_deferredPairing[Link::Session::k_pairingNoticeIdSize + 120];
  void applyStartScreen(StartScreen screen);
  void showPairing(const uint8_t * data, size_t length);
  uint8_t m_pairingId[Link::Session::k_pairingNoticeIdSize];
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
  uint64_t m_flashUntil;             // calibrage : écran éclairé jusqu'à cet instant
  uint8_t m_flashNumber;             // calibrage : numéro du dernier bip annoncé (1 à 4)
  bool m_calibrating;                // le Pi joue les bips
  bool m_flashSeen;                  // calibrage : au moins un éclair reçu (le son sort du casque)
  bool m_silentShown;                // calibrage : « aucun bip » affiché
  uint64_t m_calibrationStartedAt;   // calibrage : départ (aucun éclair après k_calibrationSilentMs : erreur)
  int m_calibrationStartOffset;      // réglage avant le calibrage (Retour l'y remet)
  bool m_adding;                     // parcours « Ajouter un casque » en cours (titres numérotés)
  bool m_soundOnly;                  // ouvert par Labo > Médias > Son : Retour revient au Labo
  enum class TestState : uint8_t { Playing, Heard, Failed };
  TestState m_testState;             // son d'essai (étape 4)
  char m_headset[k_nameSize];        // casque choisi (ajout ou casques connus)
  uint8_t m_headsetFlags;            // ses drapeaux (k_entryActive, k_entrySelected)
};

}

#endif
