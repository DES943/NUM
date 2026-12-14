#include "notifications.h"
#include <string.h>

namespace Link {

// Zéro au démarrage (.bss), sans constructeur
static Notice s_notices[k_noticeCount];
static int s_count;
static int s_newest;                 // indice de la plus récente
static bool s_bannerDismissed;
static uint32_t s_serial;

bool PostNotice(const uint8_t * id, uint8_t kind, const char * text, size_t length, uint64_t now) {
  if (kind == 0 || kind > k_lastNoticeKind) {
    return false;
  }
  for (int i = 0; i < s_count; i++) {
    if (memcmp(s_notices[i].id, id, k_noticeIdSize) == 0) {
      return false;                  // renvoi : accusé perdu
    }
  }
  s_newest = s_count == 0 ? 0 : (s_newest + 1) % k_noticeCount;
  if (s_count < k_noticeCount) {
    s_count++;
  }
  Notice & n = s_notices[s_newest];
  n.kind = static_cast<NoticeKind>(kind);
  memcpy(n.id, id, k_noticeIdSize);
  n.at = now;
  if (length > k_noticeTextSize - 1) {
    length = k_noticeTextSize - 1;
    while (length > 0 && (static_cast<uint8_t>(text[length]) & 0xC0) == 0x80) {
      length--;
    }
  }
  size_t n0 = 0;
  while (n0 < length && text[n0] != 0) {
    n0++;
  }
  memcpy(n.text, text, n0);
  n.text[n0] = 0;
  s_bannerDismissed = false;
  s_serial++;
  return true;
}

int NoticeCount() {
  return s_count;
}

const Notice * NoticeAt(int index) {
  if (index < 0 || index >= s_count) {
    return nullptr;
  }
  return &s_notices[(s_newest - index + k_noticeCount) % k_noticeCount];
}

const Notice * BannerNotice(uint64_t now) {
  const Notice * n = NoticeAt(0);
  if (n == nullptr || s_bannerDismissed || now - n->at >= k_bannerMs) {
    return nullptr;
  }
  return n;
}

int BannerReveal(uint64_t now, int height) {
  const Notice * n = BannerNotice(now);
  if (n == nullptr) {
    return 0;
  }
  uint64_t age = now - n->at;
  uint64_t left = k_bannerMs - age;
  uint64_t edge = age < left ? age : left;
  if (edge >= k_bannerSlideMs) {
    return height;
  }
  // Glissement adouci : vite au début, lentement à la fin
  int linear = static_cast<int>(edge * 256 / k_bannerSlideMs);      // 0 à 255
  int eased = 256 - (256 - linear) * (256 - linear) / 256;
  int shown = height * eased / 256;
  return shown < 1 ? 1 : shown;
}

void DismissBanner() {
  if (!s_bannerDismissed) {
    s_bannerDismissed = true;
    s_serial++;
  }
}

uint32_t NoticeSerial() {
  return s_serial;
}

void ResetNotices() {
  s_count = 0;
  s_newest = 0;
  s_bannerDismissed = false;
  s_serial++;
}

}
