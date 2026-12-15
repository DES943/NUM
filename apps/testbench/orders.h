#ifndef TESTBENCH_ORDERS_H
#define TESTBENCH_ORDERS_H

#include <stddef.h>
#include <stdint.h>

/* Banc de test (Labo > Outils) : protocole des ordres du Pi (« num test »).
 *
 * Port 24, canal 2 :
 *   Pi -> calculatrice  ORDRE    0x01, id u16, opération u8, arguments
 *   calculatrice -> Pi  RÉSULTAT 0x81, id u16, état u8, texte « clé=valeur;… »
 *   calculatrice -> Pi  PRÉSENT  0x82, réussites u16, échecs u16 (chaque seconde,
 *                       seulement app ouverte et au premier plan)
 * Port 24, canal 1 (capture d'écran) : ligne u8, moitié u8, 160 pixels RGB565.
 *
 * Aucun ordre ne peut flasher, toucher au bootloader, au slot B, aux
 * réglages, ni effacer un fichier de l'utilisateur : seuls les fichiers de
 * test (banc_*.py, numbench.py du bench §8.5) s'écrivent et s'effacent. */

namespace Testbench {

constexpr uint8_t k_port = 24;
constexpr uint8_t k_order = 0x01;
constexpr uint8_t k_result = 0x81;
constexpr uint8_t k_present = 0x82;

enum class Op : uint8_t {
  Info = 1,          // batterie, mémoire, version, module, notifications
  Ping = 2,          // renvoie ses arguments (latence du canal 2)
  Screen = 3,        // capture d'écran sur le canal 1, puis RÉSULTAT
  ChatSend = 4,      // texte -> port Discussion
  ChatReceived = 5,  // messages Discussion reçus depuis l'ouverture
  SendScript = 6,    // « /envoyer NOM » (vers l'autre module), fichier de test seulement
  Notices = 7,       // notifications reçues (numéro de série, dernière)
  Tiles = 8,         // mode u8 (0 arrêt, 1 vidéo, 2 jeux), durée u16 (s) : tuiles décodées et affichées
  TilesReport = 9,   // images, tuiles, octets, décodage par image
  Volume = 10,       // volume u8 (%) -> VOLUME du lecteur vidéo (port 18)
};

enum class Status : uint8_t { Ok = 0, Failed = 1, Unknown = 2, Refused = 3 };

enum class TilesMode : uint8_t { Off = 0, Video = 1, Games = 2 };

struct Order {
  uint16_t id;
  Op op;
  const uint8_t * args;
  size_t argsLength;
};

bool ParseOrder(const uint8_t * data, size_t length, Order * order);

/* Texte d'un RÉSULTAT : « clé=valeur » séparés par « ; », jamais plus que
 * k_textSize (le reste est coupé, « …=coupe » le signale). Les valeurs ne
 * gardent ni « ; » ni « = » ni octets de contrôle. */
class Result {
public:
  static constexpr size_t k_textSize = 240;   // + 4 octets d'en-tête < 255 (canal 2)
  Result() : m_length(0), m_truncated(false) { m_text[0] = 0; }
  void add(const char * key, const char * value);
  void add(const char * key, int64_t value);
  const char * text() const { return m_text; }
  size_t encode(uint16_t id, Status status, uint8_t * out, size_t outSize) const;
private:
  void append(const char * text, size_t length);
  char m_text[k_textSize + 1];
  size_t m_length;
  bool m_truncated;
};

size_t EncodePresent(uint16_t ok, uint16_t failed, uint8_t * out);

// banc_*.py ou numbench.py : seuls fichiers que le Pi peut écrire ou effacer
bool TestFileName(const char * name);

}

#endif
