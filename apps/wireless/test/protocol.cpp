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
