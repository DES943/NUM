#ifndef CHAT_CHAT_CONTROLLER_H
#define CHAT_CHAT_CONTROLLER_H

#include <escher.h>
#include <apps/shared/link/waiting_view.h>
#include "chat_state.h"
#include "chat_view.h"
#include "conversations.h"
#include "transport.h"

namespace Chat {

/* Le controleur est aussi un Timer : le systeme appelle fire()
 * toutes les 300 ms environ, ce qui permet de verifier les messages
 * recus meme quand l'utilisateur ne tape rien. */
class ChatController : public ViewController, public Timer {
public:
  ChatController(Responder * parentResponder, Transport * transport, Conversations * conversations);
  View * view() override { return &m_frame; }
  bool handleEvent(Ion::Events::Event event) override;
  void viewWillAppear() override;
  void viewDidDisappear() override;

private:
  bool fire() override;                 // appele par le timer
  bool pollIncoming();
  void announceHidden(const char * text);   // message reçu hors de l'écran (fil remonté)
  void addMessage(const char * text, Kind kind);
  bool pollFailures();
  void send();
  void insertText(const char * text);
  void deleteBeforeCursor();
  void updateInputScroll();             // garde le curseur visible
  bool followPeer();                    // correspondant changé : son fil
  void loadConversation(int conversation);

  ChatState m_state;
  ChatView m_view;
  Link::WaitingView m_waiting;   // fil vide et pas de module : écran d'attente commun
  Link::WaitingFrame m_frame;
  Transport * m_transport;
  Conversations * m_conversations;      // dans le Snapshot : survit à la fermeture
  int m_conversation;                   // fil affiché (-1 : aucun encore)
};

}

#endif
