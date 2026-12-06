#ifndef CHAT_CHAT_VIEW_H
#define CHAT_CHAT_VIEW_H

#include <escher.h>
#include "chat_state.h"

namespace Chat {

/* L'écran de Discussion, en trois sous-vues pour ne redessiner que ce qui
 * change (Escher ne garde qu'un rectangle sale par vue) :
 * - le fil (avec le bandeau temporaire en bas), peint en une seule passe :
 *   chaque pixel est écrit une fois, sans effacement préalable, pour qu'un
 *   balayage de l'écran au milieu du dessin ne montre jamais une zone vide ;
 * - la pastille d'état de la liaison ;
 * - la ligne de saisie (texte et curseur). */
class ChatView : public View {
public:
  ChatView(const ChatState * state);
  // Nouveaux messages, défilement, bandeau, fil vide qui change de texte
  void reloadHistory() { m_history.reload(); }
  void reloadInput() { m_input.reload(); }
  void reloadStatus() { m_status.reload(); }
  // Nombre de caracteres visibles dans la zone de saisie
  int inputSlots() const;

  static constexpr KDCoordinate k_margin = 4;
  static constexpr KDCoordinate k_padding = 3;
  static constexpr KDCoordinate k_inputHeight = 20;
  static constexpr KDCoordinate k_statusWidth = 12;  // pastille d'etat a gauche

private:
  class HistoryView : public View {
  public:
    HistoryView(const ChatState * state) : View(), m_state(state), m_paintedTop(0) {}
    void reload();
    void drawRect(KDContext * ctx, KDRect rect) const override;
  private:
    KDCoordinate paint(KDContext * ctx) const;
    // Une ligne d'un message decoupe : debut + longueur en octets
    struct Line {
      const char * start;
      int bytes;
    };
    static constexpr int k_maxLines = 8;
    static int wrap(const char * text, int maxGlyphsPerLine, Line lines[], int maxLines);
    KDCoordinate drawBanner(KDContext * ctx, KDCoordinate bottom) const;
    const ChatState * m_state;
    mutable KDCoordinate m_paintedTop;  // haut de la zone occupée à l'écran
  };

  class StatusView : public View {
  public:
    StatusView(const ChatState * state) : View(), m_state(state) {}
    void reload() { markRectAsDirty(bounds()); }
    void drawRect(KDContext * ctx, KDRect rect) const override;
  private:
    const ChatState * m_state;
  };

  class InputView : public View {
  public:
    InputView(const ChatState * state) : View(), m_state(state) {}
    void reload() { markRectAsDirty(bounds()); }
    void drawRect(KDContext * ctx, KDRect rect) const override;
  private:
    const ChatState * m_state;
  };

  int numberOfSubviews() const override { return 3; }
  View * subviewAtIndex(int index) override;
  void layoutSubviews(bool force = false) override;

  HistoryView m_history;
  StatusView m_status;
  InputView m_input;
};

}

#endif
