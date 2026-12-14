#include "num_status_view.h"
#include <apps/shared/link/module_info.h>
#include <apps/shared/link/num_icons.h>
#include <escher/palette.h>

using NumIcons::Icon;

static constexpr KDCoordinate k_iconGap = 3;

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

/* Icônes montrées, de gauche à droite : le moyen de liaison du module
 * (USB seul, Wi-Fi avec son signal, réseau du Pi), le Bluetooth, puis le
 * pair relié ou, à défaut, un module à portée */
static int IconsFor(const NumStatus & s, Icon icons[4]) {
  int n = 0;
  if (!s.session) {
    icons[n++] = Icon::Usb;
    return n;
  }
  if (s.flags & Link::k_moduleWifi) {
    icons[n++] = Icon::Wifi;          // dessinée en barres de signal
  } else if (s.flags & Link::k_moduleHotspot) {
    icons[n++] = Icon::Share;
  } else {
    icons[n++] = Icon::Usb;
  }
  if (s.flags & Link::k_moduleBluetooth) {
    icons[n++] = Icon::Bluetooth;
  }
  if (s.flags & Link::k_modulePeer) {
    icons[n++] = Icon::Link;
  } else if (s.flags & Link::k_moduleNearby) {
    icons[n++] = Icon::Board;
  }
  return n;
}

KDCoordinate NumStatusView::iconsWidth() const {
  if (!m_status.visible) {
    return 0;
  }
  Icon icons[4];
  int n = IconsFor(m_status, icons);
  return n * (NumIcons::k_size + k_iconGap);
}

void NumStatusView::drawIcons(KDContext * ctx, KDCoordinate right) const {
  KDColor background = Palette::Toolbar;
  KDColor color = Palette::ToolbarText;
  KDColor dim = KDColor::blend(color, background, 110);
  Icon icons[4];
  int n = IconsFor(m_status, icons);
  KDCoordinate y = (bounds().height() - NumIcons::k_size) / 2;
  KDCoordinate x = right - n * (NumIcons::k_size + k_iconGap);
  ctx->fillRect(KDRect(x, 0, right - x, y), background);
  ctx->fillRect(KDRect(x, y + NumIcons::k_size, right - x, bounds().height() - y - NumIcons::k_size), background);
  for (int i = 0; i < n; i++) {
    KDPoint origin(x + i * (NumIcons::k_size + k_iconGap), y);
    if (icons[i] == Icon::Wifi) {
      NumIcons::DrawBars(ctx, KDPoint(origin.x() - 1, origin.y()), m_status.signal, color, dim, background);
      ctx->fillRect(KDRect(origin.x() - 1 + NumIcons::k_barsWidth, y, NumIcons::k_size + k_iconGap - NumIcons::k_barsWidth + 1, NumIcons::k_size), background);
    } else {
      NumIcons::Draw(ctx, icons[i], origin, 1, m_status.session ? color : dim, background);
      ctx->fillRect(KDRect(origin.x() + NumIcons::k_size, y, k_iconGap, NumIcons::k_size), background);
    }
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
