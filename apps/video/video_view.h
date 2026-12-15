#ifndef VIDEO_VIDEO_VIEW_H
#define VIDEO_VIDEO_VIEW_H

#include <escher.h>
#include "progress.h"
#include "stream.h"
#include <apps/num_status_view.h>

namespace Video {

enum class Mode {
  Waiting,      // pas de bibliothèque : écran d'attente
  Home,         // accueil : « Vidéos » et « Réglages »
  Settings,     // réglages de lecture
  List,         // bibliothèque du Pi (§8.7)
  Streaming,    // les tuiles sont dessinées directement à l'écran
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
  Sound,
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
  bool hasSummary;          // un BILAN existe (stats du dernier flux) : renvoyé sur demande
  const Stats * stats;
  const Settings * settings;
  // Lecture
  bool paused;
  bool hasPosition;
  Position position;
  bool preparing;           // pi-sim convertit encore : « Préparation n % »
  uint8_t preparePercent;
  bool progressVisible;     // barre de lecture, au-dessus de la ligne de mesures
  ProgressState progress;
  bool fast;                // OK tenu : lecture en 2x, badge « 2x » en haut
  bool volumeBadge;         // + ou − : badge « Volume n % » en haut, quelques instants
  uint8_t volume;           // volume en cours (%), envoyé au Pi (VOLUME)
  bool noSound;             // le Pi lit sans son (SON 0) : badge « Sans son », mention dans les mesures
  bool muted;
  bool waitingImage;        // flux commencé, aucune tuile encore : cercle de chargement
  uint32_t spinnerMs;       // instant de l'animation du cercle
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
  static constexpr KDCoordinate k_settingRowHeight = 18;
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
  void reloadProgress();         // nouvelles valeurs de la barre de lecture
  /* Barre montrée ou cachée. Cachée : ses pixels restent jusqu'à ce que
   * les tuiles de cette bande (demandées au Pi) les recouvrent, au lieu
   * d'un passage par le noir ; renvoie la bande libérée (vide sinon) */
  KDRect progressVisibilityChanged();
  void streamStarted();          // ligne de mesures remise à une ligne
  /* Badge « 2x » montré ou caché ; caché : ses pixels restent jusqu'aux
   * tuiles de cette bande (demandées au Pi), renvoie la zone libérée */
  KDRect speedVisibilityChanged();
  /* Notification (Vidéo est en plein écran, sans barre du haut) : bandeau
   * en haut, de hauteur reveal (glissement). En lecture, renvoie la bande
   * libérée quand il remonte (tuiles à redemander au Pi), vide sinon */
  KDRect setNotice(uint8_t kind, const char * text, KDCoordinate reveal);
  // Les tuiles ne montent pas au-dessus de cette ligne (bandeau de notification)
  KDCoordinate videoTop() const { return m_noticeReveal; }
  // Zone que les tuiles ne touchent pas (badge « 2x »), vide sinon
  KDRect videoHole() const { return speedFrame(); }
  // Cercle de chargement : préparation, ou flux sans image encore
  bool spinnerVisible() const;
  void reloadSpinner();
  // Les tuiles ne descendent pas sous cette ligne (barre de lecture, ligne de mesures)
  KDCoordinate videoBottom() const;
  static constexpr KDCoordinate k_progressHeight = 13;
  // Liste : hauteur d'une ligne (nom long : deux lignes), dernière ligne entièrement visible depuis top
  KDCoordinate rowHeight(int index) const;
  int lastVisibleRow(int top) const;

  /* Miniatures de la liste : jamais gardées en mémoire. Dessinées à l'écran
   * à leur arrivée (thumbChunk), redemandées quand leur ligne est repeinte
   * (défilement, retour à la liste). La vue sait seulement lesquelles sont
   * à l'écran. */
  static constexpr KDCoordinate k_thumbWidth = 40;
  static constexpr KDCoordinate k_thumbHeight = 30;
  static constexpr KDCoordinate k_thumbLeft = 8;
  int nextThumbToRequest() const;          // ligne visible dont la miniature manque, ou -1
  void thumbRequested(int index);
  void thumbChunk(const ThumbChunk & chunk);
  void thumbFailed(int index);
  void forgetThumbs();                     // nouvelle liste
  int thumbPending() const { return m_thumbPending; }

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

  class SpeedView : public View {
  public:
    SpeedView(const Status * status) : View(), m_status(status) {}
    void drawRect(KDContext * ctx, KDRect rect) const override;
    void reload() { markRectAsDirty(bounds()); }
  private:
    const Status * m_status;
  };

  class NoticeView : public View {
  public:
    NoticeView(const VideoView * parent) : View(), m_parent(parent) {}
    void drawRect(KDContext * ctx, KDRect rect) const override;
    void reload() { markRectAsDirty(bounds()); }
  private:
    const VideoView * m_parent;
  };

  class ProgressView : public View {
  public:
    ProgressView(const Status * status) : View(), m_status(status) {}
    void drawRect(KDContext * ctx, KDRect rect) const override;
    void reload() { markRectAsDirty(bounds()); }
  private:
    void paintTrack(KDContext * ctx, KDCoordinate from, KDCoordinate to, KDCoordinate barX) const;
    const Status * m_status;
  };

  int numberOfSubviews() const override { return 4; }
  View * subviewAtIndex(int index) override {
    if (index == 0) {
      return &m_banner;
    }
    if (index == 3) {
      return &m_notice;          // dernier : par-dessus le reste
    }
    return index == 1 ? static_cast<View *>(&m_progress) : static_cast<View *>(&m_speed);
  }
  KDRect speedFrame() const;
  KDRect spinnerFrame() const;
  void drawSpinnerArea(KDContext * ctx, KDRect rect) const;   // noir autour, cercle dedans
  KDRect progressFrame() const;
  KDRect progressStrip() const;   // où la barre est (ou serait) montrée
  void layoutSubviews(bool force = false) override;
  void drawWaiting(KDContext * ctx) const;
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
  ProgressView m_progress;
  SpeedView m_speed;
  NoticeView m_notice;
  uint8_t m_noticeKind;
  const char * m_noticeText;     // texte de Link::Notice (gardé en RAM par notifications.cpp)
  KDCoordinate m_noticeReveal;
  mutable KDRect m_keptNotice;   // bandeau qui remonte en lecture : pas repeint en noir
  int m_bannerLines;             // ne diminue pas pendant un flux (rien ne clignote)
  mutable KDRect m_keptStrip;    // bande de la barre cachée : pas repeinte en noir
  mutable KDRect m_keptBadge;    // badge « 2x » caché : pareil
  KDRect m_badgeShown;           // cadre du badge affiché (2x ou volume)
  enum class Thumb : uint8_t { Unknown, Requested, Shown, None };
  KDRect thumbFrame(int index) const;      // à l'écran, KDRectZero si la ligne n'est pas visible
  KDCoordinate nameWidth(int index) const;
  Thumb m_thumbs[k_maxEntries];
  int m_thumbPending;            // miniature demandée, en cours d'arrivée (-1 : aucune)
  mutable bool m_thumbRepainted; // sa ligne a été repeinte depuis : il faudra la redemander
};

}

#endif
