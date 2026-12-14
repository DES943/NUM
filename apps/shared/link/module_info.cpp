#include "module_info.h"
#include <string.h>

namespace Link {

// Zéro au démarrage (.bss), sans constructeur
static char s_name[k_moduleNameSize];
static ModuleState s_state;
static bool s_stateReceived;

static void CopyName(const uint8_t * data, size_t start, size_t length, char * name, size_t nameSize) {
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
}

bool ParseModuleMessage(const uint8_t * data, size_t length, ModuleState * state, char * name, size_t nameSize) {
  if (nameSize == 0 || length < k_moduleHeaderSize) {
    return false;
  }
  if (data[0] == k_moduleVersion) {
    state->flags = data[1];
    state->signal = data[2];
    CopyName(data, k_moduleHeaderSize, length, name, nameSize);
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
  if (!ParseModuleMessage(data, length, &state, name, sizeof(name))) {
    return false;
  }
  s_state = state;
  s_stateReceived = true;
  if (name[0] != 0) {
    memcpy(s_name, name, sizeof(s_name));
  }
  return true;
}

const char * ModuleName() {
  return s_name;
}

ModuleState LastModuleState() {
  return s_state;
}

bool ModuleStateReceived() {
  return s_stateReceived;
}

}
