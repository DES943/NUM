#ifndef SHARED_LINK_BYTE_LINK_H
#define SHARED_LINK_BYTE_LINK_H

#include <stddef.h>
#include <stdint.h>

namespace Link {

/* Liaison d'octets bruts sous le protocole (docs/protocole.md, §2) : TCP sur
 * le simulateur, USB sur la calculatrice. Rien ne bloque. */
class ByteLink {
public:
  virtual ~ByteLink() = default;
  // Fait avancer la liaison (connexion, envoi de ce qui attend)
  virtual void update(uint64_t nowMs) = 0;
  virtual bool isOpen() const = 0;
  // Tout ou rien : false si la place manque ou si la liaison est fermée
  virtual bool write(const uint8_t * data, size_t length) = 0;
  /* Octets que write accepterait maintenant. Sert aux priorités (§5.0) : les
   * canaux 1 et 3 laissent une réserve au contrôle et au chat. */
  virtual size_t writeSpace() const = 0;
  // Octets reçus, 0 s'il n'y a rien
  virtual size_t read(uint8_t * buffer, size_t bufferSize) = 0;
  // Coupe la liaison en cours (elle pourra se rouvrir plus tard)
  virtual void close() = 0;
  /* Compteurs cumulés de la liaison, pour le banc de mesure (§8.5) :
   * requêtes reçues, passages de service avec requêtes, temps passé (ms),
   * images dessinées pendant la liaison et temps d'attente de l'écran (ms).
   * Zéro hors USB. */
  struct Statistics {
    uint32_t requests;
    uint32_t busyServices;
    uint32_t busyMs;
    uint32_t displayWaits;
    uint32_t displayWaitMs;
  };
  virtual Statistics statistics() const { return Statistics{0, 0, 0, 0, 0}; }
};

}

#endif
