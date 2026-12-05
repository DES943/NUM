#ifndef CHAT_TRANSPORT_H
#define CHAT_TRANSPORT_H

#include <stddef.h>

namespace Chat {

class Transport {
public:
  virtual bool isConnected() const = 0;
  virtual bool send(const char * text) = 0;
  // Copie un message recu dans buffer. Renvoie false s'il n'y a rien.
  virtual bool receive(char * buffer, size_t bufferSize) = 0;
};

}

#endif
