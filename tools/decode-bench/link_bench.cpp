/* Banc de réception NUM Link (tools/decode-bench/link.sh) : le chemin
 * d'un octet entre la FIFO USB et le gestionnaire du canal 3, compilé
 * comme sur la calculatrice. Comme LinkDevice::processOutPacket (mot de
 * FIFO, ByteBuffer, answerStreamPings), Ion::USB::Link::read (take), puis
 * Session::update (morceaux de 256 octets, Decoder feed/next). */
#include <apps/shared/link/frame.h>
#include <ion/src/device/shared/usb/link_buffer.h>
#include <string.h>

inline void * operator new(size_t, void * p) noexcept { return p; }

using Ion::Device::USB::ByteBuffer;
using Ion::Device::USB::StaticByteBuffer;

static StaticByteBuffer<24 * 1024> s_fromHost;
static StaticByteBuffer<8 * 1024> s_toHost;
static Link::Decoder s_decoder;
static size_t s_pingScan;

// Lecture de la FIFO : un mot volatil, comme OTG.DFIFO0()->get()
static const uint32_t * volatile s_fifo;

static void __attribute__((noinline)) irq_packet(uint16_t byteCount) {
  uint8_t * destination = s_fromHost.reserve(byteCount);
#ifdef OLD_FIFO_COPY
  for (uint16_t i = 0; i < byteCount; i += 4) {
    uint32_t word = *s_fifo;
    s_fifo = s_fifo + 1;
    uint16_t count = byteCount - i < 4 ? byteCount - i : 4;
    memcpy(destination + i, &word, count);
  }
#else
  typedef uint32_t __attribute__((aligned(1), may_alias)) UnalignedWord;
  uint16_t whole = byteCount & ~3;
  for (uint16_t i = 0; i < whole; i += 4) {
    *reinterpret_cast<UnalignedWord *>(destination + i) = *s_fifo;
    s_fifo = s_fifo + 1;
  }
  if (whole < byteCount) {
    uint32_t word = *s_fifo;
    s_fifo = s_fifo + 1;
    memcpy(destination + whole, &word, byteCount - whole);
  }
#endif
  s_fromHost.commit(byteCount);
  s_pingScan = Ion::Device::USB::answerStreamPings(&s_fromHost, &s_toHost, s_pingScan);
}

static size_t __attribute__((noinline)) app_read(uint8_t * buffer, size_t size) {
#ifdef OLD_FIFO_COPY
  size_t n = s_fromHost.take(buffer, size);
  s_pingScan = s_pingScan > n ? s_pingScan - n : 0;
#else
  size_t n = s_fromHost.length() < size ? s_fromHost.length() : size;
  s_pingScan = Ion::Device::USB::pingScanAfterTake(s_fromHost.data(), s_fromHost.length(), s_pingScan, n);
  s_fromHost.take(buffer, n);
#endif
  return n;
}

static uint32_t s_checksum;
static uint32_t s_frames;

static void __attribute__((noinline)) handle(const Link::Frame & frame) {
  s_frames++;
  s_checksum += frame.payload[0] + frame.length;
}

static void __attribute__((noinline)) app_update() {
  uint8_t chunk[256];
  size_t length;
  while ((length = app_read(chunk, sizeof(chunk))) > 0) {
    size_t offset = 0;
    while (offset < length) {
      offset += s_decoder.feed(chunk + offset, length - offset);
      Link::Frame frame;
      while (s_decoder.next(&frame)) {
        handle(frame);
      }
    }
  }
}

/* Le flux arrive par paquets de 64 ; l'application vide le tampon tous les
 * `perService` paquets (36 = ~2,3 Ko, un LinkData de 4 ms à ~580 Ko/s). */
extern "C" uint32_t link_all(const uint8_t * stream, uint32_t length, uint32_t perService) {
  // Pas de constructeurs statiques ici (ni crt0) : on construit à la main
  new (&s_fromHost) StaticByteBuffer<24 * 1024>();
  new (&s_toHost) StaticByteBuffer<8 * 1024>();
  new (&s_decoder) Link::Decoder();
  s_fifo = reinterpret_cast<const uint32_t *>(stream);
  uint32_t done = 0, packets = 0;
  while (done < length) {
    uint16_t n = length - done < 64 ? length - done : 64;
    irq_packet(n);
    done += n;
    if (++packets % perService == 0) {
      app_update();
    }
  }
  app_update();
  return s_frames;
}
