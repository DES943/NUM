# NUM sans fil : calculatrice ↔ Pi ↔ Mac

But : rendre le module mobile. La calculatrice reste branchée au Pi en
USB ; le Pi parle sans fil au Mac, plus tard à un autre Pi (calculatrice à
calculatrice) et à Internet (météo, puis d'autres services).

Ce document décrit l'architecture choisie avant le code. L'état (ce qui
marche, ce qui reste) est en fin de document.

## 1. Rôles

```
calculatrice ──USB──► Pi Zero 2 WH ──Wi-Fi (TCP chiffré)──► Mac
 (inchangée)          relais de trames                     pi-sim « pair »
                      + services locaux                    (Discussion, fichiers, banc)
                        (vidéo, précalcul)
```

- **Calculatrice** : ne change pas de protocole. Elle voit un hôte NUM Link
  (HELLO, canaux 0 à 3), qu'il soit le Pi ou le Mac à travers le Pi.
- **Pi** : relais. Il découpe en trames le flux qui vient du pair et les
  donne à l'USB, et renvoie au pair tel quel ce que la calculatrice écrit.
  Il ne regarde ni ne modifie les messages. Sans pair connecté, la
  calculatrice est servie par le Pi lui-même (bibliothèque vidéo,
  précalcul) : c'est le service `num-link` habituel.
- **Pair distant** (Mac, plus tard un autre Pi) : il fait tourner la
  session NUM Link côté hôte, exactement comme `pisim usb` le fait en USB.
  Tous les outils de pi-sim marchent donc à travers le Pi sans changement :
  console de discussion, `send`/`get`/`ls`/`rm`, `bench`.

Pourquoi relayer les **trames** plutôt que les messages : la calculatrice
garde une seule session, de bout en bout avec le Mac. Le canal fiable, les
accusés et le banc mesurent le vrai chemin. Le Pi n'a pas besoin de
connaître chaque service, et un service ajouté plus tard (requête Internet,
§7) passe sans toucher au relais.

### Qui a la calculatrice

| Situation | La calculatrice parle à |
|---|---|
| aucun pair connecté | Pi (session locale : vidéo, précalcul) |
| un pair authentifié se connecte | le pair : la session locale du Pi s’efface sans BYE (un BYE fait couper la socket au simulateur et vider le tampon USB à la calculatrice), puis le HELLO du pair remet la session de la calculatrice à zéro |
| le pair part ou le Wi-Fi coupe (5 s sans nouvelles) | Pi : sa session locale renvoie un HELLO |
| la calculatrice est débranchée ou rebranchée | le pair l'apprend (événement « calculatrice présente / absente ») et renvoie lui-même son HELLO |

Un seul pair à la fois : un nouveau pair authentifié remplace l'ancien.
Pendant que le Mac a la calculatrice, l'app Vidéo attend : la bibliothèque
reste sur le Pi.

## 2. Transport Wi-Fi

- **TCP**, port 5560 sur le Pi (`--port-sans-fil`).
- **Découverte** : mDNS/Bonjour, service `_numlink._tcp`, nom `NUM-xxxx`
  (xxxx : fin de l'adresse MAC du Wi-Fi du Pi), TXT `id=` (identifiant du
  Pi, 16 octets en hex), `v=1`. Le Pi l'annonce avec `avahi-publish` (déjà
  sur Raspberry Pi OS) ou la bibliothèque `zeroconf` ; le Mac le cherche
  avec `zeroconf`. Sans mDNS (réseau qui le filtre) : `--pi ADRESSE[:PORT]`.
- **Reconnexion automatique** : le Mac réessaie toutes les 2 s, en
  cherchant de nouveau le Pi (son adresse a pu changer). Chaque bout envoie
  un PING chiffré après 1 s de silence ; 5 s sans rien reçu = liaison
  perdue. La session NUM Link reprend par un nouveau HELLO ; Discussion
  garde son historique.
