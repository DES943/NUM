#include "num_status_view.h"
#include <apps/shared/link/module_info.h>
#include <apps/shared/link/num_icons.h>
#include <escher/palette.h>

using NumIcons::Icon;

static constexpr KDCoordinate k_iconGap = 2;
static constexpr KDCoordinate k_miniSize = 9;   // hauteur des mini-icônes
static constexpr KDCoordinate k_top = 2;        // collées en haut

/* Mini-icônes de la barre du haut (9 lignes, bit 10 = colonne de gauche,
 * largeur propre à chacune) : plus petites que NumIcons (14), pour laisser
 * toute la place au titre */
enum class Mini : uint8_t { Usb, Wifi, Hotspot, Bluetooth, Peer, Nearby };

struct MiniBitmap {
  uint8_t width;
  uint16_t rows[k_miniSize];
};

static constexpr MiniBitmap k_minis[] = {
  // Usb : une prise
  {7, {0b00100100000, 0b00100100000, 0b01111110000, 0b01111110000, 0b01111110000,
       0b00111100000, 0b00011000000, 0b00011000000, 0b00011000000}},
  // Wifi : barres dessinées à part (DrawMiniBars)
  {11, {0, 0, 0, 0, 0, 0, 0, 0, 0}},
  // Hotspot : une antenne qui émet
  {9, {0b01000001000, 0b10010100100, 0b10100010100, 0b10101010100, 0b10010100100,
       0b01000001000, 0b00001000000, 0b00001000000, 0b00011100000}},
  // Bluetooth
  {6, {0b00100000000, 0b00110000000, 0b10101000000, 0b01110000000, 0b00100000000,
       0b01110000000, 0b10101000000, 0b00110000000, 0b00100000000}},
  // Peer : deux maillons
  {10, {0, 0b01110011100, 0b10001100010, 0b10010010010, 0b10010010010,
        0b10001100010, 0b01110011100, 0, 0}},
  // Nearby : une carte (le Pi)
  {9, {0b01010101000, 0b11111111100, 0b10000000100, 0b10110000100, 0b10110000100,
       0b10000000100, 0b10000000100, 0b11111111100, 0b01010101000}},
};

static constexpr int k_maxIcons = 3;

/* Icônes montrées, de gauche à droite : le moyen de liaison du module
 * (USB seul, Wi-Fi avec son signal, réseau du Pi), le Bluetooth, puis le
 * pair relié ou, à défaut, un module à portée */
static int IconsFor(const NumStatus & s, Mini icons[k_maxIcons]) {
  int n = 0;
  if (!s.session) {
    icons[n++] = Mini::Usb;
    return n;
  }
  if (s.flags & Link::k_moduleWifi) {
    icons[n++] = Mini::Wifi;
  } else if (s.flags & Link::k_moduleHotspot) {
    icons[n++] = Mini::Hotspot;
  } else {
    icons[n++] = Mini::Usb;
  }
  if (s.flags & Link::k_moduleBluetooth) {
    icons[n++] = Mini::Bluetooth;
  }
  if (s.flags & Link::k_modulePeer) {
    icons[n++] = Mini::Peer;
  } else if (s.flags & Link::k_moduleNearby) {
    icons[n++] = Mini::Nearby;
  }
  return n;
}

static KDCoordinate MiniWidth(Mini icon) {
  return k_minis[static_cast<int>(icon)].width;
}

/* Une icône en une seule écriture (chaque pixel une fois, avec son fond) */
static void DrawMini(KDContext * ctx, Mini icon, KDPoint origin, KDColor color, KDColor background) {
  const MiniBitmap & bitmap = k_minis[static_cast<int>(icon)];
  KDColor pixels[11 * k_miniSize];
  for (int row = 0; row < k_miniSize; row++) {
    for (int column = 0; column < bitmap.width; column++) {
      bool on = bitmap.rows[row] & (1 << (10 - column));
      pixels[row * bitmap.width + column] = on ? color : background;
    }
  }
  ctx->fillRectWithPixels(KDRect(origin, bitmap.width, k_miniSize), pixels, nullptr);
}

/* Quatre barres de signal de 2 pixels (hauteurs 3, 5, 7, 9), pleines selon
 * le signal, pâles sinon */
static void DrawMiniBars(KDContext * ctx, KDPoint origin, uint8_t percent, KDColor color, KDColor empty, KDColor background) {
  int full = NumIcons::BarsFor(percent);
  KDColor pixels[11 * k_miniSize];
  for (int row = 0; row < k_miniSize; row++) {
    for (int column = 0; column < 11; column++) {
      int bar = column / 3;
      int height = 3 + 2 * bar;
      KDColor c = background;
      if (column % 3 != 2 && row >= k_miniSize - height) {
        c = bar < full ? color : empty;
      }
      pixels[row * 11 + column] = c;
    }
  }
  ctx->fillRectWithPixels(KDRect(origin, 11, k_miniSize), pixels, nullptr);
}

NumStatusView::NumStatusView() :
  View(),
  m_status{false, false, 0, 255, nullptr, 0}
{
}

