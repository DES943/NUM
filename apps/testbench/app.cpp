#include "app.h"
#include "apps/i18n.h"
#include <apps/apps_container.h>
#include <apps/labo/session.h>
#include <apps/shared/link/module_info.h>
#include <apps/shared/link/notifications.h>
#include <apps/shared/link/presence.h>
#include <ion/battery.h>
#include <ion/display.h>
#include <ion/storage.h>
#include <ion/timing.h>
#include <ion/usb.h>
#include <string.h>

#ifndef NUM_VERSION
#error This file expects NUM_VERSION to be defined
#endif

namespace Testbench {

using Video::Tile;

I18n::Message App::Descriptor::name() { return I18n::Message::TestbenchApp; }
I18n::Message App::Descriptor::upperName() { return I18n::Message::TestbenchAppCapital; }

App * App::Snapshot::unpack(Container * container) {
  return new (container->currentAppBuffer()) App(this);
}

App::Descriptor * App::Snapshot::descriptor() {
  static Descriptor descriptor;
  return &descriptor;
}

App::App(Snapshot * snapshot) :
  ::App(snapshot, &m_controller),
  m_link(),
  m_session(&m_link, "NUM Banc"),
  m_files(&m_session),
  m_controller(&m_modalViewController, &m_session, &m_files)
{
  // Le Pi ne peut écrire ou effacer que les fichiers de test
  m_files.setWriteFilter(TestFileName);
  m_session.setReliableHandler(&m_files);
}

/* ---------- Vue ---------- */

static void DrawLine(KDContext * ctx, KDCoordinate width, KDCoordinate y, KDCoordinate height,
                     const char * text, const KDFont * font, KDColor color, KDColor background) {
  // Chaque pixel une fois : le texte, puis le fond autour
  KDSize size = font->stringSize(text);
  KDCoordinate textY = y + (height - size.height()) / 2;
  KDCoordinate shown = size.width() < width - 10 ? size.width() : width - 10;
  ctx->fillRect(KDRect(0, y, 10, height), background);
  ctx->fillRect(KDRect(10 + shown, y, width - 10 - shown, height), background);
  ctx->fillRect(KDRect(10, y, shown, textY - y), background);
  ctx->fillRect(KDRect(10, textY + size.height(), shown, y + height - textY - size.height()), background);
  ctx->drawString(text, KDPoint(10, textY), font, color, background);
}

static void AppendUnsigned(char * buffer, size_t size, unsigned value) {
  char digits[12];
  size_t n = 0;
  do {
    digits[n++] = '0' + value % 10;
    value /= 10;
  } while (value > 0);
  size_t length = strlen(buffer);
  while (n > 0 && length + 1 < size) {
    buffer[length++] = digits[--n];
  }
  buffer[length] = 0;
}

void BenchView::drawRect(KDContext * ctx, KDRect rect) const {
  KDColor page = Palette::BackgroundApps;
  KDCoordinate width = bounds().width();
  KDCoordinate y = 0;
  constexpr KDCoordinate k_line = 24;
  DrawLine(ctx, width, y, 32, I18n::translate(m_state->connected ? I18n::Message::TestbenchDriven
                                                                  : I18n::Message::TestbenchWaiting),
           KDFont::LargeFont, m_state->connected ? Palette::PrimaryText : Palette::SecondaryText, page);
  y += 32;
  char line[64];
  strlcpy(line, I18n::translate(I18n::Message::TestbenchOrder), sizeof(line));
  strlcat(line, " ", sizeof(line));
  strlcat(line, m_state->order[0] ? m_state->order : "-", sizeof(line));
  DrawLine(ctx, width, y, k_line, line, KDFont::SmallFont, Palette::PrimaryText, page);
  y += k_line;
  strlcpy(line, I18n::translate(I18n::Message::TestbenchPassed), sizeof(line));
  strlcat(line, " ", sizeof(line));
  AppendUnsigned(line, sizeof(line), m_state->ok);
  strlcat(line, "   ", sizeof(line));
  strlcat(line, I18n::translate(I18n::Message::TestbenchFailed), sizeof(line));
  strlcat(line, " ", sizeof(line));
  AppendUnsigned(line, sizeof(line), m_state->failed);
  DrawLine(ctx, width, y, k_line, line, KDFont::SmallFont, m_state->failed ? Palette::Red : Palette::PrimaryText, page);
  y += k_line;
  DrawLine(ctx, width, y, k_line, m_state->result, KDFont::SmallFont, Palette::SecondaryText, page);
  y += k_line;
  KDCoordinate hintY = bounds().height() - k_line;
  ctx->fillRect(KDRect(0, y, width, hintY - y), page);
  DrawLine(ctx, width, hintY, k_line, I18n::translate(I18n::Message::TestbenchStopHint),
           KDFont::SmallFont, Palette::SecondaryText, page);
}

/* ---------- Contrôleur ---------- */

Controller::Controller(Responder * parent, Link::Session * session, Link::FileService * files) :
  ViewController(parent),
  Timer(1),
  m_session(session),
  m_files(files),
  m_state{false, 0, 0, {0}, {0}},
  m_view(&m_state),
  m_lastPresent(0),
  m_pendingReplyLength(0),
  m_chatReceived(0),
  m_chatLast{0},
  m_tiles(TilesMode::Off),
  m_tilesStart(0), m_tilesStop(0), m_lastKeys(0),
  m_stopSent(false),
  m_images(0), m_tileCount(0), m_tileBytes(0), m_decodeCycles(0),
  m_lastImage(0),
  m_hasImage(false),
  m_screenActive(false),
  m_screenId(0),
  m_screenPiece(0)
{
}

void Controller::viewWillAppear() {
  ViewController::viewWillAppear();
  setNext(nullptr);
  AppsContainer::sharedAppsContainer()->addTimer(this);
  update();
}

void Controller::viewDidDisappear() {
  AppsContainer::sharedAppsContainer()->removeTimer(this);
  ViewController::viewDidDisappear();
}

bool Controller::fire() {
  update();
  return false;
}

bool Controller::handleEvent(Ion::Events::Event event) {
  if (event == Ion::Events::Home || event == Ion::Events::OnOff) {
    return false;
  }
  if (event.isKeyboardEvent()) {
    /* N'importe quelle touche (Retour compris) : fin du pilotage, menu du
     * Labo ; la session se ferme avec l'app (~App) */
    AppsContainer * container = AppsContainer::sharedAppsContainer();
    ::App::Snapshot * labo = container->laboAppSnapshot();
    Labo::RequestMenuOnNextOpen();
    container->switchTo(labo != nullptr ? labo : container->appSnapshotAtIndex(0));
    return true;
  }
  update();
  return event == Ion::Events::LinkData;
}

void Controller::setOrder(const char * text) {
  strlcpy(m_state.order, text, sizeof(m_state.order));
  if (m_tiles == TilesMode::Off) {
    m_view.reload();
  }
}

void Controller::reply(uint16_t id, Status status, const Result & result) {
  uint8_t message[Link::Session::k_normalMaxPayload];
  size_t n = result.encode(id, status, message, sizeof(message));
  if (m_pendingReplyLength > 0 || !m_session->sendNormal(k_port, message, n)) {
    // Le Pi renvoie les ordres sans effet restés sans réponse ; la plus
    // récente réponse est gardée
    memcpy(m_pendingReply, message, n);
    m_pendingReplyLength = n;
  }
  if (status == Status::Ok) {
    m_state.ok++;
  } else {
    m_state.failed++;
  }
  strlcpy(m_state.result, result.text(), sizeof(m_state.result));
  if (m_tiles == TilesMode::Off) {
    m_view.reload();
  }
}

void Controller::update() {
  uint64_t now = Ion::Timing::millis();
  m_session->update(now);
  bool connected = m_session->isConnected();
  if (connected != m_state.connected) {
    m_state.connected = connected;
    if (!connected) {
      m_pendingReplyLength = 0;
      stopTiles();
      m_screenActive = false;
    }
    m_view.reload();
  }
  if (!connected) {
    return;
  }
  uint8_t port;
  uint8_t data[Link::Session::k_normalMaxPayload];
  size_t length;
  while (m_session->receiveNormal(&port, data, sizeof(data), &length)) {
    if (port == k_port) {
      Order order;
      if (ParseOrder(data, length, &order)) {
        handleOrder(order, now);
      }
    } else if (port == Link::k_portChat) {
      m_chatReceived++;
      size_t n = length < sizeof(m_chatLast) - 1 ? length : sizeof(m_chatLast) - 1;
      memcpy(m_chatLast, data, n);
      m_chatLast[n] = 0;
    } else if (port == Video::k_port && length > 0 && m_tiles == TilesMode::Video) {
      if (data[0] == Video::k_palette) {
        m_palette.apply(data, length);
      } else if (data[0] == Video::k_start) {
        m_palette.reset();
      }
    }
  }
  if (m_pendingReplyLength > 0 && m_session->sendNormal(k_port, m_pendingReply, m_pendingReplyLength)) {
    m_pendingReplyLength = 0;
  }
  if (m_pendingReplyLength == 0 && now - m_lastPresent >= k_presentMs) {
    uint8_t present[5];
    if (m_session->sendNormal(k_port, present, EncodePresent(m_state.ok, m_state.failed, present))) {
      m_lastPresent = now;
    }
  }
  if (m_screenActive) {
    pumpScreen();
  }
  if (m_tiles == TilesMode::Video && !m_stopSent && m_tilesStop != 0 && now >= m_tilesStop) {
    // Durée écoulée : STOP au lecteur, comme Retour dans Vidéo
    const uint8_t stop[] = {Video::k_stop};
    m_stopSent = m_session->sendNormal(Video::k_catalogPort, stop, sizeof(stop));
  }
  if (m_tiles == TilesMode::Games) {
    if (m_tilesStop != 0 && now >= m_tilesStop) {
      stopTiles();
    } else if (now - m_lastKeys >= k_keysMs) {
      // Paquet K de Jeux du Pi : aucune touche, accusé et image complète au besoin
      uint8_t packet[9] = {'K', 0, 0, 0, 0, uint8_t(m_games.ack), uint8_t(m_games.ack >> 8),
                           uint8_t(m_games.need), 0};
      if (m_session->sendFast(Strates::Port, packet, sizeof(packet))) {
        m_lastKeys = now;
      }
    }
  }
}

void Controller::handleOrder(const Order & order, uint64_t now) {
  Result result;
  switch (order.op) {
    case Op::Info: {
      setOrder("info");
      result.add("batterie_mv", static_cast<int64_t>(Ion::Battery::voltage() * 1000.0f + 0.5f));
      result.add("niveau", static_cast<int64_t>(Ion::Battery::level()));
      result.add("en_charge", static_cast<int64_t>(Ion::Battery::isCharging()));
      result.add("usb", static_cast<int64_t>(Ion::USB::isPlugged()));
      result.add("stockage_libre", static_cast<int64_t>(Ion::Storage::sharedStorage()->availableSize()));
      result.add("version", NUM_VERSION);
      result.add("hash", Ion::patchLevel());
      result.add("module", Link::ModuleName());
      result.add("notifications", static_cast<int64_t>(Link::NoticeSerial()));
      result.add("ms", static_cast<int64_t>(now));
      reply(order.id, Status::Ok, result);
      return;
    }
    case Op::Ping: {
      // Pas d'affichage : la latence mesurée ne doit pas compter un redessin
      uint8_t message[Link::Session::k_normalMaxPayload];
      message[0] = k_result;
      message[1] = order.id & 0xFF;
      message[2] = order.id >> 8;
      message[3] = static_cast<uint8_t>(Status::Ok);
      size_t n = order.argsLength < sizeof(message) - 4 ? order.argsLength : sizeof(message) - 4;
      memcpy(message + 4, order.args, n);
      m_session->sendNormal(k_port, message, 4 + n);
      m_state.ok++;
      return;
    }
    case Op::Screen:
      if (m_screenActive) {
        result.add("erreur", "capture en cours");
        reply(order.id, Status::Refused, result);
        return;
      }
      // Capture de ce qui est à l'écran maintenant, sans redessiner d'abord
      m_screenActive = true;
      m_screenId = order.id;
      m_screenPiece = 0;
      return;
    case Op::ChatSend: {
      setOrder("discussion : envoi");
      bool sent = order.argsLength > 0 && m_session->sendNormal(Link::k_portChat, order.args, order.argsLength);
      result.add("envoye", static_cast<int64_t>(sent));
      reply(order.id, sent ? Status::Ok : Status::Failed, result);
      return;
    }
    case Op::ChatReceived:
      setOrder("discussion : recus");
      result.add("recus", static_cast<int64_t>(m_chatReceived));
      result.add("dernier", m_chatLast);
      reply(order.id, Status::Ok, result);
      return;
    case Op::SendScript: {
      setOrder("fichiers : envoi d'un script");
      char name[Link::FileService::k_maxNameLength + 1];
      size_t n = order.argsLength < sizeof(name) - 1 ? order.argsLength : sizeof(name) - 1;
      memcpy(name, order.args, n);
      name[n] = 0;
      if (!TestFileName(name) || Ion::Storage::sharedStorage()->recordNamed(name).isNull()) {
        result.add("erreur", "fichier de test absent");
        reply(order.id, Status::Refused, result);
        return;
      }
      char command[10 + sizeof(name)];
      strlcpy(command, "/envoyer ", sizeof(command));
      strlcat(command, name, sizeof(command));
      bool sent = m_session->sendNormal(Link::k_portChat, reinterpret_cast<const uint8_t *>(command), strlen(command));
      result.add("demande", static_cast<int64_t>(sent));
      reply(order.id, sent ? Status::Ok : Status::Failed, result);
      return;
    }
    case Op::Notices: {
      setOrder("notifications");
      result.add("serie", static_cast<int64_t>(Link::NoticeSerial()));
      result.add("gardees", static_cast<int64_t>(Link::NoticeCount()));
      const Link::Notice * last = Link::NoticeAt(0);
      if (last != nullptr) {
        result.add("genre", static_cast<int64_t>(last->kind));
        result.add("texte", last->text);
      }
      reply(order.id, Status::Ok, result);
      return;
    }
    case Op::Tiles: {
      TilesMode mode = order.argsLength >= 1 ? static_cast<TilesMode>(order.args[0]) : TilesMode::Off;
      uint16_t seconds = order.argsLength >= 3 ? static_cast<uint16_t>(order.args[1] | (order.args[2] << 8)) : 0;
      if (mode != TilesMode::Off && mode != TilesMode::Video && mode != TilesMode::Games) {
        result.add("erreur", "mode inconnu");
        reply(order.id, Status::Unknown, result);
        return;
      }
      setOrder(mode == TilesMode::Video ? "video" : (mode == TilesMode::Games ? "jeux" : "tuiles : arret"));
      startTiles(mode, seconds, now);
      result.add("mode", static_cast<int64_t>(mode));
      reply(order.id, Status::Ok, result);
      return;
    }
    case Op::TilesReport: {
      uint64_t elapsed = (m_tiles != TilesMode::Off ? now : m_tilesStop) - m_tilesStart;
      result.add("images", static_cast<int64_t>(m_images));
      result.add("tuiles", static_cast<int64_t>(m_tileCount));
      result.add("octets", static_cast<int64_t>(m_tileBytes));
      result.add("ms", static_cast<int64_t>(elapsed));
      result.add("ips_x10", static_cast<int64_t>(elapsed > 0 ? m_images * 10000ULL / elapsed : 0));
      // Décodage par image (µs) : cycles DWT sur la calculatrice, ns sur le simulateur
      result.add("decodage_cycles_image", static_cast<int64_t>(m_images ? m_decodeCycles / m_images : 0));
      result.add("perdues_canal3", static_cast<int64_t>(m_session->fastStats().lost));
      reply(order.id, Status::Ok, result);
      return;
    }
    case Op::Volume: {
      uint8_t volume = order.argsLength >= 1 ? order.args[0] : 0;
      if (volume > 100) {
        volume = 100;
      }
      setOrder("volume");
      uint8_t message[4];
      size_t n = Video::EncodeVolume(volume, false, message);
      bool sent = m_session->sendNormal(Video::k_catalogPort, message, n);
      result.add("volume", static_cast<int64_t>(volume));
      reply(order.id, sent ? Status::Ok : Status::Failed, result);
      return;
    }
  }
  result.add("erreur", "ordre inconnu");
  reply(order.id, Status::Unknown, result);
}

void Controller::startTiles(TilesMode mode, uint16_t seconds, uint64_t now) {
  stopTiles();
  if (mode == TilesMode::Off) {
    return;
  }
  m_tiles = mode;
  m_tilesStart = now;
  m_tilesStop = seconds > 0 ? now + 1000ULL * seconds : 0;
  m_lastKeys = 0;
  m_stopSent = false;
  m_images = m_tileCount = m_tileBytes = m_decodeCycles = 0;
  m_hasImage = false;
  m_palette.reset();
  m_games = Strates::Receiver{};
  uint8_t port = mode == TilesMode::Video ? Video::k_port : static_cast<uint8_t>(Strates::Port);
  m_session->setFastHandler(port, this);
  m_session->setFastLatestOnly(port, mode == TilesMode::Games);
  // Les tuiles couvrent tout l'écran : plus de barre du haut par-dessus
  AppsContainer::sharedAppsContainer()->setTemporaryFullScreen(true);
}

void Controller::stopTiles() {
  if (m_tiles == TilesMode::Off) {
    return;
  }
  uint64_t now = Ion::Timing::millis();
  if (m_tilesStop == 0 || now < m_tilesStop) {
    m_tilesStop = now;
  }
  m_tiles = TilesMode::Off;
  m_session->setFastHandler(0, nullptr);
  // Les tuiles ont recouvert l'écran : barre du haut rendue, tout est redessiné
  AppsContainer::sharedAppsContainer()->setTemporaryFullScreen(false);
  AppsContainer::sharedAppsContainer()->redrawWindow(true);
}

void Controller::fastReceived(uint8_t port, const uint8_t * data, size_t length) {
  if (length == 0) {
    return;
  }
  if (m_tiles == TilesMode::Video && port == Video::k_port) {
    if (data[0] != Video::k_tileBatch) {
      receiveVideoTile(data, length);
      return;
    }
    size_t offset = 1;
    const uint8_t * tile;
    size_t tileLength;
    while (Video::NextBatchedTile(data, length, &offset, &tile, &tileLength)) {
      receiveVideoTile(tile, tileLength);
    }
  } else if (m_tiles == TilesMode::Games && port == Strates::Port) {
    m_tileBytes += length;
    m_tileCount++;
    uint32_t mark = Ion::Timing::cycleCount();
    if (m_games.accept(data, length, [](int x, int y, const uint16_t * pixels) {
          Ion::Display::pushRect(KDRect(x, y, Strates::TileW, Strates::TileH),
                                 reinterpret_cast<const KDColor *>(pixels));
        })) {
      m_images++;
    }
    m_decodeCycles += Ion::Timing::cycleCount() - mark;
  }
}

void Controller::receiveVideoTile(const uint8_t * data, size_t length) {
  Tile tile;
  if (!Video::ParseTile(data, length, &tile)) {
    return;
  }
  m_tileCount++;
  m_tileBytes += length;
  if (!m_hasImage || tile.image != m_lastImage) {
    m_hasImage = true;
    m_lastImage = tile.image;
    m_images++;
  }
  drawVideoTile(tile);
}

void Controller::drawVideoTile(const Tile & tile) {
  // Comme VideoController::drawTile, sans bandeau ni badge
  uint32_t mark = Ion::Timing::cycleCount();
  const uint8_t * pixels = Video::TilePixels(tile, m_scratch, sizeof(m_scratch));
  if (pixels == nullptr) {
    return;
  }
  if (tile.encoding == Video::Encoding::Rgb565 && (reinterpret_cast<uintptr_t>(pixels) & 1) != 0) {
    memcpy(m_scratch, pixels, tile.dataLength);
    pixels = m_scratch;
  }
  int scale = tile.scale2 ? 2 : 1;
  KDCoordinate x = tile.x * scale;
  KDCoordinate width = tile.width * scale;
  KDCoordinate top = tile.y * scale;
  int outRows = tile.height * scale;
  if (top + outRows > Ion::Display::Height) {
    outRows = Ion::Display::Height - top;
  }
  if (outRows <= 0) {
    return;
  }
  if (Video::DirectRgb565(tile, pixels)) {
    m_decodeCycles += Ion::Timing::cycleCount() - mark;
    Ion::Display::pushRect(KDRect(x, top, width, outRows), reinterpret_cast<const KDColor *>(pixels));
    return;
  }
  constexpr int k_bandPixels = 2048;
  alignas(4) KDColor band[k_bandPixels];
  int perBand = k_bandPixels / (width * scale);
  perBand = perBand > 1 ? (perBand & ~1) : 1;
  int sourceRows = (outRows + scale - 1) / scale;
  uint32_t decode = 0;
  for (int r = 0; r < sourceRows; r += perBand) {
    int count = sourceRows - r < perBand ? sourceRows - r : perBand;
    uint32_t start = Ion::Timing::cycleCount();
    Video::ExpandRows(tile, pixels, r, count, band, m_palette.colors());
    decode += Ion::Timing::cycleCount() - start;
    KDCoordinate y = top + r * scale;
    int lines = count * scale;
    if (y + lines > top + outRows) {
      lines = top + outRows - y;
    }
    Ion::Display::pushRect(KDRect(x, y, width, lines), band);
  }
  m_decodeCycles += decode;
}

void Controller::pumpScreen() {
  // Demi-lignes de 160 pixels sur le canal 1 (garanti, dans l'ordre)
  constexpr int k_pieces = Ion::Display::Height * 2;
  while (m_screenPiece < k_pieces && m_session->reliableFreeSlots() > 0) {
    int row = m_screenPiece / 2;
    int half = m_screenPiece % 2;
    uint8_t message[2 + 160 * 2];
    message[0] = static_cast<uint8_t>(row);
    message[1] = static_cast<uint8_t>(half);
    KDColor pixels[160];
    Ion::Display::pullRect(KDRect(half * 160, row, 160, 1), pixels);
    for (int i = 0; i < 160; i++) {
      uint16_t c = pixels[i];
      message[2 + 2 * i] = c & 0xFF;
      message[3 + 2 * i] = c >> 8;
    }
    if (!m_session->sendReliable(k_port, Link::k_flagFirstLast, message, sizeof(message))) {
      return;
    }
    m_screenPiece++;
  }
  if (m_screenPiece >= k_pieces) {
    m_screenActive = false;
    Result result;
    result.add("largeur", static_cast<int64_t>(Ion::Display::Width));
    result.add("hauteur", static_cast<int64_t>(Ion::Display::Height));
    reply(m_screenId, Status::Ok, result);
  }
}

}
