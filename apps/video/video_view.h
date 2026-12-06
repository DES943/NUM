#ifndef VIDEO_VIDEO_VIEW_H
#define VIDEO_VIDEO_VIEW_H

#include <escher.h>
#include "stream.h"

namespace Video {

enum class Mode {
  Waiting,      // pas de bibliothèque : écran d'attente
  Home,         // accueil : « Vidéos » et « Réglages »
  Settings,     // réglages de lecture
  List,         // bibliothèque du Pi (§8.7)
  Streaming,    // les tuiles sont dessinées directement à l'écran
  Summary,      // bilan du dernier flux, jusqu'à un appui
};

constexpr int k_maxEntries = 40;

// Lignes de l'écran Réglages
enum class SettingRow : uint8_t {
  Size = 0,
  Colors,
  Fps,
  Delta,
  Dither,
  Banner,
  Defaults,
  Count
};
constexpr int k_settingRows = static_cast<int>(SettingRow::Count);
constexpr int k_homeRows = 2;     // Vidéos, Réglages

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
  const Settings * settings;
  // Lecture
  bool paused;
  bool hasPosition;
  Position position;
  bool preparing;           // pi-sim convertit encore : « Préparation n % »
  uint8_t preparePercent;
  // Charge de pi-sim (CONSO), pour la ligne de mesures et le bilan
  bool hasUsage;
  Usage usage;
  uint32_t cpuSum10;
  uint16_t usageCount;
  uint16_t memoryMaxMb;
  // Accueil et réglages
  uint8_t homeSelected;
  uint8_t settingSelected;
  // Bibliothèque
  bool libraryPresent;      // le Pi a répondu à LISTE
  bool listComplete;        // FIN DE LISTE reçue
  bool acceptsSettings;     // le Pi lit les réglages dans LIRE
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
 * préparation, bandeau masqué). La ligne de mesures est une sous-vue,
 * seule redessinée quand ses valeurs changent. Dans les listes (accueil,
 * réglages, vidéos), un changement de sélection ne redessine que les
 * lignes concernées, et chaque pixel n'est peint qu'une fois. */
class VideoView : public View {
public:
  // Ligne de mesures : une ligne de TinyFont, ou plus si tout ne tient pas
  static constexpr KDCoordinate k_bannerLineHeight = 11;
  static constexpr KDCoordinate k_bannerPadding = 5;
  static constexpr int k_maxBannerLines = 4;
  static constexpr KDCoordinate k_headerHeight = 30;
  static constexpr KDCoordinate k_rowHeight = 36;        // nom sur une ligne ; +k_nameLineHeight sur deux
  static constexpr KDCoordinate k_nameLineHeight = 17;
  static constexpr KDCoordinate k_settingRowHeight = 22;
  static constexpr int k_visibleRows = 5;
  static constexpr KDCoordinate k_footerTop = k_headerHeight + k_visibleRows * k_rowHeight;
  static constexpr KDCoordinate k_settingsFooterTop = k_headerHeight + k_settingRows * k_settingRowHeight;

  VideoView(const Status * status);
  void drawRect(KDContext * ctx, KDRect rect) const override;
  void reload();                 // changement de mode : tout l'écran
  void reloadBanner();           // nouvelles valeurs de la ligne de mesures
  void bannerVisibilityChanged();
  void reloadRow(int index);     // une ligne de la liste (index absolu), de l'accueil ou des réglages
  void reloadList();             // en-tête, lignes et pied de la liste
  void reloadFooter();
  void reloadCenter();           // texte de préparation
  void streamStarted();          // ligne de mesures remise à une ligne
  // Les tuiles ne descendent pas sous cette ligne (la ligne de mesures)
  KDCoordinate videoBottom() const;
  // Liste : hauteur d'une ligne (nom long : deux lignes), dernière ligne entièrement visible depuis top
  KDCoordinate rowHeight(int index) const;
  int lastVisibleRow(int top) const;

private:
  class BannerView : public View {
  public:
    BannerView(const Status * status) : View(), m_status(status) {}
    void drawRect(KDContext * ctx, KDRect rect) const override;
    void reload() { markRectAsDirty(bounds()); }
    int linesNeeded(KDCoordinate width) const;
  private:
    const Status * m_status;
  };

  int numberOfSubviews() const override { return 1; }
  View * subviewAtIndex(int index) override { return &m_banner; }
  void layoutSubviews(bool force = false) override;
  void drawWaiting(KDContext * ctx) const;
  void drawSummary(KDContext * ctx) const;
  void drawHome(KDContext * ctx, KDRect rect) const;
  void drawSettings(KDContext * ctx, KDRect rect) const;
  void drawPreparation(KDContext * ctx, KDRect rect) const;
  void drawList(KDContext * ctx, KDRect rect) const;
  void drawRow(KDContext * ctx, int index, KDCoordinate y) const;
  KDRect rowFrame(int line) const;    // accueil
  KDRect listRowFrame(int index) const;  // liste : KDRectZero si la ligne n'est pas visible
  KDRect settingFrame(int line) const;
  KDRect centerFrame() const;
  KDCoordinate bannerHeight() const;

  const Status * m_status;
  BannerView m_banner;
  int m_bannerLines;             // ne diminue pas pendant un flux (rien ne clignote)
};

}

#endif
