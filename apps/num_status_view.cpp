#include "num_status_view.h"
#include <apps/shared/link/module_info.h>
#include <apps/shared/link/num_icons.h>
#include <apps/shared/link/notifications.h>
#include <escher/palette.h>

using NumIcons::Icon;

static constexpr KDCoordinate k_iconGap = 2;
static constexpr KDCoordinate k_miniSize = 9;   // hauteur des mini-icônes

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
  m_status{false, false, 0, 255, nullptr, 0, 0, 0}
{
}

bool NumStatusView::setStatus(const NumStatus & status) {
  bool same = status.visible == m_status.visible && status.session == m_status.session
    && status.flags == m_status.flags && status.signal == m_status.signal
    && (status.banner == nullptr) == (m_status.banner == nullptr) && status.serial == m_status.serial
    && status.kind == m_status.kind && status.reveal == m_status.reveal;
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
  // Centrées sur la hauteur de la barre, comme la batterie
  const KDCoordinate top = height > k_miniSize ? (height - k_miniSize) / 2 : 0;
  ctx->fillRect(KDRect(x, 0, right - x, top), background);
  ctx->fillRect(KDRect(x, top + k_miniSize, right - x, height - top - k_miniSize), background);
  for (int i = 0; i < n; i++) {
    KDPoint origin(x, top);
    if (icons[i] == Mini::Wifi) {
      DrawMiniBars(ctx, origin, m_status.signal, color, dim, background);
    } else {
      DrawMini(ctx, icons[i], origin, m_status.session ? color : dim, background);
    }
    x += MiniWidth(icons[i]);
    ctx->fillRect(KDRect(x, top, k_iconGap, k_miniSize), background);
    x += k_iconGap;
  }
}

/* Texte du Pi (UTF-8 NFC) pour SmallFont, qui n'a pas les lettres
 * accentuées précomposées mais dessine les accents combinants : é -> e +
 * U+0301, etc. « » deviennent '"', ’ une apostrophe, œ « oe » ; un autre
 * caractère hors ASCII, '?'. Coupé à capacity sans casser un caractère. */
static void ForSmallFont(const char * in, char * out, size_t capacity) {
  struct Map { uint16_t code; char base; uint8_t mark; };   // mark : octet bas de U+03xx
  static constexpr Map k_map[] = {
    {0xC0, 'A', 0x80}, {0xC2, 'A', 0x82}, {0xC4, 'A', 0x88}, {0xC7, 'C', 0xA7}, {0xC8, 'E', 0x80},
    {0xC9, 'E', 0x81}, {0xCA, 'E', 0x82}, {0xCB, 'E', 0x88}, {0xCE, 'I', 0x82}, {0xCF, 'I', 0x88},
    {0xD4, 'O', 0x82}, {0xD6, 'O', 0x88}, {0xD9, 'U', 0x80}, {0xDB, 'U', 0x82}, {0xDC, 'U', 0x88},
    {0xE0, 'a', 0x80}, {0xE2, 'a', 0x82}, {0xE4, 'a', 0x88}, {0xE7, 'c', 0xA7}, {0xE8, 'e', 0x80},
    {0xE9, 'e', 0x81}, {0xEA, 'e', 0x82}, {0xEB, 'e', 0x88}, {0xEE, 'i', 0x82}, {0xEF, 'i', 0x88},
    {0xF4, 'o', 0x82}, {0xF6, 'o', 0x88}, {0xF9, 'u', 0x80}, {0xFB, 'u', 0x82}, {0xFC, 'u', 0x88},
    {0xFF, 'y', 0x88},
  };
  size_t o = 0;
  const uint8_t * p = reinterpret_cast<const uint8_t *>(in);
  while (*p != 0) {
    uint32_t code = *p;
    int extra = code < 0x80 ? 0 : (code >= 0xF0 ? 3 : (code >= 0xE0 ? 2 : 1));
    code = extra == 0 ? code : (extra == 1 ? code & 0x1F : (extra == 2 ? code & 0x0F : code & 0x07));
    p++;
    for (int i = 0; i < extra && (*p & 0xC0) == 0x80; i++) {
      code = (code << 6) | (*p++ & 0x3F);
    }
    char piece[4];
    size_t length = 0;
    if (code < 0x80) {
      piece[length++] = static_cast<char>(code);
    } else if (code == 0xAB || code == 0xBB || code == 0x201C || code == 0x201D) {
      piece[length++] = '"';
    } else if (code == 0x2019 || code == 0x2018) {
      piece[length++] = '\'';
    } else if (code == 0x153) {
      piece[length++] = 'o';
      piece[length++] = 'e';
    } else if (code == 0xA0 || code == 0x202F) {
      piece[length++] = ' ';
    } else {
      piece[length++] = '?';
      for (const Map & m : k_map) {
        if (m.code == code) {
          piece[0] = m.base;
          piece[length++] = static_cast<char>(0xCC);       // U+03xx en UTF-8 : CC xx
          piece[length++] = static_cast<char>(m.mark);
          break;
        }
      }
    }
    if (o + length >= capacity) {
      break;
    }
    for (size_t i = 0; i < length; i++) {
      out[o++] = piece[i];
    }
  }
  out[o] = 0;
}

