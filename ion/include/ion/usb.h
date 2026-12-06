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

/* NUM Link (docs/protocole.md, §6) : pendant qu'une application ouvre la
 * liaison, la calculatrice quitte le mode DFU et se présente au PC (ou au
 * module) comme un périphérique à part. Les trames passent par des requêtes
 * de contrôle « vendeur » sur l'endpoint 0 ; Ion ne fait que transporter des
 * octets, le protocole est dans apps/shared/link. */
namespace Link {
/* La mémoire du périphérique USB est fournie par l'application : elle
 * n'occupe de la RAM que pendant son exécution. */
constexpr unsigned int k_storageSize = 7680;
constexpr unsigned int k_bufferSize = 2048;   // par sens
void start(void * storage, unsigned int storageSize);
void stop();                  // retour au comportement normal (DFU)
bool isActive();
/* Traite les requêtes USB en attente, sans bloquer : sans requête, un seul
 * passage dans la pile ; sinon on continue tant que le PC en enchaîne (4 ms
 * au plus). Appelé toutes les millisecondes par la boucle d'événements tant
 * que le lien est actif. Renvoie true si des octets sont arrivés ou partis
 * (la boucle d'événements émet alors Ion::Events::LinkData). */
bool service();
/* Un seul passage dans la pile USB (quelques microsecondes), sans jamais
 * attendre : pour Ion::Display::waitForVBlank, qui boucle assez vite pour
 * enchaîner les passages et ne doit pas commencer à dessiner en retard. */
void pollOnce();
/* true si un service() ou un pollOnce() a vu de l'activité depuis le dernier appel (y compris
 * ceux faits pendant l'attente de l'écran, Ion::Display::waitForVBlank). */
bool takeActivity();
/* true si le dernier service() a trouvé des requêtes : l'hôte envoie, la
 * boucle d'événements revient alors le servir sans faire de pause. */
bool hostIsBusy();
/* Compteurs cumulés depuis start(), pour le banc de mesure : requêtes
 * ÉCRIRE/LIRE/ÉTAT reçues, passages de service() qui ont trouvé des
 * requêtes, temps passé dans ces passages (ms), et attentes de l'écran
 * (Ion::Display::waitForVBlank, donc images dessinées) avec leur durée
 * totale (ms). */
struct Statistics {
  unsigned int requests;
  unsigned int busyServices;
  unsigned int busyMs;
  unsigned int displayWaits;
  unsigned int displayWaitMs;
};
Statistics statistics();
// Appelé par Ion::Display::waitForVBlank pendant la liaison
void countDisplayWait(unsigned int ms);
bool hostIsConnected();       // le PC a fait une requête depuis moins de 2 s
// Tout ou rien : false s'il n'y a pas la place
bool write(const unsigned char * data, unsigned int length);
// Place libre pour write (0 si le PC n'est pas là)
unsigned int writeSpace();
// Octets reçus du PC, 0 s'il n'y a rien
unsigned int read(unsigned char * buffer, unsigned int bufferSize);
void flush();                 // vide les deux tampons
}

}
}

#endif
