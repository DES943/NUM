#include "num_icons.h"

namespace NumIcons {

// Dans l'ordre de l'énumération Icon (sans None) ; dessins : voir l'historique
static const uint16_t k_bitmaps[][k_size] = {
  {0x00C0, 0x01E0, 0x00C0, 0x00CE, 0x08CE, 0x1CC4, 0x1CC4, 0x08CC, 0x0CD8, 0x06F0, 0x03C0, 0x00C0, 0x01E0, 0x01E0},   // Usb
  {0x0000, 0x07F8, 0x1806, 0x21E1, 0x0618, 0x1806, 0x01E0, 0x0618, 0x0000, 0x01E0, 0x01E0, 0x00C0, 0x0000, 0x0000},   // Wifi
  {0x0000, 0x003C, 0x0042, 0x009A, 0x0124, 0x0248, 0x0490, 0x0920, 0x1240, 0x1640, 0x1080, 0x0F00, 0x0000, 0x0000},   // Link
  {0x03F0, 0x0C0C, 0x1002, 0x2001, 0x2001, 0x2001, 0x3C0F, 0x3E1F, 0x3E1F, 0x3E1F, 0x3E1F, 0x3C0F, 0x0000, 0x0000},   // Headphones
  {0x1FFE, 0x1002, 0x17FA, 0x140A, 0x140A, 0x17FA, 0x1002, 0x16DA, 0x16DA, 0x1002, 0x16DA, 0x16DA, 0x1002, 0x1FFE},   // Module
  {0x0000, 0x10C2, 0x2409, 0x29E5, 0x2A15, 0x29E5, 0x24C9, 0x10C2, 0x00C0, 0x01E0, 0x01E0, 0x03F0, 0x03F0, 0x0000},   // Share
  {0x00C0, 0x04C8, 0x0FFC, 0x0738, 0x0C0C, 0x3C0F, 0x38C7, 0x38C7, 0x3C0F, 0x0C0C, 0x0738, 0x0FFC, 0x04C8, 0x00C0},   // Gear
  {0x0080, 0x00C0, 0x00A0, 0x0890, 0x0488, 0x0290, 0x01C0, 0x01C0, 0x0290, 0x0488, 0x0890, 0x00A0, 0x00C0, 0x0080},   // Bluetooth
  {0x00C0, 0x00C0, 0x0CCC, 0x18C6, 0x30C3, 0x20C1, 0x2001, 0x2001, 0x2001, 0x3003, 0x1806, 0x0C0C, 0x07F8, 0x0000},   // Power
  {0x01E8, 0x061C, 0x081C, 0x101E, 0x1000, 0x2000, 0x2000, 0x2000, 0x2001, 0x1002, 0x1002, 0x0804, 0x0618, 0x01E0},   // Refresh
  {0x0000, 0x03C0, 0x0420, 0x0990, 0x0990, 0x0430, 0x03D0, 0x0018, 0x000C, 0x0006, 0x000E, 0x0004, 0x000C, 0x0000},   // Key
  {0x01E0, 0x1FFC, 0x0000, 0x0FF8, 0x0AA8, 0x0AA8, 0x0AA8, 0x0AA8, 0x0AA8, 0x0AA8, 0x0AA8, 0x0AA8, 0x0FF8, 0x0000},   // Forget
  {0x0000, 0x1FFE, 0x2001, 0x26D9, 0x2001, 0x27F9, 0x2001, 0x1FFE, 0x0600, 0x0400, 0x0800, 0x0000, 0x0000, 0x0000},   // Chat
  {0x1FC0, 0x1060, 0x1050, 0x1078, 0x1008, 0x17E8, 0x1008, 0x17E8, 0x1008, 0x17E8, 0x1008, 0x1FF8, 0x0000, 0x0000},   // Files
  {0x0000, 0x0000, 0x0FFC, 0x1002, 0x2409, 0x2E1D, 0x2441, 0x2009, 0x20C1, 0x1332, 0x0C0C, 0x0000, 0x0000, 0x0000},   // Game
  {0x0000, 0x1FF8, 0x2004, 0x2005, 0x2007, 0x2007, 0x2007, 0x2005, 0x2004, 0x1FF8, 0x0000, 0x0000, 0x0000, 0x0000},   // Video
  {0x000E, 0x0012, 0x0024, 0x0048, 0x0090, 0x0120, 0x0240, 0x0480, 0x0D00, 0x1200, 0x2400, 0x2800, 0x1000, 0x0000},   // Tools
  {0x0030, 0x0060, 0x00C0, 0x0180, 0x03E0, 0x07F0, 0x0060, 0x00C0, 0x0180, 0x0300, 0x0600, 0x0C00, 0x0000, 0x0000},   // Flash
  {0x0000, 0x0000, 0x03F0, 0x0C0C, 0x10C2, 0x21E1, 0x21E1, 0x10C2, 0x0C0C, 0x03F0, 0x0000, 0x1FFE, 0x0000, 0x0000},   // Hide
  {0x0000, 0x0000, 0x0000, 0x0100, 0x0100, 0x0280, 0x228F, 0x1450, 0x0850, 0x0050, 0x0020, 0x0000, 0x0000, 0x0000},   // Pulse
  {0x00C0, 0x01E0, 0x0120, 0x02D0, 0x02D0, 0x04C8, 0x04C8, 0x08C4, 0x0804, 0x10C2, 0x10C2, 0x2001, 0x3FFF, 0x0000},   // Warning
  {0x0210, 0x0210, 0x0210, 0x0FFC, 0x0804, 0x0804, 0x0804, 0x0408, 0x0210, 0x01E0, 0x00C0, 0x00C0, 0x00C0, 0x00C0},   // Plug
  {0x0000, 0x0780, 0x0840, 0x1020, 0x1020, 0x1020, 0x1020, 0x0860, 0x07B0, 0x0018, 0x000C, 0x0006, 0x0002, 0x0000},   // Search
  {0x00C0, 0x01E0, 0x0210, 0x0408, 0x0408, 0x0408, 0x0408, 0x0804, 0x0804, 0x1002, 0x1FFE, 0x0000, 0x01E0, 0x00C0},   // Bell
  {0x0000, 0x1554, 0x3FFF, 0x2001, 0x2F01, 0x2F39, 0x2F39, 0x2F01, 0x2001, 0x2C1D, 0x2C1D, 0x3FFF, 0x0000, 0x0000},   // Board
  {0x0000, 0x0000, 0x2000, 0x53FC, 0x2000, 0x0000, 0x2000, 0x53FC, 0x2000, 0x0000, 0x2000, 0x53FC, 0x2000, 0x0000},   // Test
};

const uint16_t * Bitmap(Icon icon) {
  int index = static_cast<int>(icon) - 1;
  if (index < 0 || index >= static_cast<int>(sizeof(k_bitmaps) / sizeof(k_bitmaps[0]))) {
    return nullptr;
  }
  return k_bitmaps[index];
}

int InkShift(const uint16_t * bitmap) {
  /* Beaucoup de dessins laissent des lignes vides en bas : sans décalage,
   * l'icône paraît collée en haut de sa ligne. On centre l'encre. */
  int first = 0;
  while (first < k_size && bitmap[first] == 0) {
    first++;
  }
  if (first == k_size) {
    return 0;
  }
  int last = k_size - 1;
  while (bitmap[last] == 0) {
    last--;
  }
  return ((k_size - 1 - last) - first) / 2;
}

KDCoordinate Draw(KDContext * ctx, Icon icon, KDPoint origin, int scale, KDColor color, KDColor background) {
  const uint16_t * bitmap = Bitmap(icon);
  if (bitmap == nullptr) {
    return 0;
  }
  // Une bande de deux lignes de points au plus par écriture (pile bornée)
  constexpr int k_maxScale = 3;
  if (scale < 1) {
    scale = 1;
  } else if (scale > k_maxScale) {
    scale = k_maxScale;
  }
  KDCoordinate side = k_size * scale;
  KDColor pixels[k_size * k_maxScale * k_maxScale];
  KDColor working[k_size * k_maxScale * k_maxScale];
  int shift = InkShift(bitmap);
  for (int row = 0; row < k_size; row++) {
    int source = row - shift;
    uint16_t bits = source >= 0 && source < k_size ? bitmap[source] : 0;
    for (int dy = 0; dy < scale; dy++) {
      for (int column = 0; column < k_size; column++) {
        KDColor c = (bits & (1 << (k_size - 1 - column))) ? color : background;
        for (int dx = 0; dx < scale; dx++) {
          pixels[dy * side + column * scale + dx] = c;
        }
      }
    }
    ctx->fillRectWithPixels(KDRect(origin.x(), origin.y() + row * scale, side, scale), pixels, working);
  }
  return side;
}

int BarsFor(uint8_t percent) {
  if (percent == 255 || percent == 0) {
    return 0;
  }
  return percent >= 75 ? 4 : (percent >= 50 ? 3 : (percent >= 25 ? 2 : 1));
}

void DrawBars(KDContext * ctx, KDPoint origin, uint8_t percent, KDColor color, KDColor empty, KDColor background) {
  // 4 barres de 3 px, 1 px d'écart, hauteurs 5, 8, 11, 14 : colonne par colonne
  int full = BarsFor(percent);
  for (int bar = 0; bar < 4; bar++) {
    KDCoordinate x = origin.x() + bar * 4;
    KDCoordinate height = 5 + 3 * bar;
    KDColor c = bar < full ? color : empty;
    ctx->fillRect(KDRect(x, origin.y(), 3, k_size - height), background);
    ctx->fillRect(KDRect(x, origin.y() + k_size - height, 3, height), c);
    if (bar < 3) {
      ctx->fillRect(KDRect(x + 3, origin.y(), 1, k_size), background);
    }
  }
}

void DrawChevron(KDContext * ctx, KDPoint origin, KDColor color, KDColor background) {
  static const uint8_t k_chevron[k_size] = {0, 0, 0, 0x20, 0x10, 0x08, 0x04, 0x04, 0x08, 0x10, 0x20, 0, 0, 0};
  KDColor pixels[k_chevronWidth * k_size];
  KDColor working[k_chevronWidth * k_size];
  for (int row = 0; row < k_size; row++) {
    for (int column = 0; column < k_chevronWidth; column++) {
      pixels[row * k_chevronWidth + column] = (k_chevron[row] & (1 << (k_chevronWidth - 1 - column))) ? color : background;
    }
  }
  // Trait doublé (plus lisible) : chaque point aussi à sa gauche
  for (int row = 0; row < k_size; row++) {
    for (int column = 0; column + 1 < k_chevronWidth; column++) {
      if (k_chevron[row] & (1 << (k_chevronWidth - 2 - column))) {
        pixels[row * k_chevronWidth + column] = color;
      }
    }
  }
  ctx->fillRectWithPixels(KDRect(origin.x(), origin.y(), k_chevronWidth, k_size), pixels, working);
}

void DrawWaitingDots(KDContext * ctx, KDRect area, int phase, KDColor color, KDColor background) {
  /* Trois carrés arrondis de 8 px espacés de 8 : celui de la phase est plein,
   * les autres pâles ; dessinés chacun avec leur fond, l'entre-deux une fois */
  constexpr KDCoordinate k_dot = 8;
  constexpr KDCoordinate k_gap = 8;
  KDCoordinate width = 3 * k_dot + 2 * k_gap;
  KDCoordinate x0 = area.x() + (area.width() - width) / 2;
  KDCoordinate y0 = area.y() + (area.height() - k_dot) / 2;
  ctx->fillRect(KDRect(area.x(), area.y(), area.width(), y0 - area.y()), background);
  ctx->fillRect(KDRect(area.x(), y0 + k_dot, area.width(), area.bottom() + 1 - y0 - k_dot), background);
  ctx->fillRect(KDRect(area.x(), y0, x0 - area.x(), k_dot), background);
  ctx->fillRect(KDRect(x0 + width, y0, area.right() + 1 - x0 - width, k_dot), background);
  int lit = (phase / 4) % 3;
  for (int i = 0; i < 3; i++) {
    KDCoordinate x = x0 + i * (k_dot + k_gap);
    KDColor c = i == lit ? color : KDColor::blend(color, background, 70);
    // Coins arrondis : le coin d'un pixel prend le fond
    KDColor pixels[k_dot * k_dot];
    KDColor working[k_dot * k_dot];
    for (int p = 0; p < k_dot * k_dot; p++) {
      int r = p / k_dot, q = p % k_dot;
      bool corner = (r == 0 || r == k_dot - 1) && (q == 0 || q == k_dot - 1);
      pixels[p] = corner ? background : c;
    }
    ctx->fillRectWithPixels(KDRect(x, y0, k_dot, k_dot), pixels, working);
    if (i < 2) {
      ctx->fillRect(KDRect(x + k_dot, y0, k_gap, k_dot), background);
    }
  }
}

void DrawScene(KDContext * ctx, KDRect area, Icon left, Icon right, int phase, KDColor color, KDColor background) {
  constexpr KDCoordinate k_icon = 3 * k_size;
  constexpr KDCoordinate k_gap = 18;
  constexpr KDCoordinate k_dots = 40;
  KDCoordinate x0 = area.x() + (area.width() - k_sceneWidth) / 2;
  KDCoordinate y0 = area.y() + (area.height() - k_icon) / 2;
  // Bandes au-dessus, en dessous, à gauche et à droite de la scène
  ctx->fillRect(KDRect(area.x(), area.y(), area.width(), y0 - area.y()), background);
  ctx->fillRect(KDRect(area.x(), y0 + k_icon, area.width(), area.bottom() + 1 - y0 - k_icon), background);
  ctx->fillRect(KDRect(area.x(), y0, x0 - area.x(), k_icon), background);
  ctx->fillRect(KDRect(x0 + k_sceneWidth, y0, area.right() + 1 - x0 - k_sceneWidth, k_icon), background);
  Draw(ctx, left, KDPoint(x0, y0), 3, color, background);
  ctx->fillRect(KDRect(x0 + k_icon, y0, k_gap, k_icon), background);
  DrawWaitingDots(ctx, KDRect(x0 + k_icon + k_gap, y0, k_dots, k_icon), phase, color, background);
  ctx->fillRect(KDRect(x0 + k_icon + k_gap + k_dots, y0, k_gap, k_icon), background);
  Draw(ctx, right, KDPoint(x0 + k_icon + 2 * k_gap + k_dots, y0), 3, color, background);
}

}