bool NumStatusView::setStatus(const NumStatus & status) {
  bool same = status.visible == m_status.visible && status.session == m_status.session
    && status.flags == m_status.flags && status.signal == m_status.signal
    && (status.banner == nullptr) == (m_status.banner == nullptr) && status.serial == m_status.serial;
  m_status = status;
  if (!m_status.visible) {
    m_status.banner = nullptr;
  }
  if (!same) {
    markRectAsDirty(bounds());
  }
  return !same;
}

KDCoordinate NumStatusView::iconsWidth() const {
  if (!m_status.visible) {
    return 0;
  }
  Mini icons[k_maxIcons];
  int n = IconsFor(m_status, icons);
  KDCoordinate width = 0;
  for (int i = 0; i < n; i++) {
    width += MiniWidth(icons[i]) + k_iconGap;
  }
  return width;
}

void NumStatusView::drawIcons(KDContext * ctx, KDCoordinate right) const {
  KDColor background = Palette::Toolbar;
  KDColor color = Palette::ToolbarText;
  KDColor dim = KDColor::blend(color, background, 110);
  Mini icons[k_maxIcons];
  int n = IconsFor(m_status, icons);
  KDCoordinate x = right - iconsWidth();
  KDCoordinate height = bounds().height();
  ctx->fillRect(KDRect(x, 0, right - x, k_top), background);
  ctx->fillRect(KDRect(x, k_top + k_miniSize, right - x, height - k_top - k_miniSize), background);
  for (int i = 0; i < n; i++) {
    KDPoint origin(x, k_top);
    if (icons[i] == Mini::Wifi) {
      DrawMiniBars(ctx, origin, m_status.signal, color, dim, background);
    } else {
      DrawMini(ctx, icons[i], origin, m_status.session ? color : dim, background);
    }
    x += MiniWidth(icons[i]);
    ctx->fillRect(KDRect(x, k_top, k_iconGap, k_miniSize), background);
    x += k_iconGap;
  }
}

void NumStatusView::drawRect(KDContext * ctx, KDRect rect) const {
  KDCoordinate width = bounds().width();
  KDCoordinate height = bounds().height();
  if (!m_status.visible) {
    ctx->fillRect(bounds(), Palette::Toolbar);
    return;
  }
  KDCoordinate iconsLeft = width - iconsWidth();
  if (m_status.banner == nullptr) {
    ctx->fillRect(KDRect(0, 0, iconsLeft, height), Palette::Toolbar);
    drawIcons(ctx, width);
    return;
  }
  /* Bandeau : cloche et texte sur fond plus sombre, coupé avec « ... » s'il
   * ne tient pas ; les icônes restent à droite */
  KDColor band = KDColor::blend(KDColorBlack, Palette::Toolbar, 50);
  KDColor text = Palette::ToolbarText;
  KDCoordinate bandRight = iconsLeft - 4;
  ctx->fillRect(KDRect(bandRight, 0, iconsLeft - bandRight, height), Palette::Toolbar);
  KDCoordinate y = (height - NumIcons::k_size) / 2;
  ctx->fillRect(KDRect(0, 0, 3, height), band);
  ctx->fillRect(KDRect(3, 0, NumIcons::k_size, y), band);
  ctx->fillRect(KDRect(3, y + NumIcons::k_size, NumIcons::k_size, height - y - NumIcons::k_size), band);
  NumIcons::Draw(ctx, Icon::Bell, KDPoint(3, y), 1, text, band);
  KDCoordinate textLeft = 3 + NumIcons::k_size + 4;
  /* TinyFont : seule police avec les lettres françaises précomposées (le
   * texte vient du Pi en NFC) et plus étroite, donc plus de texte visible */
  const KDFont * font = KDFont::TinyFont;
  KDCoordinate glyph = font->glyphSize().width();
  int fit = (bandRight - textLeft) / glyph;
  char shown[64];
  const char * source = m_status.banner;
  // Caractères (pas octets) : on recopie en comptant les glyphes
  int glyphs = 0;
  size_t out = 0;
  const char * p = source;
  int total = 0;
  for (const char * q = source; *q != 0; q++) {
    if ((static_cast<uint8_t>(*q) & 0xC0) != 0x80) {
      total++;
    }
  }
  int keep = total <= fit ? total : (fit > 3 ? fit - 3 : 0);
  while (*p != 0 && out < sizeof(shown) - 4) {
    if ((static_cast<uint8_t>(*p) & 0xC0) != 0x80) {
      if (glyphs == keep) {
        break;
      }
      glyphs++;
    }
    shown[out++] = *p++;
  }
  if (keep < total) {
    shown[out++] = '.'; shown[out++] = '.'; shown[out++] = '.';
  }
  shown[out] = 0;
  KDSize size = font->stringSize(shown);
  KDCoordinate ty = (height - size.height()) / 2;
  ctx->fillRect(KDRect(3 + NumIcons::k_size, 0, textLeft - 3 - NumIcons::k_size, height), band);
  ctx->fillRect(KDRect(textLeft, 0, bandRight - textLeft, ty), band);
  ctx->fillRect(KDRect(textLeft, ty + size.height(), bandRight - textLeft, height - ty - size.height()), band);
  ctx->fillRect(KDRect(textLeft + size.width(), ty, bandRight - textLeft - size.width(), size.height()), band);
  ctx->drawString(shown, KDPoint(textLeft, ty), font, text, band);
  drawIcons(ctx, width);
}
