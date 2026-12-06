#ifndef GRAPH_LIST_FUNCTION_CELL_H
#define GRAPH_LIST_FUNCTION_CELL_H

#include <escher.h>
#include <apps/i18n.h>

namespace Graph {

/* NUM : ligne d'une fonction dans la liste, comme dans Epsilon : barre de la
 * couleur de la courbe à gauche, « f(x)=… », type de la fonction en petit
 * dessous, et à droite un bouton « … » (options) ou « Modèles » (fonction
 * vide). Le bouton se sélectionne à part (flèches gauche et droite). */
class FunctionCell : public HighlightCell {
public:
  enum class Button : uint8_t {
    Ellipsis,
    Models
  };
  FunctionCell();
  void setLayout(Poincare::Layout layout) { m_expressionView.setLayout(layout); }
  void setColor(KDColor color);
  void setTextColor(KDColor color) { m_expressionView.setTextColor(color); }
  void setCaption(I18n::Message caption);
  void setButton(Button button);
  void setButtonSelected(bool selected);
  bool isButtonSelected() const { return m_buttonSelected; }

  // Zone de l'expression (sans la barre de couleur ni le bouton)
  KDRect mainFrame() const;
  static KDCoordinate Height(Poincare::Layout layout, bool hasCaption);
  static KDCoordinate ButtonWidth(Button button);

  // HighlightCell
  void setHighlighted(bool highlight) override;
  Poincare::Layout layout() const override { return m_expressionView.layout(); }
  void drawRect(KDContext * ctx, KDRect rect) const override;

  static constexpr KDCoordinate k_colorBarWidth = 4;
  /* Pendant l'édition, une barre grise de cette largeur reste visible de
   * chaque côté du champ (après la barre de couleur, et avant le bouton). */
  static constexpr KDCoordinate k_editionBarWidth = 3;
  // Le champ d'édition a une marge de 5 pixels : le texte commence ici
  static constexpr KDCoordinate k_textLeftMargin = k_colorBarWidth + k_editionBarWidth + 5;
private:
  static constexpr KDCoordinate k_verticalMargin = 8;
  static constexpr KDCoordinate k_scrollBarRoom = 6;
  static constexpr KDCoordinate k_captionMargin = 2;
  int numberOfSubviews() const override { return 1; }
  View * subviewAtIndex(int index) override { return &m_expressionView; }
  void layoutSubviews(bool force = false) override;
  KDColor mainBackgroundColor() const;
  KDColor buttonBackgroundColor() const;
  KDCoordinate buttonWidth() const { return ButtonWidth(m_button); }
  ExpressionView m_expressionView;
  KDColor m_color;
  I18n::Message m_caption;
  Button m_button;
  bool m_buttonSelected;
};

}

#endif
