#ifndef SHARED_LINK_NOTIFICATIONS_H
#define SHARED_LINK_NOTIFICATIONS_H

#include <stddef.h>
#include <stdint.h>

/* Notifications du module (contrôle NOTIFY 0x1B, docs/protocole.md §4.4),
 * montrées seulement dans le Labo et ses apps : bandeau de quelques
 * secondes dans la barre du haut, liste dans Labo > Outils > Notifications,
 * Maj + OK ouvre l'app de la dernière. Gardées en RAM jusqu'au reset ;
 * globales POD sans constructeur. Toujours compilé. */

namespace Link {

enum class NoticeKind : uint8_t {
  None = 0,
  Message = 1,       // message reçu (« NUM-061C : salut »)
  PairRequest = 2,   // un module demande à se relier
  PeerJoined = 3,    // pair relié (Mac, autre module)
  PeerLeft = 4,      // pair parti
  Headset = 5,       // casque audio connecté
  WifiLost = 6,      // Wi-Fi perdu
  WifiBack = 7,      // Wi-Fi retrouvé
  HeadsetLost = 8,   // casque audio déconnecté
  WifiRoam = 9,      // le Pi a changé de point d'accès (borne) sur le même réseau
  PongInvite = 10    // l'autre calculatrice joue à Pong (Maj + OK : Pong)
};
constexpr uint8_t k_lastNoticeKind = 10;

constexpr int k_noticeCount = 6;
constexpr size_t k_noticeIdSize = 4;
constexpr size_t k_noticeTextSize = 48;
constexpr uint64_t k_bannerMs = 5000;
constexpr uint64_t k_bannerSlideMs = 180;   // entrée et sortie du bandeau

struct Notice {
  NoticeKind kind;
  uint8_t id[k_noticeIdSize];
  uint64_t at;                      // Ion::Timing::millis() à l'arrivée
  char text[k_noticeTextSize];
};

/* Ajoute une notification (texte UTF-8 coupé sans casser un caractère).
 * false si son identifiant vient d'être vu (renvoi) ou si elle est
 * invalide : il faut quand même l'accuser. */
bool PostNotice(const uint8_t * id, uint8_t kind, const char * text, size_t length, uint64_t now);
int NoticeCount();
const Notice * NoticeAt(int index);      // 0 : la plus récente
// La plus récente si elle est encore à montrer en bandeau, sinon nullptr
const Notice * BannerNotice(uint64_t now);
void DismissBanner();
/* Hauteur visible du bandeau (0 à height) : il descend pendant
 * k_bannerSlideMs, reste, puis remonte pendant les k_bannerSlideMs de la fin */
int BannerReveal(uint64_t now, int height);
// Change à chaque notification ou bandeau fermé (pour redessiner)
uint32_t NoticeSerial();
void ResetNotices();                     // essais

}

#endif
