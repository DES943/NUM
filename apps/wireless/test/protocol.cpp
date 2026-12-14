#include <quiz.h>
#include <string.h>
#include "../protocol.h"

using namespace Wireless;

QUIZ_CASE(wireless_status_and_entries) {
  const uint8_t status[] = {k_repStatus, 1, 72, 255, k_statusWifiControl | k_statusPeer,
    'N', 'U', 'M', '-', 'C', '3', 'D', '4', 0, 'B', 'o', 'x', 0, '1', '0', '.', '0', '.', '0', '.', '2', 0, 'M', 'a', 'c', 0};
  Status s;
  quiz_assert(ParseStatus(status, sizeof(status), &s));
  quiz_assert(s.valid && s.mode == WifiMode::Client && s.signal == 72 && s.clients == k_unknownByte);
  quiz_assert(strcmp(s.name, "NUM-C3D4") == 0 && strcmp(s.network, "Box") == 0);
  quiz_assert(strcmp(s.address, "10.0.0.2") == 0 && strcmp(s.peer, "Mac") == 0);
  // Tronqué (pas de \0 final, chaînes manquantes) : lu sans déborder
  Status t;
  quiz_assert(ParseStatus(status, 10, &t) && strcmp(t.name, "NUM-C") == 0 && t.network[0] == 0);
  quiz_assert(!ParseStatus(status, 4, &t));

  const uint8_t entry[] = {k_repEntry, 2, 255, k_entryKnown, 'N', 'U', 'M', '-', '0', 'F', '0', 'F', 0};
  ListKind kind;
  Entry e;
  quiz_assert(ParseEntry(entry, sizeof(entry), &kind, &e));
  quiz_assert(kind == ListKind::Modules && e.flags == k_entryKnown && strcmp(e.name, "NUM-0F0F") == 0);

  const uint8_t end[] = {k_repEnd, 0, 3, 1, 'o', 'u', 'p', 's', 0};
  char error[16];
  quiz_assert(ParseEnd(end, sizeof(end), &kind, error, sizeof(error)) && strcmp(error, "oups") == 0);
  const uint8_t endOk[] = {k_repEnd, 0, 3, 0, 0};
  quiz_assert(ParseEnd(endOk, sizeof(endOk), &kind, error, sizeof(error)) && error[0] == 0);
  // Pi en point d'accès : erreur + « héberge », la calculatrice ne redemande pas
  const uint8_t hosting[] = {k_repEnd, 0, 0, k_endError | k_endHosting, 'h', 0};
  uint8_t endFlags = 0;
  quiz_assert(ParseEnd(hosting, sizeof(hosting), &kind, error, sizeof(error), &endFlags)
              && (endFlags & k_endHosting) && strcmp(error, "h") == 0);

  // CONNECTER : mot de passe demandé (réseau inconnu, ou enregistré refusé) ;
  // un statut inconnu reste une erreur
  const uint8_t password[] = {k_repResult, k_reqConnect, 4, 'm', 'd', 'p', 0};
  uint8_t request;
  ResultStatus result;
  char text[16];
  quiz_assert(ParseResult(password, sizeof(password), &request, &result, text, sizeof(text)));
  quiz_assert(request == k_reqConnect && result == ResultStatus::PasswordNeeded && strcmp(text, "mdp") == 0);
  const uint8_t future[] = {k_repResult, k_reqConnect, 9, 0};
  quiz_assert(ParseResult(future, sizeof(future), &request, &result, text, sizeof(text)));
  quiz_assert(result == ResultStatus::Error);
}

QUIZ_CASE(wireless_strings_never_split_characters) {
  // « é » = C3 A9 : une coupure à 3 octets garderait un octet seul
  const uint8_t data[] = {'a', 'b', 0xC3, 0xA9, 'c', 0};
  char out[4];
  size_t offset = 0;
  ReadString(data, sizeof(data), &offset, out, sizeof(out));
  quiz_assert(strcmp(out, "ab") == 0 && offset == sizeof(data));
}

