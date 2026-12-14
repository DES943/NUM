#ifndef APPS_NUM_STATUS_VIEW_H
#define APPS_NUM_STATUS_VIEW_H

#include <escher.h>

/* Barre du haut, dans le Labo et ses apps seulement : icônes de connexion
 * du module NUM à gauche de la batterie (USB, Wi-Fi avec signal ou réseau
 * du Pi, Bluetooth, pair relié ou module à portée), et bandeau de la
 * dernière notification pendant quelques secondes à la place du titre. */
struct NumStatus {
  bool visible;          // app du Labo et câble branché
  bool session;          // session en cours avec le module
  uint8_t flags;         // Link::k_module… (dernier MODULE)
  uint8_t signal;        // % du Wi-Fi, 255 inconnu
  const char * banner;   // texte du bandeau, nullptr sans bandeau
  uint32_t serial;       // Link::NoticeSerial()
  uint8_t kind;          // Link::NoticeKind du bandeau (icône, couleur)
  KDCoordinate reveal;   // hauteur visible du bandeau (glissement)
};

/* Bandeau d'une notification (barre du haut, ou haut de l'écran de Vidéo,
 * qui est en plein écran) : toute la largeur, k_noticeBannerHeight de haut,
 * dessiné dans un cadre de hauteur reveal (glissement depuis le haut). */
constexpr KDCoordinate k_noticeBannerHeight = 18;
void DrawNoticeBanner(KDContext * ctx, KDCoordinate width, KDCoordinate reveal, uint8_t kind, const char * text);

class NumStatusView : public View {
public:
  NumStatusView();
  void drawRect(KDContext * ctx, KDRect rect) const override;
  // Vrai si quelque chose a changé (la vue s'est salie)
  bool setStatus(const NumStatus & status);
  bool hasBanner() const { return m_status.visible && m_status.banner != nullptr && m_status.reveal > 0; }
  KDCoordinate bannerHeight() const { return hasBanner() ? m_status.reveal : 0; }
  bool hasIcons() const { return m_status.visible; }
  KDCoordinate iconsWidth() const;
private:
  void drawIcons(KDContext * ctx, KDCoordinate right) const;
  void drawBanner(KDContext * ctx) const;
  NumStatus m_status;
};

#endif