namespace NumIcons {

/* Anneau d'activité : 12 points autour de l'icône ; une tête pleine suivie
 * d'une traîne qui pâlit, les autres points en couleur de piste. Peint par
 * bandes de 8 lignes, chaque pixel une fois (icône, points lissés au bord,
 * fond). Positions des points : cos/sin × 1024 des 12 angles. */
static constexpr int k_ringDots = 12;
static constexpr int16_t k_cos[k_ringDots] = {0, 512, 887, 1024, 887, 512, 0, -512, -887, -1024, -887, -512};
static constexpr int16_t k_sin[k_ringDots] = {-1024, -887, -512, 0, 512, 887, 1024, 887, 512, 0, -512, -887};

KDRect ActivityBox(KDRect area) {
  KDCoordinate cx = area.x() + area.width() / 2;
  KDCoordinate cy = area.y() + area.height() / 2;
  KDCoordinate half = k_activityRadius + 5;
  return KDRect(cx - half, cy - half, 2 * half, 2 * half);
}

void DrawActivity(KDContext * ctx, KDRect area, Icon icon, int phase, KDColor color, KDColor background) {
  KDRect box = ActivityBox(area);
  // Autour de la boîte : quatre bandes de fond
  ctx->fillRect(KDRect(area.x(), area.y(), area.width(), box.y() - area.y()), background);
  ctx->fillRect(KDRect(area.x(), box.bottom() + 1, area.width(), area.bottom() - box.bottom()), background);
  ctx->fillRect(KDRect(area.x(), box.y(), box.x() - area.x(), box.height()), background);
  ctx->fillRect(KDRect(box.right() + 1, box.y(), area.right() - box.right(), box.height()), background);
  KDCoordinate cx = box.x() + box.width() / 2;
  KDCoordinate cy = box.y() + box.height() / 2;
  // Couleur et rayon (×4) de chaque point
  KDColor dotColor[k_ringDots];
  int dotRadius4[k_ringDots];
  int dotX[k_ringDots], dotY[k_ringDots];
  KDColor track = KDColor::blend(color, background, 45);
  int head = ((phase % k_ringDots) + k_ringDots) % k_ringDots;
  for (int i = 0; i < k_ringDots; i++) {
    int behind = (head - i + k_ringDots) % k_ringDots;
    if (behind < 6) {
      dotColor[i] = KDColor::blend(color, track, 255 - behind * 38);
      dotRadius4[i] = 14 - behind;          // 3,5 px pour la tête, puis plus petits
    } else {
      dotColor[i] = track;
      dotRadius4[i] = 8;
    }
    dotX[i] = cx * 4 + k_cos[i] * k_activityRadius * 4 / 1024;
    dotY[i] = cy * 4 + k_sin[i] * k_activityRadius * 4 / 1024;
  }
  const uint16_t * bitmap = Bitmap(icon);
  constexpr int k_scale = 2;
  KDCoordinate iconSide = k_size * k_scale;
  KDCoordinate iconX = cx - iconSide / 2;
  KDCoordinate iconY = cy - iconSide / 2;
  constexpr int k_band = 8;
  KDColor pixels[(2 * k_activityRadius + 10) * k_band];
  KDColor working[(2 * k_activityRadius + 10) * k_band];
  for (KDCoordinate y0 = box.y(); y0 <= box.bottom(); y0 += k_band) {
    int rows = box.bottom() + 1 - y0 < k_band ? box.bottom() + 1 - y0 : k_band;
    for (int r = 0; r < rows; r++) {
      KDCoordinate y = y0 + r;
      for (KDCoordinate x = box.x(); x <= box.right(); x++) {
        KDColor c = background;
        if (bitmap != nullptr && x >= iconX && x < iconX + iconSide && y >= iconY && y < iconY + iconSide) {
          int row = (y - iconY) / k_scale;
          int column = (x - iconX) / k_scale;
          if (bitmap[row] & (1 << (k_size - 1 - column))) {
            c = color;
          }
        } else {
          // Centre du pixel en quarts de pixel
          int px = x * 4 + 2, py = y * 4 + 2;
          for (int i = 0; i < k_ringDots; i++) {
            int dx = px - dotX[i], dy = py - dotY[i];
            int d2 = dx * dx + dy * dy;
            int rad = dotRadius4[i];
            if (d2 <= (rad - 2) * (rad - 2)) {
              c = dotColor[i];
              break;
            }
            if (d2 <= (rad + 2) * (rad + 2)) {
              c = KDColor::blend(dotColor[i], background, 128);   // bord adouci
              break;
            }
          }
        }
        pixels[r * box.width() + (x - box.x())] = c;
      }
    }
    ctx->fillRectWithPixels(KDRect(box.x(), y0, box.width(), rows), pixels, working);
  }
}

}