static Icon NoticeIcon(uint8_t kind) {
  switch (static_cast<Link::NoticeKind>(kind)) {
    case Link::NoticeKind::Message: return Icon::Chat;
    case Link::NoticeKind::PairRequest: return Icon::Key;
    case Link::NoticeKind::PeerJoined: return Icon::Link;
    case Link::NoticeKind::PeerLeft: return Icon::Forget;
    case Link::NoticeKind::Headset:
    case Link::NoticeKind::HeadsetLost: return Icon::Headphones;
    case Link::NoticeKind::WifiLost:
    case Link::NoticeKind::WifiBack:
    case Link::NoticeKind::WifiRoam: return Icon::Wifi;
    case Link::NoticeKind::PongInvite: return Icon::Game;
    default: return Icon::Bell;
  }
}

static KDColor NoticeColor(uint8_t kind) {
  switch (static_cast<Link::NoticeKind>(kind)) {
    case Link::NoticeKind::PeerLeft:
    case Link::NoticeKind::HeadsetLost:
    case Link::NoticeKind::WifiLost: return KDColor::RGB24(0xFF6B6B);     // perdu
    case Link::NoticeKind::PeerJoined:
    case Link::NoticeKind::Headset:
    case Link::NoticeKind::WifiBack: return KDColor::RGB24(0x4CD98C);     // retrouvé
    default: return KDColor::RGB24(0xFFB347);                            // à voir
  }
}

/* Bandeau : toute la largeur de la barre, fond sombre, icône du genre en
 * couleur, texte en SmallFont, « Maj+OK » à droite. Il glisse depuis le
 * haut : la vue a la hauteur visible (reveal) et le contenu est dessiné
 * décalé vers le haut, coupé par le cadre. Chaque pixel une fois. */
void NumStatusView::drawBanner(KDContext * ctx) const {
  DrawNoticeBanner(ctx, bounds().width(), m_status.reveal, m_status.kind, m_status.banner);
}

