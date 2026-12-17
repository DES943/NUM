# Protocole NUM Link (v1) — calculatrice ↔ Pi

Statut : **validé** (décisions au §11). Mis en œuvre par étapes : canaux 0 et 2,
en TCP (simulateur) et en USB par l'endpoint 0 (calculatrice), côté
calculatrice et côté `pi-sim`. Canaux 1 et 3 à venir.

Ce document décrit le protocole qui relie la calculatrice (NUM, slot A) à un
module « Pi » : d'abord le programme `pi-sim` sur un ordinateur, plus tard un
Raspberry Pi Zero 2 WH. Un seul lien physique porte trois canaux de qualité
de service différente :

| Canal | Nom | Usage | Garantie |
|---|---|---|---|
| 1 | **fiable** | fichiers, scripts | tout arrive, dans l'ordre, ou erreur explicite |
| 2 | **normal** | chat | chaque message est confirmé ; échec signalé après quelques essais |
| 3 | **rapide** | jeux, streaming | aucune confirmation ; une trame perdue ou périmée est abandonnée |

Le canal 0 sert au contrôle de la session (poignée de main, présence).

---

## 1. Point de départ : le transport actuel du Chat

### 1.1 Côté application (`apps/chat/`)

- `Chat::Transport` (`transport.h`) a trois méthodes : `isConnected()`,
  `send(const char *)` et `receive(char *, size_t)`. L'unité échangée est une
  **chaîne C**, sans type ni numéro.
