#ifndef SHARED_LINK_SESSION_H
#define SHARED_LINK_SESSION_H

#include "byte_link.h"
#include "frame.h"
#include <string.h>

/* NUM Link, côté calculatrice : canal 0 (session), canal 1 (fiable,
 * fichiers), canal 2 (normal, chat) et canal 3 (rapide, jeux).
 * docs/protocole.md, §5.1 à §5.4.
 *
 * Aucune allocation : tout tient dans l'objet (environ 7 Ko). */

namespace Link {

constexpr uint8_t k_portChat = 1;
constexpr uint8_t k_portFiles = 2;
constexpr uint8_t k_portConsole = 3;
constexpr uint8_t k_portBench = 4;      // banc de mesure (§8.5)

/* Destinataire des messages du canal 1 (le service fichiers, §8.2). Les
 * messages sont livrés au fil de l'eau, pendant Session::update : la
 * calculatrice n'a pas de tampon de réception pour ce canal. */
class ReliableHandler {
public:
  /* Une trame reçue dans l'ordre. false : le destinataire ne peut pas la
   * prendre maintenant (pas de place pour sa réponse) ; elle n'est pas
   * confirmée et l'émetteur la renverra. */
  virtual bool reliableReceived(uint8_t port, uint8_t flags, const uint8_t * data, size_t length) = 0;
  /* Canal 1 remis à zéro (session perdue ou rouverte, RESET) : les
   * transferts en cours sont abandonnés. */
  virtual void reliableReset() = 0;
  // Appelé à chaque update quand la session est ouverte : émettre la suite
  virtual void reliablePump() = 0;
};

/* Destinataire direct des trames du canal 3 d'un port (flux vidéo, §8.6) :
 * appelé pendant Session::update, sans file ni copie, avec des trames
 * jusqu'au MTU. Les trames périmées sont déjà écartées. */
class FastHandler {
public:
  virtual void fastReceived(uint8_t port, const uint8_t * data, size_t length) = 0;
};

/* Notification locale du relais Pi, indépendante de la session du pair. */
class PairingHandler {
public:
  virtual bool pairingNoticeReceived(const uint8_t * data, size_t length) = 0;
};

/* NUM : dernier rapport de banc envoyé à pi-sim (Diagnostic du Labo).
 * Gardé après la fermeture de la session ; POD sans constructeur (pas de
 * constructeur statique sur la calculatrice). */
struct LastBench {
  bool valid;
  bool sent;           // rapport d'envoi (calculatrice → Pi), sinon de réception
  uint64_t atMs;
  uint32_t bytes;
  uint32_t frames;
  uint32_t lost;
};
const LastBench & lastBench();

class Session {
public:
  static constexpr uint8_t k_roleCalculator = 1;
  static constexpr uint8_t k_rolePi = 2;
  static constexpr uint16_t k_capabilityFiles = 1 << 0;
  static constexpr uint16_t k_capabilityChat = 1 << 1;
  static constexpr uint16_t k_capabilityRelay = 1 << 4;
  static constexpr uint16_t k_capabilityPairingNotice = 1 << 5;
  static constexpr uint16_t k_capabilityModule = 1 << 6;     // MODULE (0x19) compris
  static constexpr uint16_t k_capabilityNotify = 1 << 7;     // NOTIFY (0x1B) compris
  // Réception en arrière-plan (inbox.h) : chat (port 1) rangé pour Discussion ; fichiers (port 2)
  static constexpr uint16_t k_capabilityInboxChat = 1 << 8;
  static constexpr uint16_t k_capabilityInboxFiles = 1 << 9;
  static constexpr size_t k_pairingNoticeIdSize = 4;
  static constexpr uint64_t k_pingAfterMs = 1000;
  static constexpr uint64_t k_lostAfterMs = 3000;
  static constexpr uint16_t k_normalMaxPayload = 255;
  static constexpr int k_normalQueue = 4;
  static constexpr uint64_t k_normalRtoMs = 1000;
  static constexpr int k_normalMaxRetries = 3;
  // Canal 1 (§5.2)
  /* Fenêtre du canal 1 annoncée dans HELLO ; chacun prend le minimum des
   * deux. pi-sim annonce 4 en USB et en TCP (aller-retour de 1 à 2 ms) et 24
   * à travers le relais sans fil (20 ms : 4 trames de 512 octets plafonnaient
   * vers 100 Ko/s, P3). 24 × 516 octets dans Session : sans effet sur la RAM,
   * les apps à liaison (Vidéo : 47 Ko) restent loin de Python et de
   * l'Accueil (110 Ko), qui fixent la taille de l'union des apps. */
  static constexpr int k_reliableWindow = 24;
  static constexpr uint64_t k_reliableRtoMs = 500;
  static constexpr uint64_t k_reliableMaxRtoMs = 4000;
  static constexpr int k_reliableMaxRetries = 8;
  /* Place laissée dans la liaison au contrôle et au canal 2 quand les canaux
   * 1 et 3 émettent (§5.0) : une trame du chat et quelques ACK. */
  static constexpr size_t k_priorityReserve = 320;
  // Canal 3 (§5.4)
  static constexpr int k_fastQueue = 2;               // trames par sens
  static constexpr uint16_t k_fastMaxPayload = 64;    // en file (le banc envoie ses trames MTU directement)
  static constexpr int k_fastPorts = 8;               // ports suivis en réception
  static constexpr uint64_t k_fastForgetMs = 1000;    // port oublié après 1 s sans trame

