#ifndef VIDEO_VIDEO_CONTROLLER_H
#define VIDEO_VIDEO_CONTROLLER_H

#include <escher.h>
#include <apps/shared/link/waiting_view.h>
#include <ion/keyboard.h>
#include <apps/shared/link/session.h>
#include "progress.h"
#include "stream.h"
#include "video_view.h"

namespace Video {

/* Bibliothèque du Pi (§8.7) et flux vidéo du canal 3 (§8.6).
 *
 * À la connexion, la calculatrice demande la LISTE et montre l'accueil
 * (Vidéos, Réglages). OK sur une vidéo envoie LIRE avec les réglages, et
 * le Pi répond par un DÉBUT, des PRÉPARATION tant qu'il convertit, puis
 * les tuiles. Pendant la lecture : OK pause/reprise (au relâchement ; tenu,
 * 2x tant qu'il est tenu, badge « 2x » en haut), ←/→ recul/avance de 5 s
 * (tenues : regroupées, une AVANCE toutes les 250 ms au plus), ↑/↓
 * bandeau, Boîte à outils barre de lecture en permanence, Retour STOP
 * (bilan, puis liste). Un cercle tourne pendant la préparation et avant la
 * première image. La barre de lecture se montre quelques
 * secondes au début, après une reprise et à chaque ←/→, et pendant toute
 * la pause. Home quitte : le BILAN part avant le BYE (prepareToClose).
 *
 * Les tuiles arrivent pendant Session::update (FastHandler) et sont
 * dessinées aussitôt, directement à l'écran, ligne par ligne : pas de tampon
 * d'image. Avant la première tuile de chaque image, on attend le signal de
 * l'écran (waitForVBlank, qui sert l'USB pendant l'attente) : le dessin
 * commence juste après le balayage. Une tuile perdue laisse l'ancienne en
 * place. */
class VideoController : public ViewController, public Timer, public Link::FastHandler {
public:
  static constexpr int16_t k_seekSeconds = 5;
  static constexpr int k_volumeStep = 10;
  static constexpr uint64_t k_volumeBadgeMs = 1500;
  static constexpr uint64_t k_noSoundBadgeMs = 3000;
  static constexpr uint64_t k_closeWaitMs = 150;

  VideoController(Responder * parentResponder, Link::Session * session, const Link::ByteLink * link,
                  Settings * settings);
  View * view() override { return &m_frame; }
  bool handleEvent(Ion::Events::Event event) override;
  void viewWillAppear() override;
  void viewDidDisappear() override;
  void fastReceived(uint8_t port, const uint8_t * data, size_t length) override;
  void receiveTile(const uint8_t * data, size_t length);
  /* Sortie de l'application : bilan du flux en cours, confirmé par le Pi
   * (150 ms au plus), avant que App ferme la session (BYE) */
  void prepareToClose();

private:
  bool fire() override;
  void frame();
  void receiveMessages(uint64_t now);
  void receiveCatalog(const uint8_t * message, size_t length);
  void startStream(uint64_t now);
  void endStream(EndReason reason, uint64_t now);
  // (Re)envoie le BILAN du dernier flux ; true s'il est parti dans la file du canal 2
  bool sendSummary();
  void drawTile(const Tile & tile);
  uint32_t usbBusyMs() const;
  bool sendCatalog(const uint8_t * data, size_t length);
  bool sendCatalogCommand(uint8_t command) { return sendCatalog(&command, 1); }
  void requestList();
  void requestThumb(uint64_t now);
  void updateNotice(uint64_t now);
  static constexpr uint64_t k_thumbTimeoutMs = 3000;
  void showList();
  void select(int index);
  void play();
  void showHome();
  void selectHome(int index);
  void selectSetting(int index);
  void changeSetting(int direction);
  void setPreparing(bool preparing, uint64_t now);
  void updateProgress(uint64_t now);
  uint32_t estimatedPosition(uint64_t now) const;
  uint32_t scrubTarget() const;
  void finishScrub(uint64_t now);
  bool handleStreamingEvent(Ion::Events::Event event);
  void togglePause(uint64_t now);
  void setFast(bool fast);
  void flushSeek(uint64_t now);
  void streamingFrame(uint64_t now);
  void setMessage(const char * text);

  Status m_status;
  Settings * m_settings;       // dans le Snapshot : gardés d'une ouverture à l'autre
  Stats m_stats;
  Palette m_palette;
  VideoView m_view;
  Link::WaitingView m_waiting;   // pas encore de module : écran d'attente commun
  Link::WaitingFrame m_frame;
  Link::Session * m_session;
  const Link::ByteLink * m_link;
  uint32_t m_usbBusyAtStart;
  uint32_t m_usbBusyAtWindow;
  uint64_t m_windowStart;
  uint64_t m_decodeCycles;     // drawTile : décodage (LZ4, couleurs)
  uint64_t m_waitCycles;       // attente de l'écran (VBlank) avant une image
  uint64_t m_receiveCycles;    // Session::update hors tuiles : lecture, trames, CRC
  uint64_t m_drawCycles;       // drawTile : lignes envoyées à l'écran
  bool m_listRequested;
  int m_thumbAsked;            // miniature demandée (-1 : aucune)
  uint64_t m_thumbAskedAt;
  ProgressVisibility m_progressVisibility;
  uint64_t m_positionAt;       // réception de la dernière POSITION
  uint32_t m_bufferedMs;       // converti jusque-là (k_unknownMs : on ne sait pas)
  HoldButton m_okHold;         // OK (ou EXE) : pause, ou 2x s'il est tenu
  Ion::Keyboard::Key m_okKey;
  SeekBatch m_seekBatch;
  ScrubButton m_scrub;         // ←/→ : saut bref, ou curseur qui accélère s'il est tenu
  Ion::Keyboard::Key m_scrubKey;
  uint32_t m_scrubBaseMs;      // position au moment de l'appui
  uint64_t m_spinnerAt;        // dernière image du cercle de chargement
  uint64_t m_volumeBadgeUntil; // badge du volume affiché jusqu'à cet instant
  VolumeRepeat m_volumeRepeat; // Alpha + / Alpha − : un cran par appui, répétition lente
  void changeVolume(int step, bool toggleMute, uint64_t now);
  alignas(4) uint8_t m_scratch[k_maxTileBytes];    // tuile LZ4 décompressée (alignée : RGB565 part tel quel)
};

}

#endif
