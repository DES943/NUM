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
constexpr uint8_t k_reqPiState = 0x0D;     // état du Pi (température, CPU, mémoire…)
constexpr uint8_t k_reqRestartWifi = 0x0E; // Wi-Fi du Pi bloqué : radio, interface, pilote, puce
constexpr uint8_t k_reqReboot = 0x0F;      // calculatrice reliée au Pi en USB seulement
constexpr uint8_t k_reqPowerOff = 0x10;    // idem : RÉSULTAT OK, puis le Pi s'éteint
// Casque audio (son des vidéos)
constexpr uint8_t k_reqAudioStatus = 0x11;
constexpr uint8_t k_reqAudioScan = 0x12;
constexpr uint8_t k_reqAudioPair = 0x13;       // nom\0
constexpr uint8_t k_reqAudioConnect = 0x14;    // nom\0
constexpr uint8_t k_reqAudioForget = 0x15;     // nom\0
constexpr uint8_t k_reqAudioDisconnect = 0x16;
constexpr uint8_t k_reqAudioSettings = 0x17;   // volume u8, décalage i16 (gardés pour ce casque)
constexpr uint8_t k_reqAudioCalibrate = 0x18;  // u8 : 1 commencer, 0 finir
constexpr uint8_t k_reqApPassword = 0x19;     // mot de passe\0 du réseau NUM-xxxx (8 à 63)
constexpr uint8_t k_reqAudioKnown = 0x1A;     // casques mémorisés : entrées AudioKnown, puis FIN
constexpr uint8_t k_reqAudioTest = 0x1B;      // son d'essai sur le casque connecté : RÉSULTAT une fois joué

// Réponses
constexpr uint8_t k_repStatus = 0x81;
constexpr uint8_t k_repEntry = 0x82;
constexpr uint8_t k_repEnd = 0x83;
constexpr uint8_t k_repResult = 0x84;
constexpr uint8_t k_repCreated = 0x85;
constexpr uint8_t k_repPiState = 0x86;
constexpr uint8_t k_repAudio = 0x87;
constexpr uint8_t k_repAudioFlash = 0x88;      // le bip du calibrage sort du casque maintenant

enum class WifiMode : uint8_t { None = 0, Client = 1, AccessPoint = 2, Unavailable = 3 };
enum class ListKind : uint8_t { Networks = 0, Known = 1, Modules = 2, Audio = 3, AudioKnown = 4 };
// PasswordNeeded : réseau protégé sans profil utilisable sur le Pi (inconnu,
// ou mot de passe enregistré refusé) : la saisie du mot de passe s'ouvre
enum class ResultStatus : uint8_t { Ok = 0, Error = 1, Pending = 2, CodeNeeded = 3, PasswordNeeded = 4 };

constexpr uint8_t k_entrySecured = 1;
constexpr uint8_t k_entryActive = 2;
constexpr uint8_t k_entryKnown = 4;
constexpr uint8_t k_entryBluetooth = 8;   // module vu en Bluetooth seulement
constexpr uint8_t k_entryNetwork = 16;    // module : seulement son réseau NUM-xxxx est visible (le rejoindre d'abord)
constexpr uint8_t k_entrySaved = 32;      // casque déjà mémorisé par NUM (« Ajouter un casque » : déjà connu)
constexpr uint8_t k_entrySelected = 64;   // casque sélectionné : celui qui joue le son des vidéos
constexpr uint8_t k_statusWifiControl = 1;
constexpr uint8_t k_statusBluetooth = 2;
constexpr uint8_t k_statusLinked = 4;
constexpr uint8_t k_statusPeer = 8;
constexpr uint8_t k_statusPower = 0x10;          // REDÉMARRER et ÉTEINDRE acceptés (liaison USB)
constexpr uint8_t k_statusWifiStuck = 0x20;      // le gardien du Pi voit son Wi-Fi bloqué
constexpr uint8_t k_statusRebootAdvised = 0x40;  // réparations épuisées : redémarrer le Pi
constexpr uint8_t k_statusPeerWaiting = 0x80;    // pair présent, aucun aller-retour depuis 3 s (Lot 1)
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
/* FIN DE LISTE, octet 3 : bit 0 erreur (texte ensuite), bit 1 le Pi héberge
 * son réseau et ne peut pas chercher (ne pas redemander toutes les 2 s) */
