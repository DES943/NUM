#ifndef WIRELESS_PROTOCOL_H
#define WIRELESS_PROTOCOL_H

#include <stdint.h>
#include <stddef.h>
#include <string.h>

/* Service Sans-fil (docs/protocole.md §8.8), port 6, canal 2. La
 * calculatrice demande, le Pi répond (pi-sim, pisim/wifi_service.py).
 * Pur : testé dans test/protocol.cpp. Les chaînes finissent par \0. */

namespace Wireless {

constexpr uint8_t k_port = 6;

// Demandes
constexpr uint8_t k_reqStatus = 0x01;
constexpr uint8_t k_reqScan = 0x02;
constexpr uint8_t k_reqConnect = 0x03;     // réseau\0 mot de passe\0
constexpr uint8_t k_reqForget = 0x04;      // réseau\0
constexpr uint8_t k_reqCreate = 0x05;
constexpr uint8_t k_reqStop = 0x06;
constexpr uint8_t k_reqKnown = 0x07;
constexpr uint8_t k_reqModules = 0x08;
constexpr uint8_t k_reqLink = 0x09;        // drapeaux u8 (bit 0 Bluetooth), nom\0
constexpr uint8_t k_reqUnlink = 0x0A;
constexpr uint8_t k_reqBluetooth = 0x0B;   // u8 : 1 marche, 0 arrêt
constexpr uint8_t k_reqCode = 0x0C;        // 4 chiffres ASCII

// Réponses
constexpr uint8_t k_repStatus = 0x81;
constexpr uint8_t k_repEntry = 0x82;
constexpr uint8_t k_repEnd = 0x83;
constexpr uint8_t k_repResult = 0x84;
constexpr uint8_t k_repCreated = 0x85;

enum class WifiMode : uint8_t { None = 0, Client = 1, AccessPoint = 2, Unavailable = 3 };
enum class ListKind : uint8_t { Networks = 0, Known = 1, Modules = 2 };
enum class ResultStatus : uint8_t { Ok = 0, Error = 1, Pending = 2, CodeNeeded = 3 };

constexpr uint8_t k_entrySecured = 1;
constexpr uint8_t k_entryActive = 2;
constexpr uint8_t k_entryKnown = 4;
constexpr uint8_t k_entryBluetooth = 8;   // module vu en Bluetooth seulement
constexpr uint8_t k_statusWifiControl = 1;
constexpr uint8_t k_statusBluetooth = 2;
constexpr uint8_t k_statusLinked = 4;
constexpr uint8_t k_statusPeer = 8;
constexpr uint8_t k_unknownByte = 255;

constexpr size_t k_maxMessage = 255;
constexpr size_t k_nameSize = 33;          // nom de réseau ou de module (32 octets + \0)
constexpr size_t k_addressSize = 41;
constexpr size_t k_textSize = 201;
constexpr size_t k_passwordSize = 64;      // WPA : 8 à 63 caractères

/* Copie la chaîne qui commence à *offset (jusqu'à \0 ou la fin), tronquée
 * à size - 1 octets sans couper de caractère UTF-8 ; *offset passe après. */
inline void ReadString(const uint8_t * data, size_t length, size_t * offset, char * out, size_t size) {
  size_t start = *offset;
  size_t end = start;
  while (end < length && data[end] != 0) {
    end++;
  }
  size_t n = end - start;
  if (n > size - 1) {
    n = size - 1;
    while (n > 0 && (data[start + n] & 0xC0) == 0x80) {
      n--;                       // pas de caractère coupé en deux
    }
  }
  memcpy(out, data + start, n);
  out[n] = 0;
  *offset = end < length ? end + 1 : end;
}

// Ajoute text et son \0 ; false si ça ne tient pas
inline bool AppendString(uint8_t * buffer, size_t capacity, size_t * length, const char * text) {
  size_t n = strlen(text) + 1;
  if (*length + n > capacity) {
    return false;
  }
  memcpy(buffer + *length, text, n);
  *length += n;
  return true;
}

struct Status {
  bool valid;
  WifiMode mode;
  uint8_t signal;              // %, 255 inconnu
  uint8_t clients;             // appareils sur le réseau du Pi, 255 inconnu
  uint8_t flags;
  char name[17];               // NUM-xxxx
  char network[k_nameSize];
  char address[k_addressSize];
  char peer[k_addressSize];    // pair connecté ou module relié
};

inline bool ParseStatus(const uint8_t * data, size_t length, Status * status) {
  if (length < 5 || data[0] != k_repStatus) {
    return false;
  }
  status->valid = true;
  status->mode = data[1] <= 3 ? static_cast<WifiMode>(data[1]) : WifiMode::Unavailable;
  status->signal = data[2];
  status->clients = data[3];
  status->flags = data[4];
  size_t offset = 5;
  ReadString(data, length, &offset, status->name, sizeof(status->name));
  ReadString(data, length, &offset, status->network, sizeof(status->network));
  ReadString(data, length, &offset, status->address, sizeof(status->address));
  ReadString(data, length, &offset, status->peer, sizeof(status->peer));
  return true;
}

struct Entry {
  char name[k_nameSize];
  uint8_t signal;
  uint8_t flags;
};

inline bool ParseEntry(const uint8_t * data, size_t length, ListKind * kind, Entry * entry) {
  if (length < 5 || data[0] != k_repEntry) {
    return false;
  }
  *kind = static_cast<ListKind>(data[1]);
  entry->signal = data[2];
  entry->flags = data[3];
  size_t offset = 4;
  ReadString(data, length, &offset, entry->name, sizeof(entry->name));
  return true;
}

// Fin de liste : kind, nombre, erreur éventuelle (texte vide si aucune)
inline bool ParseEnd(const uint8_t * data, size_t length, ListKind * kind, char * error, size_t errorSize) {
  if (length < 4 || data[0] != k_repEnd) {
    return false;
  }
  *kind = static_cast<ListKind>(data[1]);
  size_t offset = 4;
  ReadString(data, length, &offset, error, errorSize);
  if (data[3] == 0) {
    error[0] = 0;
  }
  return true;
}

inline bool ParseResult(const uint8_t * data, size_t length, uint8_t * request, ResultStatus * status, char * text, size_t textSize) {
  if (length < 3 || data[0] != k_repResult) {
    return false;
  }
  *request = data[1];
  *status = data[2] <= 3 ? static_cast<ResultStatus>(data[2]) : ResultStatus::Error;
  size_t offset = 3;
  ReadString(data, length, &offset, text, textSize);
  return true;
}

inline bool ParseCreated(const uint8_t * data, size_t length, char * name, size_t nameSize,
                         char * password, size_t passwordSize, char * address, size_t addressSize) {
  if (length < 2 || data[0] != k_repCreated) {
    return false;
  }
  size_t offset = 1;
  ReadString(data, length, &offset, name, nameSize);
  ReadString(data, length, &offset, password, passwordSize);
  ReadString(data, length, &offset, address, addressSize);
  return true;
}

/* CONNECTER : réseau\0 mot de passe\0. Le mot de passe ne fait que passer :
 * l'appelant efface ensuite buffer et sa saisie. */
inline size_t EncodeConnect(uint8_t * buffer, size_t capacity, const char * ssid, const char * password) {
  size_t length = 0;
  if (capacity < 1) {
    return 0;
  }
  buffer[length++] = k_reqConnect;
  if (!AppendString(buffer, capacity, &length, ssid) || !AppendString(buffer, capacity, &length, password)) {
    return 0;
  }
  return length;
}

inline size_t EncodeNamed(uint8_t * buffer, size_t capacity, uint8_t request, const char * name, bool bluetooth = false) {
  size_t length = 0;
  buffer[length++] = request;
  if (request == k_reqLink) {
    buffer[length++] = bluetooth ? 1 : 0;   // bit 0 : par Bluetooth
  }
  if (!AppendString(buffer, capacity, &length, name)) {
    return 0;
  }
  return length;
}

// Mot de passe WPA acceptable : 8 à 63 caractères ASCII imprimables (vide : réseau ouvert)
inline bool PasswordLooksValid(const char * password, bool secured) {
  size_t n = strlen(password);
  if (!secured) {
    return n == 0 || (n >= 8 && n <= 63);
  }
  if (n < 8 || n > 63) {
    return false;
  }
  for (size_t i = 0; i < n; i++) {
    uint8_t c = static_cast<uint8_t>(password[i]);
    if (c < 32 || c > 126) {
      return false;
    }
  }
  return true;
}

}

#endif
