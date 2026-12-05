#include "function_cell.h"
#include <escher/palette.h>
#include <escher/metric.h>
#include <algorithm>

namespace Graph {

FunctionCell::FunctionCell() :
  HighlightCell(),
  m_expressionView(0.0f, 0.5f, Palette::PrimaryText, Palette::BackgroundHard),
  m_color(Palette::PrimaryText),
  m_caption(I18n::Message::Default),
  m_button(Button::Ellipsis),
  m_buttonSelected(false)
{
}

void FunctionCell::setColor(KDColor color) {
  if (color != m_color) {
    m_color = color;
    markRectAsDirty(KDRect(0, 0, k_colorBarWidth, bounds().height()));
  }
}

void FunctionCell::setCaption(I18n::Message caption) {
  if (caption != m_caption) {
    m_caption = caption;
    layoutSubviews();
    markRectAsDirty(bounds());
  }
}

void FunctionCell::setButton(Button button) {
  if (button != m_button) {
    m_button = button;
    layoutSubviews();
    markRectAsDirty(bounds());
  }
}

void FunctionCell::setButtonSelected(bool selected) {
  if (selected != m_buttonSelected) {
    m_buttonSelected = selected;
    m_expressionView.setBackgroundColor(mainBackgroundColor());
    markRectAsDirty(bounds());
  }
}

void FunctionCell::setHighlighted(bool highlight) {
  HighlightCell::setHighlighted(highlight);
  m_expressionView.setBackgroundColor(mainBackgroundColor());
}

KDCoordinate FunctionCell::ButtonWidth(Button button) {
  if (button == Button::Ellipsis) {
    return 32 + k_scrollBarRoom;
  }
  return KDFont::SmallFont->stringSize(I18n::translate(I18n::Message::FunctionModels)).width() + 24;
}

KDCoordinate FunctionCell::Height(Poincare::Layout layout, bool hasCaption) {
  KDCoordinate expressionHeight = layout.isUninitialized() ? KDFont::LargeFont->glyphSize().height() : layout.layoutSize().height();
  KDCoordinate captionHeight = hasCaption ? k_captionMargin + KDFont::SmallFont->glyphSize().height() : 0;
  return std::max<KDCoordinate>(Metric::StoreRowHeight, 2 * k_verticalMargin + expressionHeight + captionHeight);
}

KDRect FunctionCell::mainFrame() const {
  return KDRect(k_colorBarWidth, 0, bounds().width() - k_colorBarWidth - buttonWidth(), bounds().height());
}

void FunctionCell::layoutSubviews(bool force) {
  KDCoordinate captionHeight = m_caption == I18n::Message::Default ? 0 : k_captionMargin + KDFont::SmallFont->glyphSize().height();
  KDCoordinate width = bounds().width() - k_textLeftMargin - buttonWidth();
  // L'expression est centrée dans la place laissée au-dessus du type
  m_expressionView.setFrame(KDRect(k_textLeftMargin, k_verticalMargin, std::max<KDCoordinate>(0, width), std::max<KDCoordinate>(0, bounds().height() - 2 * k_verticalMargin - captionHeight)), force);
}

KDColor FunctionCell::mainBackgroundColor() const {
  return isHighlighted() && !m_buttonSelected ? Palette::ListCellBackgroundSelected : Palette::BackgroundHard;
}

KDColor FunctionCell::buttonBackgroundColor() const {
  return isHighlighted() && m_buttonSelected ? Palette::ListCellBackgroundSelected : Palette::BackgroundHard;
}

void FunctionCell::drawRect(KDContext * ctx, KDRect rect) const {
  KDCoordinate width = bounds().width();
  KDCoordinate height = bounds().height();
  KDCoordinate buttonX = width - buttonWidth();
  // Barre de couleur, zone principale, zone du bouton, séparateur du bas
  ctx->fillRect(KDRect(0, 0, k_colorBarWidth, height), m_color);
  ctx->fillRect(KDRect(k_colorBarWidth, 0, buttonX - k_colorBarWidth, height), mainBackgroundColor());
  ctx->fillRect(KDRect(buttonX, 0, buttonWidth(), height), buttonBackgroundColor());
  ctx->fillRect(KDRect(k_colorBarWidth, height - 1, width - k_colorBarWidth, 1), Palette::ListCellBorder);

  // Type de la fonction, en petit et en gris
  if (m_caption != I18n::Message::Default) {
    KDCoordinate captionY = height - k_verticalMargin - KDFont::SmallFont->glyphSize().height();
    ctx->drawString(I18n::translate(m_caption), KDPoint(k_textLeftMargin, captionY), KDFont::SmallFont, Palette::SecondaryText, mainBackgroundColor());
  }

  if (m_button == Button::Ellipsis) {
    /* Trois points carrés, centrés sur la ligne. On laisse à droite la place
     * de la barre de défilement. */
    constexpr KDCoordinate dot = 2;
    constexpr KDCoordinate gap = 3;
    constexpr KDCoordinate dotsWidth = 3 * dot + 2 * gap;
    KDCoordinate x = buttonX + (buttonWidth() - k_scrollBarRoom - dotsWidth) / 2;
    KDCoordinate y = (height - dot) / 2;
    for (int i = 0; i < 3; i++) {
      ctx->fillRect(KDRect(x + i * (dot + gap), y, dot, dot), Palette::SecondaryText);
    }
  } else {
    // Bouton « Modèles » encadré
    const char * text = I18n::translate(I18n::Message::FunctionModels);
    KDSize s = KDFont::SmallFont->stringSize(text);
    KDRect button(buttonX + 6, (height - s.height()) / 2 - 6, buttonWidth() - 12, s.height() + 12);
    KDColor fill = isHighlighted() && m_buttonSelected ? Palette::ButtonBackgroundSelected : Palette::ButtonBackground;
    ctx->fillRect(button, Palette::ButtonBorder);
    ctx->fillRect(KDRect(button.x() + 1, button.y() + 1, button.width() - 2, button.height() - 2), fill);
    ctx->drawString(text, KDPoint(button.x() + (button.width() - s.width()) / 2, button.y() + 6), KDFont::SmallFont, Palette::ButtonText, fill);
  }
}

}
