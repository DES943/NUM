#ifndef SHARED_LINK_PLATFORM_LINK_H
#define SHARED_LINK_PLATFORM_LINK_H

/* La liaison de la plate-forme (apps/shared/link/Makefile) :
 * - calculatrice (NUM_LINK_USB) : USB ;
 * - simulateur macOS ou Linux (NUM_LINK) : TCP vers pi-sim ;
 * - ailleurs : aucune (la liaison ne s'ouvre jamais). */

#if NUM_LINK_USB
#include "usb_link.h"
namespace Link { typedef UsbLink PlatformLink; }
#elif NUM_LINK
#include "tcp_link.h"
namespace Link { typedef TcpLink PlatformLink; }
#else
#include "byte_link.h"
namespace Link {
class PlatformLink : public ByteLink {
public:
  void update(uint64_t) override {}
  bool isOpen() const override { return false; }
  bool write(const uint8_t *, size_t) override { return false; }
  size_t writeSpace() const override { return 0; }
  size_t read(uint8_t *, size_t) override { return 0; }
  void close() override {}
};
}
#endif

#endif