- `ChatController` appelle `receive` toutes les 300 ms (minuteur Escher).
- Trois implémentations, choisies à la compilation (`apps/chat/Makefile`) :
  - `UsbTransport` (calculatrice) : simple adaptateur vers `Ion::USB::Chat`.
  - `TcpTransport` (simulateur, **Linux seulement** d'après le Makefile) :
    pair symétrique — il tente de se connecter à `CHAT_HOST:CHAT_PORT`
    (défaut `127.0.0.1:5555`), sinon il écoute. Messages délimités par `'\n'`.
  - `LoopbackTransport` (simulateur macOS, faute de TCP) : renvoie
    `Echo: …`.

### 1.2 Côté Ion (`ion/src/device/shared/usb/chat*.cpp`)

- `Ion::USB::Chat::start()` coupe le DFU et construit un `ChatDevice`
  (VID `0x0483`, PID `0xC4A7`, interface de classe `0xFF`, **aucun endpoint
  en plus de l'endpoint 0**) dans 4 Ko fournis par l'application. Un
  descripteur Microsoft OS fait installer WinUSB automatiquement sous Windows.
- Tout passe par des **requêtes de contrôle « vendeur »** :
  - `0x60` (OUT, PC → calculatrice) : un message ;
  - `0x61` (IN, calculatrice → PC) : le plus ancien message en attente, ou
    une réponse vide.
- Deux files `MessageQueue` de **4 messages de 128 octets** (`\0` compris),
  une par sens.
- Le PC est « présent » s'il a fait une requête depuis moins de 2 s.
- La pile USB n'a pas d'interruption : la calculatrice ne répond que pendant
  `poll(ms)`. `UsbTransport` appelle `poll(30)` toutes les 300 ms, et
  `poll(10)` à chaque envoi.

### 1.3 Limites à corriger

1. **Pertes silencieuses.** Si la file `fromHost` est pleine,
   `wholeDataReceivedCallback` ignore l'échec de `push` : le PC croit le
   message livré. Côté calculatrice, `send` renvoie `false` mais rien ne dit
   au PC qu'un message a été refusé.
2. **Aucun type, aucun numéro, aucune confirmation** : impossible de
   distinguer un fichier d'un message, de détecter un doublon ou de reprendre
   après une coupure.
3. **Troncature** à 127 octets côté USB, 120 côté application.
4. **Débit et latence bornés par le service USB** : la calculatrice écoute
   30 ms toutes les 300 ms (10 % du temps). Une requête qui tombe hors de
   cette fenêtre attend jusqu'à 270 ms (le contrôleur USB renvoie NAK, l'hôte
   réessaie). Au mieux un message de 127 octets par passage, soit de l'ordre
   de **0,5 Ko/s** : trop peu pour des fichiers, beaucoup trop pour des jeux.
5. **Deux formats différents** : texte + `'\n'` en TCP, un message par
   requête en USB. `pi-sim` devrait gérer deux protocoles.
6. **Pas de TCP sur le simulateur macOS** (restriction du Makefile ; le code
   est POSIX et compilerait sur macOS).

Ce qui est bon et qu'on garde : la mémoire du périphérique fournie par
l'application, l'installation WinUSB automatique, le retour au DFU à la
sortie, et l'idée d'un `Transport` abstrait.

---

## 2. Architecture en couches

```
 Calculatrice                                   pi-sim / Pi
 ┌───────────────────────────┐                ┌───────────────────────────┐
 │ Apps : Chat, fichiers,    │                │ Apps : chat console,      │
 │ jeux, module Python…      │                │ envoi de fichiers, bench… │
 ├───────────────────────────┤                ├───────────────────────────┤
 │ Canaux 0 1 2 3  (§5)      │  ◄── même ──►  │ Canaux 0 1 2 3            │
 │ Trames          (§4)      │      format    │ Trames                    │
 ├───────────────────────────┤                ├───────────────────────────┤
 │ Liaison : octets bruts    │                │ Liaison : octets bruts    │
 │  USB EP0 (§6) | TCP (§7)  │◄── câble/TCP ─►│  pyusb (§6) | socket (§7) │
 └───────────────────────────┘                └───────────────────────────┘
```

- **Liaison** : ne fait que transporter des octets (lots de trames entières
  en USB, flux en TCP). C'est la seule partie qui change selon la plateforme.
- **Trames** : un format unique, identique partout (§4).
- **Canaux** : la logique de fiabilité, identique des deux côtés (§5).
- **Ports** : à l'intérieur d'un canal, un octet `port` désigne l'application
  destinataire (chat, fichiers, jeu…). Le canal dit *comment* livrer, le port
  dit *à qui*.

Conséquence : `pi-sim` a un seul moteur de protocole et deux petits
adaptateurs de liaison (TCP, USB) ; le futur Pi réutilise l'adaptateur USB.

---

## 3. Conventions

- Entiers en **petit-boutiste** (little-endian).
- Texte en **UTF-8, forme NFC** (lettres précomposées : `é` = `C3 A9`). La
  calculatrice compose déjà les accents dans le Chat (`Utf8::composeFrench`) ;
  elle décompose si besoin pour l'affichage.
- Numéros de séquence sur 8 bits, comparés **modulo 256** : `a` est « avant »
  `b` si `(b - a) mod 256` est entre 1 et 127.
- **Chaque canal a sa propre numérotation, dans chaque sens.** Les canaux 1, 2
  et 3 ont chacun leur compteur d'émission, qui part de 0 à l'ouverture de la
  session et après un `RESET` de ce canal ; un `ACK` du canal 2 ne parle que
  des trames du canal 2. Les deux sens sont indépendants. Le canal 0 ne
  numérote pas (`seq` = 0).
- « MTU » : taille maximale de la charge utile d'une trame, négociée (§5.1).

---

## 4. Format d'une trame

```
 0      1      2      3      4      5      6      7      8      9      10 …         n-2   n-1
┌──────┬──────┬──────┬──────┬──────┬──────┬──────┬──────┬─────────────┬────────────┬───────────┐
│ 'N'  │ 'M'  │ ver  │canal │ type │flags │ port │ seq  │ longueur L  │ charge (L) │ CRC-16    │
│ 0x4E │ 0x4D │ 0x01 │      │      │      │      │      │ u16         │            │ u16       │
└──────┴──────┴──────┴──────┴──────┴──────┴──────┴──────┴─────────────┴────────────┴───────────┘
```

| Champ | Taille | Rôle |
|---|---|---|
| magique | 2 | `4E 4D` (« NM ») : début de trame, sert à se resynchroniser en TCP |
| `ver` | 1 | version du format, `1` |
| `canal` | 1 | `0` contrôle, `1` fiable, `2` normal, `3` rapide |
| `type` | 1 | voir ci-dessous |
| `flags` | 1 | bit 0 `FIRST`, bit 1 `LAST` (découpage), autres bits à 0 |
| `port` | 1 | application destinataire (§8) |
| `seq` | 1 | numéro de séquence (`DATA`) ou prochain numéro attendu (`ACK`) |
| `L` | 2 | longueur de la charge utile, 0 ≤ L ≤ MTU |
| charge | L | données |
| CRC | 2 | CRC-16/CCITT-FALSE (poly `0x1021`, init `0xFFFF`, sans réflexion, sans XOR final) sur **tous les octets précédents**, magique compris |

En-tête 10 octets + CRC 2 octets = **12 octets** de surcoût par trame.

Le CRC n'est pas indispensable sur USB (le bus a le sien) ni sur TCP, mais il
coûte peu, attrape les bogues d'implémentation et resservira si le Pi passe un
jour par une liaison série. Une trame dont le CRC est faux est **ignorée** ;
la fiabilité du canal 1 et 2 s'occupe de la renvoyer.

### Types

| Type | Valeur | Canaux | Rôle |
|---|---|---|---|
| `DATA` | `0x01` | 1, 2, 3 | données |
| `ACK` | `0x02` | 1, 2 | accusé de réception (§5.2, §5.3) |
| `HELLO` | `0x10` | 0 | ouverture de session |
| `HELLO_ACK` | `0x11` | 0 | réponse à `HELLO` |
| `PING` | `0x12` | 0 | présence |
| `PONG` | `0x13` | 0 | réponse à `PING` |
| `RESET` | `0x14` | 0 | réinitialise un canal (charge : numéro du canal) |
| `ERROR` | `0x15` | 0 | erreur (charge : code u8 + texte facultatif) |
| `BYE` | `0x16` | 0 | fermeture propre |
| `PAIRING_NOTICE` | `0x17` | 0 | avis d'appairage envoyé par le relais Pi |
| `PAIRING_NOTICE_ACK` | `0x18` | 0 | réception de l'avis confirmée par Discussion |
| `MODULE` | `0x19` | 0 | nom du module et état de ses connexions, Pi → calculatrice (§5.1) |
| `MODULE_ACK` | `0x1A` | 0 | réception de `MODULE` confirmée |
| `NOTIFY` | `0x1B` | 0 | notification pour le Labo, Pi → calculatrice |
| `NOTIFY_ACK` | `0x1C` | 0 | réception de `NOTIFY` confirmée (charge : identifiant, 4 octets) |

Une trame de type inconnu est ignorée (compatibilité future).

---

## 5. Canaux

### 5.0 Priorités d'émission

Quand plusieurs trames attendent, l'émetteur choisit dans cet ordre :
**contrôle (0) > normal (2) > rapide (3) > fiable (1)**.

Pour qu'un transfert de fichier ne soit jamais bloqué par un jeu, le canal 1
a droit à **au moins une trame sur quatre** quand il a des données en
attente. Les `ACK` partent toujours en priorité contrôle.

**Mise en œuvre.**
- Calculatrice : le contrôle, les `ACK` et le canal 2 sont écrits tout de
  suite dans le tampon d'émission (USB : 2048 octets). Les canaux 1 et 3
  n'écrivent une trame que s'il reste ensuite au moins **320 octets** libres
  (`Session::k_priorityReserve`, `ByteLink::writeSpace()`) : un message du
  chat et quelques `ACK` passent toujours, même pendant un transfert ou un
  flux.
- `pi-sim` en USB : les trames attendent dans une file par canal
  (`FrameQueue`, `link_usb.py`), servies dans l'ordre ci-dessus avec la règle
  « une sur quatre » ; chaque lot écrit respecte la place libre annoncée par
  la calculatrice. En TCP, tout part tout de suite.

### 5.1 Canal 0 — contrôle et session

**Ouverture.** Le Pi (ou `pi-sim`) envoie `HELLO` dès que la liaison est
établie ; la calculatrice répond `HELLO_ACK`. Charge utile des deux :

| Octets | Champ |
|---|---|
| 1 | version du protocole (`1`) |
| 1 | rôle : `1` calculatrice, `2` Pi |
| 2 | MTU maximal accepté en réception |
| 1 | fenêtre du canal 1 acceptée en réception (1 à 24 ; chaque côté émet avec le plus petit des deux : 4 en USB direct, 24 proposé par pi-sim en Wi-Fi et en Bluetooth, docs/sans-fil.md §2) |
| 2 | capacités (bits : 0 fichiers, 1 chat, 2 rapide, 3 Python, 4 relais Pi local, 5 avis d'appairage, 6 `MODULE` compris, 7 `NOTIFY` compris, 8 chat reçu en arrière-plan : l'app range le port 1 pour Discussion, 9 fichiers reçus en arrière-plan : l'app a le service fichiers ; 8 et 9 seulement dans le HELLO d'une app NUM autre que Discussion, `docs/sans-fil.md`) |
| 1 + n | nom lisible (longueur puis UTF-8, ≤ 32 octets), ex. `NUM 1.1` |

Valeurs effectives : MTU = minimum des deux, fenêtre = minimum des deux.
Valeurs proposées : calculatrice MTU **2036** (depuis le point 2 des
performances, 512 avant), fenêtre **4**.

**MTU de réception (NUM).** Le champ MTU dit ce que *reçoit* celui qui
envoie le HELLO. La calculatrice annonce 2036 octets (une trame entière
fait alors 2048 octets, un ÉCRIRE `0x70`, §6.2) mais n'émet jamais plus de
512 : ses tampons d'émission (fenêtre du canal 1) restent à 512.
`pi-sim` annonce 2036 sur les liaisons directes (USB, TCP ; `PISIM_MTU=512`
pour comparer) et 512 en Wi-Fi et en Bluetooth (un ancien relais rejette
les trames plus longues). Compatibilité : avec une ancienne calculatrice ou
un ancien `pi-sim` (512), le minimum reste 512 et rien ne change. Le
décodeur de la calculatrice accepte 2036 octets ; il garde un indice de
début au lieu de décaler son tampon à chaque trame.

**Règles.**
- Avant la poignée de main, toute trame autre que `HELLO`/`HELLO_ACK` est
  ignorée.
- Un `HELLO` reçu en pleine session signifie que l'autre côté a redémarré :
  on réinitialise **tous** les canaux (files vidées, numéros à 0, transferts
  en cours annulés et signalés en erreur aux applications), puis on répond.
- **Présence** : sans aucune trame reçue depuis 1 s, on envoie `PING` ; sans
  aucune trame depuis **3 s**, la session est considérée perdue (même effet
  qu'un `HELLO` : tout est réinitialisé, l'application affiche « déconnecté »).
- `BYE` : fermeture volontaire (sortie de l'application côté calculatrice,
  arrêt de `pi-sim`). L'autre côté réinitialise sans attendre les 3 s.
  Le relais intercepte le `BYE` du pair sans fil et reprend la session USB.

Le relais annonce la capacité 4 dans son propre `HELLO`. Discussion
annonce la capacité 5 et reçoit du Pi des `PAIRING_NOTICE` composés d'un
identifiant de 4 octets suivi du texte UTF-8. Discussion confirme en
renvoyant cet identifiant dans `PAIRING_NOTICE_ACK` et garde le dernier
identifiant affiché pour éviter un doublon en cas de retransmission. Ces
avis sont indépendants du canal normal du correspondant sans fil. Le texte
est en NFKD (Labo > Sans-fil l'affiche en grande police ; Discussion
recompose les accents). **Refus** (ajout de NUM) : Retour sur l'avis d'un
code dans Labo > Sans-fil envoie `PAIRING_NOTICE_ACK` avec l'identifiant
suivi de l'octet `1` ; le Pi coupe la poignée de main en attente du code
et renvoie un avis « … : refusé sur la calculatrice. ». Un Pi d'avant
ignore l'octet de plus. Le Pi envoie aussi une notification (`NOTIFY`
genre 2, « X demande l'appairage ») ; Maj + OK ouvre Sans-fil, où l'avis
du code encore en attente est remontré (il l'est à chaque nouvelle
session de la calculatrice tant que la demande n'a pas de résultat).

**`MODULE`** (ajout de NUM) : quand la calculatrice annonce la capacité 6,
pi-sim envoie après chaque poignée de main, puis à chaque changement
d'état, la version `2`, un octet de drapeaux, le signal Wi-Fi en %
(`255` : inconnu), puis le nom (UTF-8, 16 octets au plus) et `\0` ; nom
vide sur un Mac, `NUM-xxxx` sur un Pi ou un Pi virtuel (`--nom-module`).
Facultatif ensuite : le nom du pair relié (24 octets au plus) et `\0`.
Drapeaux : bit 0 relié à un Wi-Fi, 1 héberge son réseau `NUM-xxxx`, 2
Bluetooth allumé, 3 un pair (Mac, autre module) est relié, 4 un autre
module est à portée, 5 casque audio connecté, 6 le pair passe par le
Bluetooth, 7 un pair est présent mais aucun aller-retour avec lui depuis
3 s (6 s en BLE) : « connexion… » (bit 3 alors à 0, `docs/sans-fil.md`).
La calculatrice garde le nom et l'état jusqu'au reset
(Paramètres > À propos > Module NUM, Labo > Diagnostic, icône de
connexion du Labo) et répond `MODULE_ACK` ; sans accusé, pi-sim renvoie
chaque seconde, 5 fois au plus. Le relais ne transmet jamais un `MODULE`
venu d'un pair sans fil : seul le Pi branché donne son nom.

**`NOTIFY`** (ajout de NUM) : quand la calculatrice annonce la capacité 7,
le Pi branché lui envoie ses notifications : identifiant (4 octets,
choisi par le Pi), genre u8 (1 message reçu, 2 demande d'appairage, 3 pair
relié, 4 pair parti, 5 casque connecté, 6 Wi-Fi perdu, 7 Wi-Fi retrouvé,
8 casque déconnecté, 9 le Pi a changé de borne sur le même réseau :
bascule demandée par la box, 10 l'autre calculatrice joue à Pong et
celle-ci n'y est pas : invitation, au plus une par minute), puis le texte (UTF-8, 47 octets au plus, sans `\0`).
La calculatrice répond `NOTIFY_ACK` avec l'identifiant, ignore un
identifiant déjà reçu (retransmission) et garde les 6 dernières en RAM.
Sans accusé, pi-sim renvoie chaque seconde, 10 fois au plus. Comme
`MODULE`, le relais l'injecte même quand un pair sans fil tient la session,
et ne transmet jamais un `NOTIFY` venu d'un pair. Elles ne s'affichent que
dans le Labo et toutes ses apps (bandeau de 5 s sur toute la largeur de
la barre du haut, qui glisse en entrant et en sortant ; en haut de l'écran
dans Vidéo, en plein écran ; liste Labo > Outils > Notifications). Rien ne
s'ouvre tout seul : seul Maj + OK ouvre l'app de la dernière (Discussion,
Pong, Connexions ; une demande d'appairage n'est affichée dans Connexions
que par Maj + OK).

Plus aucune heure ne vient du Pi : le Pi Zero 2 W n'a pas d'horloge temps
réel, son heure n'est juste qu'après une synchronisation réseau. Ancien
format (avant la version 2, toujours accepté) : année u16, mois, jour,
heure, minute, seconde, jour de la semaine, puis le nom ; la calculatrice
n'en garde que le nom.

**Codes `ERROR`** : `1` version non gérée, `2` port inconnu, `3` plus de
place (stockage plein), `4` fichier refusé, `5` canal réinitialisé, `255`
autre.

### 5.2 Canal 1 — fiable (fichiers, scripts)

Fenêtre glissante « go-back-N » avec accusés cumulés et contrôle de flux.

**Émission.**
- Chaque `DATA` porte un `seq` qui augmente de 1 (modulo 256).
- Au plus `W` trames non confirmées (W = fenêtre négociée, ≤ 8, donc bien
  moins que 128 : pas d'ambiguïté modulo 256).
- Chaque trame non confirmée est gardée pour être renvoyée.
- **Délai de renvoi** (RTO) : 500 ms au départ, doublé à chaque échec jusqu'à
  4 s, remis à 500 ms dès qu'un `ACK` fait avancer la fenêtre.
- Au bout de **8 renvois** sans progrès : le canal envoie `RESET` (charge
  `1`), signale l'erreur à l'application, et repart à zéro.

**Réception.**
- On n'accepte que `seq` = prochain attendu ; tout le reste (doublon, trame
  en avance) est jeté.
- On répond par un `ACK` (canal 1) dont `seq` = **prochain numéro attendu**
  et dont la charge (1 octet) = **crédit**, le nombre de trames que l'on peut
  encore recevoir. Crédit 0 : l'émetteur s'arrête et sonde avec la plus
  ancienne trame à chaque RTO.
- On peut regrouper les `ACK` (un pour plusieurs trames), mais au plus 50 ms
  après la dernière trame reçue.

**Messages longs.** Une unité applicative plus grande que le MTU est
découpée : `FIRST` sur la première trame, `LAST` sur la dernière, les deux
sur une trame unique. Taille maximale d'un message : 64 Ko (au-delà, utiliser
le transfert de fichier, §8.2, qui découpe en blocs).

**Mise en œuvre** (`apps/shared/link/session.cpp`, `tools/pi-sim/pisim/reliable.py`).
- Fenêtre proposée : 4 des deux côtés. La calculatrice garde au plus 4
  trames de taille MTU en émission (~2 Ko) ; rien n'est alloué.
- La calculatrice n'a **pas de tampon de réception** pour ce canal : chaque
  trame attendue est livrée tout de suite au service (le service fichiers),
  qui l'écrit directement dans le stockage. Le crédit annoncé est donc
  toujours plein. Si le service ne peut pas la prendre (pas de place dans la
  fenêtre pour sa réponse), la trame n'est pas confirmée et l'émetteur la
  renverra.
- La calculatrice ne reçoit que des messages d'une seule trame
  (`FIRST|LAST`) ; elle peut en émettre en plusieurs (`LISTE`). `pi-sim`
  réassemble jusqu'à 64 Ko.
- La calculatrice envoie un seul `ACK` cumulé par passage dans sa boucle
  (toutes les 20 ms au plus, §6.4), après avoir lu tout ce qui est arrivé ;
  `pi-sim` confirme chaque trame.
- RTO, renvois et `RESET` comme ci-dessus, des deux côtés. Un `RESET` (reçu
  ou envoyé), un `HELLO` ou une session perdue abandonnent les transferts en
  cours ; la calculatrice supprime alors le fichier partiel (§8.2).

### 5.3 Canal 2 — normal (chat)

Un message = une trame (`FIRST|LAST`), au plus **255 octets** de charge.

- Arrêt-et-attente (fenêtre 1) : un seul message non confirmé à la fois, ce
  qui garde l'ordre.
- Le récepteur **accepte tout `seq` différent du dernier livré** : il le livre,
  le retient comme « dernier livré », et répond `ACK` (`seq` = ce numéro + 1,
  charge = crédit). Un `seq` égal au dernier livré est un doublon : il est
  jeté mais confirmé quand même (son premier `ACK` s'est peut-être perdu).
  Le récepteur n'attend donc pas un numéro précis : quand l'émetteur abandonne
  un message et passe au suivant, celui-ci est accepté et le canal ne se
  bloque pas.
- Après l'ouverture de la session ou un `RESET`, il n'y a pas de « dernier
  livré » : la première trame est acceptée quel que soit son `seq`.
- Si la file de réception est pleine, la trame est jetée **sans `ACK`** :
  l'émetteur la renverra (contrôle de flux).
- L'émetteur considère un `ACK` comme le sien si son `seq` vaut le `seq` du
  message en attente + 1 ; les autres `ACK` (en retard, doublons) sont
  ignorés.
- RTO **1 s**, au plus **3 renvois**. Ensuite, le message est abandonné et
  l'application est prévenue (le Chat peut afficher le message comme non
  remis). Le canal continue avec le message suivant.
- File d'émission : 4 messages ; si elle est pleine, `send` échoue tout de
  suite (l'application le sait, contrairement à aujourd'hui).

Différence avec le canal 1 : pas de découpage, pas de fenêtre, et un échec
n'arrête pas le canal.

### 5.4 Canal 3 — rapide (jeux, streaming)

- Pas d'`ACK`, pas de renvoi.
- `seq` sert seulement à repérer les pertes et le désordre : une trame plus
  ancienne que la dernière livrée **pour le même port** est jetée.
- Une trame = une unité (`FIRST|LAST`) ; pas de découpage.
- File d'émission courte (2 trames par défaut). Si elle est pleine, la **plus
  ancienne est remplacée** : pour un jeu ou un flux, seule la dernière image
  compte.
- L'application peut demander pour un port le mode « dernière valeur
  seulement » : file d'une seule trame, chaque envoi écrase le précédent
  (position d'un joueur, état d'une manette).

**Mise en œuvre** (calculatrice : `Link::Session`, `session.cpp` ; `pi-sim` :
`pisim/fast.py`).
- Une numérotation pour tout le canal, dans chaque sens. À la réception,
  les trous comptent comme pertes ; une trame dont le `seq` n'est pas plus
  récent (modulo 256, demi-fenêtre de 128) que la dernière livrée pour son
  port est jetée (doublon ou retard). La calculatrice suit 8 ports à la
  fois ; un port muet depuis 1 s est oublié (l'autre bout a pu redémarrer).
- Files de 2 trames dans chaque sens, charge ≤ 64 octets
  (`Session::k_fastMaxPayload`) ; pleine, la plus ancienne est écrasée.
  Le mode « dernière valeur seulement » (`setFastLatestOnly(port)`) vaut
  pour l'émission et la réception de ce port.
- La file d'émission se vide dès que la liaison a de la place, en laissant
  la réserve de §5.0 ; en USB, `pi-sim` ne confie une trame du canal 3 à la
  `FrameQueue` que quand la précédente est partie, pour que l'écrasement
  joue dans sa file à lui.
- Compteurs (`fastStats()`) : envoyées, reçues, perdues (trous), en retard
  (jetées), écrasées.

---

## 6. Liaison USB (calculatrice réelle ↔ Windows, puis Raspberry Pi)

### 6.1 Périphérique

On garde le périphérique actuel (VID `0x0483`, PID `0xC4A7`, interface
`0xFF`, WinUSB automatique sous Windows par le descripteur Microsoft OS),
avec :
- `bcdDevice` = `0x0300` : v2, endpoints bulk (§6.5) en plus de l'endpoint
  0. (`0x0200` = v1, endpoint 0 seul ; `0x0100` = ancien Chat texte.)
  Windows relit les descripteurs Microsoft OS quand `bcdDevice` change :
  WinUSB s'installe tout seul pour la v2 aussi ;
- chaîne d'interface `NUM Link`.

### 6.2 Requêtes (endpoint 0)

Nouvelles requêtes vendeur, pour ne pas confondre avec l'ancien Chat
(`0x60`/`0x61` disparaissent) :

| Requête | Sens | `wLength` | Données |
|---|---|---|---|
| `0x70` ÉCRIRE | OUT | 1 à 2048 | une ou plusieurs **trames entières** |
| `0x71` LIRE | IN | 2048 | zéro, une ou plusieurs **trames entières** (réponse vide = rien à envoyer) |
| `0x72` ÉTAT | IN | 8 | voir ci-dessous |

2048 octets = taille maximale d'un transfert de l'endpoint 0 dans la pile
actuelle (`Endpoint0::MaxTransferSize`). Une trame n'est jamais coupée entre
deux requêtes.

Réponse à ÉTAT :

| Octets | Champ |
|---|---|
| 1 | version du protocole (`2` depuis la v2) |
| 1 | drapeaux : bit 0 = des trames attendent d'être lues |
| 2 | place libre en réception (octets) |
| 2 | octets en attente d'émission |
| 2 | lots ÉCRIRE refusés faute de place, depuis l'ouverture de l'app |

Une requête IN qui annonce des données (`wLength` > 0) a toujours une phase
de données, même vide (LIRE quand rien n'attend) : la calculatrice envoie un
paquet de longueur nulle, puis l'hôte envoie son statut.

**Contrôle de flux USB.** L'hôte lit ÉTAT avant d'écrire et n'envoie pas
plus que la place libre annoncée. Si une écriture arrive quand même sans
place, la calculatrice ignore le lot **en entier** (jamais à moitié) et
incrémente le compteur des octets 6–7 de ÉTAT. (La pile USB de la
calculatrice ne sait pas répondre STALL à une requête OUT.) Les trames des
canaux confirmés perdues ainsi sont renvoyées par le canal lui-même : aucune
perte silencieuse.

**Ouverture et fermeture.** Côté calculatrice, la liaison est « ouverte »
tant que l'hôte l'interroge (une requête depuis moins de 2 s). L'hôte
l'interroge au moins toutes les 50 ms, et envoie HELLO dès qu'il a trouvé le
périphérique. Quand la session est perdue, la calculatrice vide ses tampons
et attend un nouveau HELLO ; l'hôte lâche le périphérique, le rouvre 1 s plus
tard et renvoie HELLO.

### 6.3 Cadence et regroupement côté hôte (`pi-sim`, Pi)

- Lien actif (trame de données, hors canal 0, échangée depuis moins
  d'1 s) : un échange toutes les **1 ms** ; lien calme : toutes les
  **50 ms**.
- **Regroupement.** Un échange = un ÉCRIRE (s'il y a des trames à envoyer)
  puis un LIRE. L'ÉCRIRE emporte **toutes** les trames en attente qui
  tiennent dans la place libre (jusqu'à 2048 octets), dans l'ordre des
  priorités du §5.0, canal 3 compris (jusqu'à 4 trames du canal 3 attendent
  dans la file USB ; au-delà, la file courte du §5.4 remplace la plus
  ancienne). Le LIRE rend toutes les trames entières préparées par la
  calculatrice ; s'il revient presque plein, `pi-sim` relit tout de suite
  (4 fois au plus).
- **ÉTAT économisé.** `pi-sim` garde une estimation de la place libre côté
  calculatrice : la valeur lue par ÉTAT, moins ce qu'il a écrit depuis. Elle
  ne peut qu'être trop basse (la calculatrice vide son tampon de son côté),
  donc un lot ne déborde jamais. ÉTAT n'est demandé que quand l'estimation
  ne suffit plus : un échange courant coûte deux requêtes, pas trois.
- Sous Windows, `pi-sim` règle la minuterie du système à 1 ms
  (`timeBeginPeriod`), sans quoi une attente de 1 ms peut durer 15,6 ms.
- Délai d'attente d'une requête : 500 ms. Une requête expirée n'est pas une
  erreur (la calculatrice peut être occupée à un calcul) ; la session n'est
  perdue qu'après 3 s sans réponse (§5.1).

### 6.4 Service USB côté calculatrice

C'est le point dur : la pile USB de la calculatrice n'avance que pendant
`poll()`. Le débit et la latence dépendent entièrement de la fréquence de ce
service. Le protocole demande donc :

- un appel de service **à chaque tour de la boucle d'événements** tant que le
  lien est ouvert (fait : quand la liaison est active, la boucle qui attend
  une touche tourne toutes les **1 ms** au lieu de 10, et sert la pile à
  chaque tour ; elle la sert aussi pendant l'attente de l'écran, par
  passages de quelques microsecondes, et ne l'attend plus quand il n'y a
  rien à dessiner) ;
- un service **non bloquant** : sans requête, un seul passage dans la pile ;
  si une requête arrive, on continue tant que l'hôte en enchaîne ou qu'un
  transfert est en cours, et on s'arrête après 1 ms de calme, **4 ms au
  plus** (une application, un jeu, garde sa cadence ; l'hôte attend le tour
  suivant) ;
- l'événement `Ion::Events::LinkData` : dès que des octets sont arrivés ou
  partis (au plus toutes les 4 ms), et sinon toutes les 16 ms. L'application
  fait alors avancer le protocole sans attendre son minuteur de 300 ms, et
  un jeu y trouve une cadence régulière (Pong, §8.4) ;
- une session qui lit **tout le lot** reçu à chaque mise à jour et renvoie
  aussitôt ce qui doit l'être (l'écho du banc part trame par trame pendant
  la lecture du lot, sans passer par une file qui déborderait) ;
- répondre aux `PING` de l'hôte **pendant le service**, dans Ion : la
  calculatrice ajoute le `PONG` (trame fixe, §10) à ses trames à envoyer et
  retire le `PING` du lot. La latence ne dépend donc plus de l'application.
  La session de la calculatrice ne voit pas ces `PING` ; elle reste vivante
  grâce à ses propres `PING` et aux `PONG` de l'hôte (§5.1)

Ordres de grandeur attendus (à mesurer avec la commande de test de `pi-sim`) :
latence du canal rapide de l'ordre de 10 ms, débit du canal fiable de
quelques dizaines de Ko/s en contrôle sur l'endpoint 0.

**Correction du service (décembre 2026).** La première version mesurée sur
la vraie calculatrice avait une latence fixe d'environ 500 ms et un débit
Pi → calculatrice de 3,5 Ko/s. Deux défauts de la pile USB de la
calculatrice (`ion/src/device/shared/usb/stack`), partagée avec le mode DFU :

1. **LIRE vide.** Une requête IN qui annonce des données (`wLength` = 2048)
   mais n'a rien à renvoyer était traitée comme une requête *sans* phase de
   données. L'hôte, lui, attendait une phase de données puis envoyait son
   statut ; la calculatrice le refusait (NAK) indéfiniment et la requête
   expirait au bout des 500 ms de `pi-sim`. Comme `pi-sim` lit juste après
   avoir écrit, chaque PING attendait 500 ms avant que la lecture suivante
   ramène le PONG, et chaque écriture Pi → calculatrice coûtait 500 ms.
   Correction : un paquet de données de longueur nulle, puis le statut.
2. **Écriture écrasée.** Avec un service par fenêtres, le statut d'une
   ÉCRITURE et le SETUP de la requête suivante pouvaient être en attente
   ensemble ; le SETUP était traité en premier et écrasait l'écriture avant
   que ses données soient rangées : le lot entier était perdu (3 trames au
   banc). Correction : `Device::poll` termine le transfert IN en cours avant
   de lire le SETUP suivant.

S'y ajoutent les points ci-dessus (toutes les requêtes en attente traitées à
chaque service, `PONG` direct dans Ion, événement `LinkData`).

Mesures sur la vraie calculatrice (N0110, Windows, `pi-sim` en USB, MTU 512,
fenêtre 4, `python -m pisim bench` : 100 PING, 10 s de débit par sens en
trames de 512 octets), à chaque étape (les corrections suivantes sont
décrites plus bas) :

| Mesure | 1re version | Service corrigé (9ac3a2d89) | Canaux 1 et 3 (4571f2efd) | Regroupement (efda1e033) | Boucle à 1 ms (bfabbcab3) | Écran sans clignotement (d64e42d50) | ep0 / bulk + interruption (ec6af371d) | Réception 24 Ko, lots bulk 16 Ko (partie 1) |
|---|---|---|---|---|---|---|---|---|
| Latence PING/PONG | 518 ms (min 505, max 531) | 3,0 ms (min 0,8, médiane 2,0, max 31,4) | 2,8 ms (min 0,6, médiane 1,6, max 22,1) | 8,1 ms (max 47,7) | **0,9 ms** (max 2,7) | 0,9 ms | ep0 0,5 ms · bulk 0,7 ms | à mesurer |
| Pi → calculatrice | 3,5 Ko/s, 3 trames perdues sur 74 | 54,1 Ko/s, 0 perte sur 1083 | 52,9 Ko/s, 0 perte | 35,7 Ko/s | **179,7 Ko/s** | 132,1 Ko/s (89 échanges/s) | ep0 180,9 · bulk **208,9 Ko/s** (60 écritures/s de 3,6 Ko, 8,85 ms chacune ; 3460 paquets/s) | à mesurer |
| Calculatrice → Pi | 48,8 Ko/s | 60,9 Ko/s | 61,4 Ko/s | 59,4 Ko/s | **191,8 Ko/s** | 144,8 Ko/s | ep0 174,9 · bulk **462,6 Ko/s** (232 lectures/s de 2025 o) | à mesurer |
| Fichier 32 Ko : envoi / lecture | — | — | 35,6 / 27,7 Ko/s | 26,0 / 23,2 Ko/s | **82,2 / 87,1 Ko/s** | 87,9 / 70,4 Ko/s | ep0 115,8 / 115,6 · bulk 163,3 / 131,7 Ko/s | à mesurer |
| Canal 3 seul (écho, 100 trames/s) | — | — | 26,4 % de pertes, 30,8 ms (max 86,9) | 0,5 %, 52,1 ms (max 124) | **0 %, 8,0 ms** (max 13,3) | 0 %, 8,1 ms | ep0 0 %, 4,9 ms · bulk 0 %, 4,6 ms | à mesurer |
| Canal 3 pendant des transferts de fichier | — | — | 50,4 %, 45,7 ms (max 102,4) | 2,4 %, 56,1 ms | **0 %, 14,5 ms** (max 46,7) | 0,4 %, 14,9 ms (max 75,7) | — | à mesurer |
| Service USB côté calculatrice | — | — | — | ~40 passages/s, 13 % du temps | 37 à 69 % du temps pendant le banc | 90 passages/s de 4,0 ms (122 avant) | ep0 1–2 % · bulk 0–3 % du temps | à mesurer |
| Pong | — | — | lent, gels fréquents | — | **fluide** : 47 images/s, RTT 24 ms, Pi 30 messages/s, 0 perte | — | — | à mesurer |

**Canal 3 et regroupement (décembre 2026).** Au banc, sur la vraie
calculatrice, le canal 3 seul (100 trames/s de 13 octets en écho) ne
revenait qu'à 74 trames/s, avec 26 % de pertes et 31 ms d'aller-retour ;
Pong était lent et saccadé. Le débit plafonnait vers 100–120 trames/s quelle
que soit leur taille. Trois freins se cumulaient, d'après le code :

1. `pi-sim` ne confiait qu'**une** trame du canal 3 à chaque échange USB, et
   chaque échange coûtait trois requêtes (ÉTAT, ÉCRIRE, LIRE) ;
2. la calculatrice ne servait la pile USB qu'entre deux attentes de 10 ms :
   une requête pouvait attendre 10 ms, et le service s'arrêtait souvent
   entre ÉCRIRE et LIRE ;
3. la session ne lisait ses trames que sur `LinkData`, au plus toutes les
   20 ms ; l'écho du banc passait par la file de 2 trames, qui débordait
   dès qu'un lot en portait plus (199 trames écrasées).

Corrections : regroupement et ÉTAT économisé (§6.3), service toutes les
millisecondes et non bloquant, `LinkData` toutes les 4 ms au plus en cas
d'activité, écho immédiat (ci-dessus). Le banc affiche maintenant, pour
chaque mesure en USB, les échanges par seconde, les requêtes et leur durée
vues de `pi-sim`, les trames par requête, et le temps que la calculatrice
passe à servir l'USB (§8.5) : de quoi confirmer le diagnostic sur la vraie
calculatrice.

**Boucle à 40 Hz et touches perdues (décembre 2026).** Mesuré ensuite sur la
vraie calculatrice : le service USB ne tournait que ~40 fois par seconde
(requêtes de 8 à 16 ms vues de `pi-sim`, PING 8 ms, canal 3 à 52 ms), et on
ne pouvait plus quitter Discussion après le banc. Deux causes :

1. **Attente de l'écran à chaque événement.** Escher redessine la fenêtre
   après chaque événement traité, et `Window::redraw` attendait le VBlank
   (16 à 25 ms) **même sans rien à dessiner**. Chaque `LinkData` coûtait
   donc une image : la boucle tombait à ~40 Hz. Corrections : pas d'attente
   ni de dessin quand aucune vue n'a de zone à redessiner
   (`View::needsRedraw`) ; pendant l'attente du VBlank (quand il y a
   vraiment à dessiner, Pong à chaque image), Ion sert la pile USB
   (`Ion::USB::Link::takeActivity` remonte l'activité vue pendant cette
   attente). Les pauses de 1 ms de la boucle d'événements sont des attentes
   actives (`msleep` baisse puis remonte la fréquence d'horloge à chaque
   appel).
2. **Touches perdues.** La boucle d'événements ne voyait une touche que si
   elle la trouvait relevée puis enfoncée **dans le même appel** de
   `getEvent` ; sa mémoire repartait de zéro à chaque appel. Avec un
   `LinkData` toutes les quelques ms (et le battement de 16 ms même liaison
   perdue), une touche enfoncée entre deux appels n'était jamais vue :
   Retour, Home et On/Off restaient sans effet. Correction : cette mémoire
   (`Ion::Events::KeyTransitions`) survit d'un appel à l'autre jusqu'à ce
   qu'une touche soit rapportée (test `ion_events_key_press_survives_platform_events`).
   Le service en attente d'énumération (câble sur un chargeur) écoute par
   tranches de 20 ms au lieu de 100.

**Clignotement de l'écran (décembre 2026).** Signalé après bfabbcab3 : en
naviguant dans Éléments, la partie droite de l'écran semblait s'éteindre
puis se rallumer à chaque déplacement. Mesuré dans le simulateur (zones
réellement peintes à chaque événement) et comparé avec efda1e033 :

- sans liaison ouverte, bfabbcab3 ne change rien au dessin : les zones
  peintes sont identiques, `Window::redraw` attend toujours le signal de
  l'écran avant de dessiner, et `View::needsRedraw` ne supprime que les
  redessins vides (il est évalué avant l'attente, il ne retarde pas le
  dessin). Le clignotement d'Éléments existait déjà ;
- la vraie cause : l'écran d'Éléments était une seule vue. Escher ne garde
  qu'un rectangle sale par vue : l'union « ancienne case + nouvelle case +
  case agrandie + bandeau » couvrait 320 × 222 pixels, effacés en blanc puis
  repeints à chaque déplacement. Le dessin d'une telle zone dure plusieurs
  millisecondes et le balayage de l'écran le rattrape : il montre des
  morceaux encore blancs (sans doute à droite parce que l'écran, monté en
  portrait, est balayé dans l'autre sens que le dessin). Discussion faisait de même à chaque message, et à
  chaque touche ;
- avec la liaison ouverte (Discussion, Pong), un vrai défaut de bfabbcab3 :
  pendant l'attente du signal, `service()` pouvait durer jusqu'à 4 ms et
  faire commencer le dessin en retard, pendant le balayage.

Corrections :

1. Pendant l'attente du signal, Ion ne fait plus que des passages d'un
   appel à `poll()` (`Ion::USB::Link::pollOnce`, quelques microsecondes) :
   la boucle d'attente les enchaîne et lit le signal entre deux, le dessin
   commence aussitôt après. Le service complet reste dans la boucle
   d'événements (toutes les millisecondes).
2. Éléments : la case agrandie et le bandeau sont des sous-vues. Un
   déplacement ne peint plus que les deux cases (2 × 18 × 18), la case
   agrandie (169 × 72) et le bandeau (320 × 26).
3. Discussion : trois sous-vues (fil, pastille, saisie). Une touche ne
   repeint que la ligne de saisie ; un message, la bande du fil occupée par
   les bulles (avant ou après le défilement) ; un changement d'état de la
   liaison, la pastille (et le texte du fil vide s'il est affiché) ; un
   `LinkData` sans nouveau message, rien.
4. Chaque zone est peinte en une passe, sans effacement préalable : chaque
   pixel n'est écrit qu'une fois, un balayage au milieu du dessin ne montre
   jamais une zone vide.

Les autres écrans de NUM (accueil, Paramètres, Pong, thème, polices)
redessinent déjà de petites zones. Grapheur, Python et Équations
redessinent toute leur liste à chaque déplacement, comme Upsilon d'origine.

**Sortie de Pong en plusieurs appuis (décembre 2026).** En pleine partie, il
fallait souvent appuyer plusieurs fois sur Home ou Retour. La boucle
d'événements demandait d'abord l'événement de plate-forme, et ne lisait le
clavier que s'il n'y en avait pas. Or un `LinkData` est dû dès que 4 ms se
sont écoulées : Pong dessine une image (et attend l'écran) à chaque
`LinkData`, donc chaque appel repartait sur un nouveau `LinkData` sans lire
le clavier, et un appui bref passait inaperçu. Le clavier est maintenant lu
en premier à chaque passage, et une touche pressée passe avant le
`LinkData` (test `ion_events_key_has_priority_over_link_data`). En USB, le
`BYE` de fin de session était mis en file puis effacé aussitôt par la
fermeture : la calculatrice sert maintenant l'USB jusqu'à 50 ms pour que
l'hôte le lise. On/Off, liaison ouverte, quitte d'abord l'application
(liaison fermée proprement) puis met en veille ; un hôte qui dialogue
empêche la mise en veille automatique.

**Débit en baisse après d64e42d50 (décembre 2026).** Pi → calculatrice
132 Ko/s au lieu de 180, calculatrice → Pi 145 au lieu de 192, 90 passages
de service par seconde au lieu de 122, chacun de 4,0 ms. d64e42d50 ne
touche ce chemin que lorsqu'il y a quelque chose à dessiner (passages
`pollOnce` pendant l'attente de l'écran, non comptés dans les passages) ;
or, mesuré en TCP, Discussion ne dessine rien pendant le banc. Les chiffres
de la calculatrice montrent autre chose : chaque passage atteint sa limite
de 4 ms, l'hôte envoie donc encore quand la calculatrice rend la main, puis
elle faisait une pause de 1 ms avant de le servir à nouveau. Corrections :

- tant que le dernier service a trouvé des requêtes
  (`Ion::USB::Link::hostIsBusy`), la boucle d'événements revient le servir
  sans pause (le clavier reste lu à chaque passage, et les `LinkData`
  continuent) ;
- le rapport du banc compte aussi les images dessinées pendant la liaison
  et le temps passé à attendre l'écran (§8.5, 37 octets) : `pi-sim bench`
  les affiche, ce qui dira sur la vraie calculatrice si un dessin coûte
  encore quelque chose pendant le banc.

### 6.5 Endpoints bulk (v2)

Mesuré sur la vraie calculatrice avec l'endpoint 0 seul : ~190 Ko/s
Pi → calculatrice, ~140 Ko/s dans l'autre sens, 20 à 70 % du temps passé à
servir l'USB ; en vidéo, 0,9 image/s en 320x240-16bits, 3,2 en
160x120-16bits. Chaque requête de contrôle coûte trois étapes (SETUP,
données, statut) et la pile n'avance que si la calculatrice la sert. La v2
ajoute deux endpoints bulk ; **le format des trames et les canaux ne
changent pas**, seule la liaison change.

**Descripteurs.** Interface 0 (classe `0xFF`) avec deux endpoints bulk de
64 octets (Full Speed) : `0x81` (calculatrice → hôte) et `0x01` (hôte →
calculatrice). Les requêtes de l'endpoint 0 (§6.2) restent servies : un
hôte v1 marche toujours.

**Choix du transport (hôte).** `pi-sim` prend le bulk si la calculatrice
l'offre (`bcdDevice` ≥ `0x0300` et les deux endpoints), sinon l'endpoint 0 ;
`--link ep0` ou `--link bulk` force l'un ou l'autre (`--link usb`, par
défaut, choisit). Côté calculatrice, le **mode bulk** commence au premier
paquet reçu sur `0x01` (`pi-sim` envoie un paquet vide à l'ouverture) et
s'arrête à la première requête v1 : tant qu'il n'a pas commencé, rien ne
part sur `0x81`, et un hôte v1 lit tout par LIRE.

**Flux.** Les trames passent **bout à bout**, comme en TCP (§7) : une trame
peut être coupée entre deux paquets ou deux transferts, et le décodeur se
resynchronise sur le magique `NM` si des octets manquent.

- Hôte → calculatrice (`0x01`) : l'hôte écrit des lots de trames (16 Ko au
  plus par écriture, deux lots confiés d'avance au fil d'écriture). La
  calculatrice arme l'endpoint pour autant de paquets de 64 octets que son
  tampon de réception (24 Ko) peut en recevoir, 256 au plus (16 Ko) : le
  cœur USB les accepte à la suite, sans le logiciel entre deux ; au-delà,
  il répond NAK et l'hôte attend. **Contrôle de flux
  par le matériel** : plus d'ÉTAT, plus de lot refusé.
- Calculatrice → hôte (`0x81`) : un transfert emporte ce qui attend (8191
  octets au plus) et sa longueur n'est **jamais un multiple de 64** : le
  dernier paquet est court, la lecture de l'hôte se termine sur lui, sans
  paquet vide à envoyer. L'hôte garde une lecture toujours en cours (16 Ko,
  délai 100 ms, relancée aussitôt).
- **Présence.** L'hôte envoie un paquet vide après 250 ms sans écrire ; la
  calculatrice compte l'hôte présent tant qu'elle reçoit un paquet ou qu'il
  lit un transfert (2 s au plus, comme en v1). Si un pilote refuse les
  paquets vides, `pi-sim` envoie un octet nul, que le décodeur saute.
- **PING.** Comme en v1, Ion répond `PONG` sans passer par l'application ;
  dans le flux, il suit les trames d'une réception à l'autre et attend la
  fin d'un `PING` coupé entre deux paquets.

**Service par interruption.** Le contrôleur USB Full Speed du STM32F730 n'a
pas de DMA (seul le contrôleur High Speed en a, et il n'est pas relié au
connecteur). La calculatrice sert donc la pile **par l'interruption
OTG_FS** (IRQ 67) dès qu'un paquet arrive ou que le FIFO d'émission se vide
à moitié, au lieu de la scruter dans la boucle d'événements : rien ne coûte
quand l'hôte se tait, et l'USB avance aussi pendant un dessin ou un calcul.
L'application touche aux tampons avec les interruptions masquées (quelques
microsecondes). La boucle d'événements garde sa cadence (`LinkData` au plus
toutes les 4 ms en cas d'activité, toutes les 16 ms sinon). Mémoire USB du
contrôleur (320 mots) : réception 512 octets, émission de l'endpoint 0
64 octets, émission de `0x81` 512 octets (8 paquets). Tampons de la liaison :
24 Ko en réception, 8 Ko en émission (2048 octets par sens en v1).

**Premières mesures du bulk (ec6af371d) et le plafond de 200 Ko/s.** Pi →
calculatrice plafonnait à ~3460 paquets/s (209 Ko/s), à peine mieux que
l'endpoint 0, et le flux vidéo était plus lent qu'en endpoint 0. Ce n'était
ni l'USB ni Windows : l'endpoint était déjà armé pour 64 paquets à la fois
(PKTCNT/XFRSIZ). Le tampon de réception ne faisait que 4 Ko, et
l'application ne le vide qu'à chaque `LinkData` ; quand elle dessine, elle
attend le signal de l'écran (jusqu'à 16 ms). Il entrait donc ~4 Ko par
passage, 50 passages par seconde : ~200 Ko/s. Les **8,85 ms par écriture de
3,6 Ko** côté Windows sont cette attente : à pleine vitesse, 57 paquets
passent en ~3 ms (19 paquets par trame de 1 ms) ; le reste du temps, la
calculatrice répond NAK, tampon plein, et le contrôleur de l'hôte
réessaie. Corrections : réception 24 Ko (de quoi tenir 16 ms à 1,5 Mo/s ;
l'app Vidéo reste plus petite que la plus grosse application, la RAM ne
change pas), armement jusqu'à 16 Ko, transferts IN de 8 Ko, et côté
`pi-sim` des lots de 16 Ko, deux confiés d'avance (pas de trou entre deux
écritures), 64 trames en attente au plus pour la vidéo et le banc. Le FIFO
matériel de réception reste à 512 octets (8 paquets, soit ~0,4 ms à pleine
vitesse, contre quelques microsecondes de latence de l'interruption) : il
est partagé avec le DFU et réglé avant l'énumération ; l'agrandir demande
de déplacer le FIFO de l'endpoint 0 pendant la configuration, sans gain
attendu tant que l'interruption suit.

**Sortie de l'application.** L'interruption est coupée et le contrôleur
remis à zéro comme au démarrage (endpoints, FIFO, masques). L'USB reste
ensuite déconnecté (la calculatrice charge seulement) : brancher un PC
n'ouvre plus le mode DFU, qui s'ouvre à la demande par Labo > Outils >
Flash. Avec `NUM_USB_AUTO_DFU=1` (ancien comportement), la calculatrice est
reconnectée et le PC la retrouve en DFU, flashable comme avant.

**Côté hôte** (`pi-sim`, `link_usb.py`) : un fil garde une lecture de
`0x81` en cours, un autre écrit les lots confiés par la boucle principale
(deux d'avance), qui ne bloque jamais. Plusieurs écritures réellement en
vol en même temps demanderaient l'interface asynchrone de libusb, que
pyusb n'a pas (et l'ordre des trames doit être gardé) : deux lots d'avance
et des lots de 16 Ko suffisent à garder l'endpoint occupé. Un lot qui n'a pas pu partir en 3 s (calculatrice
bloquée) est perdu : le canal 1 renvoie le sien, le décodeur se
resynchronise.

Le banc compare les deux transports : `python -m pisim bench --link ep0`
puis `--link bulk` (de même `stream --bench`). En bulk, ses lignes USB
donnent les écritures et lectures par seconde, leur taille et leur durée ;
côté calculatrice, les « passages » sont les interruptions servies et le
temps est mesuré au cycle près (compteur DWT).

---

## 7. Liaison TCP (simulateur sur Mac ↔ `pi-sim`)

- `pi-sim` **écoute** sur `127.0.0.1:5555` (variables `NUM_LINK_HOST`,
  `NUM_LINK_PORT`). Le simulateur de la calculatrice se **connecte** (le
  `TcpTransport` actuel essaie déjà de se connecter avant d'écouter) et
  réessaie toutes les secondes tant qu'il n'y arrive pas.
- Le flux TCP transporte les trames bout à bout, sans séparateur.
- **Resynchronisation** : si le magique, la version, la longueur (> MTU) ou
  le CRC est faux, on avance d'un octet et on cherche le prochain `4E 4D`.
- Fermeture de la socket = session perdue (§5.1). Inversement, une session
  perdue (3 s sans trame) ferme la socket : la reconnexion repart d'un
  `HELLO` neuf.
- Le simulateur macOS et Linux est compilé avec le transport TCP
  (`apps/chat/Makefile`). Le simulateur Windows n'est pas visé : sous
  Windows, `pi-sim` parle à la vraie calculatrice en USB.
- Comme en USB (§6.4), tant que la liaison TCP est ouverte, la boucle
  d'événements du simulateur réveille l'application toutes les 20 ms
  (`Ion::Events::LinkData`) : elle ne dépend pas de son minuteur de 300 ms.
  En mode `--headless`, le simulateur ne s'arrête plus à la fin des touches
  rejouées tant que la liaison est ouverte (pi-sim peut encore le faire
  avancer) : on l'arrête de l'extérieur.

### 7.1 Relais sans fil (Pi ↔ Mac, docs/sans-fil.md)

- La calculatrice ne voit aucune différence : le Pi relaie ses trames,
  telles quelles, vers un pair distant (Mac, plus tard un autre Pi) par
  TCP, port 5560, dans un canal chiffré et authentifié (appairage par un
  code à 4 chiffres). La session NUM Link est alors entre la calculatrice
  et le pair : HELLO, ACK, canaux et ports sont les siens.
- Passation : quand un pair appairé se connecte, la session locale du Pi
  s'efface **sans BYE** (un BYE ferait fermer la socket au simulateur et
  vider le tampon USB à la calculatrice) ; le HELLO du pair remet la
  session de la calculatrice à zéro. Quand le pair part, le Pi renvoie
  son propre HELLO.
- Le Pi redécoupe les trames venant du pair et jette celles du canal 3
  quand l'USB ne suit pas (dernière valeur). Format du lien chiffré :
  docs/sans-fil.md §2.

---

## 8. Ports et services

| Port | Service | Canal |
|---|---|---|
| 0 | réservé (contrôle) | 0 |
| 1 | chat | 2 |
| 2 | fichiers | 1 |
| 3 | console / commandes (`ping`, version, infos) | 2 |
| 4 | banc de mesure (§8.5) | 2 (commandes) et 3 (données) |
| 5 | requête Internet (prévu, non codé : docs/sans-fil.md §7) | 1 |
| 6 | Sans-fil : Wi-Fi du Pi, modules, Bluetooth (§8.8) | 2 |
| 16–31 | jeux et flux (choisis par l'application) : 16 Pong (§8.4), 17 Vidéo (§8.6), 18 catalogue vidéo (§8.7), 23 Jeux du Pi, 24 Banc de test (docs/pi.md §11), 25 Mise à jour (§8.9) | 3 (et 2 pour les messages de contrôle de la Vidéo, le catalogue, le Banc et la Mise à jour) |
| 32–63 | scripts Python (module `link`, plus tard) | 1, 2 ou 3 |
| 64–255 | libres pour la suite | — |

### 8.1 Chat (port 1, canal 2)

Charge = le texte du message, UTF-8 NFC, ≤ 255 octets. Rien d'autre :
l'expéditeur est implicite (c'est l'autre bout du lien).

### 8.2 Fichiers (port 2, canal 1)

Chaque message commence par un octet de commande. Un « nom » est toujours
précédé de sa longueur : longueur u8 + UTF-8 (1 à 255 octets).

| Code | Commande | Contenu | Sens |
|---|---|---|---|
| `0x01` | OFFRE | id (u8), taille (u32), CRC-32 (u32), nom | celui qui envoie |
| `0x02` | ACCEPTE | id | celui qui reçoit |
| `0x03` | REFUSE | id, code (§5.1 : `3` plus de place, `4` refusé) | celui qui reçoit |
| `0x04` | BLOC | id, position (u32), données | celui qui envoie |
| `0x05` | FIN | id | celui qui envoie |
| `0x06` | RÉSULTAT | id, `0` ok / `1` CRC faux / `2` écriture impossible | celui qui reçoit |
| `0x07` | LISTE? | filtre d'extension (ex. `py`, sans longueur), vide = tout | Pi → calculatrice |
| `0x08` | LISTE | suite de (taille u32, nom) | calculatrice → Pi |
| `0x09` | DEMANDE | nom | Pi → calculatrice (la calculatrice répond par une OFFRE) |
| `0x0A` | ANNULE | id | les deux |
| `0x0B` | SUPPRIME | nom | Pi → calculatrice (réponse : RÉSULTAT id `0`, `0` supprimé / `2` absent) — **ajout de NUM** |

- CRC-32 : IEEE 802.3 (celui de `zlib.crc32` en Python). Sur la
  calculatrice, `Link::Crc32` (`frame.h`) ; `Ion::crc32Byte` n'est **pas** le
  même.
- **Identifiants** : choisis par celui qui fait l'OFFRE, de 1 à 255 (jamais
  0), propres à chaque sens. Un BLOC, une FIN ou un RÉSULTAT désigne donc
  sans ambiguïté le transfert de l'un ou l'autre sens ; ANNULE est comparé
  aux deux.
- Les noms sont ceux du stockage de la calculatrice (`script.py`,
  `f.func`…).
- **Un seul transfert à la fois par sens** (v1). Une nouvelle OFFRE du Pi
  remplace une réception en cours (la copie partielle est supprimée). Une
  DEMANDE pendant un envoi de la calculatrice, ou d'un fichier absent, reçoit
  REFUSE avec l'id `0` et le code `4`.

**Calculatrice : réception** (`apps/shared/link/file_service.cpp`).
- Elle n'accepte que des **scripts Python** dont le nom est valide pour
  l'application Python : `([a-z_][a-z0-9_]*)\.py`, au plus 63 octets. Le
  reste reçoit REFUSE `4`.
- Un script est stocké comme dans l'application Python : un octet d'état
  (`0x01`, import automatique dans la console ; celui de l'ancienne version
  s'il y en a une), le texte, puis `\0`. **Sur la liaison, seul le texte
  circule** : la taille et le CRC de l'OFFRE portent sur le texte.
- **Fins de ligne** : la calculatrice stocke les scripts en LF, comme son
  éditeur. À la réception, CRLF et CR seuls deviennent LF et un BOM UTF-8 en
  tête est retiré (au fil des blocs, un CRLF à cheval sur deux BLOC compris).
  La taille et le CRC-32 de l'OFFRE portent sur les octets **envoyés** : le
  CRC est vérifié sur les octets reçus, avant conversion. Le texte stocké
  peut donc être plus court que la taille annoncée ; la place est réservée
  pour la taille annoncée, et le surplus est rendu à la FIN. Un script relu
  (DEMANDE) revient en LF (`pi-sim get --crlf` remet des fins de ligne
  Windows).
- **Contrainte calculatrice** : le stockage utilisateur fait 64 Ko en tout.
  À l'OFFRE, la calculatrice vérifie la place libre (en-tête et nom de
  l'enregistrement compris) et répond REFUSE `3` si elle manque. Sinon elle
  crée tout de suite l'enregistrement temporaire `numlink.tmp` à sa taille
  finale (sans tampon en RAM : il prend d'abord toute la place libre, puis
  rend le surplus) et écrit chaque BLOC à sa position.
- Les BLOC doivent arriver dans l'ordre (le canal 1 le garantit) et ne pas
  dépasser la taille annoncée ; sinon RÉSULTAT `2` et la copie est
  supprimée.
- À la FIN : si la taille reçue ou le CRC-32 ne correspondent pas, RÉSULTAT
  `2` ou `1` et la copie est supprimée. Sinon l'ancienne version (s'il y en
  a une) est supprimée, la copie prend le nom définitif, RÉSULTAT `0`.
- Pas assez de place pour la copie et l'ancienne version ensemble, mais
  assez en supprimant l'ancienne : l'ancienne est supprimée à l'OFFRE et le
  fichier est écrit directement sous son nom (en cas d'échec, il n'y a alors
  plus de version du tout).
- En cas d'ANNULE, de `RESET` du canal 1, de session perdue ou de sortie de
  l'application, la copie partielle est supprimée. Un `numlink.tmp` resté
  après un redémarrage est supprimé à la prochaine ouverture de la liaison.

**Calculatrice : émission.** Sur DEMANDE : OFFRE (taille et CRC du texte
pour un script, de l'enregistrement brut sinon), puis après ACCEPTE les BLOC
(MTU − 6 octets de données chacun), puis FIN ; le transfert se termine au
RÉSULTAT. Si le fichier change ou disparaît en cours de route : ANNULE.
LISTE? reçoit une LISTE, en plusieurs trames si besoin (`numlink.tmp`
n'y figure pas ; taille du texte pour un script). Les envois longs (BLOC,
LISTE) laissent toujours une place libre dans la fenêtre du canal 1 pour les
réponses.

**`pi-sim`** (`pisim/files.py`) : `python -m pisim ls [ext]`,
`send FICHIER [--name NOM]`, `get NOM [DESTINATION] [--crlf]`, `rm NOM`, ou `/ls`,
`/send`, `/get`, `/rm` dans la console du chat. Il garde au plus deux
fenêtres de BLOC d'avance ; le chat continue pendant un transfert.

### 8.3 Console (port 3, canal 2)

Lignes de texte UTF-8 : `ping` → `pong`, `version` → version de NUM,
`free` → place libre. Sert au diagnostic depuis `pi-sim`.

### 8.4 Jeux et flux (ports 16–31, canal 3)

Format libre, défini par chaque application. Recommandation : premier octet
= type de message de l'application.

**Pong** (app Pong, port 16, « dernière valeur seulement » des deux côtés).
La calculatrice fait foi pour la balle et le score ; le Pi ne déplace que la
raquette de droite. Petit-boutiste.

| Message | Sens | Contenu |
|---|---|---|
| `0x01` ÉTAT (29 octets) | calculatrice → Pi, 30 fois par seconde | n° d'image u16, heure calculatrice u32 (ms), écho de l'heure du Pi u32, délai de l'écho u16, balle x i16, y i16, raquette gauche i16, droite i16 (haut), score gauche u8, droit u8, largeur u16, hauteur u16 du terrain, hauteur de raquette u8, taille de balle u8 |
| `0x02` RAQUETTE (13 octets) | Pi → calculatrice, à chaque ÉTAT (et au moins toutes les 50 ms) | raquette droite i16, heure du Pi u32 (ms), écho de l'heure de la calculatrice u32, délai de l'écho u16 |

- Chaque côté mesure l'aller-retour avec l'écho de sa propre heure (`0` =
  pas encore d'écho), moins le **délai de l'écho** : le temps pendant
  lequel l'autre côté a gardé cette heure avant de la renvoyer (sans lui,
  l'attente du prochain ÉTAT, jusqu'à 33 ms, compterait dans la mesure).
- **Boucle de jeu de la calculatrice** : la physique avance par pas fixes
  de 16 ms (rattrapage limité à 4 pas après une pause), à chaque
  `LinkData` ou au minuteur ; rien n'attend le Pi. L'ÉTAT part 30 fois par
  seconde, à cadence régulière. La raquette du Pi est **interpolée** : à
  chaque RAQUETTE, elle glisse de sa position affichée à la nouvelle, en
  autant de temps qu'il s'en est écoulé depuis la précédente (10 à 100 ms).
- La calculatrice affiche images/s, aller-retour, messages du Pi par seconde
  et pertes ; `python -m pisim pong [--auto]` affiche états/s, aller-retour
  et pertes.

---

### 8.5 Banc de mesure (port 4)

Sert à mesurer la liaison (`python -m pisim bench`). La session de la
calculatrice y répond elle-même, quelle que soit l'application qui a ouvert
la liaison ; les commandes ne sont pas livrées à l'application.

Commandes, du Pi vers la calculatrice, sur le canal 2 :

| Charge | Effet |
|---|---|
| `01` | remet à zéro les compteurs |
| `02` | demande un rapport de réception : réponse `82` |
| `03` + durée u16 (ms, ≤ 60 000) [+ fenêtre u16] | la calculatrice envoie des trames du canal 3, port 4, de taille MTU, aussi vite que la liaison les prend, pendant cette durée ; puis réponse `83`. Avec une fenêtre non nulle (Bluetooth), jamais plus de trames envoyées que le Pi n'en a accusé par `05` |
| `04` + marche u8 (`1`/`0`) | mode écho : chaque trame reçue sur le canal 3, port 4, est renvoyée telle quelle (par la file du canal 3, donc écrasable) |
| `05` + trames u32 | accusé de l'envoi à fenêtre : trames reçues depuis le `03`, trous de numérotation compris (une trame perdue ne bloque pas l'envoi). Ignoré au-delà de ce qui est parti |

Réponses, sur le canal 2, port 4, 37 octets : code (1 octet), octets u32,
trames u32, trous de numérotation u32, trames écrasées u32 (files du canal
3, tous ports), puis, depuis la remise à zéro, requêtes USB reçues u32,
passages du service USB qui ont trouvé des requêtes u32, temps passé dans
ces passages u32 (ms), images dessinées pendant la liaison u32 (attentes du
signal de l'écran) et temps passé à attendre ce signal u32 (ms) ; ces cinq
derniers valent 0 hors USB. Les versions précédentes s'arrêtaient à 29
octets (sans les images) ; `pi-sim` accepte les deux. Pour `82` : ce que
la calculatrice a reçu sur le canal 3, port 4, depuis la remise à zéro. Pour
`83` : ce qu'elle a envoyé (trous = 0).

Le canal 3 se mesure en écho : `pi-sim` envoie 100 trames/s de 13 octets
(marque `0xEC`, numéro u32, heure u64) et chronomètre leur retour, d'abord
seul, puis pendant des envois et lectures de `numbench.py` enchaînés sur le
canal 1. Il affiche trames/s revenues, pertes, aller-retour moyen et
maximal, trames écrasées des deux côtés et le débit du fichier pendant la
mesure.

En USB, chaque mesure de débit et de canal 3 est suivie de deux ou trois
lignes « USB » : échanges par seconde, requêtes ÉCRIRE, LIRE (dont non
vides) et ÉTAT par seconde, trames par ÉCRIRE et par LIRE non vide, durée
moyenne et maximale de chaque requête vue de `pi-sim`, puis côté
calculatrice les requêtes reçues par seconde, la part du temps passée à
servir l'USB, les images dessinées par seconde et la part du temps passée à
attendre l'écran.

La latence se mesure avec `PING`/`PONG` (§5.1). Le débit du canal 1 se
mesure avec le service fichiers (§8.2) : `pi-sim` envoie puis relit un
script `numbench.py` (32 Ko par défaut, divisé par deux tant que la
calculatrice répond REFUSE `3`), compare, puis le supprime (SUPPRIME).

---

### 8.6 Vidéo (port 17, canaux 3 et 2)

App **Vidéo** : `pi-sim` envoie des images en **tuiles** sur le canal 3, la
calculatrice les dessine directement à l'écran, sans tampon d'image complet.
Commandes : `python -m pisim library` (bibliothèque, §8.7),
`python -m pisim video FICHIER` (vidéo, GIF, PNG animé, `.numv` ou dossier
d'images) et `python -m pisim stream` (mire générée). Petit-boutiste.

**Formats** (octet « format ») :

| Code | Nom | Image envoyée | Affichage | Tuile | Codage |
|---|---|---|---|---|---|
| 0 | `320x240-16bits` | 320 × 240 | ×1 | 32 × 15, LZ4 (sinon deux 16 × 15 brutes, 480 octets) | RGB565 |
| 1 | `160x120-16bits` | 160 × 120 | ×2 | 32 × 15, LZ4 (sinon deux 16 × 15 brutes) | RGB565 |
| 2 | `160x120-palette` | 160 × 120 | ×2 | 32 × 30, LZ4 (sinon deux 32 × 15 brutes) | index 8 bits, palette (PALETTE, sinon fixe) |
| 3 | `320x240-palette` | 320 × 240 | ×1 | 32 × 30, LZ4 (sinon deux 32 × 15 brutes) | index 8 bits, palette (PALETTE, sinon fixe) |
| 4 | `160x120-yuv420` | 160 × 120 | ×2 | 32 × 16 (dernière rangée 32 × 8), LZ4 (sinon deux 16 × 16 brutes, 384 octets) | YUV 4:2:0, 12 bits par pixel |
| 5 | `320x240-yuv420` | 320 × 240 | ×1 | 32 × 16, LZ4 (sinon deux 16 × 16 brutes) | YUV 4:2:0 |

Dans un nom de fichier, `-160x120-256c`, `-320x240-palette`,
`-320x240-16bits`, `-320x240-yuv420`… choisissent le format (`--format` l'impose ; sinon
`160x120-palette`).

**Tuile** (canal 3, Pi → calculatrice), en-tête de 12 octets puis les données :

| Octets | Champ |
|---|---|
| 0 | type `0x01` |
| 1–2 | n° d'image u16 (fait le tour) |
| 3–4 | n° de tuile u16, continu d'une image à l'autre (sert à compter les pertes) |
| 5–6, 7–8 | x, y u16, en pixels de l'image envoyée (avant agrandissement) |
| 9, 10 | largeur, hauteur u8 |
| 11 | codage : bits 0–3 = `0` RGB565 (2 octets par pixel, petit-boutiste), `1` index bruts (1 octet par pixel), `2` index compressés en **bloc LZ4** (sans taille en tête), `3` RGB565 compressé en bloc LZ4, `4` YUV 4:2:0 (largeur et hauteur paires : Y, largeur × hauteur octets, puis Cb et Cr, (largeur/2) × (hauteur/2) octets chacun, ligne par ligne), `5` YUV 4:2:0 compressé en bloc LZ4 ; bits 4–5 réservés (0) ; bit 6 = agrandi ×2 ; bit 7 = dernière tuile de l'image |

- Les pixels vont ligne par ligne. La tuile doit tenir dans l'écran une
  fois agrandie ; sinon (ou longueur incohérente, codage inconnu, bloc LZ4
  abîmé ou trop court), elle est ignorée.
- **LOT DE TUILES** `0x02` (NUM) : `0x02`, puis pour chaque tuile sa
  longueur u16 et le message TUILE entier, dans l'ordre. `pi-sim` groupe
  ainsi les tuiles quand le MTU négocié dépasse 1024 (calculatrice récente
  en USB ou TCP) : ~4 tuiles par trame de ≤ 2036 octets, 5 fois moins de
  trames. Avec un MTU de 512, chaque tuile part seule, comme avant. La
  calculatrice traite chaque tuile du lot comme une TUILE reçue seule
  (`NextBatchedTile`, `VideoController::receiveTile`).
- **Taille** : charge ≤ 500 octets, donc trame ≤ 512 octets ; quatre trames
  remplissent exactement un ÉCRIRE de 2048 octets (§6.3). Une tuile que LZ4
  ne ramène pas sous 488 octets part en deux tuiles brutes : 32 × 30 en
  palette → deux 32 × 15 ; 32 × 15 en RGB565 → deux 16 × 15 (moitiés
  gauche et droite) ; 32 × 16 en YUV → deux 16 × 16. Une tuile
  décompressée fait au plus 960 octets (768 en YUV). **MTU** : les tuiles
  gardent cette taille ; un MTU de 2036 sert à les grouper (LOT DE TUILES),
  pas à les agrandir : une trame perdue n'efface qu'un lot de petites
  tuiles, et le coût par trame (encodage et file de `pi-sim`, CRC,
  décodeur, gestionnaire) est payé 5 fois moins souvent.
- **Dessin sur la calculatrice** (`VideoController::drawTile`) : une
  tuile part à l'écran en un seul envoi (une fenêtre, puis les pixels),
  par bandes de 2 048 pixels au plus, et non plus ligne par ligne ; chaque
  fenêtre coûte trois commandes à l'écran. Une tuile RGB565 non agrandie,
  décompressée dans un tampon aligné, part telle quelle, sans conversion.
  Les autres sont converties sans test par pixel, deux pixels à la fois ;
  en YUV, deux lignes partagent leur chrominance et la saturation est une
  instruction `usat` avec décalage. Résultat identique au bit près (test
  `video_fast_expand_matches_reference`). Autour du badge « 2x », le
  dessin repasse ligne par ligne.
- **Palette** (codages 1 et 2) : celle du dernier message PALETTE du flux ;
  sans PALETTE (le DÉBUT la remet), 256 couleurs fixes : index
  `42·r + 6·v + b` (r 0–5, v 0–6, b 0–5) pour un cube de 6 × 7 × 6
  niveaux, valeurs `r·255/5`, `v·255/6`, `b·255/5` ; puis 252–255 = gris
  `0x24`, `0x49`, `0xB6`, `0xDB`. La calculatrice garde la palette en
  RGB565 (512 octets) et convertit chaque index au dessin.
- **Palette adaptative** (`pi-sim`, formats palette) :
  - source déjà en palette (GIF à palette globale) : index et palette
    **repris tels quels**, sans requantifier ni retramer (Pillow garde les
    images en mode « P » tant que la palette ne change pas ; un GIF à
    palettes locales passe en couleurs vraies à la première image qui
    change de palette, et suit alors le cas suivant) ;
  - autres sources : palette de 256 couleurs calculée (médiane, Pillow) sur
    la première image, puis à chaque **changement de scène** (vignettes
    16 × 12 : écart moyen > 24 sur 255, au plus une fois toutes les 15
    images) ; une image de peu de couleurs complète sa palette avec la
    palette fixe, pour les couleurs qui arrivent ensuite. Chaque image y
    est ramenée avec `--dither` : `bayer` (défaut : ordonné 4 × 4, amplitude
    16, léger et stable d'une image à l'autre, donc les tuiles inchangées le
    restent), `none`, ou `fs` (Floyd-Steinberg : plus fin à l'arrêt, mais
    tout changement se propage au reste de l'image, et `--delta` et les
    `.numv` n'économisent presque plus rien) ;
  - nouvelle palette : `pi-sim` attend que les tuiles déjà parties soient
    écrites, envoie PALETTE, attend son accusé de réception, puis envoie
    une image complète.
  - L'ancienne palette fixe (tramage ordonné d'amplitude 40) reste pour la
    mire et `video --check --capture` (colonne « avant »).
- **YUV 4:2:0** (codages 4 et 5) : luminance à pleine résolution,
  chrominance moyennée sur 2 × 2 pixels, soit 1,5 octet par pixel au lieu
  de 2. Convention JPEG (BT.601, pleine échelle, comme `YCbCr` de Pillow) ;
  la calculatrice convertit en RGB565 en virgule fixe 16 bits :
  R = Y + 1,402 (Cr − 128), V = Y − 0,344 (Cb − 128) − 0,714 (Cr − 128),
  B = Y + 1,772 (Cb − 128), bornés à 0–255 ; les termes de chrominance
  servent à deux pixels.
- **Dessin** : la calculatrice reçoit la tuile pendant `Session::update`
  (livraison directe au gestionnaire du port, sans passer par la file du
  canal 3, qui ne garde que 2 trames). À la première tuile d'une nouvelle
  image, elle attend le signal de l'écran (l'USB est servi pendant
  l'attente), puis dessine chaque ligne (et sa copie si ×2) en un seul
  envoi. Une tuile perdue laisse l'ancienne en place.
- **Pertes** : trous dans les n° de tuile (écart de 1 à 32 767) ; une
  tuile en retard ne compte ni comme perte ni comme recul.
- **`--delta`** (par défaut pour `video` et `library`, `--no-delta`
  l'enlève ; pas pour la mire de `stream`) : `pi-sim` n'envoie que les
  tuiles qui ont changé (comparées octet à octet avant compression, dans
  tous les formats), plus 1/30 des autres à chaque image (renouvellement
  tournant, pour réparer les pertes) ; image complète au début, à chaque
  palette et sur demande (IMAGE COMPLÈTE).
- Débit côté `pi-sim` : au plus 64 trames en attente en USB, cadence limitée
  par `--fps` (30 par défaut), images identiques sautées.
- **Temps réel** (vraies vidéos : `video`, `library`) : l'horloge de la
  vidéo avance avec le temps réel, jamais plus lentement. `pi-sim` mesure
  ce que coûte l'envoi d'une image (moyenne de la dernière seconde :
  conversion, puis attente de place dans la liaison ; une image clé ou une
  PALETTE seule ne compte donc que pour 1/30) ; si c'est plus que la durée d'une
  image de la source, il n'en envoie qu'**une sur n**, à intervalles
  réguliers, au lieu de prendre au hasard celle qui se trouve prête. n va
  de 1 à 10 par paliers de 1/8 (1,125, 1,25, 1,5…) : le coût mesuré + 5 %,
  arrondi au palier supérieur ; une sur 1,5 envoie 2 images sur 3, à
  l'image de la source la plus proche de chaque instant visé. n redescend
  au plus toutes les 0,5 s, directement à ce que permet le coût mesuré
  (marge de 15 %), quand la liaison suit de nouveau. Avant, n était entier : un film à 15 i/s dont 11
  passaient tombait à une sur 2 (7,5 i/s) ; il est maintenant à une sur
  1,5 (10 i/s). La cadence de la
  source est la plus courte durée d'image vue (GIF à 60/70 ms), `--fps`
  au plus. Les images jamais montrées sont comptées (« images sautées »),
  annoncées dans POSITION et FIN, et affichées dans le Bilan. La mire de
  `stream` part toujours au plus vite.
- **Adaptation au débit** (vidéos converties à la demande, `library`) :
  d'abord moins d'images par seconde, régulièrement et par paliers fins,
  jusqu'à 7,5 i/s (une sur 2 à 15 i/s, une sur 4 à 30 i/s) ; si ça ne suffit pas, la
  **qualité** baisse d'un cran par seconde (5 crans) : les tuiles qui
  ont changé de moins de 4, 8, 16, 32 puis 64 (écart 0-255 mesuré à la
  conversion, voir « tolérance » au §8.7) attendent, 2 s au plus, avant
  de partir. Quand la liaison a de nouveau de la marge, la qualité
  remonte d'abord, les images/s ensuite. Le bilan de pi-sim donne le
  niveau atteint et les tuiles laissées de côté.
- **Tuiles déjà à l'écran** : pi-sim retient ce qu'il a envoyé à chaque
  place ; une tuile identique ne repart pas (les images clés d'une vidéo
  convertie ont toutes leurs tuiles, pour l'avance, mais seules celles
  qui diffèrent de l'écran partent). Une nouvelle palette, une
  préparation ou une avance remettent tout à zéro (l'écran entier part).

**Messages de contrôle** (canal 2, port 17) :

| Message | Sens | Contenu |
|---|---|---|
| `0x10` DÉBUT | Pi → calculatrice | format u8, largeur u16, hauteur u16, agrandissement u8, drapeaux u8 (bit 0 delta, bit 1 boucle), images/s max u8, longueur du nom u8, nom (UTF-8 NFKD, ≤ 32 octets) |
| `0x12` PALETTE | Pi → calculatrice | premier index u8, nombre n u8, puis n couleurs RGB565 u16 (premier + n ≤ 256 ; 100 couleurs au plus par message, donc 3 messages pour 256) ; s'applique aux tuiles qui suivent |
| `0x11` FIN | Pi → calculatrice | images envoyées u32, tuiles envoyées u32, durée u32 (ms), images sautées u32 (facultatif, @13) |
| `0x90` BILAN (33 octets) | calculatrice → Pi, à la FIN, au STOP et en quittant l'app | durée u32 (ms, pauses exclues) @1, images reçues u32 @5, octets u32 @9, tuiles u32 @13, tuiles perdues u32 @17, images/s minimal ×10 u16 @21, format u8 @23, largeur u16 @24, hauteur u16 @26, temps de service USB u32 (ms) @28, raison u8 @32 (`0` FIN, `1` STOP (Retour), `2` app quittée) ; depuis la partie 3, 45 octets : images sautées u32 @33 (selon le Pi), décodage u32 @37 et écran u32 @41 (µs par image reçue) ; 49 octets : service USB u32 @45 (µs par image reçue, interruption comprise) ; 53 octets : réception u32 @49 (µs par image reçue : `Session::update` hors tuiles, c'est-à-dire lecture du tampon USB, découpage en trames et CRC ; décodage + écran + réception + USB = temps de la calculatrice par image, affiché dans le Bilan et la colonne « calc. » des bancs). `pi-sim` lit aussi les BILAN de 33, 45 et 49 octets |
| `0x13` BILAN ? | Pi → calculatrice | vide : renvoyer le BILAN du dernier flux (pi-sim le demande chaque seconde tant qu'il ne l'a pas reçu après la FIN, 6 s au plus ; la calculatrice le renvoie aussi d'elle-même tant qu'il n'est pas confirmé) |
| `0x91` IMAGE COMPLÈTE | calculatrice → Pi | demande de renvoyer toutes les tuiles (bandeau masqué) ; avec haut u16 et bas u16 (lignes de l'écran, bas exclu), seulement les tuiles de cette bande (barre de lecture cachée) ; un Pi d'avant renvoie tout l'écran |

- `pi-sim` attend l'accusé de réception du DÉBUT avant la première tuile.
  Des tuiles sans DÉBUT (app ouverte en plein flux) démarrent quand même un
  flux, format déduit de la tuile.
- Le BILAN part à la FIN, au STOP (Retour) et quand on quitte l'app
  (Home, On/Off) : dans ce dernier cas, la calculatrice attend son accusé
  de réception (150 ms au plus) avant le BYE, et `pi-sim` garde les
  messages reçus quand la session se ferme (un nouveau HELLO les efface),
  puis attend le BILAN 200 ms. Si la liaison tombe, la calculatrice
  affiche son bilan sans l'envoyer. Une pause ne compte ni dans la durée
  ni dans les fenêtres d'une seconde. Les images/s minimales se calculent par
  fenêtres d'une seconde, la première exclue (moyenne s'il y en a moins de
  deux) ; % USB = temps de service ÷ durée (0 en TCP).
- **Écran** : la liste de la bibliothèque (§8.7), ou « En attente de
  pi-sim… » sans bibliothèque ; pendant le flux, plein écran, avec un
  bandeau en bas (images/s, Ko/s, tuiles perdues, % USB, position) que
  ↑/↓ masque ou affiche ; OK/EXE pause et reprise (« En pause » dans le
  bandeau), ←/→ recul/avance de 5 s, Boîte à outils garde la barre de
  lecture affichée (un second appui la laisse se cacher), Retour arrête
  (STOP) ; à la fin,
  l'écran **Bilan** (raison, durée, images reçues et sautées, images/s
  moyen et minimal, Ko/s moyen, tuiles perdues en nombre et en %, format
  et résolution, % USB, temps de décodage et d'écran par image) jusqu'à un appui, puis la liste. Home quitte en un
  appui (Retour aussi, depuis la liste). La liaison n'est ouverte que tant
  que l'app est à l'écran.
- **Barre de lecture** (comme YouTube, `progress.*`, `ProgressView`) :
  13 pixels au-dessus de la ligne de mesures (ou en bas de l'écran si
  elle est masquée) : temps écoulé, piste (lu en rouge, déjà converti en
  gris clair, reste en gris foncé) avec un repère rond, temps restant et
  durée totale (mm:ss, h:mm:ss au-delà d'une heure). Position : POSITION
  (une par seconde), avancée entre deux avec l'horloge de la calculatrice
  pendant la lecture ; converti : position + avance de CONSO. Elle se
  montre 3 s au début, après une reprise et à chaque ←/→ (elle reste tant
  qu'on avance ou recule, et pendant la préparation qui suit), toute la
  pause, ou en permanence (Boîte à outils). Redessinée seulement quand
  une seconde ou un pixel change, chaque pixel peint une fois. Cachée :
  ses pixels restent jusqu'à ce que les tuiles de sa bande, demandées
  par IMAGE COMPLÈTE avec bande, les recouvrent (pas de passage par le
  noir) ; les tuiles ne descendent pas sous elle tant qu'elle est là.
- **Coût de calcul** : la calculatrice chronomètre chaque tuile au
  compteur de cycles (`Ion::Timing::cycleCount`, DWT à 216 MHz ; le
  simulateur compte en nanosecondes) : décodage (LZ4 et conversion des
  couleurs : palette, RGB565 ou YUV) d'un côté, envoi des lignes à l'écran
  de l'autre. Le Bilan et le BILAN donnent les deux en ms par image.
- `pi-sim` affiche le bilan de la calculatrice à côté de ses propres
  chiffres. Bancs : `stream --bench` passe chaque format (les six) 10 s sur
  la mire ; `library --bench [--bench-seconds 10]` passe chaque vidéo de la
  bibliothèque, en temps réel avec `--delta`, et, pour une source en
  16 bits, aussi en YUV de même taille (l'app Vidéo ouverte suffit : chaque
  DÉBUT lance un essai). Les deux finissent par le même tableau : images/s
  (moyenne, minimum), Ko/s, images sautées, pertes, décodage et écran
  (ms/image), % USB. `--link ep0` ou `--link bulk` pour comparer.

Mesures (mire, sans `--delta`, `stream --bench`) :

| Format | TCP (simulateur, Mac) | USB ep0 (e51dac2ba) | USB ep0 (ec6af371d) | USB bulk (ec6af371d) | bulk, réception 24 Ko (partie 1) |
|---|---|---|---|---|---|
| 320x240-16bits | 14–17 images/s, 2,2–2,7 Mo/s, 0 % perdu | 0,9 image/s | 11,1 images/s | 6,8 images/s | à mesurer |
| 160x120-16bits | 30 images/s, 0 % perdu | 3,2 images/s | 30,1 | 24,4 | à mesurer |
| 160x120-palette | 30 images/s, ~63 Ko/s, 0 % perdu | 27 images/s (mire très compressible) | 30,0 | 30,0 | à mesurer |
| 320x240-palette | — | — | 19,6 | 13,1 | à mesurer |

Bibliothèque (`library`, bulk, ec6af371d ; vraies vidéos à 15 images/s,
image utile 180 × 100) : 160x120-16bits 7,2 images/s (207 Ko/s, 46 images
reçues sur 90), 160x120-palette 14,0 images/s (148 Ko/s),
320x240-16bits 1,9 image/s (199 Ko/s, 13 sur 90), 320x240-palette
4,7 images/s (164 Ko/s) ; 0 perte. Les versions 16 bits saturaient le sens
Pi → calculatrice (le plafond de 200 Ko/s expliqué au §6.5).

Palette adaptative (partie 2, mesuré sur Mac, conversion seule) : la
qualité coûte du débit, car une palette fine se compresse moins bien en
LZ4 et le tramage léger change plus de tuiles. Débit nécessaire à
15 images/s avec `--delta` :

| Source → format | Palette fixe (avant) | `bayer` | `none` | `fs` |
|---|---|---|---|---|
| `test-160x120-256c.gif` → 160x120-palette | 98 Ko/s | 123 Ko/s (palette du GIF, `--dither` sans effet) | = | = |
| `test-320x240-256c.gif` → 320x240-palette | 322 Ko/s | 418 Ko/s (palette du GIF) | = | = |
| `test-160x120-16bits.png` → 160x120-palette | 143 Ko/s | 194 Ko/s | 183 Ko/s | 192 Ko/s |
| `test-320x240-16bits.png` → 320x240-palette | 463 Ko/s | 727 Ko/s | 630 Ko/s | 717 Ko/s |

3 palettes pour ces PNG (une par plan), conversion 0,3–0,6 ms par image
(`fs` : 0,5–1,4 ms). Simulateur (TCP), `test-320x240-16bits.png` en
320x240-palette, `--delta` : 14,0 images/s, 0 perte. Captures
avant/après (source | palette fixe | nouvelle conversion) dans
[`docs/captures/`](captures/), produites par
`python -m pisim video --check FICHIER --capture IMAGE.png --at 3
[--format …] [--dither …]` : `gif-160x120.png`, `gif-320x240.png` (palette
du GIF) et `png-320x240-{bayer,none,fs}.png` (palette adaptative).

Partie 3, simulateur (TCP, Mac ; décodage et écran < 0,2 ms par image sur
le Mac, sans valeur pour la calculatrice) :

| Banc | 160x120-16bits | 160x120-yuv420 | 160x120-palette | 320x240-16bits | 320x240-yuv420 | 320x240-palette |
|---|---|---|---|---|---|---|
| `stream --bench` (mire, sans delta) | 29,5 images/s, 109 Ko/s | 29,4, 152 Ko/s | 29,4, 62 Ko/s | 29,5, 393 Ko/s | 29,4, 527 Ko/s | 29,5, 216 Ko/s |
| `library --bench` (échantillons, 15 images/s, delta) | 15,3, 432 Ko/s | 15,3, 319 Ko/s | 15,0, 198 Ko/s (GIF) | 15,2, 1541 Ko/s | 15,3, 1179 Ko/s | 14,9, 669 Ko/s (GIF) |

0 perte, 0 image sautée. Sur une vraie vidéo, le YUV fait 26 % de moins
que le 16 bits (le gain théorique est de 25 % ; LZ4 compresse un peu
mieux la luminance seule), pour une image très proche
([`captures/png-320x240-yuv420.png`](captures/png-320x240-yuv420.png) :
source | 16 bits | YUV). Sur la mire (aplats de couleurs), LZ4 compresse
mieux le RGB565 que le YUV : c'est la vraie vidéo qui compte. `.numv`
de `test-320x240-16bits.png` : 1560 Ko/s en 16 bits, 1168 Ko/s en YUV.

Sur la calculatrice (à mesurer : colonnes « décodage » et « écran » de
`library --bench`, en ep0 et en bulk) : la conversion YUV coûte une
quinzaine d'opérations par pixel, attendu de l'ordre de 1 à 2 ms par
image en 160x120 et de 5 à 8 ms en 320x240, à comparer à l'écran
(~5 ms pour 320 × 240 pixels).

Avec `--delta` en TCP : 29,9 images/s pour les trois formats (1909, 479 et
49,6 Ko/s).

Débit nécessaire des échantillons (`samples/test-*`, prises de vue, 15
images/s, préparés en `.numv`) : 160x120-palette ~160 Ko/s (tient en
endpoint 0), 320x240-palette ~520 Ko/s, 320x240-16bits ~1,5 Mo/s (bulk).

### 8.7 Bibliothèque de vidéos (port 18, canal 2)

`python -m pisim library [DOSSIER…]` sert les fichiers d'un ou plusieurs
dossiers (par défaut `tools/pi-sim/samples` et `tools/pi-sim/videos`) :
`.numv` (ci-dessous, sans décodeur), GIF, PNG animés, WebP (Pillow),
vidéos (PyAV, sinon ffmpeg). Les fichiers sont vérifiés **avant** de
chercher la calculatrice (les illisibles sont signalés et grisés), puis à
chaque LISTE. Une seule source par film suffit : la calculatrice envoie ses
réglages dans LIRE, pi-sim convertit à la demande (ci-dessous,
« Conversion à la demande ») ; un `.numv` part tel quel si les réglages demandent son format, sinon il est converti comme une vidéo (images recomposées à partir de ses tuiles). Au plus 40 vidéos, noms uniques d'au plus 48 octets (UTF-8
NFKD) ; un nom plus long est coupé à une espace et suivi de « ... ». Le
DÉBUT n'en porte que 32 octets : le Bilan reprend le nom de la liste.

**Calculatrice → Pi** :

| Message | Contenu |
|---|---|
| `0x20` LISTE | — (envoyé à la connexion et au retour à la liste) |
| `0x21` LIRE | nom (UTF-8) ; si le Pi accepte les réglages (FIN DE LISTE, bit 0) : nom, `0`, puis les réglages (7 octets, ou 11 avec le son, ci-dessous) ; sinon le nom seul, jusqu'à la fin du message |
| `0x22` PAUSE | — |
| `0x23` REPRENDRE | — |
| `0x24` AVANCE | secondes i16 (négatif : recule) |
| `0x25` STOP | — (la calculatrice envoie ensuite son BILAN, §8.6) |
| `0x26` VITESSE | pourcentage u16 (`100` normale, `200` : 2x tant que OK est tenu sur la calculatrice). Un Pi plus ancien l'ignore |
| `0x28` MINIATURE ? | n° u16 : une demande à la fois, la première ligne visible dont la miniature manque ; abandonnée après 3 s (cadre gris). Un Pi plus ancien l'ignore |
| `0x27` VOLUME | volume u8 (%), muet u8 (0 ou 1) : Alpha + et Alpha − pendant la lecture (0 : muet). Le Pi le garde pour ce casque et règle le volume absolu du casque (AVRCP : SoftVolume coupé dans bluealsa, `bluealsa-cli volume`) ; sans volume absolu, il relance le son avec un gain logiciel (jusqu'à +4 dB à 100 %, limiteur contre la saturation). Le Pi l'envoie aussi à la calculatrice au départ d'une lecture. Un Pi plus ancien l'ignore |

**Pi → calculatrice** :

| Message | Contenu |
|---|---|
| `0xA0` ENTRÉE | n° u16 @1, total u16 @3, durée u32 (ms) @5, format u8 @9, largeur u16 @10, hauteur u16 @12, images u32 @14 (0 : inconnu), longueur du nom u8 @18, nom @19, puis état u8 (facultatif : `0` lisible, `1` aucun décodeur vidéo sur le Pi, `2` illisible ; la calculatrice grise la vidéo et donne la raison), puis drapeaux u8 (facultatif ; bit 0 : miniature disponible, à demander par MINIATURE ? ; bit 1 : extension du fichier à afficher). Si le bit 1 est présent, les 1 à 5 derniers octets contiennent l’extension ASCII en minuscules sans le point. Le nom transmis dans LIRE reste le nom complet de l’entrée. Les champs format de lecture, taille et images ne sont plus utilisés par la calculatrice |
| `0xA1` FIN DE LISTE | total u16, drapeaux u8 (facultatif ; bit 0 : réglages acceptés dans LIRE) |
| `0xA2` POSITION | position u32 (ms), durée u32 (ms, 0 : inconnue), drapeaux u8 (bit 0 : en pause), images sautées depuis le début u32 (facultatif, @10) ; chaque seconde pendant la lecture, et tout de suite après PAUSE, REPRENDRE, AVANCE ou VITESSE |
| `0xA3` ERREUR | texte (UTF-8 NFKD) : vidéo introuvable ou illisible |
| `0xA4` PRÉPARATION | pourcentage u8 @1, secondes prêtes ×10 u16 @2 (facultatif) : le Pi convertit encore, la lecture attend ; la calculatrice remplace l'image par « Préparation n % » jusqu'à la tuile suivante (~4 fois par seconde) |
| `0xA6` MINIATURE | n° u16 @1, largeur u8 @3, hauteur u8 @4, première ligne u8 @5, lignes u8 @6, puis les pixels RGB565 petit-boutistes de ces lignes (40×30 ; 3 lignes par message, la charge du canal 2 étant ≤ 255 octets). Aucune ligne : pas de miniature. La calculatrice ne garde rien : elle dessine les lignes à l'écran à leur arrivée et redemande la miniature quand la ligne de la liste est repeinte |
| `0xA5` CONSO | charge de pi-sim, ~2 fois par seconde pendant la lecture : CPU % ×10 u16 @1 (plusieurs cœurs : plus de 100 %), mémoire du processus Mo u16 @3 (`0xFFFF` : pas mesurée ; le Bilan affiche « ? Mo »), cache Mo u16 @5, décodage + conversion ms/image ×10 u16 @7, avance de la conversion sur la lecture s ×10 u16 @9 (`0xFFFF` : sans objet) ; valeurs bornées à `0xFFFF` |

**Réglages** (LIRE, après le `0`), choisis sur la calculatrice (écran
Réglages, gardés dans le Snapshot de l'app jusqu'à la réinitialisation) :

| Octet | Réglage |
|---|---|
| 0 | version (1) |
| 1 | taille : `0` 160x120 (agrandie ×2), `1` 320x240 |
| 2 | couleurs : `0` 16 bits, `1` 256 couleurs, `2` YUV 4:2:0 |
| 3 | images/s max : 10, 15, 20 ou 30 |
| 4 | delta : `1` oui |
| 5 | tramage (256 couleurs) : `0` aucun, `1` léger (Bayer, `--dither bayer`), `2` fort (Floyd-Steinberg, `fs`) |
| 6 | mesures affichées au début de la lecture (calculatrice seulement) |
| 7 | son : `1` oui (facultatif) |
| 8 | (calculatrice d'avant la mémoire par casque seulement) volume au départ (%) ; absent ou 255 : celui gardé pour le casque |
| 9–10 | (idem) décalage du son i16 (ms, positif : son plus tôt, −300 à 300) |

La calculatrice envoie maintenant 8 octets : volume et réglage fin du son
sont gardés par le Pi pour chaque casque (dernier volume choisi avec
Alpha + / Alpha −, réglage de Casque audio > Calibrer). Au départ d'une
lecture avec son, le Pi envoie VOLUME (`0x27`, Pi → calculatrice, même
contenu) pour que le badge parte du bon volume.

Valeurs par défaut : 160x120, 16 bits, 15 images/s, delta oui, tramage
léger, mesures oui. Compatibilité : un pi-sim plus ancien ne met pas le
drapeau dans FIN DE LISTE, la calculatrice envoie alors le nom seul ; un
LIRE sans réglages (calculatrice plus ancienne) est lu avec les valeurs
par défaut (format écrit dans le nom du fichier s'il y en a un). Des
réglages illisibles valent les valeurs par défaut.

- Lecture : LIRE → DÉBUT (§8.6, port 17) → tuiles → FIN → BILAN. Pendant
  la lecture, PAUSE arrête l'envoi (l'image reste), AVANCE repart de la
  position ± n s (bornée à la vidéo ; image complète tout de suite ; ←/→
  tenues : la calculatrice additionne les sauts et envoie une AVANCE
  toutes les 250 ms au plus), VITESSE change le rythme du temps de la
  vidéo (le Pi repart de la position courante ; en 2x, la cadence
  d'images reste celle de la liaison, l'adaptation saute des images
  plus tôt), STOP arrête sans FIN. Sur la calculatrice, OK bref = pause
  (au relâchement), OK tenu 400 ms = 2x avec un badge « 2x » en haut au
  milieu (les tuiles passent autour ; badge caché : IMAGE COMPLÈTE de sa
  bande). `pi-sim video FICHIER` suit aussi ces commandes, sans
  répondre à LISTE (la calculatrice reste alors sur l'écran d'attente).
- **Écrans** : à la connexion, l'accueil (« Vidéos » : nombre de vidéos ;
  « Réglages » : résumé). Réglages : ↑/↓ choisit, ←/→ (ou OK) change, une
  phrase d'explication en bas suit la ligne choisie ; « Valeurs par
  défaut » remet tout. Vidéos : nom et durée, vidéos grisées avec leur
  raison ; OK lit avec les réglages, Retour revient à l'accueil.
- **Ligne de mesures** (↑/↓ pendant la lecture, police 6 × 10) : images/s,
  Ko/s, tuiles perdues, images sautées, % USB de la calculatrice, et à
  droite le % CPU de pi-sim (CONSO) ; en pause, la position.
- **Décodeurs** : la bibliothèque décode vraiment la première image de
  chaque vidéo avec PyAV (c'est au premier décodage que Windows refuse les
  DLL de PyAV, pas à l'import) ; en cas de refus, PyAV est mis de côté
  pour tout le reste (la ligne « décodeurs » le dit), ffmpeg prend le
  relais s'il est installé, sinon la vidéo est grisée (« aucun décodeur
  vidéo sur pi-sim ») au lieu d'échouer à la lecture.
- Sans bibliothèque (ni ENTRÉE ni FIN DE LISTE), la calculatrice affiche
  l'écran d'attente ; des tuiles sans DÉBUT y démarrent un flux.

**Conversion à la demande** (`pisim/convert.py`, `pisim/fastconv.py`) : à
LIRE avec réglages, pi-sim convertit la source selon ces réglages, hors du
fil USB :

- **Vraie vidéo lisible par PyAV** (`fastconv`) : recadrage, mise à
  l'échelle et couleurs en une passe par le moteur C de ffmpeg (graphe de
  filtres libavfilter/libswscale : `crop`, `scale` aux proportions
  gardées par moyenne `area` (`bilinear` crénelait les vidéos HD réduites
  4 à 8 fois), plage complète pour le YUV comme JPEG, `pad` noir, puis
  `format` `rgb565le`, `yuv420p` ou `rgb24` ; ce dernier pour les formats
  palette, quantifiés ensuite par Pillow). Le RGB565 passe par du RGB24
  puis une troncature : en sortie RGB565 directe, swscale trame (motif
  2 × 2 sans option pour l'enlever), ce qui coûtait 12 à 25 % d'octets
  (LZ4 et delta). Les octets sortent au format de la calculatrice ;
  restent en Python la découpe en tuiles et la comparaison delta (LZ4 en
  C).
- **Plusieurs processus** (`--workers N`, par défaut le nombre de cœurs
  moins un, 3 au plus : 3 sur un Pi Zero 2 W ; `0` : un seul fil) : la
  vidéo est coupée en morceaux qui commencent sur une image clé de la
  source (première image clé à 2 s au moins de la précédente, trouvée par
  un seek sans décoder ; sinon chaque processus décoderait aussi tout ce
  qui précède son morceau dans le GOP). Le premier morceau est converti
  dans le fil de conversion, image par image (la lecture part vite), les
  suivants en même temps par les processus (« spawn », démarrés au
  lancement de `library`), remis dans l'ordre. Une source avec très peu
  d'images clés (une toutes les 8 s ou plus) se parallélise mal.
- **L'envoi passe avant la conversion** (`pisim/priority.py`) : processus
  de conversion en priorité basse (Windows `BELOW_NORMAL_PRIORITY_CLASS`,
  ailleurs `nice 10`), fil de conversion en priorité basse, fil d'envoi
  (`Streamer`) en priorité haute et fils bulk en priorité maximale
  (Windows ; ailleurs, monter une priorité demande d'être root). Pendant
  la lecture, la conversion se modère : au-delà de 10 s d'avance, un seul
  morceau à la fois ; au-delà de 30 s, elle attend que la lecture avance.
  Sans lecture (vidéo quittée), elle va jusqu'au bout au rythme de tous
  les processus.
- **Mesure de la charge** (`meter.py`) : sous Windows, toutes les fonctions
  Win32 (`GetCurrentProcess`, `OpenProcess`, `GetProcessTimes`,
  `GetProcessMemoryInfo`, `GlobalMemoryStatusEx`, `CloseHandle`) ont leurs
  `argtypes`/`restype` déclarés (`wintypes.HANDLE`…), dans des `WinDLL`
  propres à `meter`. Sans cela, un HANDLE 64 bits passait comme un int
  32 bits : `ctypes.ArgumentError` (« int too long to convert », Python
  3.14) qui faisait planter `library --bench` au premier CONSO, ou un
  handle tronqué (colonne « mém » toujours à 0). Une mesure ne fait jamais
  planter pi-sim : en cas d'erreur, « ? » (console, tableaux, CONSO
  `0xFFFF`) et un seul avertissement par mesure dans la console.
- **Ctrl+C** : le terminal l'envoie à tous les processus ; ceux de
  conversion l'ignorent (`fastconv.worker_init`), le processus principal
  les arrête (`Cache.close` : chacun finit son image, terminé au-delà
  d'1 s) et affiche un seul message (« bibliothèque arrêtée » ou
  « interrompu (Ctrl+C) »), sans trace `KeyboardInterrupt`.
- Autres sources (GIF, PNG animés, PyAV absent : ffmpeg en ligne de
  commande) : l'ancien chemin, un seul fil (décodage réduit à au plus
  2 fois la taille du format, Pillow ensuite) ; un GIF garde ses index.
- Bandes noires : 8 images des 2 premières secondes, en niveaux de gris ;
  la boîte qui contient tout ce qui dépasse 24/255 est gardée si elle
  retire au moins 3 % de l'image. Puis agrandissement maximal sans
  déformer (comme `scripts/make-videos.sh`), couleurs, tramage, et tuiles
  comme `prepare` (image clé chaque seconde et à chaque palette, puis les
  tuiles changées seulement ; sans delta, toutes les images sont clés).
- **Sources tramées** (GIF « bayer » de `make-videos.sh`, par exemple) :
  la trame change d'une image à l'autre et partout ; ni LZ4 ni le delta
  n'y trouvent rien (~30 à 100 Ko par image en 320x240). Détection sur
  les images du recadrage (`dither_score` : ce qu'enlève un flou 3 × 3
  rapporté à ce qu'enlève ensuite un flou 7 × 7 ; ~0,6 pour une vraie
  vidéo, 2 à 3 pour une trame ordonnée ; seuil 1,3 ; une trame
  Floyd-Steinberg n'est pas reconnue). `--lisser auto|oui|non` (auto par
  défaut : si la trame est détectée) : flou gaussien léger (σ = 0,8) par
  ffmpeg (`gblur`, le GIF passe alors par les filtres, PyAV le lit), ou
  par Pillow sans PyAV. Pas de débruitage dans le temps par ffmpeg
  (`hqdn3d` est GPL, absent de PyAV ; `atadenoise` et `tmedian`
  retiennent des images) : la tolérance s'en charge.
- **Tolérance du delta** (`--tolerance N`, 3 par défaut, 0 : au moindre
  changement) : une tuile changée n'est pas renvoyée si l'écart avec ce
  que montre la calculatrice reste sous N. Écart : différence avec la
  dernière version envoyée de la tuile (pas avec l'image d'avant, donc
  pas d'écart qui s'accumule), moyenne par bloc de 8 × 5 pixels (un
  petit objet qui bouge ne se noie pas dans la tuile), le plus fort des
  blocs ; canaux RGB 0-255 (luminance en YUV, couleurs de la palette
  pour les formats palette). L'écart de chaque tuile envoyée est gardé
  avec elle (adaptation au débit, §8.6).
- **LZ4 HC** (`--lz4 hc|rapide`, hc par défaut, aussi pour `prepare`) :
  même format de bloc, même décompression sur la calculatrice, blocs plus
  petits ; ~1,5 fois plus lent à compresser.
- Mesures (GIF 320x240 tramé bayer, dégradés qui bougent lentement et un
  carré, 15 i/s ; Ko par image, images clés comprises) :

| Réglages | 320x240-16bits | 320x240-yuv420 |
|---|---|---|
| sans lissage, tolérance 0, LZ4 rapide (avant) | 31,4 | 20,1 |
| + LZ4 HC | 26,0 | 19,2 |
| + tolérance 3 | 8,4 | 5,1 |
| + lissage (réglages par défaut) | 4,6 | 4,9 |

  Bout en bout (simulateur, `library --bench`) : 457 → 64 Ko/s en
  16 bits, 293 → 70 Ko/s en YUV, à 15 i/s, rien de sauté. Vraies vidéos
  (non tramées) : 10 à 20 % de moins (tolérance et HC).
- Images/s : une image tous les 1/fps (instant arrondi à la milliseconde
  inférieure) ; une image identique à la précédente n'est pas gardée.
- **Progressive** : la lecture commence dès que 3 s sont prêtes (DÉBUT,
  puis PRÉPARATION tant qu'il le faut). Si la conversion prend du retard,
  la vidéo s'arrête (son horloge aussi) et PRÉPARATION repart jusqu'à 3 s
  d'avance : pas d'images sautées pour cette raison. À la reprise, l'écran
  entier est renvoyé (il était recouvert par « Préparation »).
- **AVANCE** dans ce qui est converti (ou moins de 3 s au-delà) : repart de
  l'image clé qui précède, les images jusqu'à l'instant demandé sont
  appliquées sans être envoyées, puis l'écran entier part. Plus loin, la
  conversion repart de là (recadrage gardé) ; cette version partielle
  n'est pas gardée.
- **Cache** en mémoire seulement (jamais sur le disque) : `--cache-mo`
  (par défaut 200 Mo, ou le quart de la mémoire disponible si c'est moins :
  ~100 Mo sur un Pi Zero 2 W à 512 Mo), la plus ancienne vidéo jetée
  d'abord. Clé : fichier (chemin, taille, date), format, images/s, delta,
  tramage (formats palette seulement). Relire avec les mêmes réglages part
  tout de suite. Une conversion commencée continue après Retour (sauf si
  une autre vidéo est demandée : une seule conversion à la fois). Une vidéo
  plus grosse que tout le cache est lue en fenêtre glissante : 5 s gardées
  derrière la lecture, au plus ~10 s devant, et elle n'est pas gardée.
- `--limiter-cpu N` : la conversion dort N − 1 fois le temps qu'elle a
  pris (dans chaque processus), pour voir sur un PC ce que ferait un
  processeur N fois plus lent (Pi Zero 2 W : de l'ordre de 6 à 10).
- `python -m pisim profile VIDÉO [--formats …] [--fps 15] [--seconds 10]
  [--workers N]` : ms par image et par étape sur un cœur, ancien chemin
  (décodage, vers RGB, recadrage, échelle, couleurs, tuiles, LZ4) et
  nouveau (décodage, filtre, palette, tuiles, LZ4), puis images/s
  atteintes sur un cœur et avec tous les processus, et « jouable ? »
  (au moins 1,2 fois les images/s visées).
- Calculatrice d'avant les réglages (LIRE sans réglages) : conversion en
  direct comme avant, dans le format écrit dans le nom du fichier.

**Charge de pi-sim** (`pisim/meter.py`, CONSO toutes les 0,5 s pendant la
lecture, y compris en préparation) : CPU par `time.process_time` (tous les
fils du processus, donc plus de 100 % sur plusieurs cœurs) ; mémoire du
processus sans psutil (Windows : `GetProcessMemoryInfo` par ctypes ;
Linux : `VmRSS` de `/proc/self/status` ; macOS : `task_info` par ctypes,
sinon le pic `ru_maxrss`) ; taille du cache ; décodage + conversion par
image sur un cœur (conversion à la demande : somme des étapes, tous
processus ; conversion en direct : `payloads_at`) ; CPU et mémoire
comptent les processus de conversion (`/proc/PID` sous Linux,
`GetProcessTimes` sous Windows, `proc_pidinfo` sous macOS) ; avance de la conversion sur la lecture
(ce qui reste à lire quand tout est converti). pi-sim l'affiche sur sa
ligne de progression et dans son bilan ; `stream --bench` et
`library --bench` l'ajoutent au tableau (CPU Pi, mém, conv) ; `bench`
donne CPU et mémoire après chaque mesure.

**Mesures** (calculatrice réelle, Windows, liaison bulk, avant
`fastconv` : conversion dans un seul fil ; `library --bench`, 15 i/s visés
sauf sources à 30 i/s) :

| Source | Format | i/s | Sautées | Ko/s | Décodage calc. (ms/image) | Conv. pi-sim (ms/image) | CPU pi-sim |
|---|---|---|---|---|---|---|---|
| Enregistrement d'écran (peu de mouvement, 30 i/s) | 160x120-16bits | 29,9 | | | | 5,5 | 225 % |
| | 320x240-16bits | 22,8 | 71 | | | 21,7 | |
| | 320x240-yuv420 | 21,0 | | | | 23,7 | |
| Film (beaucoup de mouvement, 30 i/s) | 160x120-16bits | 18,4 | 114 | 320 | | 10,2 | |
| | 320x240-16bits | 5,2 | 246 | 308 | 16,6 | 32,7 | 111 % |
| | 320x240-yuv420 | 6,0 | | | 29,8 | 31,1 | |
| Échantillons 160x120 agrandis en 320x240 | 16 bits | 4–7 | | | 15–19 | | |
| | YUV | 4–7 | | | 37–40 | | |

`--limiter-cpu 8` (Pi simulé) : 320x240-16bits à 297 ms/image, 2,7 i/s,
26 s de préparation ; 160x120 pas jouable non plus. Conclusion : la
liaison (473 Ko/s au plus) n'est pas le goulot principal ; c'est la
conversion dans pi-sim, puis le décodage sur la calculatrice.

**Mesures après `fastconv`** (9c3b4a43f, même calculatrice, Windows,
bulk). `pisim profile film.mp4` (10 s, 15 i/s, 4 processus) :
160x120-16bits 3,6 ms/image, 455 i/s ; 320x240-16bits 7,1 ms, 348 i/s ;
320x240-yuv420 6,5 ms, 296 i/s ; 160x120-palette 4,1 ms, 322 i/s. La
conversion n'est plus le goulot sur PC. Mais `library --bench` a
**régressé** :

| Source | Format | i/s | Sautées | Avant (un fil) | Décodage / écran calc. (ms/image) |
|---|---|---|---|---|---|
| Film | 160x120-16bits | 11,1 | 186 | 18,4 i/s | |
| | 320x240-16bits | 3,2 | | 5,2 i/s | |
| | 320x240-yuv420 | | | | 45 / 11 (avant 37 / 6) |
| Échantillon test-160x120-16bits | 160x120-16bits | 10,0 | | 13,9 i/s | |
| Enregistrement d'écran | 160x120-16bits | 27,2 | | | |
| | 320x240-16bits | 9,4 | 205 | | (CPU pi-sim 240 %) |
| Échantillons GIF/PNG | 320x240 | 3–4 | | | (250–430 Ko/s) |

Causes (corrigées ensuite) :

1. **Les processus de conversion prenaient le CPU au fil d'envoi.** Le
   banc convertit d'avance 11 s, puis la conversion continue pendant
   l'essai : 4 processus à 100 % sur tous les cœurs, à la même priorité
   que le fil d'envoi USB (l'ancien chemin n'occupait qu'un cœur, à cause
   du GIL). Le `Streamer` mesure le temps de préparation + envoi d'une
   image ; dès qu'il dépasse la durée d'une image, il n'en envoie plus
   qu'une sur N. D'où les images sautées.
2. **Les images sautées coûtent plus cher à la calculatrice.** Quand le
   `Streamer` saute des images, `payloads_at` envoie les tuiles de toutes
   les images sautées avec la suivante (sinon l'écran serait faux) :
   l'image envoyée porte plus de tuiles, donc plus de décodage et d'écran
   **par image**. C'est ce que montrent les 45 / 11 ms en YUV : la
   calculatrice n'est pas plus lente, elle reçoit plus par image. Le
   compteur de cycles compte aussi les interruptions USB qui tombent
   pendant le décodage. L'effet s'entretient : plus d'images sautées, des
   images plus lourdes, encore plus d'images sautées.
3. **Plus d'octets par image.** swscale trame le RGB565 et `bilinear`
   crénèle la réduction. Sur une mire 1280x720 à 15 i/s : 160x120-16bits
   5,4 Ko/image (ancien chemin 4,8), 320x240-16bits 14,4 Ko (13,0) ; avec
   `area` et la troncature : 4,1 et 10,8 Ko, YUV 12,7 → 11,8 Ko.
4. Ni le transfert des morceaux entre processus (moins de 1 Mo par
   morceau de 2 s, désérialisé hors du fil d'envoi) ni l'attente des
   images clés (le banc ne commence qu'avec 11 s converties) ne
   ralentissaient l'envoi.

Sur Mac (simulateur en TCP), `library --bench` donne les mêmes i/s avec
`--workers 0` et avec 4 processus : la limite y est le débit TCP du
simulateur (~185 tuiles par image en 320x240), et le simulateur, qui joue
la calculatrice, partage le CPU avec les processus. À mesurer sur la
vraie calculatrice, avec et sans `--workers 0`.

`pisim profile` sur Mac (Apple Silicon, H.264 1280x720 à 30 i/s, 15 i/s
visés, un cœur, ms par image) : le décodage H.264 domine (~4 ms, deux
images de la source décodées par image montrée) ; « vers RGB + échelle +
couleurs » par Pillow (1,1 à 1,7 ms) devient un filtre ffmpeg de 0,1 à
0,2 ms ; restent les tuiles (0,5 ms en 16 bits, 1,1 ms en YUV) et LZ4
(0,2 ms). 320x240-16bits : 5,9 → 4,8 ms/image sur un cœur ; avec
4 processus et une image clé toutes les 3 s, 205 → 460 images/s. Sur le
Pi, mesurer avec `pisim profile` (le décodage H.264 logiciel y sera
encore plus prépondérant).

**Décodeurs** (`pi-sim`) : PyAV d'abord ; toute erreur à l'import (paquet
absent, ou DLL refusée par une stratégie Windows : « DLL load failed while
importing reformatter ») le met de côté, avec la raison, au profit de
ffmpeg s'il est installé, sinon de Pillow seul (GIF, PNG animés, dossiers
d'images) et des `.numv`. La ligne « décodeurs : … » le dit au lancement.
`python -m pisim video --check FICHIER` vérifie un fichier sans
calculatrice (décodeur, durée, images, format, temps de la 1re image).

**Fichier `.numv`** : `python -m pisim prepare VIDÉO -o FICHIER.numv
[--format …] [--fps 15] [--name …]` convertit une fois (sur un Mac ou sur
le Pi, là où un décodeur marche) ; la bibliothèque le sert ensuite en
Python seul. Petit-boutiste :

| Octets | Champ |
|---|---|
| 0–3 | `NUMV` |
| 4 | version : 3 si des écarts sont écrits (bit 2), sinon 2 ; la 1, sans palette, se lit encore |
| 5 | format (code §8.6) |
| 6–7, 8–9 | largeur, hauteur u16 |
| 10 | images/s nominal u8 |
| 11 | drapeaux u8 : bit 0, sections à la fin du fichier (ci-dessous) ; 0 dans un fichier plus ancien |
| 12–15 | nombre d'images u32 |
| 16–19 | durée u32 (ms) |
| 20–27 | position de l'index u64 |
| 28–31 | nombre d'entrées de l'index u32 |
| 32 | longueur du nom u8 ; 33–63 nom (UTF-8 NFKD, ≤ 31 octets), complété par des zéros |

- Puis les images, à la suite : instant u32 (ms), drapeaux u8 (bit 0 :
  image clé ; bit 1 : palette ; bit 2 : écarts, v3), nombre de tuiles
  u16, la palette si bit 1
  (256 couleurs RGB565 u16, 512 octets), puis pour chaque tuile sa longueur u16
  et la tuile de §8.6 **sans ses 5 premiers octets** (x, y, largeur,
  hauteur, codage, données ; bit « dernière de l'image » à 0). Les tuiles
  restent compressées : `pi-sim` les renvoie telles quelles.
- Si bit 2 : après les tuiles, un octet par tuile, l'écart 0–255 mesuré à
  la conversion (comme la conversion à la demande). À la lecture, pi-sim
  peut alors baisser la qualité quand la liaison ne suit pas (tuiles
  presque inchangées gardées un moment). Écrits par `library --precalc`
  (fichiers de `DOSSIER/.precalc/`), pas par `prepare`.
- Une image clé (toutes les tuiles) chaque seconde et à chaque nouvelle
  palette ; entre deux, seules les tuiles qui ont changé. Formats palette :
  la palette est écrite sur chaque image clé (AVANCE la retrouve), sauf
  pour une source sans palette adaptative. `prepare --dither …` choisit le
  tramage.
- Index : `NUMI`, puis une entrée par image clé : instant u32 (ms), n°
  d'image u32, position u64.
- Lecture : `pi-sim` tient la dernière version de chaque tuile ; quand il
  saute des images (retard), leurs tuiles partent avec la suivante ; une
  IMAGE COMPLÈTE se reconstruit sans décoder ; AVANCE repart de l'image clé
  qui précède.
- Échantillonnage de `prepare` : une demi-période d'avance, pour ne pas
  perdre d'images d'une source à 60/70 ms par image.
- Sections (octet 11, bit 0) : après l'index, les données de chaque
  section, puis la table (genre u8, position u64, longueur u64 par
  section), et dans les 16 derniers octets du fichier `NUMX`, nombre de
  sections u32, position de la table u64. Genres : 1 son (la piste audio
  de la source copiée sans réencodage dans un conteneur Matroska ; lue
  par ffmpeg directement dans le fichier, protocole `subfile`), 2
  miniature (PNG 160×120 : `prepare --miniature`, sinon choisie
  automatiquement), 3 titre complet (UTF-8, `prepare --name`, montré dans
  la liste). Un lecteur plus ancien ignore
  l'octet 11 et lit les images comme avant. Les `.numv` d'avant gardent
  leur son à côté (`NOM.son.mka`), toujours lu.

### 8.8 Sans-fil (port 6, canal 2)

App Sans-fil du Labo (calculatrice) ↔ pi-sim (`pisim/wifi_service.py`,
dans le relais du Pi, `--sans-fil`). La calculatrice demande, le Pi
répond ; une liste arrive en ENTRÉE puis FIN DE LISTE. Chaînes UTF-8
finies par `\0`, en NFKD (les polices n'ont pas les lettres accentuées
précomposées) ; pi-sim retrouve le vrai nom quand la calculatrice le
renvoie. Messages ≤ 255 octets.

| Demande | Code | Contenu |
|---|---|---|
| ÉTAT ? | `0x01` | — |
| SCAN | `0x02` | — (réponse : ENTRÉE ×n, FIN DE LISTE, genre 0 ; redemandé toutes les 2 s tant que la liste est ouverte, sauf erreur) |
| CONNECTER | `0x03` | réseau `\0`, mot de passe `\0` (vide : ouvert ou déjà mémorisé) |
| OUBLIER | `0x04` | réseau `\0` |
| CRÉER | `0x05` | u8 facultatif : 1 = nouveau mot de passe (« Changer le mot de passe du réseau ») ; sinon toujours le même réseau et le même mot de passe (réponse : RÉSEAU CRÉÉ, puis ÉTAT) |
| ARRÊTER | `0x06` | — |
| MÉMORISÉS | `0x07` | — (liste, genre 1) |
| MODULES | `0x08` | — (liste, genre 2 : mDNS, et BLE si le Bluetooth est actif) |
| RELIER | `0x09` | drapeaux u8 (bit 0 : par Bluetooth), nom du module `\0` |
| DÉLIER | `0x0A` | — |
| BLUETOOTH | `0x0B` | u8 : 1 activer, 0 couper |
| CODE | `0x0C` | 4 chiffres ASCII (appairage demandé par RELIER) |
| ÉTAT DU PI ? | `0x0D` | — (réponse : ÉTAT DU PI ; redemandé toutes les 2 s par l'écran) |
| REDÉMARRER LE WI-FI | `0x0E` | — (RÉSULTAT en cours, puis fait ou erreur, puis ÉTAT ; jusqu'à 4 étapes, `docs/sans-fil.md` §5.1) |
| REDÉMARRER LE PI | `0x0F` | — (calculatrice reliée au Pi en USB seulement) |
| ÉTEINDRE LE PI | `0x10` | — (idem ; RÉSULTAT fait, puis le Pi s'éteint) |
| CASQUE ? | `0x11` | — (réponse : CASQUE) |
| CHERCHER LES CASQUES | `0x12` | — (recherche Bluetooth classique de 8 s ; liste, genre 3) |
| APPAIRER LE CASQUE | `0x13` | nom tel qu'affiché `\0` (RÉSULTAT en cours, puis fait ou erreur, puis CASQUE) |
| CONNECTER LE CASQUE | `0x14` | nom `\0` (casque déjà appairé) |
| OUBLIER LE CASQUE | `0x15` | nom `\0` |
| DÉCONNECTER LE CASQUE | `0x16` | — |
| RÉGLAGES DU SON | `0x17` | volume u8 (%), réglage fin i16 (ms, positif : son plus tôt, −300 à 300 autour du calcul automatique) : gardés pour le casque connecté (réponse : CASQUE ; aucune pendant le calibrage) |
| CALIBRER | `0x18` | u8 : 1 commencer, 0 finir (RÉSULTAT) ; pendant le calibrage, le Pi joue des bips numérotés 1 à 4 (toutes les 1,5 s) et envoie ÉCLAIR au moment où chaque bip sort du casque, moins le réglage fin (que RÉGLAGES DU SON change en direct). Si aucun son ne sort du casque dans les 6 s (sortie Bluetooth qui ne s'ouvre pas), RÉSULTAT erreur « Le casque ne joue pas le son : … » et le calibrage s'arrête ; sans casque connecté, RÉSULTAT erreur tout de suite |
| MOT DE PASSE DU RÉSEAU | `0x19` | mot de passe\0 (8 à 63 caractères ASCII) du réseau NUM-xxxx, tapé deux fois sur la calculatrice (Connexions > Module > Changer le mot de passe du réseau) : `num-wifi mot-de-passe-reseau --stdin` le garde ; réseau allumé : appliqué tout de suite (RÉSEAU CRÉÉ), sinon RÉSULTAT OK. CRÉER reprend ensuite toujours ce mot de passe (l'octet `1` de CRÉER, tirage d'un nouveau mot de passe, n'est plus envoyé par la calculatrice) |
| CASQUES CONNUS | `0x1A` | — (liste, genre 4 : casques mémorisés par le Pi, le choisi d'abord, puis le connecté, puis du plus récemment vu ; drapeaux d'ENTRÉE 1 connecté, 2 et 5 mémorisé, 6 choisi ; un Pi plus ancien ne répond pas) |
| SON D'ESSAI | `0x1B` | — (trois notes do-mi-sol dans le casque connecté ; RÉSULTAT en cours, puis fait « son joué sur … » ou erreur si rien n'est sorti du casque) |

| Réponse | Code | Contenu |
|---|---|---|
| ÉTAT | `0x81` | mode u8 (0 aucun, 1 client, 2 réseau du Pi, 3 non pilotable), signal u8 (%, 255 inconnu), appareils u8 (réseau du Pi, 255 inconnu), drapeaux u8 (bit 0 Wi-Fi pilotable, 1 Bluetooth actif, 2 module relié, 3 pair connecté, 4 arrêt et redémarrage du Pi acceptés, 5 Wi-Fi du Pi bloqué, 6 redémarrage du Pi conseillé, 7 pair présent sans aller-retour depuis 3 s : « connexion… », bits 2 et 3 alors à 0), puis nom du Pi, réseau, adresse, pair ou module (chaînes) |
| ENTRÉE | `0x82` | genre u8 (0 réseau, 1 mémorisé, 2 module, 3 casque audio, 4 casque connu), signal u8, drapeaux u8 (bit 0 protégé, 1 actuel ou relié, 2 mémorisé ou appairé, 3 vu en Bluetooth, 5 casque déjà mémorisé par le Pi, 6 casque choisi), nom |
| FIN DE LISTE | `0x83` | genre u8, nombre u8, drapeaux u8 (bit 0 erreur, bit 1 le Pi partage son réseau et ne peut pas chercher : la calculatrice l'affiche sans redemander), texte de l'erreur |
| RÉSULTAT | `0x84` | demande u8, état u8 (0 fait, 1 erreur, 2 en cours, 3 code attendu, 4 mot de passe demandé), texte |
| RÉSEAU CRÉÉ | `0x85` | nom, mot de passe, adresse du Pi |
| CASQUE | `0x87` | drapeaux u8 (bit 0 casque connecté, 1 son Bluetooth disponible sur ce module, 2 simulé), volume u8 (%), réglage fin i16 (ms), retard annoncé par le casque u16 (ms, `0xFFFF` inconnu), puis nom du casque connecté, nom du dernier casque (chaînes) ; volume et réglage sont ceux du casque connecté (sinon du dernier) |
| ÉCLAIR | `0x88` | n° u8 : calibrage, le bip sort du casque maintenant (la calculatrice éclaire son pavé 100 ms) |
| ÉTAT DU PI | `0x86` | température i16 (dixièmes de °C, `0x7FFF` inconnue), CPU u8 (%, 255 inconnu), mémoire totale u16, disponible u16, de pi-sim u16 (Mo, `0xFFFF` inconnue), throttling u32 (`vcgencmd get_throttled` : bit 0 sous-tension, 1–3 ralenti ; +16 depuis le démarrage ; `0xFFFFFFFF` inconnu), allumé depuis u32 (s), charge u16 (centièmes), puis version de pi-sim, modèle, nom (chaînes) |

- Le mot de passe ne fait que passer : la calculatrice l'efface dès
  l'envoi et en quittant l'app ; pi-sim le donne à `sudo -n num-wifi
  --json connecter RÉSEAU` sur l'entrée standard, jamais en argument ni
  dans le journal. `num-wifi` l'écrit dans un fichier de connexion
  NetworkManager en mode 600.
- CONNECTER sans mot de passe vers un réseau protégé : le Pi essaie le
  profil NetworkManager qu'il a déjà pour ce SSID (quel que soit le nom
  du profil, « preconfigured » d'Imager compris) ; il ne répond RÉSULTAT
  « mot de passe demandé » (état 4) que si le réseau est inconnu ou si le
  mot de passe enregistré est refusé, et la calculatrice ouvre alors la
  saisie avec ce texte. Un nouveau mot de passe ne remplace l'ancien
  profil que s'il marche. ENTRÉE bit 2 (mémorisé) vient du SSID des
  profils, pas de leur nom.
- RELIER vers un module pas encore appairé : le Pi hôte tire un code et
  l'affiche sur sa calculatrice ; le Pi invité répond RÉSULTAT « code
  attendu », la calculatrice demande le code et l'envoie (CODE). Le
  résultat final de RELIER suit (fait : « relié à … », ou erreur).
- Les demandes lentes (scan, connexion, création, modules) tournent dans
  un fil de pi-sim ; une seule à la fois (sinon RÉSULTAT erreur « une
  autre opération est en cours »). Sans réponse : la calculatrice abandonne
  après 15 s (80 s pour connecter, créer, relier).
- Une demande faite avant que la session soit établie attend la
  connexion, puis part.
- Les erreurs du Wi-Fi ne contiennent jamais le texte de nmcli (gardé dans
  le journal de pi-sim) ; trois causes : mot de passe refusé, réseau
  introuvable, Wi-Fi du Pi indisponible (`docs/sans-fil.md` §5.1).
- REDÉMARRER et ÉTEINDRE LE PI : acceptés seulement par la session locale
  du Pi quand sa calculatrice est branchée en USB (pi-sim lancé en `usb`,
  `num-wifi` présent) et qu'aucun pair sans fil ne tient la session
  (drapeau 4 de l'ÉTAT ; sinon RÉSULTAT erreur). Un pair sans fil (Mac,
  autre module) ne parle jamais à ce service. pi-sim répond RÉSULTAT fait,
  attend que la réponse parte (1 s), puis lance `sudo num-wifi
  eteindre|redemarrer-pi` (`systemctl --no-block poweroff|reboot`) ;
  systemd arrête num-link, qui envoie son BYE. La calculatrice affiche
  « Pi en cours d'arrêt… », puis, une fois la session perdue, « Vous
  pouvez débrancher le Pi » en conseillant d'attendre que la LED verte du
  Pi soit éteinte. `PISIM_ARRET=simule` : essais avec le simulateur (la
  session se ferme, rien ne s'éteint).

### 8.9 Mise à jour (port 25, canal 2)

NUM installé par le module (`docs/pi.md` §12, `docs/demarrage.md`). La
session est celle du Labo (HELLO « NUM Labo »), ouverte tant que son menu
est à l'écran. Calculatrice : `apps/labo/update.h` (pur, testé dans
`apps/labo/test/update.cpp`) ; module : `pisim/maj.py`. Les entiers sont
petit-boutistes, les textes en UTF-8 terminés par `00`. Un message fait au
plus 254 octets (256 côté calculatrice).

Calculatrice → module :

| Code | Message | Contenu |
|---|---|---|
| `0x01` | LISTE | version `00`, commit `00` de NUM installé (rien chez un Labo d'avant les notes). Envoyée à l'ouverture de l'écran, une fois la session établie ; le module note la version dans `~/NUM-firmware/installee.json` |
| `0x02` | INSTALLER | nom du fichier (≤ 39 octets) + `00` |
| `0x03` | ÉTAT | drapeaux u8 (bit 0 : mode examen actif dans le slot B ; bit 1 : NUM vient de démarrer après une mise à jour), version `00` (« 1.0.0 »), commit `00` |
| `0x04` | PRÊT | code u8 : `0` la calculatrice passe en DFU, `1` refus (mode examen), `2` occupée |
| `0x05` | NOTER | nom du fichier `00`, statut u8 (`1` stable, `2` test, `3` bug, `4` obsolète), note `00` (≤ 60 caractères). Le module écrit `IMAGE.json` et renvoie la liste (ou RÉSULTAT `1`) |

Module → calculatrice :

| Code | Message | Contenu |
|---|---|---|
| `0x81` | IMAGE | rang u8, total u8, drapeaux u8 (bit 0 : image acceptée), taille u32, version `00`, commit `00`, date `00` (« JJ/MM/AAAA HH:MM »), nom `00`, puis statut u8 (`0` aucun, `1` stable, `2` test, `3` bug, `4` obsolète) et note `00` (≤ 96 octets). Un Labo plus ancien ignore ces deux derniers champs |
| `0x82` | FIN DE LISTE | total u8, drapeaux u8 (bit 0 : `dfu-util` présent sur le module ; bit 1 : le module garde statut et note, NOTER accepté) |
| `0x83` | RÉSULTAT | code u8, texte `00` (≤ 90 octets). Codes : `0` version vérifiée, `1` image refusée, `2` mode examen, `3` `dfu-util` absent, `4` écriture ou relecture en échec, `5` NUM a redémarré dans une autre version, `6` mise à jour déjà en cours |
| `0x90` | ÉTAT ? | rien ; la calculatrice répond ÉTAT |
| `0x91` | FLASH | taille de l'image u32 ; la calculatrice répond PRÊT, puis passe en DFU |

Déroulement :

- **Liste** : LISTE → au plus 8 IMAGE de `~/NUM-firmware/` dans l'ordre du
  Labo (les stables d'abord, la plus récente en tête, puis les autres par
  date, les obsolètes en dernier), puis FIN DE LISTE. Sans réponse en 4 s, la
  calculatrice affiche « Le module ne répond pas » (pi-sim d'avant ce
  service).
- **Statut et note** : NOTER → le module écrit les notes de l'image, puis
  renvoie IMAGE… FIN DE LISTE ; la calculatrice garde la même image choisie.
- **Installation depuis le Labo** : INSTALLER → le module revérifie l'image
  (RÉSULTAT `1`, `3` ou `6` s'il refuse), puis FLASH. La calculatrice relit
  le mode examen du slot B, répond PRÊT, attend que PRÊT soit confirmé
  (300 ms au plus), ferme la session et la liaison USB, et passe en DFU
  (`0483:a291`) avec la taille annoncée, dont son code DFU tire la barre de
  progression. Sur PRÊT `0`, le module lance `pisim flash IMAGE --oui
  --depuis-labo`. Sans FLASH ni RÉSULTAT en 15 s : « Le module ne répond
  pas ».
- **`num flash` lancé à la main** : par son socket de contrôle
  (`/run/num-link/maj.sock`, `PISIM_MAJ_SOCKET`), la commande fait envoyer
  ÉTAT ? puis FLASH si le Labo est ouvert ; sinon elle demande une action à
  la main.
- **Après le redémarrage** : NUM rouvre le Labo (session « NUM Labo ») ; le
  module envoie ÉTAT ? chaque seconde pendant 2 minutes au plus, compare
  version et commit à ceux de l'image, puis envoie RÉSULTAT `0` ou `5`.

Pendant l'écriture la liaison NUM Link n'existe pas : la calculatrice est un
périphérique DFU. Le DFU de NUM répond à une requête de constructeur
(`bmRequestType` `0xC0`, `bRequest` `0x4E`, `wIndex` `0x4E55`) par 8 octets
« NUMD », version `1`, drapeaux `0x03` (bit 0 : écriture limitée au slot
A ; bit 1 : sait relancer le slot A), `00 00`. Le module reconnaît ainsi un
DFU qui sait relancer le slot A ; le DFU d'un NUM plus ancien et celui du
bootloader refusent la requête (STALL), et le module termine alors par un
reset.

`PISIM_FLASH=simule` : le module répond à tout, mais ne lance aucun flash
(essais avec le simulateur).

---

## 9. Implémentation prévue

> État (décembre 2026) : les quatre canaux, le banc de mesure, le service
> fichiers, Pong, la Vidéo et sa bibliothèque sont codés et testés (calculatrice et `pi-sim`), ainsi
> que les liaisons USB et TCP. Le reste de cette partie est le plan de
> départ, gardé pour mémoire.

### 9.1 Calculatrice

- **Ion** : `Ion::USB::Chat` devient un lien d'octets générique (nom à
  décider, par ex. `Ion::Link`) : `start`, `stop`, `service`, `write(lot de
  trames)`, `read(lot)`, `status`. Versions : USB (calculatrice), TCP
  (simulateur macOS et Linux), boucle locale (tests).
- **Moteur de protocole** : C++ portable, sans allocation, dans
  `apps/shared/link/` (trames, CRC, canaux, session). Testé par des
  `QUIZ_CASE` avec une liaison simulée qui perd, duplique et retarde des
  trames.
- **Applications** : le Chat utilise le port 1 ; un service de fichiers et
  un module Python viendront ensuite.
- **Mémoire** : tout vit dans l'objet de l'application qui ouvre le lien,
  donc seulement pendant qu'elle tourne. La plus grosse application occupe
  déjà ~108 Ko et le Chat ~6,5 Ko : le Chat dispose d'une large marge sans
  toucher aux 5,6 Ko libres de la RAM. Budget estimé avec MTU 512 et
  fenêtre 4 :

| Poste | Taille |
|---|---|
| périphérique USB (actuel) | 4 Ko |
| canal 1 : 4 trames en émission + 1 message en réception | ~5 Ko |
| canal 2 : 4 messages par sens | ~2 Ko |
| canal 3 : 2 trames par sens | ~2 Ko |
| tampons de liaison (lot de 2048 par sens) | 4 Ko |
| **total** | **~17 Ko** |

### 9.2 `pi-sim`

- Python 3.10 ou plus, une seule base de code pour Mac, Windows et Pi.
- Modules : `frame` (codage, CRC), `session` (HELLO, PING), `channels`
  (fiable, normal, rapide), `link_tcp` (socket), `link_usb` (pyusb), et des
  outils : chat en console, envoi/réception de fichiers, test de débit et de
  latence.
- USB : `pyusb` avec le backend libusb-1.0. Sous Windows, le pilote WinUSB
  s'installe tout seul grâce au descripteur Microsoft OS ; il faut seulement
  la DLL libusb-1.0 (paquet `libusb-package` de pip, qui sert aussi sur
  Mac). Sur le Pi, `apt install
  libusb-1.0-0` et une règle udev pour l'accès sans root.
- Tests : `pytest` sur le moteur, avec les mêmes vecteurs que la
  calculatrice (§10) et la même liaison qui perd des trames.
- Emplacement proposé : `tools/pi-sim/` (le dossier `python/` du dépôt est
  celui de MicroPython).

---

## 10. Vecteurs de test

CRC-16/CCITT-FALSE de `"123456789"` = `0x29B1`.

| Trame | Octets (hexadécimal) |
|---|---|
| Chat `DATA`, port 1, seq 0, `FIRST|LAST`, « Salut » | `4e 4d 01 02 01 03 01 00 05 00 53 61 6c 75 74 4c 98` |
| Chat `ACK`, port 1, prochain attendu 1, crédit 1 | `4e 4d 01 02 02 00 01 01 01 00 01 13 c6` |
| `PING` | `4e 4d 01 00 12 00 00 00 00 00 2a 7d` |

---

---

## 11. Décisions

1. `pi-sim` vit dans **`tools/pi-sim/`** (le dossier `python/` est celui de
   MicroPython).
2. USB : **endpoint 0 seul en v1**, endpoints *bulk* en v2.
3. Le lien est ouvert **seulement par les applications qui en ont besoin**
   (Chat, puis Python) ; pendant ce temps la calculatrice n'est plus visible
   en DFU.
4. Valeurs par défaut retenues : MTU 512, fenêtre 4, RTO 500 ms (canal 1) et
   1 s (canal 2), perte de session à 3 s.
5. L'ancien Chat texte (`0x60`/`0x61`, texte + `'\n'` en TCP) est
   **abandonné**.
