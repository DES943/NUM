#include "progress.h"
#include <math.h>

namespace Video {

static constexpr KDCoordinate k_charWidth = 6;      // TinyFont
static constexpr KDCoordinate k_margin = 6;
static constexpr KDCoordinate k_gap = 8;

static size_t putTwoDigits(uint32_t value, char * out) {
  out[0] = '0' + (value / 10) % 10;
  out[1] = '0' + value % 10;
  return 2;
}

size_t FormatClock(uint32_t seconds, char * out, size_t size) {
  char text[16];
  size_t n = 0;
  uint32_t hours = seconds / 3600;
  uint32_t minutes = (seconds / 60) % 60;
  if (hours > 0) {
    char digits[10];
    int count = 0;
    do {
      digits[count++] = '0' + hours % 10;
      hours /= 10;
    } while (hours > 0 && count < 10);
    while (count > 0) {
      text[n++] = digits[--count];
    }
    text[n++] = ':';
  } else {
    minutes = seconds / 60;
    if (minutes > 99) {
      minutes = 99;
    }
  }
  n += putTwoDigits(minutes, text + n);
  text[n++] = ':';
  n += putTwoDigits(seconds % 60, text + n);
  if (size == 0) {
    return 0;
  }
  if (n > size - 1) {
    n = size - 1;
  }
  for (size_t i = 0; i < n; i++) {
    out[i] = text[i];
  }
  out[n] = 0;
  return n;
}

ProgressLayout LayoutProgress(KDCoordinate width, bool hours) {
  KDCoordinate clock = (hours ? 7 : 5) * k_charWidth;       // h:mm:ss ou mm:ss
  KDCoordinate right = 2 * clock + 4 * k_charWidth;          // « -mm:ss / mm:ss »
  ProgressLayout layout;
  layout.leftX = k_margin;
  layout.barX = k_margin + clock + k_gap;
  layout.rightX = width - k_margin - right;
  layout.barWidth = layout.rightX - k_gap - layout.barX;
  if (layout.barWidth < 0) {
    layout.barWidth = 0;
  }
  return layout;
}

bool ProgressState::operator==(const ProgressState & other) const {
  return known == other.known && hours == other.hours && elapsedS == other.elapsedS
    && remainingS == other.remainingS && totalS == other.totalS && played == other.played
    && buffered == other.buffered && scrubbing == other.scrubbing;
}

uint32_t ScrubButton::RateAfter(uint32_t heldMs) {
  if (heldMs <= k_holdMs) {
    return k_startRate;
  }
  uint32_t doublings = (heldMs - k_holdMs) / k_doubleMs;
  uint32_t rate = k_startRate;
  while (doublings-- > 0 && rate < k_maxRate) {
    rate *= 2;
  }
  return rate < k_maxRate ? rate : k_maxRate;
}

ScrubButton::Action ScrubButton::update(uint64_t now, bool down) {
  if (!m_down) {
    return Action::None;
  }
  if (!down) {
    m_down = false;
    if (m_scrubbing) {
      m_scrubbing = false;
      return Action::ScrubEnd;
    }
    return Action::Jump;
  }
  uint64_t held = now - m_downAt;
  bool starting = false;
  if (!m_scrubbing) {
    if (held < k_holdMs) {
      return Action::None;
    }
    m_scrubbing = starting = true;
    m_lastAt = m_downAt + k_holdMs;
  }
  // Le curseur avance de vitesse × temps depuis l'image précédente
  uint64_t step = now > m_lastAt ? now - m_lastAt : 0;
  m_offsetMs += static_cast<int64_t>(RateAfter(static_cast<uint32_t>(held)) * step);
  m_lastAt = now;
  return starting ? Action::ScrubStart : Action::ScrubMove;
}

uint32_t ScrubTarget(uint32_t baseMs, int64_t offsetMs, uint32_t durationMs) {
  int64_t target = static_cast<int64_t>(baseMs) + offsetMs;
  if (target < 0) {
    target = 0;
  }
  if (durationMs > 0 && durationMs != k_unknownMs && target > durationMs) {
    target = durationMs;
  }
  return static_cast<uint32_t>(target);
}

static KDCoordinate pixelsAt(uint32_t ms, uint32_t durationMs, KDCoordinate width) {
  if (ms >= durationMs) {
    return width;
  }
  return static_cast<KDCoordinate>(static_cast<uint64_t>(ms) * width / durationMs);
}

ProgressState ComputeProgress(uint32_t positionMs, uint32_t durationMs, uint32_t bufferedMs, KDCoordinate width) {
  ProgressState state = {};
  state.known = durationMs > 0 && durationMs != k_unknownMs;
  if (state.known && positionMs > durationMs) {
    positionMs = durationMs;
  }
  state.elapsedS = positionMs / 1000;
  if (!state.known) {
    return state;
  }
  state.totalS = (durationMs + 500) / 1000;
  state.hours = state.totalS >= 3600;
  uint32_t elapsed = state.elapsedS;
  state.remainingS = state.totalS > elapsed ? state.totalS - elapsed : 0;
  KDCoordinate bar = LayoutProgress(width, state.hours).barWidth;
  state.played = pixelsAt(positionMs, durationMs, bar);
  state.buffered = state.played;
  if (bufferedMs != k_unknownMs) {
    KDCoordinate buffered = pixelsAt(bufferedMs, durationMs, bar);
    if (buffered > state.buffered) {
      state.buffered = buffered;
    }
  }
  return state;
}

uint32_t EstimatePosition(uint32_t positionMs, uint32_t durationMs, uint64_t receivedAt, uint64_t now,
                          bool running, uint16_t speedPercent) {
  if (!running || now <= receivedAt) {
    return positionMs;
  }
  uint64_t gone = now - receivedAt;
  if (gone > 2000) {
    gone = 2000;              // POSITION en retard : on n'invente pas plus
  }
  gone = gone * speedPercent / 100;     // 2x : la vidéo avance deux fois plus vite
  uint64_t estimate = positionMs + gone;
  if (durationMs > 0 && durationMs != k_unknownMs && estimate > durationMs) {
    estimate = durationMs;
  }
  return static_cast<uint32_t>(estimate);
}

static float clamp01(float v) {
  return v < 0.0f ? 0.0f : (v > 1.0f ? 1.0f : v);
}

uint8_t SpinnerCoverage(int dx2, int dy2, uint32_t timeMs) {
  constexpr float pi = 3.14159265f;
  float x = dx2 * 0.5f;
  float y = dy2 * 0.5f;
  float r = sqrtf(x * x + y * y);
  // Anneau, bords adoucis sur un pixel
  float outer = k_spinnerRadius;
  float inner = k_spinnerRadius - k_spinnerThickness;
  float ring = clamp01(outer + 0.5f - r) * clamp01(r - inner + 0.5f);
  if (ring <= 0.0f) {
    return 0;
  }
  /* Angle du pixel depuis le haut, dans le sens des aiguilles d'une montre
   * (y vers le bas à l'écran), en tours [0, 1) */
  float turn = atan2f(x, -y) / (2.0f * pi);
  if (turn < 0.0f) {
    turn += 1.0f;
  }
  // La tête tourne à 1,3 tour/s ; l'arc va de 0,1 à 0,75 tour et revient en 1,4 s
  float t = timeMs / 1000.0f;
  float head = t * 1.3f;
  head -= floorf(head);
  float wave = 0.5f - 0.5f * cosf(2.0f * pi * t / 1.4f);
  float length = 0.1f + 0.65f * wave;
  // Distance (en tours) derrière la tête, dans [0, 1)
  float behind = head - turn;
  behind -= floorf(behind);
  if (behind > length) {
    // Bord arrondi d'un pixel de chaque côté de l'arc
    float edge = (1.0f - behind) * 2.0f * pi * r;   // avant la tête
    float tail = (behind - length) * 2.0f * pi * r; // après la queue
    float d = edge < tail ? edge : tail;
    ring *= clamp01(0.5f - d);
  }
  return static_cast<uint8_t>(ring * 255.0f + 0.5f);
}

}
