#ifndef CHAT_CHAT_VIEW_H
#define CHAT_CHAT_VIEW_H

#include <escher.h>
#include "chat_state.h"

namespace Chat {

class ChatView : public View {
public:
  ChatView(const ChatState * state) : View(), m_state(state) {}
  void reload() { markRectAsDirty(bounds()); }
  // Nombre de caracteres visibles dans la zone de saisie
  int inputSlots() const;
  void drawRect(KDContext * ctx, KDRect rect) const override;

private:
  // Une ligne d'un message decoupe : debut + longueur en octets
  struct Line {
    const char * start;
    int bytes;
  };
  static constexpr int k_maxLines = 8;
  static constexpr KDCoordinate k_margin = 4;
  static constexpr KDCoordinate k_padding = 3;
  static constexpr KDCoordinate k_inputHeight = 20;
  static constexpr KDCoordinate k_statusWidth = 12;  // pastille d'etat a gauche

  static int wrap(const char * text, int maxGlyphsPerLine, Line lines[], int maxLines);
  void drawHistory(KDContext * ctx, KDCoordinate bottom) const;
  void drawInput(KDContext * ctx, KDCoordinate top) const;
  KDCoordinate drawBanner(KDContext * ctx, KDCoordinate bottom) const;

  const ChatState * m_state;
};

}

#endif
