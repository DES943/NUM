#ifndef PONG_PROTOCOL_H
#define PONG_PROTOCOL_H

#include <stdint.h>
#include <stddef.h>

/* Messages de Pong sur le canal 3, port 16 (docs/protocole.md, §8.4), en
 * mode « dernière valeur seulement » des deux côtés. Petit-boutiste.
 *
 * ÉTAT, calculatrice -> Pi (30 fois par seconde), 29 octets :
 *   0x01, image u16, heure calculatrice u32 (ms), écho de l'heure du Pi u32,
 *   délai de l'écho u16 (ms entre la réception de cette heure et l'envoi),
 *   balle x i16, balle y i16, raquette gauche i16, raquette droite i16
 *   (haut de la raquette), score gauche u8, score droit u8,
 *   largeur u16, hauteur u16 du terrain, hauteur de raquette u8,
 *   taille de la balle u8.
 * RAQUETTE, Pi -> calculatrice, 13 octets :
 *   0x02, raquette droite i16, heure du Pi u32 (ms), écho de l'heure de la
 *   calculatrice u32, délai de l'écho u16.
 * Chaque côté mesure l'aller-retour avec l'écho de sa propre heure, moins
 * le délai pendant lequel l'autre l'a gardée. */

namespace Pong {

constexpr uint8_t k_port = 16;
constexpr uint8_t k_state = 0x01;
constexpr uint8_t k_paddle = 0x02;
constexpr size_t k_stateSize = 29;
constexpr uint32_t k_stateIntervalMs = 33;   // 30 ÉTATS par seconde
constexpr size_t k_paddleSize = 13;

inline void put16(uint8_t * p, int value) {
  p[0] = static_cast<uint8_t>(value);
  p[1] = static_cast<uint8_t>(value >> 8);
}
inline void put32(uint8_t * p, uint32_t value) {
  for (int i = 0; i < 4; i++) { p[i] = static_cast<uint8_t>(value >> (8 * i)); }
}
inline int16_t get16(const uint8_t * p) {
  return static_cast<int16_t>(p[0] | (p[1] << 8));
}
inline uint32_t get32(const uint8_t * p) {
  return p[0] | (p[1] << 8) | (p[2] << 16) | (static_cast<uint32_t>(p[3]) << 24);
}

}

#endif
