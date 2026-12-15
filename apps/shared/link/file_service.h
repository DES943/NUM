#ifndef SHARED_LINK_FILE_SERVICE_H
#define SHARED_LINK_FILE_SERVICE_H

#include "session.h"
#include <ion/storage.h>

/* Service fichiers de la calculatrice (docs/protocole.md, §8.2) : port 2,
 * canal 1.
 *
 * - Réception (Pi -> calculatrice) : scripts Python seulement (nom.py). À
 *   l'OFFRE, la place est vérifiée puis l'enregistrement est créé tout de
 *   suite à sa taille finale ; chaque BLOC y est écrit directement, sans
 *   tampon de la taille du fichier. À la FIN, le CRC-32 est vérifié et
 *   l'enregistrement prend son nom définitif (en remplaçant l'ancien
 *   fichier). En cas d'échec, d'ANNULE ou de session perdue, il est supprimé.
 * - Émission (calculatrice -> Pi) : sur DEMANDE, OFFRE puis BLOC et FIN.
 * - LISTE? -> LISTE (en plusieurs trames si besoin), SUPPRIME -> RÉSULTAT.
 *
 * Un script est stocké comme dans l'application Python : un octet d'état,
 * le texte, puis un '\0'. Sur la liaison, seul le texte circule. Le texte
 * reçu est stocké avec des fins de ligne LF (voir LineEndings) ; le CRC et la
 * taille de l'OFFRE portent sur le texte envoyé, avant conversion. */

namespace Link {

/* Fins de ligne d'un script reçu, au fil des blocs : CRLF et CR seuls
 * deviennent LF, un BOM UTF-8 en tête est retiré. La sortie n'est jamais plus
 * longue que l'entrée (au total), on peut donc écrire dans l'enregistrement
 * réservé à la taille annoncée. */
class LineEndings {
public:
  LineEndings() { reset(); }
  void reset() { m_bomMatched = 0; m_bomDone = false; m_afterCR = false; }
  // Convertit count octets ; renvoie le nombre d'octets écrits dans out
  size_t feed(const uint8_t * in, size_t count, uint8_t * out);
  // Fin du fichier : rend un début de BOM incomplet ; octets écrits
  size_t finish(uint8_t * out);
private:
  uint8_t m_bomMatched;
  bool m_bomDone;
  bool m_afterCR;
};

class FileService : public ReliableHandler {
public:
  // Commandes (premier octet de chaque message)
  static constexpr uint8_t k_offer = 0x01;
  static constexpr uint8_t k_accept = 0x02;
  static constexpr uint8_t k_refuse = 0x03;
  static constexpr uint8_t k_block = 0x04;
  static constexpr uint8_t k_end = 0x05;
  static constexpr uint8_t k_result = 0x06;
  static constexpr uint8_t k_listQuery = 0x07;
  static constexpr uint8_t k_list = 0x08;
  static constexpr uint8_t k_request = 0x09;
  static constexpr uint8_t k_cancel = 0x0A;
  static constexpr uint8_t k_delete = 0x0B;
  // Codes de RÉSULTAT
  static constexpr uint8_t k_resultOk = 0;
  static constexpr uint8_t k_resultBadCrc = 1;
  static constexpr uint8_t k_resultWriteFailed = 2;
  // Codes de REFUSE (ceux de ERROR, §5.1)
  static constexpr uint8_t k_refuseNoSpace = 3;
  static constexpr uint8_t k_refuseRefused = 4;

  static constexpr size_t k_maxNameLength = 63;
  static constexpr size_t k_blockHeader = 6;   // commande, id, position
  static constexpr char k_temporaryName[] = "numlink.tmp";
  static constexpr uint8_t k_defaultScriptStatus = 0x01;  // importé dans la console

  FileService(Session * session);

  bool reliableReceived(uint8_t port, uint8_t flags, const uint8_t * data, size_t length) override;
  void reliableReset() override;
  void reliablePump() override;

  bool isReceiving() const { return m_rxActive; }
  bool isSending() const { return m_txState != TxState::Idle; }

  /* Ce qui s'est passé depuis l'ouverture (écran Fichiers du Labo) */
  enum class Action : uint8_t { None, Received, Sent, Deleted, Failed };
  struct Activity {
    uint16_t received;
    uint16_t sent;
    uint16_t deleted;
    uint16_t failed;
    Action last;
    char lastName[k_maxNameLength + 1];
  };
  const Activity & activity() const { return m_activity; }
  // Nom du fichier en cours de réception ou d'envoi, sinon nullptr
  const char * transferName() const {
    return m_rxActive ? m_rxName : (m_txState != TxState::Idle ? m_txName : nullptr);
  }
  // Nom de script valide : ([a-z_][a-z0-9_]*)\.py, comme l'application Python
  static bool ScriptNameCompliant(const char * name);
  /* Noms que le Pi peut créer, remplacer ou effacer (nullptr : tous). Le Banc
   * de test n'autorise que ses fichiers de test : jamais un script de
   * l'utilisateur. La lecture reste permise. */
  typedef bool (*NameFilter)(const char * name);
  void setWriteFilter(NameFilter filter) { m_writeFilter = filter; }

private:
  enum class TxState : uint8_t {
    Idle,
    Offered,    // OFFRE envoyée, on attend ACCEPTE ou REFUSE
    Sending,    // BLOC à la suite
    Finished    // FIN envoyée, on attend RÉSULTAT
  };

  bool reply(uint8_t command, uint8_t id, uint8_t code);
  bool send(const uint8_t * data, size_t length, uint8_t flags = k_flagFirstLast);
  bool handleOffer(const uint8_t * data, size_t length);
  bool handleBlock(const uint8_t * data, size_t length);
  bool handleEnd(const uint8_t * data, size_t length);
  bool handleRequest(const uint8_t * data, size_t length);
  bool handleDelete(const uint8_t * data, size_t length);
  void handleCancel(uint8_t id);
  void abortReceive();
  void sendNextBlock();
  void sendListFrame();
  void note(Action action, const char * name);
  const char * receivingRecordName() const { return m_rxInPlace ? m_rxName : k_temporaryName; }

  Session * m_session;

  // Réception
  bool m_rxActive;
  bool m_rxInPlace;          // place juste : on écrit directement sous le nom final
  uint8_t m_rxId;
  uint8_t m_rxStatus;
  uint32_t m_rxSize;
  uint32_t m_rxCrc;
  uint32_t m_rxReceived;
  uint32_t m_rxRunningCrc;     // sur les octets reçus, avant conversion
  uint32_t m_rxWritten;        // octets stockés, après conversion
  LineEndings m_rxLineEndings;
  char m_rxName[k_maxNameLength + 1];

  // Émission
  TxState m_txState;
  uint8_t m_txId;
  uint8_t m_lastTxId;
  uint32_t m_txSize;
  uint32_t m_txPosition;
  char m_txName[k_maxNameLength + 1];

  Activity m_activity;

  // Liste
  bool m_listing;
  bool m_listFirst;
  int m_listIndex;
  char m_listFilter[16];
  NameFilter m_writeFilter = nullptr;
};

}

#endif