  Session(ByteLink * link, const char * name);
  void update(uint64_t nowMs);
  // Poignée de main faite
  bool isConnected() const { return m_connected; }
  /* Refus d'un appairage (Labo > Sans-fil, Retour sur l'avis du code) :
   * PAIRING_NOTICE_ACK avec l'identifiant de l'avis suivi de 1 ; le Pi
   * coupe la poignée de main. Ignoré par un Pi d'avant. */
  void refusePairing(const uint8_t * noticeId) {
    uint8_t payload[k_pairingNoticeIdSize + 1];
    memcpy(payload, noticeId, k_pairingNoticeIdSize);
    payload[k_pairingNoticeIdSize] = 1;
    sendControl(Type::PairingNoticeAck, payload, sizeof(payload));
  }
  uint16_t remoteCapabilities() const { return m_remoteCapabilities; }
  /* Boîte de réception de cette app (k_capabilityInbox…), annoncée dans le
   * HELLO : à régler avant l'ouverture de la liaison. Avec le chat, les
   * messages du port 1 vont dans l'historique de Discussion, pas dans
   * receiveNormal. Les fichiers demandent un FileService (setReliableHandler). */
  void setInbox(uint16_t capabilities) { m_inbox = capabilities & (k_capabilityInboxChat | k_capabilityInboxFiles); }
  uint16_t inbox() const { return m_inbox; }
  // Nom lisible du HELLO de l'autre côté (« Mac de Martin (Wi-Fi) »), "" avant
  const char * remoteName() const { return m_remoteName; }
  static constexpr size_t k_remoteNameSize = 33;
  void setPairingHandler(PairingHandler * handler) { m_pairingHandler = handler; }
  // Fermeture volontaire : BYE puis coupure de la liaison
  void close();

  // Canal 2. false si non connecté, trop long ou file pleine.
  bool sendNormal(uint8_t port, const uint8_t * data, size_t length);
  /* Plus ancien message reçu : copie au plus bufferSize octets. false s'il
   * n'y a rien. */
  bool receiveNormal(uint8_t * port, uint8_t * buffer, size_t bufferSize, size_t * length);
  // Messages du canal 2 pas encore confirmés (en vol ou en file)
  bool normalPending() const { return m_inFlight || m_normalTx.count() > 0; }
  // Nombre de messages abandonnés depuis le dernier appel (remis à 0)
  int takeFailedCount();