void DrawNoticeBanner(KDContext * ctx, KDCoordinate width, KDCoordinate reveal, uint8_t kind, const char * banner) {
  constexpr KDColor k_band = KDColor::RGB24(0x23272E);
  constexpr KDColor k_text = KDColor::RGB24(0xF4F4F5);
  constexpr KDColor k_hint = KDColor::RGB24(0x9AA0A6);
  constexpr KDCoordinate k_full = k_noticeBannerHeight;
  KDCoordinate dy = reveal - k_full;             // contenu remonté pendant le glissement
  KDColor accent = NoticeColor(kind);
  // Liseré de couleur à gauche, puis l'icône
  ctx->fillRect(KDRect(0, dy, 3, k_full), accent);
  KDCoordinate iconX = 7;
  KDCoordinate iconY = dy + (k_full - NumIcons::k_size) / 2;
  ctx->fillRect(KDRect(3, dy, iconX - 3, k_full), k_band);
  ctx->fillRect(KDRect(iconX, dy, NumIcons::k_size, iconY - dy), k_band);
  ctx->fillRect(KDRect(iconX, iconY + NumIcons::k_size, NumIcons::k_size, dy + k_full - iconY - NumIcons::k_size), k_band);
  NumIcons::Draw(ctx, NoticeIcon(kind), KDPoint(iconX, iconY), 1, accent, k_band);
  // « Maj+OK » (TinyFont) à droite
  const KDFont * tiny = KDFont::TinyFont;
  const char * hint = "Maj+OK";
  KDSize hintSize = tiny->stringSize(hint);
  KDCoordinate hintX = width - 4 - hintSize.width();
  KDCoordinate hintY = dy + (k_full - hintSize.height()) / 2;
  // Texte, coupé avec « ... » s'il ne tient pas
  const KDFont * font = KDFont::SmallFont;
  KDCoordinate textX = iconX + NumIcons::k_size + 6;
  KDCoordinate room = hintX - 8 - textX;
  char text[3 * Link::k_noticeTextSize];
  ForSmallFont(banner, text, sizeof(text));
  KDCoordinate glyph = font->glyphSize().width();
  int fit = room / glyph;
  // Glyphes (les accents combinants ne comptent pas)
  int glyphs = 0;
  size_t cut = 0;
  bool tooLong = false;
  for (size_t i = 0; text[i] != 0; i++) {
    uint8_t c = static_cast<uint8_t>(text[i]);
    bool combining = c == 0xCC;                  // U+0300 à U+033F
    if ((c & 0xC0) != 0x80 && !combining) {
      if (glyphs == fit - 3 && cut == 0) {
        cut = i;
      }
      glyphs++;
      if (glyphs > fit) {
        tooLong = true;
        break;
      }
    }
  }
  if (tooLong && cut > 0) {
    text[cut] = '.'; text[cut + 1] = '.'; text[cut + 2] = '.'; text[cut + 3] = 0;
  }
  KDSize textSize = font->stringSize(text);
  KDCoordinate textY = dy + (k_full - textSize.height()) / 2;
  KDCoordinate textRight = textX + textSize.width();
  ctx->fillRect(KDRect(iconX + NumIcons::k_size, dy, textX - iconX - NumIcons::k_size, k_full), k_band);
  ctx->fillRect(KDRect(textX, dy, textSize.width(), textY - dy), k_band);
  ctx->fillRect(KDRect(textX, textY + textSize.height(), textSize.width(), dy + k_full - textY - textSize.height()), k_band);
  ctx->drawString(text, KDPoint(textX, textY), font, k_text, k_band);
  ctx->fillRect(KDRect(textRight, dy, hintX - textRight, k_full), k_band);
  ctx->fillRect(KDRect(hintX, dy, hintSize.width(), hintY - dy), k_band);
  ctx->fillRect(KDRect(hintX, hintY + hintSize.height(), hintSize.width(), dy + k_full - hintY - hintSize.height()), k_band);
  ctx->drawString(hint, KDPoint(hintX, hintY), tiny, k_hint, k_band);
  ctx->fillRect(KDRect(hintX + hintSize.width(), dy, width - hintX - hintSize.width(), k_full), k_band);
}

void NumStatusView::drawRect(KDContext * ctx, KDRect rect) const {
  if (!m_status.visible) {
    ctx->fillRect(bounds(), Palette::Toolbar);
    return;
  }
  if (hasBanner()) {
    drawBanner(ctx);
    return;
  }
  KDCoordinate width = bounds().width();
  KDCoordinate iconsLeft = width - iconsWidth();
  ctx->fillRect(KDRect(0, 0, iconsLeft, bounds().height()), Palette::Toolbar);
  drawIcons(ctx, width);
}
