#include "progress.h"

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
    && buffered == other.buffered;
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
                          bool running) {
  if (!running || now <= receivedAt) {
    return positionMs;
  }
  uint64_t gone = now - receivedAt;
  if (gone > 2000) {
    gone = 2000;              // POSITION en retard : on n'invente pas plus
  }
  uint64_t estimate = positionMs + gone;
  if (durationMs > 0 && durationMs != k_unknownMs && estimate > durationMs) {
    estimate = durationMs;
  }
  return static_cast<uint32_t>(estimate);
}

}
