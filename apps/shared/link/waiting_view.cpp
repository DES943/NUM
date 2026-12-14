#include "waiting_view.h"
#include "presence.h"
#include <apps/i18n.h>
#include <escher/palette.h>

namespace Link {

WaitingView::WaitingView(NumIcons::Icon appIcon) :
  WaitingView(appIcon, Palette::BackgroundApps, Palette::PrimaryText, Palette::SecondaryText)
{
}

WaitingView::WaitingView(NumIcons::Icon appIcon, KDColor background, KDColor text, KDColor dim) :
  View(),
  m_appIcon(appIcon),
  m_background(background),
  m_text(text),
  m_dim(dim),
  m_state(State::Connecting),
  m_phase(0),
  m_lastStep(0),
  m_customTitle(nullptr),
  m_customLine(nullptr)
{
}

KDRect WaitingView::sceneRect() const {
  return KDRect(0, bounds().height() / 2 - 62, bounds().width(), 54);
}

KDRect WaitingView::textRect(int line) const {
  KDRect scene = sceneRect();
  return line == 0 ? KDRect(0, scene.bottom() + 9, bounds().width(), 26)
                   : KDRect(0, scene.bottom() + 36, bounds().width(), 20);
}

void WaitingView::setState(State state) {
  if (state != m_state) {
    m_state = state;
    markRectAsDirty(bounds());
  }
}

void WaitingView::setLinkState(bool connected) {
  if (!CablePlugged()) {
    setState(State::NoCable);
  } else if (!connected) {
    setState(State::Connecting);
  }
}

void WaitingView::setCustom(const char * title, const char * line) {
  if (m_state != State::Custom || title != m_customTitle || line != m_customLine) {
    m_customTitle = title;
    m_customLine = line;
    m_state = State::Custom;
    markRectAsDirty(bounds());
  }
}

const char * WaitingView::title() const {
  switch (m_state) {
    case State::NoCable: return I18n::translate(I18n::Message::NumWaitNoCable);
    case State::Connecting: return I18n::translate(I18n::Message::NumWaitConnecting);
    case State::Custom: return m_customTitle != nullptr ? m_customTitle : "";
  }
  return "";
}

const char * WaitingView::line() const {
  switch (m_state) {
    case State::NoCable: return I18n::translate(I18n::Message::NumWaitNoCableLine);
    case State::Connecting: return I18n::translate(I18n::Message::NumWaitConnectingLine);
    case State::Custom: return m_customLine != nullptr ? m_customLine : "";
  }
  return "";
}

void WaitingView::tick(uint64_t now) {
  if (now - m_lastStep < k_stepMs) {
    return;
  }
  m_lastStep = now;
  m_phase = (m_phase + 1) % 12;
  if (m_phase % 4 == 0) {       // le point allumé change toutes les 4 étapes
    markRectAsDirty(sceneRect());
  }
}

static void DrawCentered(KDContext * ctx, KDRect band, const char * text, const KDFont * font,
                         KDColor color, KDColor background) {
  KDSize size = font->stringSize(text);
  KDCoordinate width = size.width() < band.width() ? size.width() : band.width();
  KDCoordinate x = band.x() + (band.width() - width) / 2;
  KDCoordinate y = band.y() + (band.height() - size.height()) / 2;
  // Autour du texte, puis le texte avec son fond : chaque pixel une fois
  ctx->fillRect(KDRect(band.x(), band.y(), band.width(), y - band.y()), background);
  ctx->fillRect(KDRect(band.x(), y + size.height(), band.width(), band.bottom() + 1 - y - size.height()), background);
  ctx->fillRect(KDRect(band.x(), y, x - band.x(), size.height()), background);
  ctx->fillRect(KDRect(x + width, y, band.right() + 1 - x - width, size.height()), background);
  ctx->drawString(text, KDPoint(x, y), font, color, background);
}

void WaitingView::drawRect(KDContext * ctx, KDRect rect) const {
  KDCoordinate width = bounds().width();
  KDRect scene = sceneRect();
  KDRect first = textRect(0);
  KDRect second = textRect(1);
  ctx->fillRect(KDRect(0, 0, width, scene.y()).intersectedWith(rect), m_background);
  if (rect.intersects(scene)) {
    NumIcons::Icon left = m_state == State::NoCable ? NumIcons::Icon::Plug : NumIcons::Icon::Board;
    NumIcons::DrawScene(ctx, scene, left, m_appIcon, m_phase, NumIcons::k_accent, m_background);
  }
  ctx->fillRect(KDRect(0, scene.bottom() + 1, width, first.y() - scene.bottom() - 1).intersectedWith(rect), m_background);
  if (rect.intersects(first)) {
    DrawCentered(ctx, first, title(), KDFont::LargeFont, m_text, m_background);
  }
  ctx->fillRect(KDRect(0, first.bottom() + 1, width, second.y() - first.bottom() - 1).intersectedWith(rect), m_background);
  if (rect.intersects(second)) {
    DrawCentered(ctx, second, line(), KDFont::SmallFont, m_dim, m_background);
  }
  ctx->fillRect(KDRect(0, second.bottom() + 1, width, bounds().height() - second.bottom() - 1).intersectedWith(rect), m_background);
}

void WaitingFrame::setWaiting(bool waiting) {
  if (waiting != m_showWaiting) {
    m_showWaiting = waiting;
    layoutSubviews(true);
    markRectAsDirty(bounds());
  }
}

void WaitingFrame::layoutSubviews(bool force) {
  // La vue cachée garde un cadre vide : elle ne dessine plus rien
  View * hidden = m_showWaiting ? m_content : static_cast<View *>(m_waiting);
  hidden->setFrame(KDRectZero, force);
  subviewAtIndex(0)->setFrame(bounds(), force);
}

}