constexpr uint8_t k_endError = 1 << 0;
constexpr uint8_t k_endHosting = 1 << 1;

inline bool ParseEnd(const uint8_t * data, size_t length, ListKind * kind, char * error, size_t errorSize,
                     uint8_t * endFlags = nullptr) {
  if (length < 4 || data[0] != k_repEnd) {
    return false;
  }
  *kind = static_cast<ListKind>(data[1]);
  if (endFlags != nullptr) {
    *endFlags = data[3];
  }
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
  *status = data[2] <= 4 ? static_cast<ResultStatus>(data[2]) : ResultStatus::Error;
  size_t offset = 3;
  ReadString(data, length, &offset, text, textSize);
  return true;
}

/* CASQUE (0x87) : drapeaux, volume, décalage i16, retard u16 (0xFFFF
 * inconnu), nom du casque connecté\0, nom du dernier casque\0 */
constexpr uint8_t k_audioConnected = 1;
constexpr uint8_t k_audioAvailable = 2;
constexpr uint8_t k_audioSimulated = 4;
constexpr int k_audioMaxOffset = 300;          // réglage fin autour du calcul automatique du Pi

struct AudioStatus {
  bool valid;
  uint8_t flags;
  uint8_t volume;
  int16_t offset;
  uint16_t delay;
  char name[k_nameSize];
  char last[k_nameSize];
};

inline bool ParseAudio(const uint8_t * data, size_t length, AudioStatus * audio) {
  if (length < 7 || data[0] != k_repAudio) {
    return false;
  }
  audio->valid = true;
  audio->flags = data[1];
  audio->volume = data[2] > 100 ? 100 : data[2];
  audio->offset = static_cast<int16_t>(data[3] | (data[4] << 8));
  audio->delay = static_cast<uint16_t>(data[5] | (data[6] << 8));
  size_t offset = 7;
  ReadString(data, length, &offset, audio->name, sizeof(audio->name));
  ReadString(data, length, &offset, audio->last, sizeof(audio->last));
  return true;
}

