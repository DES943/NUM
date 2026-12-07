/* Module natif de pi-sim (optionnel) : le chemin chaud de la découpe en
 * tuiles, appelé par ctypes (pisim/native/__init__.py), sans les en-têtes
 * Python. Il refait exactement ce que fait pisim.video.Tiler avec Pillow :
 * les tests (tests/test_native.py) vérifient que la sortie est identique
 * octet pour octet.
 *
 * Image à comparer (« picture ») :
 *   kind 0 : RGB565 petit-boutiste -> RGB888 (comme Pillow « BGR;16 » :
 *            v * 255 / 31, v * 255 / 63) ;
 *   kind 1 : indices 8 bits -> RGB888 par la palette (256 × 3) ;
 *   kind 2 : YUV 4:2:0 -> plan Y seul (luminance).
 * Écart d'une tuile : différence absolue par canal, moyenne de chaque bloc
 * cw × ch arrondie comme Image.reduce de Pillow, somme des canaux du bloc,
 * puis le plus fort des blocs de la tuile (le Python divise par le nombre
 * de canaux). */

#include <stdint.h>
#include <string.h>
#include "lz4.h"
#include "lz4hc.h"

#define NN_VERSION 1

int nn_version(void) { return NN_VERSION; }

/* --- Image à comparer --- */

static void picture_rows(const uint8_t *frame, int kind, int width, int y0, int rows,
                         const uint8_t *palette, uint8_t *out) {
  if (kind == 2) {
    memcpy(out, frame + (size_t)y0 * width, (size_t)rows * width);
    return;
  }
  size_t n = (size_t)rows * width;
  if (kind == 0) {
    const uint8_t *in = frame + (size_t)y0 * width * 2;
    for (size_t i = 0; i < n; i++) {
      unsigned p = in[2 * i] | (in[2 * i + 1] << 8);
      out[3 * i] = (uint8_t)(((p >> 11) & 31) * 255 / 31);
      out[3 * i + 1] = (uint8_t)(((p >> 5) & 63) * 255 / 63);
      out[3 * i + 2] = (uint8_t)((p & 31) * 255 / 31);
    }
  } else {
    const uint8_t *in = frame + (size_t)y0 * width;
    for (size_t i = 0; i < n; i++) {
      const uint8_t *c = palette + 3 * in[i];
      out[3 * i] = c[0];
      out[3 * i + 1] = c[1];
      out[3 * i + 2] = c[2];
    }
  }
}

/* Image entière (référence de départ) */
void nn_picture(const uint8_t *frame, int kind, int width, int height,
                const uint8_t *palette, uint8_t *out) {
  picture_rows(frame, kind, width, 0, height, palette, out);
}

/* --- Écart par tuile --- */

static uint32_t reduce_multiplier(int n) {
  /* Pillow (Reduce.c, division_UINT32(n, 8)) */
  float max_int = (float)(1u << 30) * 4.0f;
  return (uint32_t)(max_int / (float)((1u << 8) * (uint32_t)n));
}

/* scores[t] : somme des canaux du bloc le plus différent de la tuile t
 * (0 à 255 × canaux). picture : image à comparer (calculée ici, rendue
 * pour la mise à jour de la référence). Rend 0, ou -1 si les blocs ne
 * pavent pas l'image (le Python prend alors le relais). */