  // Canal 3
  struct FastStats {
    uint32_t sent;        // trames émises
    uint32_t received;    // trames livrées dans la file de réception
    uint32_t lost;        // trous de numérotation du canal
    uint32_t stale;       // trames en retard (ou trop longues) jetées
    uint32_t replaced;    // trames écrasées dans une file, avant d'être émises ou lues
  };
  /* Mode « dernière valeur seulement » pour un port (§5.4) : en émission
   * comme en réception, une seule trame de ce port attend, chaque nouvelle
   * écrase la précédente. */
  void setFastLatestOnly(uint8_t port, bool latestOnly);
  /* Confie une trame au canal 3. false si non connecté ou trop longue. File
   * pleine : la plus ancienne est remplacée. */
  bool sendFast(uint8_t port, const uint8_t * data, size_t length);
  // Plus ancienne trame reçue (hors banc de mesure). false s'il n'y a rien.
  bool receiveFast(uint8_t * port, uint8_t * buffer, size_t bufferSize, size_t * length);
  const FastStats & fastStats() const { return m_fastStats; }
  /* Les trames de ce port vont directement au destinataire, sans passer par
   * la file de réception (nullptr : retour à la file). */
  void setFastHandler(uint8_t port, FastHandler * handler) { m_fastHandlerPort = port; m_fastHandler = handler; }

  // Canal 1
  void setReliableHandler(ReliableHandler * handler) { m_reliableHandler = handler; }
  uint16_t mtu() const { return m_mtu; }
  // Trames que sendReliable accepterait encore
  int reliableFreeSlots() const { return m_connected ? m_reliableWindowSize - m_reliableCount : 0; }
  /* Confie une trame au canal 1 (flags : FIRST, LAST). false si non connecté,
   * trop longue ou fenêtre pleine. */
  bool sendReliable(uint8_t port, uint8_t flags, const uint8_t * data, size_t length);

  // Banc de mesure (§8.5) : commandes reçues sur le canal 2, port 4
  static constexpr uint8_t k_benchReset = 0x01;
  static constexpr uint8_t k_benchReport = 0x02;
  static constexpr uint8_t k_benchSend = 0x03;
  static constexpr uint8_t k_benchEcho = 0x04;
  static constexpr uint8_t k_benchAck = 0x05;     // trames reçues u32 (envoi à fenêtre)
  static constexpr uint8_t k_benchReportReply = 0x82;
  static constexpr uint8_t k_benchSendDone = 0x83;
  static constexpr size_t k_benchReplySize = 37;   // §8.5
  static constexpr uint16_t k_benchMaxDurationMs = 60000;

private:
  struct Message {
    uint8_t port;
    uint8_t length;
    uint8_t data[k_normalMaxPayload];
  };
  class MessageQueue {
  public:
    MessageQueue() { clear(); }
    void clear() { m_first = m_count = 0; }
    int count() const { return m_count; }
    bool isFull() const { return m_count == k_normalQueue; }
    Message * front() { return m_count > 0 ? &m_messages[m_first] : nullptr; }
    Message * pushBack();  // emplacement à remplir, nullptr si plein
    void popFront();
  private:
    Message m_messages[k_normalQueue];
    int m_first;
    int m_count;
  };

  void linkOpened();
  void linkClosed();
  void resetState();
  void handle(const Frame & frame);
  void handleControl(const Frame & frame);
  void handleNormal(const Frame & frame);
  void handleReliable(const Frame & frame);
  void resetReliable();
  void pumpReliable();
  void send(Channel channel, Type type, uint8_t flags, uint8_t port, uint8_t seq, const uint8_t * payload, uint16_t length);
  void sendControl(Type type, const uint8_t * payload = nullptr, uint16_t length = 0) {
    send(Channel::Control, type, 0, 0, 0, payload, length);
  }
  uint16_t helloPayload(uint8_t * buffer) const;
  void pumpNormal();
  void sendInFlight();
  void handleBenchCommand(const uint8_t * data, size_t length);
  void handleFast(const Frame & frame);
  bool acceptFastSeq(uint8_t port, uint8_t seq);
  bool fastLatestOnly(uint8_t port) const { return m_fastLatestOnly[port / 32] & (1u << (port % 32)); }
  void pumpFast();
  void pumpBench();
  void resetBench();