inline size_t EncodeAudioSettings(uint8_t * buffer, size_t capacity, int volume, int offset) {
  if (capacity < 4) {
    return 0;
  }
  volume = volume < 0 ? 0 : (volume > 100 ? 100 : volume);
  offset = offset < -k_audioMaxOffset ? -k_audioMaxOffset : (offset > k_audioMaxOffset ? k_audioMaxOffset : offset);
  uint16_t raw = static_cast<uint16_t>(static_cast<int16_t>(offset));
  buffer[0] = k_reqAudioSettings;
  buffer[1] = static_cast<uint8_t>(volume);
  buffer[2] = raw & 0xFF;
  buffer[3] = raw >> 8;
  return 4;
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

/* ÉTAT DU PI (0x86, pisim/pi_status.py) : température i16 (dixièmes de °C),
 * CPU u8 (%), mémoire totale, disponible et de pi-sim u16 (Mo), throttling
 * u32 (vcgencmd get_throttled), allumé depuis u32 (s), charge u16
 * (centièmes), puis version\0, modèle\0, nom\0. */
constexpr int16_t k_unknownTemperature = 0x7FFF;
constexpr uint16_t k_unknownU16 = 0xFFFF;
constexpr uint32_t k_unknownU32 = 0xFFFFFFFF;
// Bits du throttling : maintenant (0-3), depuis le démarrage (16-19)
constexpr uint32_t k_underVoltageNow = 1u << 0;
constexpr uint32_t k_slowedNow = (1u << 1) | (1u << 2) | (1u << 3);
constexpr uint32_t k_underVoltagePast = 1u << 16;
constexpr uint32_t k_slowedPast = (1u << 17) | (1u << 18) | (1u << 19);

struct PiState {
  bool valid;
  int16_t temperatureTenths;
  uint8_t cpu;
  uint16_t memoryTotal;
  uint16_t memoryAvailable;
  uint16_t pisimMemory;
  uint32_t throttled;
  uint32_t uptime;
  uint16_t loadHundredths;
  char version[49];
  char model[49];
  char name[17];
};

inline uint16_t ReadU16(const uint8_t * p) { return p[0] | (p[1] << 8); }
inline uint32_t ReadU32(const uint8_t * p) {
  return static_cast<uint32_t>(p[0]) | (static_cast<uint32_t>(p[1]) << 8) |
         (static_cast<uint32_t>(p[2]) << 16) | (static_cast<uint32_t>(p[3]) << 24);
}

inline bool ParsePiState(const uint8_t * data, size_t length, PiState * state) {
  if (length < 20 || data[0] != k_repPiState) {
    return false;
  }
  state->valid = true;
  state->temperatureTenths = static_cast<int16_t>(ReadU16(data + 1));
  state->cpu = data[3];
  state->memoryTotal = ReadU16(data + 4);
  state->memoryAvailable = ReadU16(data + 6);
  state->pisimMemory = ReadU16(data + 8);
  state->throttled = ReadU32(data + 10);
  state->uptime = ReadU32(data + 14);
  state->loadHundredths = ReadU16(data + 18);
  size_t offset = 20;
  ReadString(data, length, &offset, state->version, sizeof(state->version));
  ReadString(data, length, &offset, state->model, sizeof(state->model));
  ReadString(data, length, &offset, state->name, sizeof(state->name));
  return true;
}

// Ajoute un entier positif en décimal
inline void AppendUnsigned(char * buffer, size_t size, uint32_t value) {
  char digits[11];
  int n = 0;
  do {
    digits[n++] = '0' + value % 10;
    value /= 10;
  } while (value > 0 && n < 10);
  size_t length = strlen(buffer);
  while (n > 0 && length + 1 < size) {
    buffer[length++] = digits[--n];
  }
  buffer[length] = 0;
}

// « 48,3 », « -2,5 » : valeur en dixièmes (ou centièmes avec decimals = 2)
inline void AppendDecimal(char * buffer, size_t size, int32_t value, int decimals) {
  if (value < 0) {
    strlcat(buffer, "-", size);
    value = -value;
  }
  uint32_t scale = decimals == 2 ? 100 : 10;
  AppendUnsigned(buffer, size, static_cast<uint32_t>(value) / scale);
  strlcat(buffer, ",", size);
  uint32_t rest = static_cast<uint32_t>(value) % scale;
  if (decimals == 2 && rest < 10) {
    strlcat(buffer, "0", size);
  }
  AppendUnsigned(buffer, size, rest);
}

// Durée : « 45 s », « 12 min », « 2 h 05 », « 3 j 4 h »
inline void AppendDuration(char * buffer, size_t size, uint32_t seconds) {
  if (seconds < 60) {
    AppendUnsigned(buffer, size, seconds);
    strlcat(buffer, " s", size);
  } else if (seconds < 3600) {
    AppendUnsigned(buffer, size, seconds / 60);
    strlcat(buffer, " min", size);
  } else if (seconds < 86400) {
    AppendUnsigned(buffer, size, seconds / 3600);
    strlcat(buffer, " h ", size);
    uint32_t minutes = (seconds % 3600) / 60;
    if (minutes < 10) {
      strlcat(buffer, "0", size);
    }
    AppendUnsigned(buffer, size, minutes);
  } else {
    AppendUnsigned(buffer, size, seconds / 86400);
    strlcat(buffer, " j ", size);
    AppendUnsigned(buffer, size, (seconds % 86400) / 3600);
    strlcat(buffer, " h", size);
  }
}

// « 09:05 » : deux chiffres
inline void AppendTwoDigits(char * buffer, size_t size, int value) {
  if (value < 10) {
    strlcat(buffer, "0", size);
  }
  AppendUnsigned(buffer, size, value < 0 ? 0 : static_cast<uint32_t>(value));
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