QUIZ_CASE(wireless_requests) {
  uint8_t buffer[k_maxMessage];
  size_t n = EncodeConnect(buffer, sizeof(buffer), "Box", "motdepasse");
  quiz_assert(n == 1 + 4 + 11 && buffer[0] == k_reqConnect);
  quiz_assert(memcmp(buffer + 1, "Box\0motdepasse\0", 15) == 0);
  // Trop long pour un message : refusé, rien n'est envoyé
  char longName[250];
  memset(longName, 'x', sizeof(longName) - 1);
  longName[sizeof(longName) - 1] = 0;
  quiz_assert(EncodeConnect(buffer, sizeof(buffer), longName, "motdepasse") == 0);
  n = EncodeNamed(buffer, sizeof(buffer), k_reqLink, "NUM-0F0F");
  quiz_assert(n == 2 + 9 && buffer[1] == 0 && strcmp(reinterpret_cast<char *>(buffer + 2), "NUM-0F0F") == 0);
  n = EncodeNamed(buffer, sizeof(buffer), k_reqLink, "NUM-0BEE", true);
  quiz_assert(n == 2 + 9 && buffer[1] == 1);
  n = EncodeNamed(buffer, sizeof(buffer), k_reqForget, "Box");
  quiz_assert(n == 5 && strcmp(reinterpret_cast<char *>(buffer + 1), "Box") == 0);

  quiz_assert(PasswordLooksValid("12345678", true));
  quiz_assert(!PasswordLooksValid("1234567", true));
  quiz_assert(!PasswordLooksValid("", true));
  quiz_assert(PasswordLooksValid("", false));
  quiz_assert(!PasswordLooksValid("mot\x01passe", true));
}

QUIZ_CASE(wireless_pi_state) {
  // Mêmes valeurs que tools/pi-sim/tests/test_pi_status.py
  const uint8_t message[] = {k_repPiState, 0xE3, 0x01, 20, 0x9F, 0x01, 0xAA, 0x00, 95, 0,
                             0x00, 0x00, 0x05, 0x00, 0x58, 0x1D, 0x00, 0x00, 41, 0,
                             'a', 'b', 'c', 0, 'P', 'i', 0, 'N', 'U', 'M', '-', '2', '4', '2', '3', 0};
  PiState state;
  quiz_assert(ParsePiState(message, sizeof(message), &state));
  quiz_assert(state.temperatureTenths == 483 && state.cpu == 20);
  quiz_assert(state.memoryTotal == 415 && state.memoryAvailable == 170 && state.pisimMemory == 95);
  quiz_assert(state.throttled == 0x50000 && state.uptime == 7512 && state.loadHundredths == 41);
  quiz_assert((state.throttled & k_underVoltagePast) && (state.throttled & k_slowedPast));
  quiz_assert(!(state.throttled & (k_underVoltageNow | k_slowedNow)));
  quiz_assert(strcmp(state.version, "abc") == 0 && strcmp(state.model, "Pi") == 0);
  quiz_assert(strcmp(state.name, "NUM-2423") == 0);
  quiz_assert(!ParsePiState(message, 19, &state));

  char text[32] = "";
  AppendDecimal(text, sizeof(text), 483, 1);
  quiz_assert(strcmp(text, "48,3") == 0);
  text[0] = 0;
  AppendDecimal(text, sizeof(text), -25, 1);
  quiz_assert(strcmp(text, "-2,5") == 0);
  text[0] = 0;
  AppendDecimal(text, sizeof(text), 41, 2);
  quiz_assert(strcmp(text, "0,41") == 0);
  text[0] = 0;
  AppendDuration(text, sizeof(text), 7512);
  quiz_assert(strcmp(text, "2 h 05") == 0);
  text[0] = 0;
  AppendDuration(text, sizeof(text), 3 * 86400 + 4 * 3600 + 59);
  quiz_assert(strcmp(text, "3 j 4 h") == 0);
  text[0] = 0;
  AppendDuration(text, sizeof(text), 720);
  quiz_assert(strcmp(text, "12 min") == 0);
}

QUIZ_CASE(wireless_audio) {
  // Même message que pisim.wifi_service.encode_audio (tests/test_audio.py)
  const uint8_t message[] = {k_repAudio, k_audioConnected | k_audioAvailable, 60, 0xB0, 0xFF, 150, 0,
                             'A', 'i', 'r', 'P', 'o', 'd', 's', 0, 0};
  AudioStatus audio;
  quiz_assert(ParseAudio(message, sizeof(message), &audio));
  quiz_assert(audio.flags & k_audioConnected && audio.volume == 60 && audio.offset == -80 && audio.delay == 150);
  quiz_assert(strcmp(audio.name, "AirPods") == 0 && audio.last[0] == 0);
  quiz_assert(!ParseAudio(message, 6, &audio));
  uint8_t buffer[8];
  quiz_assert(EncodeAudioSettings(buffer, sizeof(buffer), 140, -900) == 4);
  quiz_assert(buffer[0] == k_reqAudioSettings && buffer[1] == 100);
  quiz_assert(static_cast<int16_t>(buffer[2] | (buffer[3] << 8)) == -k_audioMaxOffset);
}