  ByteLink * m_link;
  const char * m_name;
  Decoder m_decoder;
  uint64_t m_now;
  uint64_t m_lastRx;
  uint64_t m_lastPing;
  bool m_linkOpen;
  bool m_connected;
  uint16_t m_mtu;
  uint16_t m_remoteCapabilities;
  uint16_t m_inbox;                 // capacités de réception en arrière-plan de cette app
  char m_remoteName[k_remoteNameSize];

  // Canal 2, émission (le message en tête de file est celui en attente d'ACK)
  MessageQueue m_normalTx;
  bool m_inFlight;
  uint8_t m_inFlightSeq;
  uint8_t m_nextSeq;
  uint64_t m_sentAt;
  int m_retries;
  int m_failed;
  // Canal 2, réception
  MessageQueue m_normalRx;
  bool m_hasLastDelivered;
  uint8_t m_lastDelivered;

  // Canal 1, émission : fenêtre de trames non confirmées, la plus ancienne en tête
  struct ReliableFrame {
    uint8_t port;
    uint8_t flags;
    uint16_t length;
    uint8_t data[k_mtu];
  };
  ReliableFrame m_reliableTx[k_reliableWindow];
  int m_reliableFirst;
  int m_reliableCount;
  int m_reliableSent;          // trames de la fenêtre déjà émises (depuis le dernier renvoi)
  int m_reliableWindowSize;    // négociée
  uint8_t m_reliableBase;      // seq de la plus ancienne
  uint8_t m_reliableCredit;    // crédit annoncé par l'autre côté
  bool m_reliableProbe;        // crédit 0 : sonder avec la plus ancienne
  uint64_t m_reliableSentAt;
  uint64_t m_reliableRto;
  int m_reliableRetries;
  // Canal 1, réception
  uint8_t m_reliableExpected;
  bool m_reliableAckPending;
  uint8_t m_reliableAckPort;
  ReliableHandler * m_reliableHandler;
  PairingHandler * m_pairingHandler;

  // Canal 3
  struct FastMessage {
    uint8_t port;
    uint8_t length;
    uint8_t data[k_fastMaxPayload];
  };
  class FastQueue {
  public:
    FastQueue() { clear(); }
    void clear() { m_first = m_count = 0; }
    FastMessage * front() { return m_count > 0 ? &m_messages[m_first] : nullptr; }
    void popFront();
    // Ajoute une trame ; true si une autre a été écrasée pour lui faire place
    bool push(uint8_t port, const uint8_t * data, size_t length, bool latestOnly);
  private:
    FastMessage m_messages[k_fastQueue];
    int m_first;
    int m_count;
  };
  struct FastPort {
    bool used;
    uint8_t port;
    uint8_t lastSeq;
    uint64_t lastTime;
  };
  FastQueue m_fastTx;
  FastQueue m_fastRx;
  FastPort m_fastPorts[k_fastPorts];
  uint32_t m_fastLatestOnly[8];   // un bit par port
  uint8_t m_fastTxSeq;
  bool m_fastHasRxSeq;
  uint8_t m_fastRxSeq;
  FastStats m_fastStats;
  FastHandler * m_fastHandler;
  uint8_t m_fastHandlerPort;

  uint8_t m_frameBuffer[k_maxFrameSize];

  // Banc de mesure
  uint32_t m_benchRxBytes;
  uint32_t m_benchRxFrames;
  uint32_t m_benchRxLost;
  ByteLink::Statistics m_benchLinkBase;   // compteurs de la liaison à la remise à zéro
  bool m_benchHasLastSeq;
  uint8_t m_benchLastSeq;
  bool m_benchSending;
  bool m_benchEcho;               // renvoyer les trames du canal 3, port 4
  uint64_t m_benchSendUntil;
  uint32_t m_benchTxBytes;
  uint32_t m_benchTxFrames;
  /* Envoi à fenêtre (point 26 : Bluetooth) : au plus m_benchWindow trames
   * envoyées que le Pi n'a pas encore accusées ; 0 = sans limite. */
  uint16_t m_benchWindow;
  uint32_t m_benchAcked;
  uint8_t m_benchReplyPending;   // 0, ou le code de la réponse à envoyer
  uint8_t m_benchFrame[k_maxFrameSize];
};

}

#endif
