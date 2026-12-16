#ifndef LABO_EXAM_PROBE_H
#define LABO_EXAM_PROBE_H

#include <stddef.h>
#include <stdint.h>
#include <string.h>

/* Mode examen d'un slot, lu comme le lit le bootloader Upsilon 1.1.4
 * (bootloader/slots/slot_exam_mode.cpp) : c'est sa lecture qui décide du
 * démarrage direct sur un slot, sans menu (docs/demarrage.md, §4). NUM n'a
 * plus de mode examen ; ceci sert à refuser une mise à jour quand celui
 * d'Epsilon, dans le slot B, est actif.
 *
 * Lecture seule : là où le bootloader efface un secteur usé (versions
 * ≤ 15), on répond « pas d'examen », ce que donne le secteur une fois
 * effacé. Pur, testé dans test/update.cpp ; même code en Python dans
 * tools/pi-sim/pisim/flash.py, mêmes vecteurs. */

namespace Labo {
namespace ExamProbe {

constexpr uint32_t k_kernelMagic = 0xDEC00DF0;
constexpr size_t k_slotSize = 0x400000;

// Epsilon ≤ 15 : bits à 0 en tête de la zone, par groupes
inline uint8_t Fetch15(const uint8_t * start, const uint8_t * end) {
  const uint8_t * p = start;
  while (p < end && *p == 0) {
    p++;
  }
  if (p == end || (p + 1 == end && *p == 1)) {
    return 0;                    // secteur usé : le bootloader l'efface
  }
  int leadingZeros = 0;
  for (int bit = 7; bit >= 0 && ((*p >> bit) & 1) == 0; bit--) {
    leadingZeros++;
  }
  return static_cast<uint8_t>(leadingZeros % 4);
}

// Epsilon 16 : l'octet qui précède le premier 0xFF
inline uint8_t Fetch16(const uint8_t * start, const uint8_t * end) {
  const uint8_t * p = start;
  while (p < end && *p != 0xFF) {
    p++;
  }
  return p > start ? p[-1] : 0;
}

// Epsilon 17 et 18 : deux octets avant le premier 0xFF
inline uint8_t Fetch1718(const uint8_t * start, const uint8_t * end) {
  const uint8_t * p = start;
  while (p < end && *p != 0xFF) {
    p++;
  }
  return p - start >= 2 ? p[-2] : 0;
}

/* Epsilon ≥ 19 : dernier mot de 16 bits écrit de la zone (le tout dernier
 * et le premier ne sont pas lus), son octet le plus grand */
inline uint8_t Fetch19(const uint8_t * start, const uint8_t * end) {
  for (const uint8_t * p = end - 4; p > start; p -= 2) {
    if (p[0] != 0xFF || p[1] != 0xFF) {
      return p[1] > p[0] ? p[1] : p[0];
    }
  }
  return 0;
}

struct Area {
  uint32_t start;   // depuis le début du slot
  uint32_t end;
  int decoder;      // 15, 16, 17 ou 19
};

// Zone et format selon la version du noyau (en-tête du slot, +0x0C)
inline Area AreaFor(const char * version) {
  Area area = {0x3F0400, 0x400000, 19};
  bool before16 = version[0] < '1' || (version[0] == '1' && version[1] < '6');
  bool before22 = (version[0] == '2' && version[1] < '2') || version[0] == '1';
  if (before16) {
    area.start = 0x1000;
    area.end = 0x3000;
  } else if (before22) {
    area.start = 0x3F0000;
  }
  if (strcmp("15.9.0", version) >= 0) {
    area.decoder = 15;
  } else if (strcmp("16.9.0", version) > 0) {
    area.decoder = 16;
  } else if (strcmp("19.0.0", version) > 0) {
    area.decoder = 17;
  }
  return area;
}

inline uint32_t Word(const uint8_t * p) {
  return static_cast<uint32_t>(p[0]) | (static_cast<uint32_t>(p[1]) << 8)
       | (static_cast<uint32_t>(p[2]) << 16) | (static_cast<uint32_t>(p[3]) << 24);
}

// Le bootloader ne démarre que les slots qui portent les deux mots magiques
inline bool ValidSlot(const uint8_t * slot) {
  return Word(slot + 0x08) == k_kernelMagic && Word(slot + 0x1C) == k_kernelMagic;
}

/* Mode examen du slot (ses 4 Mo) : 0 = aucun, y compris pour un slot vide
 * ou sans en-tête. */
inline uint8_t SlotExamMode(const uint8_t * slot) {
  if (!ValidSlot(slot)) {
    return 0;
  }
  char version[9];
  memcpy(version, slot + 0x0C, 8);
  version[8] = 0;
  Area area = AreaFor(version);
  const uint8_t * start = slot + area.start;
  const uint8_t * end = slot + area.end;
  switch (area.decoder) {
    case 15: return Fetch15(start, end);
    case 16: return Fetch16(start, end);
    case 17: return Fetch1718(start, end);
    default: return Fetch19(start, end);
  }
}

}
}

#endif