int nn_scores(const uint8_t *frame, int kind, int width, int height, int tw, int th,
              int cw, int ch, const uint8_t *palette, const uint8_t *reference,
              uint8_t *picture, uint32_t *scores) {
  if (width % cw || height % ch || tw % cw || th % ch) {
    return -1;
  }
  int bands = kind == 2 ? 1 : 3;
  nn_picture(frame, kind, width, height, palette, picture);
  int columns = (width + tw - 1) / tw;
  int lines = (height + th - 1) / th;
  memset(scores, 0, sizeof(uint32_t) * (size_t)columns * lines);
  int n = cw * ch;
  uint64_t multiplier = reduce_multiplier(n);
  uint32_t amend = (uint32_t)(n / 2);
  size_t stride = (size_t)width * bands;
  int blocks_x = width / cw;
  for (int by = 0; by < height / ch; by++) {
    int ty = (by * ch) / th;
    for (int bx = 0; bx < blocks_x; bx++) {
      uint32_t sums[3] = {0, 0, 0};
      for (int r = 0; r < ch; r++) {
        size_t row = (size_t)(by * ch + r) * stride + (size_t)bx * cw * bands;
        const uint8_t *a = picture + row;
        const uint8_t *b = reference + row;
        if (bands == 1) {
          for (int c = 0; c < cw; c++) {
            int d = (int)a[c] - (int)b[c];
            sums[0] += (uint32_t)(d < 0 ? -d : d);
          }
        } else {
          for (int c = 0; c < cw; c++) {
            for (int k = 0; k < 3; k++) {
              int d = (int)a[3 * c + k] - (int)b[3 * c + k];
              sums[k] += (uint32_t)(d < 0 ? -d : d);
            }
          }
        }
      }
      uint32_t cell = 0;
      for (int k = 0; k < bands; k++) {
        cell += (uint32_t)(((uint64_t)(sums[k] + amend) * multiplier) >> 24);
      }
      uint32_t *score = &scores[ty * columns + (bx * cw) / tw];
      if (cell > *score) {
        *score = cell;
      }
    }
  }
  return 0;
}

/* Copie la zone d'une tuile de src vers dst (images de même forme,
 * pixel = bands octets) */
void nn_copy_box(const uint8_t *src, uint8_t *dst, int width, int bands,
                 int x, int y, int w, int h) {
  size_t stride = (size_t)width * bands;
  for (int r = 0; r < h; r++) {
    size_t at = (size_t)(y + r) * stride + (size_t)x * bands;
    memcpy(dst + at, src + at, (size_t)w * bands);
  }
}

/* --- Tuile brute (même ordre que Tiler._raw) --- */

int nn_raw(const uint8_t *frame, int kind, int bpp, int width, int height,
           int x, int y, int w, int h, uint8_t *out) {
  uint8_t *p = out;
  if (kind == 2) {
    int half = width / 2;
    for (int r = 0; r < h; r++) {
      memcpy(p, frame + (size_t)(y + r) * width + x, (size_t)w);
      p += w;
    }
    size_t planes[2] = {(size_t)width * height, (size_t)width * height + (size_t)half * (height / 2)};
    int cwid = (x + w) / 2 - x / 2;
    for (int k = 0; k < 2; k++) {
      for (int r = 0; r < h / 2; r++) {
        memcpy(p, frame + planes[k] + (size_t)(y / 2 + r) * half + x / 2, (size_t)cwid);
        p += cwid;
      }
    }
    return (int)(p - out);
  }
  size_t stride = (size_t)width * bpp;
  for (int r = 0; r < h; r++) {
    memcpy(p, frame + (size_t)(y + r) * stride + (size_t)x * bpp, (size_t)w * bpp);
    p += w * bpp;
  }
  return (int)(p - out);
}

/* Égalité d'une tuile brute avec la dernière envoyée (même disposition) */
int nn_same(const uint8_t *a, const uint8_t *b, int n) {
  return memcmp(a, b, (size_t)n) == 0;
}

/* --- LZ4 (bloc brut, sans taille, comme lz4.block.compress(store_size=False)) --- */

int nn_lz4_bound(int n) { return LZ4_compressBound(n); }

int nn_lz4(const uint8_t *src, int n, uint8_t *dst, int capacity, int hc_level) {
  if (hc_level > 0) {
    return LZ4_compress_HC((const char *)src, (char *)dst, n, capacity, hc_level);
  }
  return LZ4_compress_default((const char *)src, (char *)dst, n, capacity);
}

/* --- Tuiles changées depuis le dernier envoi --- */

/* Zone d'une tuile dans l'image (Y puis Cb, Cr en YUV) : appelle f sur
 * chaque morceau de ligne (décalage, longueur) */
