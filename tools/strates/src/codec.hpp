#pragma once
#include "render.hpp"
namespace Strates {
struct Encoder {
  Color previous[Area]{};
  uint16_t counts[65536]{};
  uint8_t lut[65536];
  bool valid = false;
  // Table of local colours followed by packed indices. Exact for <=16 colours.
  int tile(const Color* frame, int id, uint8_t* out, bool force) {
    Color unique[Pixels], local[Pixels];
    int n = 0;
    int pos = (id / 10) * TileH * W + (id % 10) * TileW;
    bool diff = force;
    for (int y = 0; y < TileH; y++, pos += W) {
      if (!diff && memcmp(frame + pos, previous + pos, TileW * 2)) diff = true;
      memcpy(local + y * TileW, frame + pos, TileW * 2);
      memcpy(previous + pos, frame + pos, TileW * 2);
    }
    if (!diff) return 0;
    for (Color c : local)
      if (!counts[c]++) unique[n++] = c;
    int b = n == 1 ? 0 : n <= 2 ? 1 : n <= 4 ? 2 : 4, num = 1 << b;
    Color pal[16]{};
    if (n <= 16) {
      for (int i = 0; i < n; i++) {
        pal[i] = unique[i];
        lut[unique[i]] = uint8_t(i);
      }
    } else {
      // Weighted farthest point sampling preserves small highlights and the HUD.
      int best[Pixels];
      fill_n(best, n, 1 << 20);
      int chosen = 0;
      for (int i = 1; i < n; i++)
        if (counts[unique[i]] > counts[unique[chosen]]) chosen = i;
      for (int j = 0; j < 16; j++) {
        Color p = pal[j] = unique[chosen];
        int highest = -1;
        for (int i = 0; i < n; i++) {
          Color c = unique[i];
          int r = (c >> 11) - (p >> 11), g = ((c >> 5) & 63) - ((p >> 5) & 63),
              bl = (c & 31) - (p & 31);
          int dist = 4 * r * r + 2 * g * g + 3 * bl * bl;
          if (dist < best[i]) {
            best[i] = dist;
            lut[c] = uint8_t(j);
          }
          int score = best[i] * (4 + counts[c]);
          if (score > highest) {
            highest = score;
            chosen = i;
          }
        }
      }
    }
    for (int i = 0; i < n; i++)
      counts[unique[i]] = 0;
    out[0] = uint8_t(id);
    out[1] = uint8_t(b);
    for (int j = 0; j < num; j++) {
      out[2 + 2 * j] = uint8_t(pal[j]);
      out[3 + 2 * j] = pal[j] >> 8;
    }
    uint8_t* dest = out + 2 + num * 2;
    if (b == 4)
      for (int j = 0; j < Pixels; j += 2)
        *dest++ = lut[local[j]] | (lut[local[j + 1]] << 4);
    else if (b)
      for (int j = 0; j < Pixels;) {
        unsigned v = 0;
        for (int shift = 0; shift < 8; shift += b)
          v |= lut[local[j++]] << shift;
        *dest++ = uint8_t(v);
      }
    return int(dest - out);
  }
  int encode(const Color* frame, unsigned seq, int mtu, bool refresh, uint8_t* out) {
    if (mtu < 295 || mtu > 2036) return -1;
    int starts[Tiles], n = 0, bytes = 0, start = -9999;
    for (int id = 0; id < Tiles; id++) {
      uint8_t t[290];
      int len = tile(frame, id, t, refresh || !valid);
      if (!len) continue;
      if (bytes - start + len > mtu) {
        starts[n++] = bytes;
        bytes += 2;
        start = bytes;
        bytes += Header;
      }
      memcpy(out + bytes, t, len);
      bytes += len;
    }
    if (!n) {
      n = 1;
      starts[0] = 0;
      bytes = Header + 2;
    }
    for (int i = 0; i < n; i++) {
      uint8_t* packet = out + starts[i];
      int len = (i + 1 == n ? bytes : starts[i + 1]) - starts[i] - 2;
      packet[0] = uint8_t(len);
      packet[1] = len >> 8;
      packet[2] = 'S';
      packet[3] = uint8_t(seq);
      packet[4] = uint8_t(seq >> 8);
      packet[5] = uint8_t(i);
      packet[6] = uint8_t(n);
    }
    valid = true;
    return bytes;
  }
};
} // namespace Strates
