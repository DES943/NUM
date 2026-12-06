#ifndef CHAT_CHAT_CONTROLLER_H
#define CHAT_CHAT_CONTROLLER_H

#include <escher.h>
#include "chat_state.h"
#include "chat_view.h"
#include "transport.h"

namespace Chat {

/* Le controleur est aussi un Timer : le systeme appelle fire()
 * toutes les 300 ms environ, ce qui permet de verifier les messages
 * recus meme quand l'utilisateur ne tape rien. */
class ChatController : public ViewController, public Timer {
public:
  ChatController(Responder * parentResponder, Transport * transport);
  View * view() override { return &m_view; }
  bool handleEvent(Ion::Events::Event event) override;
  void viewWillAppear() override;
  void viewDidDisappear() override;

private:
  bool fire() override;                 // appele par le timer
  bool pollIncoming();
  void addMessage(const char * text, Kind kind);
  bool pollFailures();
  void send();
  void insertText(const char * text);
  void deleteBeforeCursor();
  void updateInputScroll();             // garde le curseur visible

  ChatState m_state;
  ChatView m_view;
  Transport * m_transport;
};

}

#endif
