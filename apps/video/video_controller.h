#ifndef VIDEO_VIDEO_CONTROLLER_H
#define VIDEO_VIDEO_CONTROLLER_H

#include <escher.h>
#include <apps/shared/link/session.h>
#include "stream.h"
#include "video_view.h"

namespace Video {

/* Flux vidéo du canal 3 (docs/protocole.md, §8.6). Les tuiles arrivent
 * pendant Session::update (FastHandler) et sont dessinées aussitôt,
 * directement à l'écran, ligne par ligne : pas de tampon d'image. Avant la
 * première tuile de chaque image, on attend le signal de l'écran
 * (waitForVBlank, qui sert l'USB pendant l'attente) : le dessin commence
 * juste après le balayage. Une tuile perdue laisse l'ancienne en place. */
class VideoController : public ViewController, public Timer, public Link::FastHandler {
public:
  VideoController(Responder * parentResponder, Link::Session * session, const Link::ByteLink * link);
  View * view() override { return &m_view; }
  bool handleEvent(Ion::Events::Event event) override;
  void viewWillAppear() override;
  void viewDidDisappear() override;
  void fastReceived(uint8_t port, const uint8_t * data, size_t length) override;

private:
  bool fire() override;
  void frame();
  void receiveMessages(uint64_t now);
  void startStream(uint64_t now);
  void endStream(EndReason reason, uint64_t now);
  void drawTile(const Tile & tile);
  uint32_t usbBusyMs() const;

  Status m_status;
  Stats m_stats;
  VideoView m_view;
  Link::Session * m_session;
  const Link::ByteLink * m_link;
  uint32_t m_usbBusyAtStart;
  uint32_t m_usbBusyAtWindow;
  uint64_t m_windowStart;
  uint8_t m_scratch[k_maxTilePixels];   // tuile LZ4 décompressée
};

}

#endif