- **Canaux** : ceux de NUM Link, inchangés (0 contrôle, 1 fiable, 2 normal,
  3 rapide), puisque les trames passent telles quelles. Le canal 3 garde sa
  règle « dernière valeur » : le Pi jette une trame du canal 3 quand 4
  attendent déjà l'USB.
- **Contre-pression** : chaque bout garde au plus 64 enregistrements reçus
  et pas encore traités ; au-delà, son fil de lecture attend et ne lit plus
  la socket, et TCP freine l'émetteur. Le Pi traite au plus 32
  enregistrements par tour de boucle, puis relit la calculatrice. Sans
  cela, un Mac qui envoie plus vite que l'USB remplissait la mémoire du Pi
  et la session expirait (banc, débit vers la calculatrice). Un envoi
  bloqué plus de 5 s (`SO_SNDTIMEO`) compte comme une coupure.
- **Wi-Fi du Pi** : économie d'énergie coupée (`wifi.powersave 2`), sinon
  le pilote `brcmfmac` ajoute jusqu'à 100 ms de latence par paquet.

### Format sur TCP

1. **Poignée de main** (en clair, chaque message préfixé de sa longueur u16) :
   - client : `NUMW`, version 1, mode (0 connexion, 1 appairage),
     identifiant (16 octets), clé Diffie-Hellman publique (256 octets),
     aléa (16), nom (UTF-8, 32 octets au plus) ;
   - Pi : `NUMW`, version, état (0 accepté, 1 pair inconnu, 2 appairage
     refusé, 3 trop d'essais), identifiant, clé publique, aléa, nom.
2. **Appairage** ou **authentification** (§4).
3. **Enregistrements chiffrés**, dans chaque sens : type u8, longueur u16,
   données chiffrées, étiquette 16 octets. Types : `0` octets NUM Link,
   `1` PING, `2` calculatrice présente, `3` calculatrice absente, `4` au
   revoir. Le numéro d'ordre n'est pas transmis : il est compté de chaque
   côté et entre dans l'étiquette, donc un enregistrement rejoué, retiré ou
   déplacé est refusé, et la liaison est coupée.

## 3. Transport Bluetooth : BLE plutôt que RFCOMM

| | BLE (GATT) | RFCOMM (port série) |
|---|---|---|
| macOS | CoreBluetooth, l'API maintenue ; `bleak` en Python sans réglage | IOBluetooth seulement (PyObjC), port `/dev/cu.*` créé pour les profils SPP, peu fiable depuis macOS 12 ; appairage dans Réglages système |
| Pi (BlueZ) | serveur GATT par D-Bus (`bless` ou `dbus-next`) | `rfcomm` / socket `AF_BLUETOOTH`, simple |
| Autre Pi | BlueZ des deux côtés | BlueZ des deux côtés |
| Débit attendu | 50 à 150 Ko/s (MTU 185 à 247 négocié par macOS, écriture sans réponse, intervalle 15 à 30 ms) | 80 à 200 Ko/s |
| Aller-retour attendu | 30 à 90 ms (un à trois intervalles de connexion) | 20 à 40 ms |

Choix : **BLE**. C'est ce que macOS permet vraiment aujourd'hui sans
bricolage. Le Mac est le central (`bleak`), le Pi le périphérique : un
service NUM Link avec deux caractéristiques, une écrite par le Mac
(écriture sans réponse) et une notifiée par le Pi. Les mêmes
enregistrements chiffrés que sur TCP y passent, découpés à la taille du MTU.
La sécurité ne dépend donc pas de l'appairage Bluetooth, qui sert seulement
à chiffrer le lien radio en plus. Le débit suffit pour Discussion et
Fichiers, pas pour la vidéo : elle reste servie par le Pi lui-même.

Réalisation (`pisim/ble.py`) :

- Service `4e554d00-6c69-6e6b-8000-00805f9b34fb` ; RX `4e554d01-…` (écrite
  par le Mac, écriture sans réponse) ; TX `4e554d02-…` (notifiée par le Pi).
  Le Pi s'annonce sous son nom `NUM-xxxx` avec l'UUID du service (31
  octets, ça tient).
- Chaque paquet GATT commence par un octet : `0x01` OUVRE (Mac → Pi,
  suivi de la taille u16 des notifications que le Mac accepte, MTU ATT −
  3 : le Pi n'a pas d'autre moyen de la connaître avec bless), `0x00`
  DONNÉES (la suite du flux), `0x02` FERME. Le flux transporte exactement
  ce qui passe sur TCP (poignée de main et enregistrements chiffrés).
  GATT livre dans l'ordre et sans perte sur une connexion : pas de numéro.
- Pi : `--sans-fil --bluetooth` (`ble.BlePeripheral`, bibliothèque
  `bless` sur BlueZ par D-Bus ; compte dans le groupe `bluetooth`), en plus
  du Wi-Fi : le premier pair qui se connecte prend la calculatrice. Mac :
  `pisim pair --bluetooth`, `--link ble` (`ble.connect_central`, `bleak`).
- Sur le Mac, la première fois, macOS demande l'autorisation Bluetooth pour
  le Terminal ; sans elle, CoreBluetooth ne répond pas et pisim le dit
  (« le Bluetooth du Mac ne répond pas… »).
- Une seule liaison à la fois ; un OUVRE oublie la précédente. Une
  connexion radio perdue ferme le tuyau des deux côtés et le Mac se
  reconnecte comme en Wi-Fi.

## 4. Sécurité

Objectifs : aucun pair inconnu ne se connecte ; l'appairage se fait par un
code à 4 chiffres affiché d'un côté et tapé de l'autre ; aucun secret dans
git.

- **Identités** : chaque machine tire un identifiant aléatoire de 16
  octets au premier lancement.
- **Appairage** (une fois par paire de machines) :
  1. `pisim pair` sur le Mac demande l'appairage. Le Pi tire un code à 4
     chiffres et l'**affiche sur la calculatrice** : un message dans
     Discussion (« Code d'appairage : 4821 »). Le Pi le garde en mémoire
     jusqu'à l'ouverture de Discussion si la demande est encore active. Le
     résultat de la demande est transmis lui aussi, même après réouverture.
  2. On tape le code sur le Mac.
  3. Les deux machines ont fait un échange Diffie-Hellman (groupe MODP
     2048 bits, RFC 3526). Le code est vérifié bit par bit en 14 tours
     d'engagements HMAC-SHA256 croisés (comme l'appairage Bluetooth par
     code). Un attaquant au milieu doit deviner chaque bit avant de le
     voir : il réussit une fois sur 16 384. Un attaquant qui écoute
     seulement n'apprend rien du code ni de la clé.
  4. Les deux machines gardent une **clé d'appairage** de 256 bits, tirée de
     l'échange.
  - 3 codes faux à la suite : appairage refusé pendant 5 minutes. Un code
    ne sert qu'une fois.
- **Connexions suivantes** : nouvel échange Diffie-Hellman, puis chaque
  côté prouve qu'il a la clé d'appairage (HMAC de toute la poignée de
  main). Un Pi refuse un identifiant inconnu, et un Mac refuse un Pi qu'il
  ne connaît pas. Les clés de session (HKDF-SHA256) changent à chaque
  connexion.
- **Chiffrement des enregistrements** : flux BLAKE2b en mode compteur, puis
  étiquette BLAKE2b avec clé (chiffrer puis authentifier). Tout vient de la
  bibliothèque standard de Python : rien à compiler sur le Pi ni dans la
  version portable.
- **Où sont les secrets** : `~/.config/num-link/sans-fil.json` sur le Pi et
  `~/.config/pisim/sans-fil.json` sur le Mac, en mode 600. Aucun secret
  n'est dans le dépôt. Le mot de passe du point d'accès de secours est tiré
  à l'installation dans `/etc/num-link/point-acces` (root, 600). Les mots
  de passe Wi-Fi restent dans NetworkManager (`/etc/NetworkManager/
  system-connections/`, root).
- **Oublier un pair** : `pisim sans-fil oublier NOM` sur chaque machine.

## 5. Mobilité : réseaux Wi-Fi et point d'accès de secours

- **Ajouter un réseau** (Raspberry Pi OS Bookworm : NetworkManager) :
  ```sh
  sudo nmcli device wifi connect "MonRéseau" password "motdepasse"
  ```
  ou `sudo nmtui`. NetworkManager garde chaque réseau et s'y reconnecte
  seul ; `nmcli connection show` les liste, `sudo nmcli connection modify
  "MonRéseau" connection.autoconnect-priority 10` choisit l'ordre. Le mot
  de passe n'est jamais dans le dépôt.
- **Point d'accès de secours** (`pi/num-wifi-secours.sh`, installé en
  `/usr/local/sbin/num-wifi-secours` avec `num-wifi-secours.service`) : au
  démarrage, si le Pi n'a rejoint aucun réseau connu en 45 s, il crée la
  connexion NetworkManager `NUM-secours` : réseau `NUM-xxxx` (4 derniers
  chiffres hexadécimaux de l'adresse MAC du Wi-Fi), WPA2, mode `shared`
  (le Pi donne les adresses). Le mot de passe est tiré au hasard par
  `install-pi.sh` dans `/etc/num-link/point-acces` (12 caractères, lisible
  par root seulement, jamais dans git) : `sudo cat
  /etc/num-link/point-acces`. Le Mac (ou un autre Pi) rejoint `NUM-xxxx` ;
  le Pi est en 10.42.0.1 et mDNS marche sur ce réseau.
  ```sh
  sudo num-wifi-secours etat      # ce qui est actif
  sudo num-wifi-secours marche    # point d'accès tout de suite
  sudo num-wifi-secours arret     # retour aux réseaux connus
  sudo systemctl disable num-wifi-secours   # plus de point d'accès au boot
  ```
  Le choix ne se fait qu'au démarrage : un réseau connu qui revient
  ensuite n'arrête pas le point d'accès (`arret`, ou redémarrer le Pi).

## 6. Pi à Pi (plus tard)

Un Pi peut être le pair d'un autre Pi : il fait tourner `pisim pair` à la
place du Mac. Pour relier deux calculatrices, il faudra un mode où chacun
des deux Pi garde sa session locale et transmet seulement les messages de
Discussion (port 1) et de Fichiers (port 2) à l'autre. Les deux sessions ne
peuvent pas être de bout en bout : chacune des deux calculatrices est un
« côté calculatrice ».

## 7. Préparation d'Internet : le service « requête » (non codé)

- **Port 5, canal 1** (fiable : réponses de quelques Ko). Ports 0 à 15 :
  services du système ; 5 est libre.
- **La calculatrice demande** : `0x01 REQUÊTE` id u8, service (texte court,
  par exemple `meteo`), puis paramètres `clé=valeur` séparés par `\0`
  (`ville=Paris`).
- **Le Pi répond** : `0x81 RÉPONSE` id u8, état u8 (0 bon, 1 service
  inconnu, 2 pas d'Internet, 3 erreur du site, 4 trop gros), puis un JSON
  réduit, UTF-8, sans espaces, 4 Ko au plus. Il est déjà mis en forme pour
  la calculatrice : peu de clés, nombres arrondis, textes courts, sans
  accents combinants.
  Exemple : `{"v":"Paris","t":[12,14,9],"c":"nuageux","h":"18:00"}`.
- **Où c'est fait** : sur le Pi, ou sur le pair distant quand il a la
  calculatrice. Les clés d'API restent sur la machine qui fait la requête,
  hors git.
- Première extension : la météo (TODO.md, « Extension météo »).

## 8. État

| | État |
|---|---|
| Canal sécurisé, appairage à 4 chiffres (`pisim/secure.py`) | fait, testé (`tests/test_secure.py`) |
| Relais du Pi (`--sans-fil` sur `usb`, `tcp`, `library` ; service num-link) | fait, testé en local (`tests/test_wireless.py`, et trois processus sur le Mac) |
| `pisim pair` (console : discussion, `/send`, `/get`, `/ls`, `/rm`), `--link wifi` pour `send`, `get`, `ls`, `rm`, `bench`… | fait |
| mDNS `_numlink._tcp` (avahi-publish ou zeroconf), `--pi` sinon | fait (vu sur le réseau local du Mac) |
| Reconnexion automatique | faite : coupure vue en 3 à 5 s, reprise dès que le Pi répond |
| Point d'accès de secours `NUM-xxxx` | écrit (`num-wifi-secours`), à essayer sur le vrai Pi |
| Essais sur le vrai Pi | à faire (commandes dans docs/pi.md §7) |
| Bluetooth (BLE) : `pisim/ble.py`, `--bluetooth` (Pi), `pair --bluetooth`, `--link ble` (Mac) | codé, testé sans radio (`tests/test_ble.py` : paquets ≤ MTU, appairage, discussion, fichier, perte radio et reconnexion) ; pas encore essayé en radio (un Mac ne se connecte pas à lui-même, et le scan CoreBluetooth demande l'autorisation Bluetooth du Terminal) |
| Calculatrice | aucun changement : pas de reflash |

## 9. Mesures

**Mac seul, 12 décembre 2026** : simulateur (Discussion) ↔ `pisim tcp
--sans-fil` (le « Pi ») ↔ `pisim bench --link wifi --pi 127.0.0.1:5560`,
trois processus sur le Mac, en local (pas de radio). Comparé au
même banc sans relais (`bench --link tcp`).

| Mesure | Direct (TCP) | Par le relais chiffré |
|---|---|---|
| Aller-retour PING/PONG | 8,6 ms (max 19,9) | 8,6 ms (min 4,9, max 14,0) |
| Débit Mac → calculatrice (canal 3) | 110 Mo/s | 4,5 Mo/s, 0 perte |
| Débit calculatrice → Mac (canal 3) | — | 30 Mo/s |
| Fichier 32 Ko (canal 1), envoi / lecture | — | 208 / 152 Ko/s |
| Canal 3 en écho, 100 trames/s | — | 8,5 ms, 0 perte ; pendant des transferts : 8,3 ms, 0 perte |
| CPU / mémoire du Mac | — | 21 % en moyenne, 18 Mo |

L'aller-retour est celui du simulateur (il traite la liaison toutes les
8 ms) : le relais n'y ajoute presque rien. Le débit Mac → calculatrice
est borné par le chiffrement en Python et la contre-pression, bien
au-dessus de l'USB réel (608 Ko/s). Coupure (Pi suspendu) : session perdue
au bout de 3 s, liaison au bout de 5 s ; reconnexion dès la reprise.

**Bluetooth** : à mesurer sur le vrai Pi (docs/pi.md §7). Attendu
(§3) : 30 à 90 ms d'aller-retour, 50 à 150 Ko/s. Le banc (`pisim bench
--link ble`) donne les deux ; son test de débit vers la calculatrice ne
dépassera pas le Bluetooth.

**Vrai Pi** : à mesurer (docs/pi.md §7). Attendu : 5 à 20 ms d'aller-retour
en plus du Wi-Fi (économie d'énergie coupée), débit borné par l'USB
(environ 600 Ko/s) ou par le Wi-Fi 2,4 GHz du Pi Zero 2 W (1 à 3 Mo/s).
