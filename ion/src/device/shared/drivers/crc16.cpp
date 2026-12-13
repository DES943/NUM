#include <ion.h>
#include <regs/regs.h>

/* NUM : CRC-16/CCITT-FALSE des trames NUM Link par l'unité CRC du STM32F7
 * (polynôme programmable). L'unité sert aussi à crc32Byte (stockage), qui
 * suppose sa configuration de reset : on la remet telle quelle après chaque
 * calcul. Au premier appel, on vérifie le résultat sur le vecteur §10
 * (« 123456789 » -> 0x29B1) et sur des longueurs non multiples de 4 ; s'il
 * diffère, on garde pour toujours la version par table (shared/crc16.cpp).
 * Seule l'application l'appelle (jamais l'interruption USB). */

namespace Ion {

using namespace Device::Regs;

#if REGS_CRC_CONFIG_BYTE_ACCESS

static constexpr uint32_t k_crcBase = 0x40023000;
static volatile uint32_t * const k_crcDR = reinterpret_cast<volatile uint32_t *>(k_crcBase + 0x00);
static volatile uint8_t * const k_crcDR8 = reinterpret_cast<volatile uint8_t *>(k_crcBase + 0x00);
static volatile uint32_t * const k_crcCR = reinterpret_cast<volatile uint32_t *>(k_crcBase + 0x08);
static volatile uint32_t * const k_crcINIT = reinterpret_cast<volatile uint32_t *>(k_crcBase + 0x10);
static volatile uint32_t * const k_crcPOL = reinterpret_cast<volatile uint32_t *>(k_crcBase + 0x14);
static constexpr uint32_t k_crcReset = 1u << 0;
static constexpr uint32_t k_polySize16 = 1u << 3;   // POLYSIZE = 01
static constexpr uint32_t k_resetPolynomial = 0x04C11DB7;

typedef uint32_t __attribute__((aligned(1), may_alias)) UnalignedWord;

static uint16_t crc16Hardware(const uint8_t * data, size_t length, uint16_t crc) {
  bool engineWasOn = RCC.AHB1ENR()->getCRCEN();
  RCC.AHB1ENR()->setCRCEN(true);
  *k_crcCR = k_polySize16;
  *k_crcPOL = 0x1021;
  *k_crcINIT = crc;
  *k_crcCR = k_polySize16 | k_crcReset;
  /* Un mot écrit dans DR est traité octet de poids fort en premier : on
   * inverse l'ordre des octets lus en mémoire (petit-boutiste). */
  size_t words = length / 4;
  const uint8_t * p = data;
  for (size_t i = 0; i < words; i++) {
    *k_crcDR = __builtin_bswap32(*reinterpret_cast<const UnalignedWord *>(p));
    p += 4;
  }
  for (size_t i = words * 4; i < length; i++) {
    *k_crcDR8 = *p++;
  }
  uint16_t result = static_cast<uint16_t>(*k_crcDR & 0xFFFF);
  // Configuration de reset, celle qu'attend crc32Byte
  *k_crcCR = 0;
  *k_crcPOL = k_resetPolynomial;
  *k_crcINIT = 0xFFFFFFFF;
  *k_crcCR = k_crcReset;
  RCC.AHB1ENR()->setCRCEN(engineWasOn);
  return result;
}

// 0 : pas encore vérifiée, 1 : unité CRC, 2 : table
static uint8_t s_crc16Mode = 0;

static bool hardwareMatches() {
  static const uint8_t k_vector[] = {'1', '2', '3', '4', '5', '6', '7', '8', '9', 0x4E, 0x4D, 0x00, 0xFF};
  for (size_t length = 0; length <= sizeof(k_vector); length++) {
    for (size_t offset = 0; offset + length <= sizeof(k_vector) && offset < 3; offset++) {
      if (crc16Hardware(k_vector + offset, length, 0xFFFF) != crc16CcittSoftware(k_vector + offset, length, 0xFFFF)) {
        return false;
      }
    }
  }
  return crc16Hardware(k_vector, 9, 0xFFFF) == 0x29B1 && crc16Hardware(k_vector, 9, 0x1234) == crc16CcittSoftware(k_vector, 9, 0x1234);
}

uint16_t crc16Ccitt(const uint8_t * data, size_t length, uint16_t crc) {
  if (s_crc16Mode == 0) {
    s_crc16Mode = hardwareMatches() ? 1 : 2;
  }
  if (s_crc16Mode == 1 && length >= 8) {
    return crc16Hardware(data, length, crc);
  }
  return crc16CcittSoftware(data, length, crc);
}

bool crc16UsesHardware() {
  return s_crc16Mode == 1;
}

#else

uint16_t crc16Ccitt(const uint8_t * data, size_t length, uint16_t crc) {
  return crc16CcittSoftware(data, length, crc);
}

bool crc16UsesHardware() {
  return false;
}

#endif

}
