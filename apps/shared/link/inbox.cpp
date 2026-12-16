#include "inbox.h"
#include "module_info.h"
#if NUM_LINK
#include "session.h"
#endif

namespace Link {

/* Pointeur POD, mis à zéro au chargement : pas de constructeur statique */
static ChatInbox * sChatInbox;

void SetChatInbox(ChatInbox * inbox) { sChatInbox = inbox; }
ChatInbox * GetChatInbox() { return sChatInbox; }

size_t CopyChatText(const uint8_t * data, size_t length, char * out, size_t outSize) {
  if (outSize == 0) {
    return 0;
  }
  size_t end = length;
  if (end > outSize - 1) {
    end = outSize - 1;
    // Coupé : pas de caractère UTF-8 à moitié (octets de suite, puis l'octet de tête)
    while (end > 0 && (data[end] & 0xC0) == 0x80) {
      end--;
    }
  }
  for (size_t i = 0; i < end; i++) {
    out[i] = static_cast<char>(data[i]);
  }
  out[end] = 0;
  return end;
}

#if NUM_LINK
const char * ConversationKey(const Session & session) {
  if (!session.isConnected()) {
    return "";
  }
  if (session.remoteCapabilities() & Session::k_capabilityRelay) {
    if (ModulePeerLinked() && ModulePeerName()[0] != 0) {
      return ModulePeerName();
    }
    return ModuleName()[0] != 0 ? ModuleName() : "Module NUM";
  }
  return session.remoteName();
}

bool StoreBackgroundChat(const Session & session, const uint8_t * data, size_t length) {
  ChatInbox * inbox = GetChatInbox();
  if (inbox == nullptr) {
    return false;
  }
  char text[Session::k_normalMaxPayload + 1];
  CopyChatText(data, length, text, sizeof(text));
  const char * key = ConversationKey(session);
  inbox->storeReceived(key[0] != 0 ? key : "Module NUM", text);
  return true;
}
#endif

}
