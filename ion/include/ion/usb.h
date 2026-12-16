#ifndef ION_USB_H
#define ION_USB_H

namespace Ion {
namespace USB {

bool isPlugged();
bool isEnumerated(); // Speed-enumerated, to be accurate
void clearEnumerationInterrupt();

void DFU(bool exitWithKeyboard = true, void * data = nullptr);
/* NUM : mise à jour pilotée par le module (Labo > Outils > Mise à jour).
 * data de DFU() pointe alors sur un UpdateInfo ; nullptr : flash à la main
 * (webDFU), sans barre de progression. */
struct UpdateInfo {
  unsigned int expectedSize;    // taille annoncée de l'image, en octets
};
/* Vrai une seule fois, au démarrage qui suit une mise à jour faite par le
 * module : le DFU de NUM a relancé le nouveau NUM sans repasser par le
 * bootloader (docs/demarrage.md). Faux sur le simulateur, sauf
 * NUM_MAJ_FAITE=1 (captures). */
bool takeUpdateBootFlag();
/* Le mot est au-dessus de la pile du slot (pile initiale 0x2003FFF8, voir
 * bootloader.A.ld) : ni start() ni la pile n'y touchent. */
constexpr unsigned int k_updateBootFlagAddress = 0x2003FFF8;
constexpr unsigned int k_updateBootFlagMagic = 0x4E554D55;   // « NUMU »
void enable();
void disable();

/* NUM Link (docs/protocole.md, §6) : pendant qu'une application ouvre la
 * liaison, la calculatrice quitte le mode DFU et se présente au PC (ou au
 * module) comme un périphérique à part. Les trames passent par deux
 * endpoints bulk (v2), ou par des requêtes de contrôle « vendeur » sur
 * l'endpoint 0 (v1, en secours) ; Ion ne fait que transporter des octets, le
 * protocole est dans apps/shared/link. */
namespace Link {
/* La mémoire du périphérique USB est fournie par l'application : elle
 * n'occupe de la RAM que pendant son exécution. */
constexpr unsigned int k_storageSize = 35840;
/* Réception : de quoi tenir pendant que l'application dessine (une attente
 * de l'écran dure jusqu'à 16 ms ; à 1 Mo/s, il en arrive 16 Ko). Avec 4 Ko,
 * le débit Pi -> calculatrice plafonnait à 4 Ko par passage de
 * l'application (~200 Ko/s). Émission : deux transferts IN de 4 Ko. */
constexpr unsigned int k_fromHostBufferSize = 24576;
constexpr unsigned int k_toHostBufferSize = 8192;
void start(void * storage, unsigned int storageSize);
void stop();                  // retour au comportement normal (DFU)
bool isActive();
/* Appelé toutes les millisecondes par la boucle d'événements tant que le
 * lien est actif. Sur la calculatrice, la pile USB est servie par son
 * interruption : service() ne fait que suivre le câble et l'activité. (Sans
 * l'interruption : traite les requêtes en attente, sans bloquer, tant que le
 * PC en enchaîne, 4 ms au plus.) Renvoie true si des octets sont arrivés ou
 * partis (la boucle d'événements émet alors Ion::Events::LinkData). */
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
 * ÉCRIRE/LIRE/ÉTAT reçues et paquets bulk reçus, interruptions USB servies
 * (sans l'interruption : passages de service() qui ont trouvé des
 * requêtes), temps passé à servir l'USB (ms), et attentes de l'écran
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
// Octets écrits que le PC n'a pas encore reçus
unsigned int pendingBytes();
// Octets reçus du PC, 0 s'il n'y a rien
unsigned int read(unsigned char * buffer, unsigned int bufferSize);
void flush();                 // vide les deux tampons
}

}
}

#endif
