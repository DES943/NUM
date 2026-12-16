#ifndef TESTBENCH_APP_H
#define TESTBENCH_APP_H

#include <escher.h>
#include <apps/shared/link/file_service.h>
#include <apps/shared/link/platform_link.h>
#include <apps/shared/link/session.h>
#include <apps/strates/wire.h>
#include <apps/video/stream.h>
#include "orders.h"

namespace Testbench {

/* Banc de test (Labo > Outils) : la calculatrice obéit aux ordres du Pi
 * (« num test » en SSH) tant que l'app est ouverte et au premier plan. Elle
 * réutilise le code des autres apps : session NUM Link (bench §8.5 compris),
 * service fichiers (limité aux fichiers de test), décodage des tuiles de
 * Vidéo (stream.h) et de Jeux du Pi (wire.h). N'importe quelle touche arrête
 * le pilotage et revient au menu du Labo. */
class BenchView : public View {
public:
  struct State {
    bool connected;
    uint16_t ok, failed;
    char order[40];
    char result[48];
  };
  BenchView(const State * state) : View(), m_state(state) {}
  void drawRect(KDContext * ctx, KDRect rect) const override;
  void reload() { markRectAsDirty(bounds()); }
private:
  const State * m_state;
};

class Controller : public ViewController, public Timer, public Link::FastHandler {
public:
  Controller(Responder * parent, Link::Session * session, Link::FileService * files);
  View * view() override { return &m_view; }
  bool handleEvent(Ion::Events::Event event) override;
  void viewWillAppear() override;
  void viewDidDisappear() override;
  void fastReceived(uint8_t port, const uint8_t * data, size_t length) override;
private:
  static constexpr uint64_t k_presentMs = 1000;
  static constexpr uint64_t k_keysMs = 100;     // jeux : touches et accusés (paquet K)
  bool fire() override;
  void update();
  void handleOrder(const Order & order, uint64_t now);
  void reply(uint16_t id, Status status, const Result & result);
  void startTiles(TilesMode mode, uint16_t seconds, uint64_t now);
  void stopTiles();
  void pumpScreen();
  void receiveVideoTile(const uint8_t * data, size_t length);
  void drawVideoTile(const Video::Tile & tile);
  void setOrder(const char * text);

  Link::Session * m_session;
  Link::FileService * m_files;
  BenchView::State m_state;
  BenchView m_view;
  uint64_t m_lastPresent;
  // Réponse que la file du canal 2 n'a pas pu prendre : renvoyée au tour
  // suivant (sinon le Pi attendait pour rien, vu pendant les jeux)
  uint8_t m_pendingReply[Link::Session::k_normalMaxPayload];
  size_t m_pendingReplyLength;
  // Discussion
  uint32_t m_chatReceived;
  char m_chatLast[48];
  // Tuiles (vidéo ou jeux)
  TilesMode m_tiles;
  uint64_t m_tilesStart, m_tilesStop, m_lastKeys;
  bool m_stopSent;
  uint32_t m_images, m_tileCount, m_tileBytes, m_decodeCycles;
  uint16_t m_lastImage;
  bool m_hasImage;
  Video::Palette m_palette;
  alignas(4) uint8_t m_scratch[Video::k_maxTileBytes];
  Strates::Receiver m_games;
  // Capture d'écran (canal 1)
  bool m_screenActive;
  uint16_t m_screenId;
  int m_screenPiece;
};

class App : public ::App {
public:
  class Descriptor : public ::App::Descriptor {
  public:
    I18n::Message name() override;
    I18n::Message upperName() override;
    const Image * icon() override { return nullptr; }
    HomeVisibility homeVisibility() override { return HomeVisibility::LaboOnly; }
    bool slowKeyRepeat() override { return true; }
  };
  class Snapshot : public ::App::Snapshot {
  public:
    App * unpack(Container * container) override;
    Descriptor * descriptor() override;
  };
  ~App() { m_session.close(); }
private:
  App(Snapshot * snapshot);
  Link::PlatformLink m_link;
  Link::Session m_session;
  Link::FileService m_files;
  Controller m_controller;
};

}

#endif
