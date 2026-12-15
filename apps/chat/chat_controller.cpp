#include "chat_controller.h"
#include "../shared/link/notifications.h"
#include "utf8.h"
#include <apps/apps_container.h>
#include <ion/timing.h>
#include <string.h>

namespace Chat {

ChatController::ChatController(Responder * parentResponder, Transport * transport, Conversations * conversations) :
  ViewController(parentResponder),
  Timer(1),                             // 1 tick = 300 ms
  m_state(),
  m_view(&m_state),
  m_waiting(NumIcons::Icon::Chat),
  m_frame(&m_view, &m_waiting),
  m_transport(transport),
  m_conversations(conversations),
  m_conversation(-1)
{
  // Rouvrir Discussion : le dernier fil, avant même la liaison
  loadConversation(m_conversations->mostRecent());
}

/* ---------- Fils par correspondant ---------- */

// « Mac de Martin (Wi-Fi) » -> « Mac de Martin » ; « NUM-0F0F (module) » -> « NUM-0F0F »
static void PeerKey(const char * name, char * key, size_t size) {
  strlcpy(key, name, size);
  size_t length = strlen(key);
  if (length > 0 && key[length - 1] == ')') {
    // Premier « ( » (liba n'a pas strstr sur la calculatrice)
    for (size_t i = 1; i + 1 < length; i++) {
      if (key[i] == ' ' && key[i + 1] == '(') {
        key[i] = 0;
        break;
      }
    }
  }
}

void ChatController::loadConversation(int conversation) {
  m_conversation = conversation;
  m_state.count = 0;
  m_state.scroll = 0;
  if (conversation < 0) {
    return;
  }
  int total = m_conversations->count(conversation);
  int first = total > k_maxMessages ? total - k_maxMessages : 0;
  for (int i = first; i < total; i++) {
    Message & message = m_state.history[m_state.count];
    if (m_conversations->messageAt(conversation, i, &message.kind, message.text, sizeof(message.text))) {
      m_state.count++;
    }
  }
}

bool ChatController::followPeer() {
  const char * name = m_transport->peerName();
  if (name[0] == 0) {
    return false;                       // pas encore connu : on garde le fil affiché
  }
  char key[k_peerNameSize];
  PeerKey(name, key, sizeof(key));
  if (m_conversation >= 0 && strcmp(m_conversations->peer(m_conversation), key) == 0) {
    return false;
  }
  loadConversation(m_conversations->select(key));
  return true;
}

/* ---------- Cycle de vie : on branche / debranche le timer ---------- */

void ChatController::viewWillAppear() {
  ViewController::viewWillAppear();
  /* Le constructeur de Timer n'initialise pas son pointeur "suivant" :
   * il contient n'importe quoi. On le remet a nullptr avant d'ajouter
   * le timer a la fin de la liste, sinon le systeme suit un pointeur
   * invalide et plante dans Timer::tick(). */
  setNext(nullptr);
  AppsContainer::sharedAppsContainer()->addTimer(this);
  fire();                               // fil ou écran d'attente dès l'ouverture
}

void ChatController::viewDidDisappear() {
  // Indispensable : a la sortie, le controleur est detruit.
  // Un timer oublie dans la liste ferait planter la calculatrice.
  AppsContainer::sharedAppsContainer()->removeTimer(this);
  ViewController::viewDidDisappear();
}

/* ---------- Reception ---------- */

/* Sans nouveau message ni changement d'état, rien n'est redessiné. */
bool ChatController::fire() {
  // Le bon fil d'abord : les messages qui arrivent y vont
  bool switched = followPeer();
  bool newMessages = pollIncoming() || switched;
  newMessages = pollFailures() || newMessages;
  if (newMessages) {
    m_view.reloadHistory();
  }
  Connection connection = m_transport->connection();
  // Rien à lire et pas encore de module : l'écran d'attente commun
  bool disconnected = connection == Connection::Disconnected;
  m_waiting.setLinkState(!disconnected);
  m_waiting.tick(Ion::Timing::millis());
  m_frame.setWaiting(disconnected && m_state.count == 0);
  bool statusChanged = connection != m_state.connection;
  if (statusChanged) {                   // la connexion a change d'etat
    m_state.connection = connection;
    m_view.reloadStatus();
    if (m_state.count == 0) {
      m_view.reloadHistory();            // le texte du fil vide en dépend
    }
  }
  return newMessages || statusChanged;
}

bool ChatController::pollIncoming() {
  bool received = false;
  char buffer[k_maxLength + 1];
  while (m_transport->receive(buffer, sizeof(buffer))) {
    addMessage(buffer, Kind::Received);
    received = true;
    if (m_state.scroll > 0) {
      /* Discussion ouverte mais le fil est remonté : le message n'est pas à
       * l'écran, un bandeau l'annonce (sinon, pas de notification) */
      announceHidden(buffer);
    }
  }
  return received;
}

void ChatController::announceHidden(const char * text) {
  static uint16_t s_serial = 0;      // identifiants locaux, distincts de ceux du Pi
  s_serial++;
  const uint8_t id[Link::k_noticeIdSize] = {'D', 'i', static_cast<uint8_t>(s_serial >> 8),
                                            static_cast<uint8_t>(s_serial & 0xFF)};
  char line[Link::k_noticeTextSize];
  const char * peer = m_transport->peerName();
  strlcpy(line, peer[0] != 0 ? peer : "Module NUM", sizeof(line));
  strlcat(line, " : ", sizeof(line));
  strlcat(line, text, sizeof(line));
  Link::PostNotice(id, static_cast<uint8_t>(Link::NoticeKind::Message), line, strlen(line),
                   Ion::Timing::millis());
}

/* Messages envoyes mais jamais confirmes (3 renvois sans reponse, ou
 * liaison coupee) : on l'ecrit dans le fil, a l'endroit ou on l'apprend. */
bool ChatController::pollFailures() {
  int failed = m_transport->takeFailedCount();
  if (failed <= 0) {
    return false;
  }
  char text[k_maxLength + 1];
  if (failed == 1) {
    strlcpy(text, "Message non remis", sizeof(text));
  } else {
    // Pas de printf sur la calculatrice : on compose le nombre a la main
    char digits[4];
    int n = failed > 99 ? 99 : failed;
    int length = 0;
    if (n >= 10) { digits[length++] = '0' + n / 10; }
    digits[length++] = '0' + n % 10;
    digits[length] = 0;
    strlcpy(text, digits, sizeof(text));
    strlcat(text, " messages non remis", sizeof(text));
  }
  addMessage(text, Kind::Notice);
  return true;
}

void ChatController::addMessage(const char * text, Kind kind) {
  if (m_state.count == k_maxMessages) {
    for (int i = 1; i < k_maxMessages; i++) {
      m_state.history[i - 1] = m_state.history[i];
    }
    m_state.count--;
  }
  m_state.history[m_state.count].kind = kind;
  strlcpy(m_state.history[m_state.count].text, text, sizeof(m_state.history[0].text));
  Utf8::composeFrench(m_state.history[m_state.count].text);
  if (m_conversation < 0) {
    m_conversation = m_conversations->select(m_transport->peerName()[0] != 0 ? m_transport->peerName() : "Module NUM");
  }
  m_conversations->append(m_conversation, kind, m_state.history[m_state.count].text);
  m_state.count++;
  // Si on a remonte dans le fil, on reste sur les memes messages
  if (m_state.scroll > 0 && m_state.scroll < m_state.count - 1) {
    m_state.scroll++;
  }
}

/* ---------- Clavier ---------- */

bool ChatController::handleEvent(Ion::Events::Event event) {
  if (event == Ion::Events::LinkData) {
    // Trames arrivées ou parties en USB : on n'attend pas le minuteur
    fire();
    return true;
  }
  const char * banner = m_state.banner;
  m_state.banner = nullptr;           // le bandeau disparait a la touche suivante
  if (banner != nullptr) {
    m_view.reloadHistory();
  }
  int count = m_state.count;
  int scroll = m_state.scroll;
  Connection connection = m_state.connection;
  if (event == Ion::Events::EXE || event == Ion::Events::OK) {
    send();
  } else if (event == Ion::Events::Backspace) {
    deleteBeforeCursor();
  } else if (event == Ion::Events::Clear) {          // Shift + effacer
    m_state.input[0] = 0;
    m_state.inputBytes = m_state.cursor = m_state.inputFirst = 0;
  } else if (event == Ion::Events::Left) {
    if (m_state.cursor > 0) { m_state.cursor--; }
  } else if (event == Ion::Events::Right) {
    if (m_state.cursor < Utf8::glyphCount(m_state.input)) { m_state.cursor++; }
  } else if (event == Ion::Events::Up) {             // remonter dans le fil
    if (m_state.scroll < m_state.count - 1) { m_state.scroll++; }
  } else if (event == Ion::Events::Down) {           // redescendre
    if (m_state.scroll > 0) { m_state.scroll--; }
  } else if (event.hasText()) {
    insertText(event.text());
  } else {
    return false;   // Back, Home... : le systeme s'en occupe
  }
  updateInputScroll();
  // Ne redessiner que ce qui a changé
  if (m_state.count != count || m_state.scroll != scroll || m_state.banner != nullptr) {
    m_view.reloadHistory();
  }
  if (m_state.connection != connection) {
    m_view.reloadStatus();
  }
  if (event != Ion::Events::Up && event != Ion::Events::Down) {
    m_view.reloadInput();
  }
  return true;
}

void ChatController::send() {
  if (m_state.inputBytes == 0) { return; }
  if (m_transport->send(m_state.input)) {
    addMessage(m_state.input, Kind::Sent);
    m_state.scroll = 0;                 // on revient en bas du fil
    m_state.input[0] = 0;
    m_state.inputBytes = m_state.cursor = m_state.inputFirst = 0;
    return;
  }
  // Envoi impossible : le texte reste dans la saisie, on dit pourquoi
  m_state.connection = m_transport->connection();
  m_state.banner = m_state.connection != Connection::Disconnected
    ? "Envoi en cours, réessaie dans un instant"
    : "Pas de liaison : message non envoyé";
}

/* Insere text a la position du curseur. On ignore les caracteres de
 * controle (certaines touches, comme sin, produisent des caracteres
 * invisibles servant de "trous" dans l'application Calculs). */
void ChatController::insertText(const char * text) {
  char clean[16];
  int n = 0;
  for (const char * p = text; *p != 0 && n < 15; p++) {
    if (static_cast<unsigned char>(*p) >= 0x20) { clean[n++] = *p; }
  }
  clean[n] = 0;
  if (n == 0 || m_state.inputBytes + n > k_maxLength) { return; }

  char * at = const_cast<char *>(Utf8::glyphAt(m_state.input, m_state.cursor));
  // On decale la fin du texte pour faire de la place (\0 compris)
  memmove(at + n, at, strlen(at) + 1);
  memcpy(at, clean, n);
  m_state.inputBytes += n;
  m_state.cursor += Utf8::glyphCount(clean);
}

void ChatController::deleteBeforeCursor() {
  if (m_state.cursor == 0) { return; }
  char * start = const_cast<char *>(Utf8::glyphAt(m_state.input, m_state.cursor - 1));
  char * end = const_cast<char *>(Utf8::glyphAt(m_state.input, m_state.cursor));
  memmove(start, end, strlen(end) + 1);
  m_state.inputBytes -= static_cast<int>(end - start);
  m_state.cursor--;
}

void ChatController::updateInputScroll() {
  int slots = m_view.inputSlots();
  if (m_state.cursor < m_state.inputFirst) {
    m_state.inputFirst = m_state.cursor;               // curseur sorti a gauche
  } else if (m_state.cursor > m_state.inputFirst + slots - 1) {
    m_state.inputFirst = m_state.cursor - slots + 1;   // sorti a droite
  }
}

}
