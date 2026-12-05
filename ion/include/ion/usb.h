#ifndef ION_USB_H
#define ION_USB_H

namespace Ion {
namespace USB {

bool isPlugged();
bool isEnumerated(); // Speed-enumerated, to be accurate
void clearEnumerationInterrupt();

void DFU(bool exitWithKeyboard = true, void * data = nullptr);
void enable();
void disable();

/* Mode "Discussion" : la calculatrice se presente au PC comme un peripherique
 * USB a part (au lieu du mode DFU) et echange des messages texte par des
 * requetes de controle "vendeur". */
namespace Chat {
/* La memoire du peripherique USB (environ 3,5 Ko) est fournie par
 * l'application : elle n'occupe ainsi de la RAM que pendant son execution. */
constexpr unsigned int k_storageSize = 4096;
void start(void * storage, unsigned int storageSize); // passe en mode Discussion
void stop();                  // revient au comportement normal (DFU)
bool isActive();
void poll(int durationMs);    // traite les requetes USB pendant durationMs
bool hostIsConnected();       // le programme du PC nous parle-t-il ?
bool send(const char * text); // met un message en attente pour le PC
bool receive(char * buffer, unsigned int bufferSize); // message venu du PC
}

}
}

#endif
