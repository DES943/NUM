#include "video_controller.h"
#include <apps/shared/link/notifications.h>
#include <apps/apps_container.h>
#include <ion/display.h>
#include <ion/timing.h>
#include <string.h>

namespace Video {

VideoController::VideoController(Responder * parentResponder, Link::Session * session, const Link::ByteLink * link,
                                 Settings * settings) :
  ViewController(parentResponder),
  Timer(1),                    // 300 ms : filet de sécurité, LinkData suffit
  m_status{},
  m_settings(settings),
  m_stats(),
  m_palette(),
  m_view(&m_status),
  m_waiting(NumIcons::Icon::Video, KDColor::RGB24(0x101820), KDColorWhite, KDColor::RGB24(0x9AA5B1)),
  m_frame(&m_view, &m_waiting),
  m_session(session),
  m_link(link),
  m_usbBusyAtStart(0),
  m_usbBusyAtWindow(0),
  m_windowStart(0),
  m_decodeCycles(0),
  m_waitCycles(0),
  m_receiveCycles(0),
  m_drawCycles(0),
  m_listRequested(false),
  m_thumbAsked(-1),
  m_thumbAskedAt(0),
  m_progressVisibility(),
  m_positionAt(0),
  m_bufferedMs(k_unknownMs),
  m_okHold(),
  m_okKey(Ion::Keyboard::Key::OK),
  m_seekBatch(),
  m_scrub(),
  m_scrubKey(Ion::Keyboard::Key::Right),
  m_scrubBaseMs(0),
  m_spinnerAt(0),
  m_volumeBadgeUntil(0)
{
  m_status.mode = Mode::Waiting;
  m_status.bannerVisible = true;
  m_status.stats = &m_stats;
  m_status.settings = settings;
  m_session->setFastHandler(k_port, this);
}

void VideoController::viewWillAppear() {
  ViewController::viewWillAppear();
  setNext(nullptr);            // voir ChatController::viewWillAppear
  AppsContainer::sharedAppsContainer()->addTimer(this);
  m_view.reload();
}

void VideoController::viewDidDisappear() {
  AppsContainer::sharedAppsContainer()->removeTimer(this);
  ViewController::viewDidDisappear();
}

bool VideoController::fire() {
  frame();
  return false;
}

/* ---------- Touches ---------- */

bool VideoController::handleEvent(Ion::Events::Event event) {
  if (event == Ion::Events::LinkData) {
    frame();
    return true;
  }
  // Home et On/Off : AppsContainer (un seul appui quitte)
  if (event == Ion::Events::Home || event == Ion::Events::OnOff) {
    return false;
  }
  switch (m_status.mode) {
    case Mode::Streaming:
      return handleStreamingEvent(event);
    case Mode::Home:
      if (event == Ion::Events::Up || event == Ion::Events::Down) {
        selectHome(m_status.homeSelected + (event == Ion::Events::Up ? -1 : 1));
        return true;
      }
      if (event == Ion::Events::OK || event == Ion::Events::EXE || event == Ion::Events::Right) {
        if (m_status.homeSelected == 0) {
          showList();
        } else {
          m_status.mode = Mode::Settings;
          m_view.reload();
        }
        return true;
      }
      return false;                              // Retour : quitte l'application
    case Mode::Settings:
      if (event == Ion::Events::Up || event == Ion::Events::Down) {
        selectSetting(m_status.settingSelected + (event == Ion::Events::Up ? -1 : 1));
        return true;
      }
      if (event == Ion::Events::Left || event == Ion::Events::Right) {
        changeSetting(event == Ion::Events::Left ? -1 : 1);
        return true;
      }
      if (event == Ion::Events::OK || event == Ion::Events::EXE) {
        changeSetting(1);
        return true;
      }
      if (event == Ion::Events::Back) {
        showHome();
        return true;
      }
      return false;
    case Mode::List:
      if (m_status.message[0] != 0 && event.isKeyboardEvent()) {
        setMessage("");
      }
      if (event == Ion::Events::Up || event == Ion::Events::Down) {
        select(m_status.selected + (event == Ion::Events::Up ? -1 : 1));
        return true;
      }
      if (event == Ion::Events::OK || event == Ion::Events::EXE) {
        play();
        return true;
      }
      if (event == Ion::Events::Back && m_status.loading) {
        sendCatalogCommand(k_stop);              // LIRE abandonné
        m_status.loading = false;
        m_view.reloadFooter();
        return true;
      }
      if (event == Ion::Events::Back) {
        showHome();
        return true;
      }
      return false;
    case Mode::Waiting:
      return false;
  }
  return false;
}

bool VideoController::handleStreamingEvent(Ion::Events::Event event) {
  uint64_t now = Ion::Timing::millis();
  if (event == Ion::Events::OK || event == Ion::Events::EXE) {
    if (m_status.paused) {
      togglePause(now);                         // reprise : tout de suite
    } else if (!m_okHold.held()) {
      // Pause au relâchement, ou 2x s'il reste tenu (streamingFrame)
      m_okKey = event == Ion::Events::OK ? Ion::Keyboard::Key::OK : Ion::Keyboard::Key::EXE;
      m_okHold.press(now);
    }
    return true;
  }
  if (event == Ion::Events::Toolbox) {
    m_progressVisibility.togglePinned();
    if (!m_progressVisibility.pinned()) {
      m_progressVisibility.show(now);
    }
    updateProgress(now);
    return true;
  }
  if (event == Ion::Events::Up || event == Ion::Events::Down) {
    if (Ion::Events::isRepeating()) {
      return true;                              // tenue : un seul basculement
    }
    m_status.bannerVisible = !m_status.bannerVisible;
    m_view.bannerVisibilityChanged();
    if (!m_status.bannerVisible) {
      /* La zone du bandeau repasse en noir : on demande une image complète
       * pour la remplir (en mode « tuiles changées », rien n'y viendrait) */
      uint8_t request = k_keyframe;
      m_session->sendNormal(k_port, &request, 1);
    }
    return true;
  }
  if (event == Ion::Events::Left || event == Ion::Events::Right) {
    /* Bref : saut de k_seekSeconds au relâchement ; tenu : curseur sur la
     * barre (streamingFrame). Les répétitions de la touche tenue sont
     * ignorées : c'est l'état de la touche qui compte. */
    if (!m_scrub.held()) {
      bool left = event == Ion::Events::Left;
      m_scrubKey = left ? Ion::Keyboard::Key::Left : Ion::Keyboard::Key::Right;
      m_scrubBaseMs = estimatedPosition(now);
      m_scrub.press(now, left ? -1 : 1);
    }
    m_progressVisibility.show(now);             // reste tant qu'on avance ou recule
    updateProgress(now);
    return true;
  }
  /* Volume du casque : Alpha + et Alpha − (minuscule ou majuscule selon le
   * verrou alpha), 0 muet ; affiché quelques instants */
  bool volumeUp = event == Ion::Events::LowerZ || event == Ion::Events::UpperZ;
  bool volumeDown = event == Ion::Events::Space || event == Ion::Events::Event::ShiftAlphaKey(Ion::Keyboard::Key::Minus);
  if (volumeUp || volumeDown || event == Ion::Events::Zero) {
    // Un cran par appui ; tenu : lentement, après une demi-seconde (VolumeRepeat)
    bool repeat = Ion::Events::isRepeating();
    if (event == Ion::Events::Zero ? !repeat : m_volumeRepeat.accept(now, repeat)) {
      changeVolume(volumeUp ? k_volumeStep : (volumeDown ? -k_volumeStep : 0), event == Ion::Events::Zero, now);
    }
    return true;
  }
  if (event == Ion::Events::Back) {
    // Retour à la liste, pas à l'accueil : STOP, puis le bilan
    sendCatalogCommand(k_stop);
    endStream(EndReason::Stopped, now);
    return true;
  }
  return false;
}

void VideoController::changeVolume(int step, bool toggleMute, uint64_t now) {
  if (toggleMute) {
    m_status.muted = !m_status.muted;
  } else {
    int volume = m_status.volume + step;
    m_status.volume = volume < 0 ? 0 : (volume > 100 ? 100 : volume);
    m_status.muted = false;
  }
  uint8_t message[3];
  sendCatalog(message, EncodeVolume(m_status.volume, m_status.muted, message));
  m_volumeBadgeUntil = now + k_volumeBadgeMs;
  if (!m_status.volumeBadge || !m_status.fast) {
    m_status.volumeBadge = true;
    m_view.speedVisibilityChanged();
  }
}

void VideoController::togglePause(uint64_t now) {
  bool pause = !m_status.paused;
  sendCatalogCommand(pause ? k_pause : k_resume);
  m_status.paused = pause;
  if (pause) {
    m_stats.pause(now);
    if (!m_status.bannerVisible) {
      m_status.bannerVisible = true;           // « En pause » doit se voir
      m_view.bannerVisibilityChanged();
    }
  } else {
    m_stats.resume(now);
    m_progressVisibility.show(now);           // encore quelques secondes après la reprise
  }
  m_view.reloadBanner();
  updateProgress(now);
}

void VideoController::setFast(bool fast) {
  if (fast == m_status.fast) {
    return;
  }
  // La position estimée change de rythme : on repart de là où elle en est
  uint64_t now = Ion::Timing::millis();
  if (m_status.hasPosition) {
    m_status.position.positionMs = estimatedPosition(now);
    m_positionAt = now;
  }
  m_status.fast = fast;
  uint8_t message[3];
  size_t length = EncodeSpeed(fast ? 200 : 100, message);
  sendCatalog(message, length);
  KDRect freed = m_view.speedVisibilityChanged();
  if (!freed.isEmpty()) {
    // Les tuiles sous l'ancien badge (la calculatrice n'a pas de copie de l'image)
    uint8_t request[5];
    size_t requestLength = EncodeKeyframeRequest(freed.y(), freed.y() + freed.height(), request);
    m_session->sendNormal(k_port, request, requestLength);
  }
}

void VideoController::flushSeek(uint64_t now) {
  int16_t seconds = m_seekBatch.take(now);
  if (seconds == 0) {
    return;
  }
  uint8_t message[3];
  size_t length = EncodeSeek(seconds, message);
  if (!sendCatalog(message, length)) {
    m_seekBatch.add(seconds);                   // file pleine : au prochain passage
  }
}

void VideoController::streamingFrame(uint64_t now) {
  if (m_status.volumeBadge && now >= m_volumeBadgeUntil) {
    // Badge du volume caché : les tuiles dessous sont redemandées au Pi
    m_status.volumeBadge = false;
    KDRect freed = m_view.speedVisibilityChanged();
    if (!freed.isEmpty()) {
      uint8_t request[5];
      size_t requestLength = EncodeKeyframeRequest(freed.y(), freed.y() + freed.height(), request);
      m_session->sendNormal(k_port, request, requestLength);
    }
  }
  // OK tenu ou relâché
  bool down = m_okHold.held() && Ion::Keyboard::scan().keyDown(m_okKey);
  switch (m_okHold.update(now, down)) {
    case HoldButton::Action::Pause:
      togglePause(now);
      break;
    case HoldButton::Action::FastStart:
      setFast(true);
      break;
    case HoldButton::Action::FastEnd:
      setFast(false);
      break;
    default:
      break;
  }
  // ←/→ : saut bref au relâchement, ou curseur qui accélère tant qu'on tient
  bool arrowDown = m_scrub.held() && Ion::Keyboard::scan().keyDown(m_scrubKey);
  switch (m_scrub.update(now, arrowDown)) {
    case ScrubButton::Action::Jump:
      m_seekBatch.add(m_scrub.direction() * k_seekSeconds);
      m_progressVisibility.show(now);
      break;
    case ScrubButton::Action::ScrubStart:
    case ScrubButton::Action::ScrubMove:
      m_progressVisibility.show(now);
      updateProgress(now);
      break;
    case ScrubButton::Action::ScrubEnd:
      finishScrub(now);
      break;
    default:
      break;
  }
  flushSeek(now);
  // Cercle de chargement : 25 images/s, seule sa petite zone est redessinée
  if (m_view.spinnerVisible() && now - m_spinnerAt >= 40) {
    m_spinnerAt = now;
    m_status.spinnerMs = static_cast<uint32_t>(now);
    m_view.reloadSpinner();
  }
}

/* ---------- Bibliothèque ---------- */

bool VideoController::sendCatalog(const uint8_t * data, size_t length) {
  return m_session->sendNormal(k_catalogPort, data, length);
}

void VideoController::requestList() {
  m_listRequested = sendCatalogCommand(k_list);
}

void VideoController::showList() {
  m_status.mode = Mode::List;
  m_status.loading = false;
  m_view.reload();
  requestList();               // des fichiers ont pu changer
}

void VideoController::select(int index) {
  if (m_status.entryCount == 0) {
    return;
  }
  if (index < 0) {
    index = 0;
  }
  if (index >= m_status.entryCount) {
    index = m_status.entryCount - 1;
  }
  int previous = m_status.selected;
  if (index == previous) {
    return;
  }
  m_status.selected = index;
  if (index < m_status.top) {
    m_status.top = index;
    m_view.reloadList();
  } else if (index > m_view.lastVisibleRow(m_status.top)) {
    // Lignes de hauteurs différentes (noms sur deux lignes) : on descend jusqu'à la voir
    while (m_status.top < index && index > m_view.lastVisibleRow(m_status.top)) {
      m_status.top++;
    }
    m_view.reloadList();
  } else {
    // Seules les deux lignes changent
    m_view.reloadRow(previous);
    m_view.reloadRow(index);
  }
}

void VideoController::play() {
  if (m_status.entryCount == 0 || m_status.loading || m_status.selected >= m_status.entryCount) {
    return;
  }
  const Entry & entry = m_status.entries[m_status.selected];
  if (entry.status != EntryStatus::Playable) {
    setMessage(EntryStatusText(entry.status));
    return;
  }
  uint8_t message[2 + k_maxNameLength + Settings::k_encodedSize];
  size_t length = EncodePlay(entry.name, message, sizeof(message), m_status.acceptsSettings ? m_settings : nullptr);
  if (sendCatalog(message, length)) {
    m_status.loading = true;
    m_view.reloadFooter();
  }
}

void VideoController::showHome() {
  m_status.mode = Mode::Home;
  m_status.message[0] = 0;
  m_view.reload();
}

void VideoController::selectHome(int index) {
  if (index < 0 || index >= k_homeRows || index == m_status.homeSelected) {
    return;
  }
  int previous = m_status.homeSelected;
  m_status.homeSelected = index;
  m_view.reloadRow(previous);
  m_view.reloadRow(index);
}

void VideoController::selectSetting(int index) {
  if (index < 0 || index >= k_settingRows || index == m_status.settingSelected) {
    return;
  }
  int previous = m_status.settingSelected;
  m_status.settingSelected = index;
  m_view.reloadRow(previous);
  m_view.reloadRow(index);
}

// Valeur suivante (direction 1) ou précédente (-1) de la ligne choisie, en boucle
static int cycle(int value, int count, int direction) {
  return (value + direction + count) % count;
}

void VideoController::changeSetting(int direction) {
  Settings * s = m_settings;
  SettingRow row = static_cast<SettingRow>(m_status.settingSelected);
  switch (row) {
    case SettingRow::Size:
      s->size = static_cast<Settings::Size>(cycle(static_cast<int>(s->size), 2, direction));
      break;
    case SettingRow::Colors:
      s->colors = static_cast<Settings::Colors>(cycle(static_cast<int>(s->colors), 3, direction));
      m_view.reloadRow(static_cast<int>(SettingRow::Dither));   // actif ou non
      break;
    case SettingRow::Fps: {
      int index = 0;
      for (int i = 0; i < 4; i++) {
        if (Settings::k_fpsChoices[i] == s->fps) {
          index = i;
        }
      }
      s->fps = Settings::k_fpsChoices[cycle(index, 4, direction)];
      break;
    }
    case SettingRow::Delta:
      s->delta = !s->delta;
      break;
    case SettingRow::Dither:
      if (s->colors != Settings::Colors::Palette) {
        return;
      }
      s->dither = static_cast<Settings::Dither>(cycle(static_cast<int>(s->dither), 3, direction));
      break;
    case SettingRow::Banner:
      s->banner = !s->banner;
      break;
    case SettingRow::Sound:
      s->sound = !s->sound;
      break;
    default:
      if (direction > 0) {
        s->reset();
        m_view.reload();
      }
      return;
  }
  m_view.reloadRow(m_status.settingSelected);
}

void VideoController::setPreparing(bool preparing, uint64_t now) {
  if (preparing == m_status.preparing) {
    return;
  }
  m_status.preparing = preparing;
  // La préparation ne compte pas dans la durée ni dans les images/s
  if (!m_status.paused) {
    if (preparing) {
      m_stats.pause(now);
    } else {
      m_stats.resume(now);
    }
  }
  if (preparing) {
    m_view.reload();             // l'image laisse la place au texte
  } else {
    m_view.reloadCenter();
    // Le texte s'efface avant que les tuiles soient dessinées par-dessus
    AppsContainer::sharedAppsContainer()->redrawWindow();
  }
}

uint32_t VideoController::estimatedPosition(uint64_t now) const {
  if (!m_status.hasPosition) {
    return 0;
  }
  bool running = !m_status.paused && !m_status.preparing;
  return EstimatePosition(m_status.position.positionMs, m_status.position.durationMs, m_positionAt, now, running,
                          m_status.fast ? 200 : 100);
}

uint32_t VideoController::scrubTarget() const {
  uint32_t duration = m_status.hasPosition ? m_status.position.durationMs : 0;
  return ScrubTarget(m_scrubBaseMs, m_scrub.offsetMs(), duration);
}

void VideoController::finishScrub(uint64_t now) {
  /* Un seul AVANCE vers le point visé (le décalage du curseur reste lisible
   * après le relâchement), compté depuis là où la vidéo en est */
  uint32_t target = scrubTarget();
  int64_t delta = static_cast<int64_t>(target) - static_cast<int64_t>(estimatedPosition(now));
  int64_t seconds = (delta + (delta >= 0 ? 500 : -500)) / 1000;
  if (seconds != 0) {
    m_seekBatch.add(static_cast<int16_t>(seconds > 32767 ? 32767 : (seconds < -32768 ? -32768 : seconds)));
    // La barre reste au point visé jusqu'à la POSITION suivante
    m_status.position.positionMs = target;
    m_positionAt = now;
  }
  m_scrub.cancel();
  m_progressVisibility.show(now);
  updateProgress(now);
}

void VideoController::updateProgress(uint64_t now) {
  if (m_status.mode != Mode::Streaming) {
    return;
  }
  bool visible = m_progressVisibility.visible(now, m_status.paused, m_status.preparing);
  if (visible != m_status.progressVisible) {
    m_status.progressVisible = visible;
    KDRect freed = m_view.progressVisibilityChanged();
    if (!freed.isEmpty()) {
      // Les tuiles de cette bande (la calculatrice n'a pas de copie de l'image)
      uint8_t request[5];
      size_t length = EncodeKeyframeRequest(freed.y(), freed.y() + freed.height(), request);
      m_session->sendNormal(k_port, request, length);
    }
  }
  if (!visible) {
    return;
  }
  uint32_t duration = m_status.hasPosition ? m_status.position.durationMs : 0;
  bool scrubbing = m_scrub.scrubbing();
  ProgressState state = ComputeProgress(scrubbing ? scrubTarget() : estimatedPosition(now), duration, m_bufferedMs,
                                        Ion::Display::Width);
  state.scrubbing = scrubbing;
  if (state != m_status.progress) {
    m_status.progress = state;
    m_view.reloadProgress();
  }
}

void VideoController::setMessage(const char * text) {
  size_t length = strlen(text);
  if (length > sizeof(m_status.message) - 1) {
    length = sizeof(m_status.message) - 1;
  }
  memcpy(m_status.message, text, length);
  m_status.message[length] = 0;
  m_view.reloadFooter();
}

void VideoController::receiveCatalog(const uint8_t * message, size_t length) {
  switch (message[0]) {
    case k_entry: {
      Entry entry;
      if (!ParseEntry(message, length, &entry)) {
        return;
      }
      bool first = !m_status.libraryPresent || entry.index == 0;
      if (entry.index == 0) {
        m_status.entryCount = 0;                 // nouvelle liste
        m_view.forgetThumbs();
        m_status.listComplete = false;
      }
      m_status.libraryPresent = true;
      if (entry.index < k_maxEntries) {
        m_status.entries[entry.index] = entry;
        if (entry.index >= m_status.entryCount) {
          m_status.entryCount = entry.index + 1;
        }
      }
      if (m_status.mode == Mode::Waiting) {
        m_status.selected = m_status.top = 0;
        showHome();
      } else if (m_status.mode == Mode::Home) {
        m_view.reloadRow(0);
      } else if (m_status.mode == Mode::List) {
        if (first) {
          m_view.reloadList();
        } else {
          m_view.reloadRow(entry.index);
        }
      }
      return;
    }
    case k_thumb: {
      ThumbChunk chunk;
      if (ParseThumb(message, length, &chunk)) {
        m_view.thumbChunk(chunk);
      }
      return;
    }
    case k_listEnd: {
      uint16_t total = m_status.entryCount;
      bool acceptsSettings = false;
      ParseListEnd(message, length, &total, &acceptsSettings);
      m_status.acceptsSettings = acceptsSettings;
      m_status.entryCount = total < k_maxEntries ? total : k_maxEntries;
      m_status.listComplete = true;
      m_status.libraryPresent = true;
      if (m_status.selected >= m_status.entryCount) {
        m_status.selected = m_status.entryCount > 0 ? m_status.entryCount - 1 : 0;
      }
      if (m_status.top > m_status.selected) {
        m_status.top = m_status.selected;
      }
      if (m_status.mode == Mode::Waiting) {
        showHome();
      } else if (m_status.mode == Mode::Home) {
        m_view.reloadRow(0);
      } else if (m_status.mode == Mode::List) {
        m_view.reloadList();
      }
      return;
    }
    case k_preparation: {
      uint8_t percent;
      if (!ParsePreparation(message, length, &percent) || m_status.mode != Mode::Streaming) {
        return;
      }
      m_status.preparePercent = percent;
      if (m_status.preparing) {
        m_view.reloadCenter();
      } else {
        setPreparing(true, Ion::Timing::millis());
      }
      return;
    }
    case k_usage: {
      Usage usage;
      if (!ParseUsage(message, length, &usage)) {
        return;
      }
      m_status.usage = usage;
      m_status.hasUsage = true;
      if (m_status.mode == Mode::Streaming && usage.buffer10 != 0xFFFF) {
        // Avance de la conversion sur la lecture : la barre la montre en gris clair
        m_bufferedMs = estimatedPosition(Ion::Timing::millis()) + usage.buffer10 * 100u;
      }
      if (m_status.mode == Mode::Streaming) {
        m_status.cpuSum10 += usage.cpu10;
        m_status.usageCount++;
        if (usage.memoryMb != 0xFFFF && usage.memoryMb > m_status.memoryMaxMb) {   // 0xFFFF : non mesurée
          m_status.memoryMaxMb = usage.memoryMb;
        }
        if (m_status.bannerVisible && !m_status.paused) {
          m_view.reloadBanner();
        }
      }
      return;
    }
    case k_sound: {
      // Le Pi lit sans son (pas de piste, casque muet) : badge quelques instants
      uint8_t state;
      if (ParseSound(message, length, &state) && state != 2) {
        bool noSound = state == 0;
        if (noSound != m_status.noSound) {
          m_status.noSound = noSound;
          if (m_status.bannerVisible) {
            m_view.reloadBanner();
          }
        }
        if (noSound && m_status.mode == Mode::Streaming) {
          uint64_t now = Ion::Timing::millis();
          m_volumeBadgeUntil = now + k_noSoundBadgeMs;
          if (!m_status.volumeBadge || !m_status.fast) {
            m_status.volumeBadge = true;
            m_view.speedVisibilityChanged();
          }
        }
      }
      return;
    }
    case k_volume: {
      // Volume gardé pour ce casque, au départ de la lecture
      uint8_t volume;
      if (ParseVolume(message, length, &volume)) {
        m_status.volume = volume;
      }
      return;
    }
    case k_position: {
      Position position;
      if (!ParsePosition(message, length, &position)) {
        return;
      }
      m_status.position = position;
      m_status.hasPosition = true;
      m_positionAt = Ion::Timing::millis();
      if (m_status.mode == Mode::Streaming && position.hasSkipped) {
        m_stats.setSkipped(position.skipped);
      }
      if (m_status.mode == Mode::Streaming) {
        uint64_t now = Ion::Timing::millis();
        if (position.paused != m_status.paused) {
          m_status.paused = position.paused;   // le Pi a le dernier mot
          if (position.paused) {
            m_stats.pause(now);
          } else {
            m_stats.resume(now);
          }
        }
        if (m_status.bannerVisible) {
          m_view.reloadBanner();
        }
      }
      return;
    }
    case k_error: {
      char text[sizeof(m_status.message)];
      size_t n = length - 1 < sizeof(text) - 1 ? length - 1 : sizeof(text) - 1;
      memcpy(text, message + 1, n);
      text[n] = 0;
      m_status.loading = false;
      setMessage(text);
      return;
    }
    default:
      return;
  }
}

/* ---------- Flux ---------- */

uint32_t VideoController::usbBusyMs() const {
  return m_link->statistics().busyMs;
}

void VideoController::startStream(uint64_t now) {
  m_stats.reset(now);
  m_status.hasSummary = false;         // m_stats repart : plus de BILAN à renvoyer
  m_decodeCycles = m_drawCycles = m_waitCycles = m_receiveCycles = 0;
  m_palette.reset();           // la palette du flux suit le DÉBUT
  m_usbBusyAtStart = m_usbBusyAtWindow = usbBusyMs();
  m_windowStart = now;
  m_status.usbPercent = 0;
  m_status.usbBusyMs = 0;
  m_status.paused = false;
  m_status.hasPosition = false;
  m_status.loading = false;
  m_status.message[0] = 0;
  m_status.preparing = false;
  m_status.hasUsage = false;
  m_status.cpuSum10 = 0;
  m_status.usageCount = 0;
  m_status.memoryMaxMb = 0;
  m_status.bannerVisible = m_settings->banner;
  m_status.progressVisible = false;
  m_status.progress = ProgressState();
  m_bufferedMs = k_unknownMs;
  m_status.fast = false;
  m_status.volumeBadge = false;
  m_status.volume = 60;          // le Pi envoie le volume gardé pour le casque (VOLUME)
  m_status.noSound = false;      // SON 0 du Pi : « Sans son »
  m_status.muted = false;
  m_okHold.cancel();
  m_scrub.cancel();
  m_seekBatch.reset();
  m_status.waitingImage = true;        // cercle de chargement jusqu'à la première tuile
  m_status.spinnerMs = static_cast<uint32_t>(now);
  m_spinnerAt = now;
  m_progressVisibility.show(now);      // quelques secondes au début
  m_status.mode = Mode::Streaming;
  m_view.streamStarted();
  m_view.reload();                     // écran noir (dessiné avant la première tuile)
  AppsContainer::sharedAppsContainer()->redrawWindow();
}

void VideoController::endStream(EndReason reason, uint64_t now) {
  m_status.preparing = false;
  m_status.fast = false;
  m_status.volumeBadge = false;
  m_status.waitingImage = false;
  m_okHold.cancel();
  m_scrub.cancel();
  m_seekBatch.reset();
  m_stats.finish(now);
  uint32_t perMicro = Ion::Timing::cyclesPerMicrosecond();
  m_stats.setWork(m_decodeCycles / perMicro, m_drawCycles / perMicro, m_receiveCycles / perMicro);
  m_status.usbBusyMs = usbBusyMs() - m_usbBusyAtStart;
  m_status.endReason = reason;
  m_status.summarySent = false;
  m_status.hasSummary = true;
  m_status.paused = false;
  if (reason != EndReason::LinkClosed) {
    /* Le BILAN part en silence (num banc s'en sert), plus d'écran de
     * compte rendu. File du canal 2 pleine : frame() réessaie tant que la
     * session est là (sinon le Pi attendait un BILAN qui n'était jamais parti) */
    sendSummary();
  }
  if (reason == EndReason::AppClosed) {
    return;                    // l'app se ferme : rien à afficher
  }
  if (m_status.libraryPresent && m_session->isConnected()) {
    showList();                // retour direct à la liste
  } else {
    m_status.mode = Mode::Waiting;
    m_view.reload();
  }
}

/* Le BILAN est recalculé depuis m_stats, gardé jusqu'au DÉBUT suivant : rien
 * de plus en mémoire. Renvoyé à la demande du Pi (BILAN ?, ou une FIN reçue
 * après la fin du flux), au cas où le premier envoi s'est perdu. */
bool VideoController::sendSummary() {
  if (!m_status.hasSummary) {
    return false;
  }
  uint8_t summary[k_summarySize];
  EncodeSummary(m_stats, m_status.format, m_status.width, m_status.height, m_status.usbBusyMs,
                m_status.endReason, summary);
  if (!m_session->sendNormal(k_port, summary, sizeof(summary))) {
    return false;
  }
  m_status.summarySent = true;
  return true;
}

void VideoController::prepareToClose() {
  uint64_t now = Ion::Timing::millis();
  if (m_status.mode == Mode::Streaming) {
    endStream(EndReason::AppClosed, now);
  } else if (m_status.loading) {
    sendCatalogCommand(k_stop);
  }
  // Le BILAN doit être confirmé avant le BYE : sinon le Pi ne l'a pas
  uint64_t start = now;
  while (m_session->isConnected() && m_session->normalPending() && now - start < k_closeWaitMs) {
    m_session->update(now);
    now = Ion::Timing::millis();
  }
}

void VideoController::receiveMessages(uint64_t now) {
  uint8_t port;
  uint8_t message[Link::Session::k_normalMaxPayload];
  size_t length;
  while (m_session->receiveNormal(&port, message, sizeof(message), &length)) {
    if (length == 0) {
      continue;
    }
    if (port == k_catalogPort) {
      receiveCatalog(message, length);
      continue;
    }
    if (port != k_port) {
      continue;
    }
    if (message[0] == k_start) {
      StartInfo info;
      if (ParseStart(message, length, &info)) {
        m_status.info = info;
        m_status.hasInfo = true;
        m_status.format = info.format;
        m_status.width = info.width;
        m_status.height = info.height;
        startStream(now);
      }
    } else if (message[0] == k_palette) {
      m_palette.apply(message, length);
    } else if (message[0] == k_end && m_status.mode == Mode::Streaming) {
      uint32_t skipped;
      if (ParseEndSkipped(message, length, &skipped)) {
        m_stats.setSkipped(skipped);
      }
      endStream(EndReason::EndOfVideo, now);
    } else if (message[0] == k_summaryRequest || message[0] == k_end) {
      // BILAN ?, ou FIN après la fin du flux : le dernier BILAN repart
      sendSummary();
    }
  }
}

/* Notifications du module : Vidéo est en plein écran, elle montre le
 * bandeau elle-même en haut ; quand il remonte en lecture, les tuiles
 * dessous sont redemandées au Pi */
void VideoController::updateNotice(uint64_t now) {
  const Link::Notice * notice = Link::BannerNotice(now);
  KDCoordinate reveal = Link::BannerReveal(now, k_noticeBannerHeight);
  KDRect freed = m_view.setNotice(notice != nullptr ? static_cast<uint8_t>(notice->kind) : 0,
                                  notice != nullptr ? notice->text : nullptr, reveal);
  if (!freed.isEmpty() && reveal == 0) {
    uint8_t request[5];
    size_t length = EncodeKeyframeRequest(0, k_noticeBannerHeight, request);
    m_session->sendNormal(k_port, request, length);
  }
}

/* Miniatures : une demande à la fois, la première ligne visible qui n'en a
 * pas ; abandonnée après k_thumbTimeoutMs (le cadre reste gris) */
void VideoController::requestThumb(uint64_t now) {
  if (m_thumbAsked >= 0 && m_view.thumbPending() != m_thumbAsked) {
    m_thumbAsked = -1;         // arrivée (ou oubliée avec la liste)
  }
  if (m_thumbAsked >= 0) {
    if (now - m_thumbAskedAt < k_thumbTimeoutMs) {
      return;
    }
    m_view.thumbFailed(m_thumbAsked);
    m_thumbAsked = -1;
  }
  int index = m_view.nextThumbToRequest();
  if (index < 0) {
    return;
  }
  uint8_t request[3];
  size_t length = EncodeThumbRequest(index, request);
  if (!sendCatalog(request, length)) {
    return;                    // file pleine : au tour suivant
  }
  m_view.thumbRequested(index);
  m_thumbAsked = index;
  m_thumbAskedAt = now;
}

void VideoController::frame() {
  uint64_t now = Ion::Timing::millis();
  /* Les tuiles sont dessinées pendant update : ce qui reste, hors décodage,
   * écran et attente du VBlank, est la réception (bilan @49) */
  uint64_t tileCycles = m_decodeCycles + m_drawCycles + m_waitCycles;
  uint32_t mark = Ion::Timing::cycleCount();
  m_session->update(now);
  uint32_t spent = Ion::Timing::cycleCount() - mark;
  uint64_t inTiles = m_decodeCycles + m_drawCycles + m_waitCycles - tileCycles;
  if (m_status.mode == Mode::Streaming && spent > inTiles) {
    m_receiveCycles += spent - inTiles;
  }
  receiveMessages(now);
  bool connected = m_session->isConnected();
  m_waiting.setLinkState(connected);
  m_waiting.tick(now);
  if (connected != m_status.connected) {
    m_status.connected = connected;
    if (!connected) {
      m_listRequested = false;
      // Le Pi suivant n'a peut-être pas de bibliothèque : on l'oublie
      m_status.libraryPresent = false;
      m_status.listComplete = false;
      m_status.entryCount = 0;
      m_status.loading = false;
      if (m_status.mode == Mode::Streaming) {
        endStream(EndReason::LinkClosed, now);
      } else if (m_status.mode != Mode::Settings) {
        m_status.mode = Mode::Waiting;
        m_view.reload();
      }
    } else if (m_status.mode == Mode::Waiting) {
      m_view.reload();
    }
  }
  m_frame.setWaiting(!connected && m_status.mode == Mode::Waiting);
  if (connected && m_status.hasSummary && !m_status.summarySent && m_status.mode != Mode::Streaming
      && m_status.endReason != EndReason::LinkClosed) {
    sendSummary();             // la file du canal 2 était pleine à la fin du flux
  }
  if (connected && !m_listRequested && m_status.mode != Mode::Streaming) {
    requestList();             // pi-sim sans bibliothèque ne répond pas : rien ne change
  }
  if (connected && m_status.mode == Mode::List) {
    requestThumb(now);
  }
  updateNotice(now);
  if (m_status.mode == Mode::Streaming) {
    streamingFrame(now);
  }
  if (m_status.mode == Mode::Streaming) {
    updateProgress(now);
  }
  if (m_status.mode == Mode::Streaming && m_stats.tick(now)) {
    uint32_t busy = usbBusyMs();
    uint64_t elapsed = now - m_windowStart;
    m_status.usbPercent = elapsed == 0 ? 0 : static_cast<uint32_t>((busy - m_usbBusyAtWindow) * 100ULL / elapsed);
    m_usbBusyAtWindow = busy;
    m_windowStart = now;
    if (m_status.bannerVisible) {
      m_view.reloadBanner();
    }
  }
}

void VideoController::fastReceived(uint8_t port, const uint8_t * data, size_t length) {
  if (port != k_port || length == 0) {
    return;
  }
  if (data[0] != k_tileBatch) {
    receiveTile(data, length);
    return;
  }
  size_t offset = 1;
  const uint8_t * tile;
  size_t tileLength;
  while (NextBatchedTile(data, length, &offset, &tile, &tileLength)) {
    receiveTile(tile, tileLength);
  }
}

void VideoController::receiveTile(const uint8_t * data, size_t length) {
  Tile tile;
  if (!ParseTile(data, length, &tile)) {
    return;
  }
  uint64_t now = Ion::Timing::millis();
  if (m_status.mode == Mode::Home || m_status.mode == Mode::Settings
      || (m_status.mode == Mode::List && !m_status.loading)) {
    return;                    // un nouveau flux commence par un DÉBUT
  }
  if (m_status.mode != Mode::Streaming) {
    // Application ouverte en plein flux : on prend le train en marche
    m_status.hasInfo = false;
    bool rgb = tile.encoding == Encoding::Rgb565 || tile.encoding == Encoding::Rgb565Lz4;
    bool yuv = tile.encoding == Encoding::Yuv420 || tile.encoding == Encoding::Yuv420Lz4;
    Format format = rgb ? (tile.scale2 ? Format::Half16 : Format::Full16)
                  : yuv ? (tile.scale2 ? Format::HalfYuv : Format::FullYuv)
                        : (tile.scale2 ? Format::HalfPalette : Format::FullPalette);
    m_status.format = static_cast<uint8_t>(format);
    m_status.width = tile.scale2 ? k_screenWidth / 2 : k_screenWidth;
    m_status.height = tile.scale2 ? k_screenHeight / 2 : k_screenHeight;
    startStream(now);
  }
  if (!m_stats.hasImage() || tile.image != m_stats.lastImage()) {
    /* Nouvelle image : on attend le signal de l'écran pour dessiner juste
     * après le balayage (l'USB est servi pendant l'attente) */
    uint32_t waitMark = Ion::Timing::cycleCount();
    Ion::Display::waitForVBlank();
    m_waitCycles += Ion::Timing::cycleCount() - waitMark;
  }
  if (m_status.preparing) {
    setPreparing(false, now);  // la conversion a repris de l'avance
  }
  m_status.waitingImage = false;   // les tuiles recouvrent le cercle
  m_stats.tileReceived(tile, length, now);
  drawTile(tile);
}

void VideoController::drawTile(const Tile & tile) {
  /* Chronométré : décodage (LZ4, couleurs) d'un côté, envoi à l'écran de
   * l'autre (bilan : coût de chaque format par image).
   * Une tuile part à l'écran en une fois (par bandes de k_bandPixels) :
   * chaque envoi coûte une fenêtre (3 commandes à l'écran), une par ligne
   * coûtait plus que les pixels eux-mêmes. RGB565 non agrandi : les pixels
   * décompressés partent tels quels, sans passer par une conversion. */
  uint32_t mark = Ion::Timing::cycleCount();
  const uint8_t * pixels = TilePixels(tile, m_scratch, sizeof(m_scratch));
  if (pixels == nullptr) {
    return;                    // bloc LZ4 abîmé : l'ancienne tuile reste
  }
  if ((tile.encoding == Encoding::Rgb565) && (reinterpret_cast<uintptr_t>(pixels) & 1) != 0) {
    memcpy(m_scratch, pixels, tile.dataLength);   // brut à une adresse impaire : réaligné
    pixels = m_scratch;
  }
  int scale = tile.scale2 ? 2 : 1;
  KDCoordinate x = tile.x * scale;
  KDCoordinate width = tile.width * scale;
  KDCoordinate top = tile.y * scale;
  KDCoordinate bottom = m_view.videoBottom();
  int outRows = tile.height * scale;
  if (top + outRows > bottom) {
    outRows = bottom - top;    // sous le bandeau
  }
  if (outRows <= 0) {
    return;
  }
  KDCoordinate videoTop = m_view.videoTop();
  if (top + outRows <= videoTop) {
    return;                    // sous le bandeau d'une notification
  }
  KDRect noticeHole = videoTop > 0 ? KDRect(0, 0, Ion::Display::Width, videoTop) : KDRectZero;
  int sourceRows = (outRows + scale - 1) / scale;
  KDRect hole = m_view.videoHole();          // badge « 2x » : les tuiles passent autour
  if (!noticeHole.isEmpty() && top < videoTop) {
    hole = noticeHole;         // bandeau en haut : toute la largeur, lignes sautées
  }
  bool inHole = !hole.isEmpty() && top < hole.y() + hole.height() && top + outRows > hole.y()
             && x < hole.x() + hole.width() && x + width > hole.x();
  uint32_t decodeCycles = 0;
  uint32_t drawCycles = 0;
  if (!inHole && DirectRgb565(tile, pixels)) {
    uint32_t decoded = Ion::Timing::cycleCount();
    decodeCycles = decoded - mark;
    Ion::Display::pushRect(KDRect(x, top, width, outRows), reinterpret_cast<const KDColor *>(pixels));
    drawCycles = Ion::Timing::cycleCount() - decoded;
  } else {
    alignas(4) KDColor band[k_bandPixels];
    // Lignes de la source par bande (agrandi : chacune donne deux lignes)
    int perBand = inHole ? 1 : k_bandPixels / (width * scale);
    if (perBand > 1) {
      perBand &= ~1;           // YUV : les lignes vont deux par deux (même chrominance)
    } else {
      perBand = 1;
    }
    for (int r = 0; r < sourceRows; r += perBand) {
      int count = sourceRows - r < perBand ? sourceRows - r : perBand;
      ExpandRows(tile, pixels, r, count, band, m_palette.colors());
      KDCoordinate y = top + r * scale;
      int lines = count * scale;
      if (y + lines > top + outRows) {
        lines = top + outRows - y;
      }
      uint32_t decoded = Ion::Timing::cycleCount();
      decodeCycles += decoded - mark;
      if (!inHole) {
        Ion::Display::pushRect(KDRect(x, y, width, lines), band);
      } else {
        // À gauche et à droite du badge, ligne par ligne
        KDCoordinate leftEnd = hole.x() > x ? hole.x() : x;
        KDCoordinate rightStart = hole.x() + hole.width() < x + width ? hole.x() + hole.width() : x + width;
        for (int k = 0; k < lines; k++) {
          KDCoordinate line = y + k;
          const KDColor * row = band + k * width;
          if (line < hole.y() || line >= hole.y() + hole.height()) {
            Ion::Display::pushRect(KDRect(x, line, width, 1), row);
            continue;
          }
          if (leftEnd > x) {
            Ion::Display::pushRect(KDRect(x, line, leftEnd - x, 1), row);
          }
          if (rightStart < x + width) {
            Ion::Display::pushRect(KDRect(rightStart, line, x + width - rightStart, 1), row + (rightStart - x));
          }
        }
      }
      mark = Ion::Timing::cycleCount();
      drawCycles += mark - decoded;
    }
  }
  m_decodeCycles += decodeCycles;
  m_drawCycles += drawCycles;
}

}
