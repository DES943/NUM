#ifndef VIDEO_VIDEO_VIEW_H
#define VIDEO_VIDEO_VIEW_H

#include <escher.h>
#include "stream.h"

namespace Video {

enum class Mode {
  Waiting,      // pas de bibliothèque : écran d'attente
  List,         // bibliothèque du Pi (§8.7)
  Streaming,    // les tuiles sont dessinées directement à l'écran
  Summary,      // bilan du dernier flux, jusqu'à un appui
};

constexpr int k_maxEntries = 40;

// Ce que la vue affiche, tenu à jour par le contrôleur
struct Status {
  Mode mode;
  bool connected;
  bool bannerVisible;
  bool hasInfo;
  StartInfo info;
  uint8_t format;           // dernier format vu (DÉBUT ou tuiles)
  uint16_t width;
  uint16_t height;
  uint32_t usbPercent;      // dernière seconde
  uint32_t usbBusyMs;       // depuis le début du flux
  EndReason endReason;
  bool summarySent;
  const Stats * stats;
  // Lecture
  bool paused;
  bool hasPosition;
  Position position;
  // Bibliothèque
  bool libraryPresent;      // le Pi a répondu à LISTE
  bool listComplete;        // FIN DE LISTE reçue
  bool loading;             // LIRE envoyé, DÉBUT attendu
  int entryCount;
  int selected;
  int top;                  // première ligne affichée
  char message[64];         // erreur du Pi (ou vide)
  Entry entries[k_maxEntries];
};

/* Plein écran (pas de barre de titre). En flux, la vue ne peint rien
 * d'elle-même : les tuiles vont directement à l'écran (VideoController) ;
 * elle ne peint en noir que lorsqu'on le lui demande (début du flux,
 * bandeau masqué). Le bandeau est une sous-vue, seule redessinée chaque
 * seconde. Dans la liste, un changement de sélection ne redessine que les
 * deux lignes concernées, et chaque pixel n'est peint qu'une fois. */
class VideoView : public View {
public:
  static constexpr KDCoordinate k_bannerHeight = 16;
  static constexpr KDCoordinate k_headerHeight = 30;
  static constexpr KDCoordinate k_rowHeight = 36;
  static constexpr int k_visibleRows = 5;
  static constexpr KDCoordinate k_footerTop = k_headerHeight + k_visibleRows * k_rowHeight;

  VideoView(const Status * status);
  void drawRect(KDContext * ctx, KDRect rect) const override;
  void reload();                 // changement de mode : tout l'écran
  void reloadBanner();           // nouvelles valeurs du bandeau
  void bannerVisibilityChanged();
  void reloadRow(int index);     // une ligne de la liste (index absolu)
  void reloadList();             // en-tête, lignes et pied de la liste
  void reloadFooter();
  // Les tuiles ne descendent pas sous cette ligne (le bandeau)
  KDCoordinate videoBottom() const;

private:
  class BannerView : public View {
  public:
    BannerView(const Status * status) : View(), m_status(status) {}
    void drawRect(KDContext * ctx, KDRect rect) const override;
    void reload() { markRectAsDirty(bounds()); }
  private:
    const Status * m_status;
  };

  int numberOfSubviews() const override { return 1; }
  View * subviewAtIndex(int index) override { return &m_banner; }
  void layoutSubviews(bool force = false) override;
  void drawWaiting(KDContext * ctx) const;
  void drawSummary(KDContext * ctx) const;
  void drawList(KDContext * ctx, KDRect rect) const;
  void drawRow(KDContext * ctx, int index, KDCoordinate y) const;
  KDRect rowFrame(int line) const;

  const Status * m_status;
  BannerView m_banner;
};

}

#endif
