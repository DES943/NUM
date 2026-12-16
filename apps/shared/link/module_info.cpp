#include "module_info.h"
#include <string.h>

namespace Link {

// Zéro au démarrage (.bss), sans constructeur
static char s_name[k_moduleNameSize];
static char s_peer[k_modulePeerSize];
static ModuleState s_state;
static bool s_stateReceived;

// Rend l'indice qui suit la chaîne (et son \0)
static size_t CopyName(const uint8_t * data, size_t start, size_t length, char * name, size_t nameSize) {
  size_t end = start;
  while (end < length && data[end] != 0) {
    end++;
  }
  size_t n = end - start;
  if (n > nameSize - 1) {
    n = nameSize - 1;
    while (n > 0 && (data[start + n] & 0xC0) == 0x80) {
      n--;
    }
  }
  memcpy(name, data + start, n);
  name[n] = 0;
  return end + 1;
}

bool ParseModuleMessage(const uint8_t * data, size_t length, ModuleState * state, char * name, size_t nameSize,
                        char * peer, size_t peerSize) {
  if (nameSize == 0 || length < k_moduleHeaderSize) {
    return false;
  }
  if (peer != nullptr && peerSize > 0) {
    peer[0] = 0;
  }
  if (data[0] == k_moduleVersion) {
    state->flags = data[1];
    state->signal = data[2];
    size_t next = CopyName(data, k_moduleHeaderSize, length, name, nameSize);
    if (peer != nullptr && peerSize > 0 && next < length) {
      CopyName(data, next, length, peer, peerSize);
    }
    return true;
  }
  // Ancien pi-sim : année u16 en tête (≥ 2020, jamais 2), heure ignorée
  if (length < k_moduleLegacyHeaderSize) {
    return false;
  }
  state->flags = 0;
  state->signal = k_moduleUnknownSignal;
  CopyName(data, k_moduleLegacyHeaderSize, length, name, nameSize);
  return true;
}

bool ApplyModuleMessage(const uint8_t * data, size_t length) {
  ModuleState state;
  char name[k_moduleNameSize];
  char peer[k_modulePeerSize];
  if (!ParseModuleMessage(data, length, &state, name, sizeof(name), peer, sizeof(peer))) {
    return false;
  }
  s_state = state;
  memcpy(s_peer, peer, sizeof(s_peer));
  s_stateReceived = true;
  if (name[0] != 0) {
    memcpy(s_name, name, sizeof(s_name));
  }
  return true;
}

const char * ModuleName() {
  return s_name;
}

const char * ModulePeerName() {
  return s_peer;
}

ModuleState LastModuleState() {
  return s_state;
}

bool ModulePeerLinked() {
  return s_stateReceived && (s_state.flags & k_modulePeer);
}

bool ModulePeerWaiting() {
  return s_stateReceived && !(s_state.flags & k_modulePeer) && (s_state.flags & k_modulePeerWaiting);
}

bool ModuleStateReceived() {
  return s_stateReceived;
}

}
