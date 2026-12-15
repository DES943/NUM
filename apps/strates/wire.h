#pragma once
#include <stdint.h>
#include <stddef.h>

namespace Strates {
constexpr int Port = 23, TileW = 32, TileH = 16, Tiles = 150, Pixels = TileW * TileH;
constexpr int Header = 5; // 'S', image LE16, fragment, nombre de fragments
// 'Q' (un octet) : le catalogue rend la main (Retour sur le catalogue)
constexpr uint8_t Quit = 'Q';
enum KeyBits : uint32_t {
  Forward = 1,
  Reverse = 2,
  West = 4,
  East = 8,
  LookLeft = 16,
  LookRight = 32,
  LookUp = 64,
  LookDown = 128,
  Jump = 256,
  Mine = 512,
  Use = 1024,
  Prev = 2048,
  Next = 4096,
  Bag = 8192,
  Craft = 16384,
  Help = 32768,
  Cancel = 65536,
  PageUp = 131072,
  PageDown = 262144,
  Sprint = 524288,
  Map = 1048576
};
inline unsigned read16(const uint8_t* d) {
  return d[0] | (unsigned(d[1]) << 8);
}

// Each packet is independently decodable. Only a complete frame is acknowledged.
struct Receiver {
  bool need = true, active = false;
  unsigned frame = 0, next = 0, parts = 0, ack = 65535;
  int remaining = 0, last = -1;
  bool reject() {
    active = false;
    need = true;
    return false;
  }
  template <class Blit> bool accept(const uint8_t* d, size_t n, Blit blit) {
    if (n < Header || d[0] != 'S' || !d[4] || d[4] > Tiles || d[3] >= d[4]) return reject();
    unsigned id = read16(d + 1);
    if (!d[3]) {
      if (active || (ack != 65535 && ((ack + 1) & 65535) != id)) need = true;
      active = true;
      frame = id;
      next = 0;
      parts = d[4];
      remaining = Tiles;
      last = -1;
    }
    if (!active || id != frame || d[3] != next || d[4] != parts) return reject();
    d += Header;
    n -= Header;
    while (n) {
      if (n < 2 || d[0] >= Tiles || int(d[0]) <= last) return reject();
      last = d[0];
      unsigned b = d[1];
      if (b > 4 || b == 3) return reject();
      unsigned cols = 1u << b, bytes = 2 + 2 * cols + Pixels * b / 8;
      if (bytes > n) return reject();
      uint16_t pal[16], pixels[Pixels];
      for (unsigned j = 0; j < cols; ++j)
        pal[j] = read16(d + 2 + 2 * j);
      const uint8_t* indices = d + 2 + cols * 2;
      if (!b) {
        for (int i = 0; i < Pixels; i++)
          pixels[i] = pal[0];
      } else if (b == 4) {
        for (int i = 0; i < Pixels / 2; i++) {
          pixels[i * 2] = pal[indices[i] & 15];
          pixels[i * 2 + 1] = pal[indices[i] >> 4];
        }
      } else {
        for (int i = 0; i < Pixels; i++)
          pixels[i] = pal[(indices[(i * b) >> 3] >> ((i * b) & 7)) & (cols - 1)];
      }
      blit((last % 10) * TileW, (last / 10) * TileH, pixels);
      remaining--;
      d += bytes;
      n -= bytes;
    }
    if (++next != parts) return false;
    ack = frame;
    active = false;
    if (!remaining) need = false;
    return !need;
  }
};
} // namespace Strates