#define FOR_TILE_ROWS(kind, bpp, width, height, x, y, w, h, BODY)                       \
  do {                                                                                  \
    if ((kind) == 2) {                                                                  \
      int half_ = (width) / 2;                                                          \
      for (int r_ = 0; r_ < (h); r_++) {                                                \
        size_t at = (size_t)((y) + r_) * (width) + (x);                                 \
        size_t len = (size_t)(w);                                                       \
        BODY                                                                            \
      }                                                                                 \
      size_t planes_[2] = {(size_t)(width) * (height),                                  \
                           (size_t)(width) * (height) + (size_t)half_ * ((height) / 2)}; \
      for (int k_ = 0; k_ < 2; k_++) {                                                  \
        for (int r_ = 0; r_ < (h) / 2; r_++) {                                          \
          size_t at = planes_[k_] + (size_t)((y) / 2 + r_) * half_ + (x) / 2;           \
          size_t len = (size_t)(((x) + (w)) / 2 - (x) / 2);                             \
          BODY                                                                          \
        }                                                                               \
      }                                                                                 \
    } else {                                                                            \
      size_t stride_ = (size_t)(width) * (bpp);                                         \
      for (int r_ = 0; r_ < (h); r_++) {                                                \
        size_t at = (size_t)((y) + r_) * stride_ + (size_t)(x) * (bpp);                 \
        size_t len = (size_t)(w) * (bpp);                                               \
        BODY                                                                            \
      }                                                                                 \
    }                                                                                   \
  } while (0)

/* changed[t] = 1 si la tuile t diffère de « sent » (ou n'a jamais été
 * envoyée : known[t] == 0). Tuiles ligne par ligne, comme Tiler. */
void nn_changed(const uint8_t *frame, const uint8_t *sent, const uint8_t *known,
                int kind, int bpp, int width, int height, int tw, int th, uint8_t *changed) {
  int t = 0;
  for (int y = 0; y < height; y += th) {
    for (int x = 0; x < width; x += tw, t++) {
      int w = x + tw <= width ? tw : width - x;
      int h = y + th <= height ? th : height - y;
      if (!known[t]) {
        changed[t] = 1;
        continue;
      }
      int differs = 0;
      FOR_TILE_ROWS(kind, bpp, width, height, x, y, w, h,
        if (!differs && memcmp(frame + at, sent + at, len) != 0) { differs = 1; });
      changed[t] = (uint8_t)differs;
    }
  }
}

/* La tuile devient « envoyée » : copie de frame vers sent */
void nn_mark_sent(const uint8_t *frame, uint8_t *sent, int kind, int bpp, int width, int height,
                  int x, int y, int w, int h) {
  FOR_TILE_ROWS(kind, bpp, width, height, x, y, w, h, memcpy(sent + at, frame + at, len););
}

/* Tuiles choisies (indices, ligne par ligne) : données brutes à la suite
 * dans out (longueurs dans lengths), marquées envoyées, et la référence
 * (si picture) prend leur zone de l'image à comparer. Rend le total. */
int nn_commit(const uint8_t *frame, uint8_t *sent, uint8_t *known,
              const uint8_t *picture, uint8_t *reference, int bands,
              int kind, int bpp, int width, int height, int tw, int th,
              const int32_t *indices, int count, uint8_t *out, int32_t *lengths) {
  int columns = (width + tw - 1) / tw;
  uint8_t *p = out;
  for (int i = 0; i < count; i++) {
    int t = indices[i];
    int x = (t % columns) * tw, y = (t / columns) * th;
    int w = x + tw <= width ? tw : width - x;
    int h = y + th <= height ? th : height - y;
    int n = nn_raw(frame, kind, bpp, width, height, x, y, w, h, p);
    lengths[i] = n;
    p += n;
    nn_mark_sent(frame, sent, kind, bpp, width, height, x, y, w, h);
    known[t] = 1;
    if (picture != NULL && reference != NULL) {
      nn_copy_box(picture, reference, width, bands, x, y, w, h);
    }
  }
  return (int)(p - out);
}
