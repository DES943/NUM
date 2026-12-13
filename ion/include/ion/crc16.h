#ifndef ION_CRC16_H
#define ION_CRC16_H

#include <stddef.h>
#include <stdint.h>

namespace Ion {

// NUM : CRC-16/CCITT-FALSE (0x1021, sans réflexion), celui des trames NUM Link.
// Unité CRC sur la N0110 (vérifiée au premier appel), table sinon.
uint16_t crc16Ccitt(const uint8_t * data, size_t length, uint16_t crc = 0xFFFF);
uint16_t crc16CcittSoftware(const uint8_t * data, size_t length, uint16_t crc = 0xFFFF);
bool crc16UsesHardware();

}

#endif
