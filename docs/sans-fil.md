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
| un pair authentifié se connecte | le pair : le Pi envoie BYE au nom de sa session locale, puis le pair envoie son HELLO |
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

## 4. Sécurité

Objectifs : aucun pair inconnu ne se connecte ; l'appairage se fait par un
code à 4 chiffres affiché d'un côté et tapé de l'autre ; aucun secret dans
git.

- **Identités** : chaque machine tire un identifiant aléatoire de 16
  octets au premier lancement.
- **Appairage** (une fois par paire de machines) :
  1. `pisim pair` sur le Mac demande l'appairage. Le Pi tire un code à 4
     chiffres et l'**affiche sur la calculatrice** : un message dans
     Discussion (« Code d'appairage : 4821 »), et dans son journal. Seul
     celui qui tient la calculatrice le lit.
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
- **Point d'accès de secours** : 45 s après le démarrage, si le Pi n'est
  connecté à aucun réseau connu, `num-wifi-secours.service` crée le point
  d'accès `NUM-xxxx` (WPA2, mot de passe de `/etc/num-link/point-acces`) :
  ```sh
  nmcli device wifi hotspot ifname wlan0 con-name NUM-secours ssid NUM-xxxx password …
  ```
  Le Mac (ou un autre Pi) le rejoint ; le Pi est en 10.42.0.1 et mDNS
  marche sur ce réseau. Pour revenir à un réseau connu : `sudo nmcli
  connection down NUM-secours`, ou redémarrer le Pi à portée du réseau.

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

Voir TODO.md (P13) pour le détail. Mesures : §9.

## 9. Mesures

À compléter après les essais (Mac seul, puis le vrai Pi).
