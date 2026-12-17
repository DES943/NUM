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
- **Pi** : le service `num-link` lit le nom de l'application dans la
  réponse au premier HELLO USB. Pour Discussion, Fichiers et Pong, il
  transmet les trames entre le pair connecté et la calculatrice. Il sert
  le catalogue et les vidéos localement.
- **Pair distant** (Mac, plus tard un autre Pi) : il fait tourner la
  session NUM Link côté hôte, exactement comme `pisim usb` le fait en USB.
  Le relais donne accès à la console de discussion, aux fichiers et à
  Pong, avec les mesures de liaison de `bench`.

Pourquoi relayer les **trames** plutôt que les messages : la calculatrice
garde une seule session, de bout en bout avec le Mac quand l'application
est relayée. Le canal fiable, les accusés et le banc mesurent le vrai
chemin. Les trames de l'application relayée gardent leur format NUM Link.

### Qui a la calculatrice

| Situation | La calculatrice parle à |
|---|---|
| aucun pair connecté ou Vidéo ouverte | Pi, avec sa session locale |
| Discussion, Fichiers ou Pong ouverte avec un pair connecté | Le Pi annonce la présence de la calculatrice au pair, puis le HELLO du pair ouvre sa propre session NUM Link sur le câble existant |
| le pair part ou le Wi-Fi coupe (5 s sans nouvelles) | Le Pi reprend la liaison si l'application était relayée |
| la calculatrice quitte l'application relayée | Le pair reste connecté au Pi et attend l'ouverture d'une application relayée |

Un seul pair à la fois : un nouveau pair authentifié remplace l'ancien.
Une vidéo servie par le Pi continue pendant la connexion ou la déconnexion
du pair.

## 2. Transport Wi-Fi

- **TCP**, port 5560 sur le Pi (`--port-sans-fil`).
- **Découverte** : mDNS/Bonjour, service `_numlink._tcp`, nom `NUM-xxxx`
  (xxxx : 4 derniers chiffres hexadécimaux du numéro de série du Pi, gardés
  dans `/etc/num-link/nom` ; le nom d'hôte devient `num-xxxx`, donc
  `num-xxxx.local`), TXT `id=` (identifiant du
  Pi, 16 octets en hex), `v=1`. Le Pi l'annonce avec `avahi-publish` (déjà
  sur Raspberry Pi OS) ou la bibliothèque `zeroconf` ; le Mac le cherche
  avec `zeroconf`. Sans mDNS (réseau qui le filtre) : `--pi ADRESSE[:PORT]`.
  Sinon, `pisim pair` et `--link wifi` essaient la dernière adresse
  connue du Pi (si elle répond), puis 10.42.0.1 (réseau créé par un Pi).
  avahi est réglé en IPv4 seulement (`use-ipv6=no`, `install-pi.sh`) :
  avec IPv6, l'arrivée d'une adresse publique faisait croire à un conflit
  de nom et avahi renommait le Pi (`…-3.local`).
- **Reconnexion automatique** : le Mac réessaie toutes les 2 s, en
  cherchant de nouveau le Pi (son adresse a pu changer). Chaque bout envoie
  chaque seconde un ÉCHO chiffré (`REC_PING` « ? » + n° u32, l'autre
  répond aussitôt `REC_PING` « ! » + le même n° ; un pi-sim plus ancien
  ignore la charge d'un PING, dans les deux sens) ; 5 s sans rien reçu
  (10 s en BLE) = liaison perdue. La session NUM Link reprend par un
  nouveau HELLO ; Discussion garde son historique.
- **« Connecté » seulement après un aller-retour** (Lot 1) : un pair n'est
  « relié » (MODULE bit 3, ÉTAT bit 2/3 : icône, Discussion verte,
  Connexions, Fichiers) que si un ÉCHO est revenu depuis moins de 3 s
  (6 s en BLE) ; sinon « connexion… » (MODULE bit 7, ÉTAT bit 7). Seuil :
  3 battements manqués ; le Wi-Fi en économie d'énergie retarde jusqu'à
  ~0,3 s (DTIM) et une retransmission TCP coûte 0,2 à 1 s, donc 1 ou 2
  échos en retard ne font pas clignoter l'état, mais au-delà de 3 s un
  message tapé ne passerait visiblement pas. Avec un pair d'avant les
  échos, l'état suit ce qu'il envoie (ses PING de chaque seconde). Journal :
  « sans fil : « X » vérifié (Wi-Fi, aller-retour N ms) » / « sans réponse
  depuis 3 s : connexion… ». Mesure : `num test lien [--coupure]`.
- **Canaux** : ceux de NUM Link, inchangés (0 contrôle, 1 fiable, 2 normal,
  3 rapide), puisque les trames passent telles quelles.
- **Canal 3 : contrôle de flux de bout en bout** (compte rendu P2 : 39 % de
  trames perdues vers la calculatrice). À la connexion, le Pi annonce une
  fenêtre (`REC_FLOW`, 48 trames) ; le Mac n'a jamais plus de 48 trames du
  canal 3 en route et attend que le Pi rende des crédits (`REC_CREDIT`, par
  lots de 4 ou toutes les 5 ms) à mesure que l'USB les prend. Le Pi les
  garde en attendant l'USB au lieu de les jeter ; un pair d'avant (sans
  crédits) garde l'ancien comportement (les plus récentes).
- **Canal 3 en UDP** (Wi-Fi) : en TCP, un paquet perdu retient tout ce
  qui le suit jusqu'à sa retransmission (100 à 200 ms) : c'étaient les pics
  du canal 3 en Wi-Fi (22 ms en moyenne, jusqu'à 115 ms). Le Pi écoute aussi
  en UDP, sur le même numéro de port que TCP (5560), et le dit au Mac après
  la poignée de main (`REC_UDP`). Le Mac envoie une sonde chiffrée chaque
  seconde vers l'adresse TCP du Pi ; le Pi répond à l'adresse d'où vient la
  sonde. Tant qu'un datagramme valide est arrivé depuis moins de 3 s, chaque
  bout envoie ses **petites trames du canal 3** (charge ≤ 256 octets : Pong,
  écho du banc) en datagrammes, sans crédit ; les grosses (débit, vidéo
  plus tard) restent en TCP avec leurs crédits. Sinon (pare-feu, ancien
  pi-sim, Bluetooth), tout reste en TCP, sans réglage. Le Pi découpe en
  trames le flux de la calculatrice vers un pair qui sait faire UDP, pour
  en sortir le canal 3. Un datagramme perdu ou arrivé après un plus récent
  est simplement absent, comme une trame remplacée dans la file courte du
  canal 3 (§5.4 du protocole). `PISIM_UDP=0` sur le Mac : TCP seul (pour
  comparer).
- **Canal 1 : fenêtre adaptée** (P3) : en Wi-Fi, le HELLO du Mac propose
  une fenêtre de 24 trames au lieu de 4 (20 ms d'aller-retour × 4 trames
  de 512 octets plafonnaient vers 100 Ko/s) ; la calculatrice accepte
  jusqu'à 24 (`Link::Session::k_reliableWindow`). L'USB direct garde 4.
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
   revoir, `5` fenêtre du canal 3 (u16, Pi → pair), `6` crédits du canal 3
   (u16, Pi → pair), `7` « je sais faire UDP » (vide, chaque sens). Le numéro d'ordre n'est pas transmis : il est compté de chaque
   côté et entre dans l'étiquette, donc un enregistrement rejoué, retiré ou
   déplacé est refusé, et la liaison est coupée.

4. **Datagrammes UDP** (canal 3) : `NWD1`, session (8 octets), numéro u64,
   données chiffrées, étiquette 16 octets (BLAKE2b sur tout ce qui
   précède). Clés et numéro de session tirés de la même poignée de main que
   les enregistrements, par une dérivation à part (`numw datagrammes`) :
   rien à appairer en plus. Chaque sens numérote ses datagrammes ; un
   numéro déjà vu ou plus ancien que le dernier accepté est refusé (rejeu).
   Données : `1` sonde, `2` réponse, `3` trame NUM Link entière du canal 3.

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
à chiffrer le lien radio en plus. Le Bluetooth relaie les mêmes apps que
le Wi-Fi. Le Pi sert la vidéo en USB.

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
- **Taille des paquets : 512 octets au plus** (`ble.MAX_PACKET`, longueur
  maximale d'une valeur GATT). Entre deux Pi (MTU 517), des paquets de 514
  octets étaient raccourcis par BlueZ et la rafale de `num test lien`
  cassait la liaison (« enregistrement altéré », 17/12). Le Pi plafonne aussi
  ce qu'annonce un central plus ancien. Si une liaison Bluetooth tombe
  quand même sur un enregistrement altéré, les connexions suivantes prennent
  des paquets deux fois plus petits (128 au moins, jusqu'au redémarrage de
  pi-sim) ; la raison de la coupure le dit (« paquets Bluetooth ramenés à
  256 octets »).
- **Paquets numérotés (point 21).** Pendant « canal 3 pendant des transferts
  de fichier » de `bench --link ble`, la liaison cassait (« enregistrement
  altéré ou hors d'ordre ») : GATT ne garantit rien pour les écritures sans
  réponse, et CoreBluetooth jette en silence une écriture quand sa file est
  pleine (`canSendWriteWithoutResponse` faux), ce que bleak n'attend pas ;
  un seul octet perdu rend tous les enregistrements chiffrés suivants
  invalides. Deux corrections : le Mac attend `canSendWriteWithoutResponse`
  avant chaque écriture, et les paquets sont numérotés. OUVRE porte un
  octet de drapeaux (bit 0 : numérotés) ; le Pi répond `0x05` OUVRE-OK
  avant tout octet du flux, puis les deux sens envoient `0x03` + numéro u16
  + données, et `0x04` ACCUSÉ + prochain numéro attendu u16 + drapeaux (bit
  0 : trou). Accusé tous les 8 paquets ou après 20 ms ; un paquet arrivé
  après un trou est jeté et l'accusé « trou », répété toutes les 50 ms,
  fait tout renvoyer depuis le numéro manquant (64 paquets en route au
  plus) ; sans accusé depuis 2,5 aller-retour mesurés (0,25 à 2 s), tout
  repart. Doublons ignorés. Un Pi d'avant ne répond pas à OUVRE : le Mac
  attend 1,5 s puis garde les paquets `0x00` non numérotés (il le dit).
  Testé avec une fausse radio qui perd 5 %, double 3 % et inverse 3 % des
  paquets dans les deux sens (`tests/test_ble.py`).
- **Adaptateur éteint (point 23).** Après le plantage du point 21,
  l'adaptateur était éteint et pi-sim ne pouvait pas le rallumer : BlueZ
  refuse `Powered` au compte du service (« Authentication Failed »). BlueZ
  ne passe pas par polkit pour cette propriété : une règle polkit ne
  servirait à rien. L'équivalent est la règle sudo déjà installée pour
  num-wifi : `num-wifi bluetooth-allumer` (root : `rfkill unblock`,
  `systemctl start bluetooth`, `bluetoothctl power on`, vérifié par
  `bluetoothctl show` ; refusé si `num bluetooth arret` l'a coupé exprès).
  pi-sim l'appelle quand le rallumage par D-Bus est refusé. Toutes les 2 s,
  la boucle de l'annonce lit aussi `Powered` : adaptateur éteint = liaison
  perdue tout de suite, puis rallumage et annonce relancée (journal
  « adaptateur éteint (plantage de la radio ?) ; rallumage »). pi-sim
  n'éteint jamais l'adaptateur (seul `num bluetooth arret` le fait) : un
  adaptateur éteint vient d'une puce relancée ou de bluetoothd redémarré.
- **Petites trames devant (point 22).** En Bluetooth, `PeerConnection` a deux
  voies avant le chiffrement : la voie urgente (tout ce qui n'est pas
  REC_DATA : crédits, PING, FLOW… et les trames du canal 3 d'au plus 256
  octets utiles : écho du banc, Pong) et la voie ordinaire, qui n'entre
  dans le tuyau BLE que lorsqu'il y reste moins de 384 octets, par morceaux
  de 512. Le Pi ne confie plus que 16 notifications d'avance à BlueZ (64
  avant, ~11 Ko de file). La fenêtre du canal 3 passe à 64 tranches (8 Ko)
  pour les grosses trames (débit calculatrice → Pi).
- Pi : `--sans-fil --bluetooth` (`ble.BlePeripheral`, bibliothèque
  `bless` sur BlueZ par D-Bus ; compte dans le groupe `bluetooth`). Sur
  le Mac, utiliser `pisim pair --bluetooth` ou `--link ble`
  (`ble.connect_central`, `bleak`).
- Sur le Mac, la première fois, macOS demande l'autorisation Bluetooth pour
  le Terminal ; sans elle, CoreBluetooth ne répond pas et pisim le dit
  (« le Bluetooth du Mac ne répond pas… »).
- Une seule liaison à la fois ; un OUVRE oublie la précédente. Une
  connexion radio perdue ferme le tuyau des deux côtés et le Mac se
  reconnecte comme en Wi-Fi.
- **Annonce relancée** (`ble.AdvertisingKeeper`, pur et testé) : BlueZ
  coupe l'annonce pendant une connexion et ne la relance pas ; pi-sim la
  relance 0,5 s après le départ d'un central BLE ou une liaison fermée
  (poignée de main ratée, pair muet 5 s), et dès que BlueZ ne l'a plus ;
  après un échec, nouvel essai à 2 s, 4, 8… 30 s. Plus de relance « de
  précaution » toutes les 60 s : seulement en cas de besoin réel. Avant,
  « aucun Pi NUM en Bluetooth » jusqu'au redémarrage du service.
- **Bluetooth classique jamais touché** (incident des AirPods, essais de
  27260731f) : un casque connecté n'est pas un central
  (`ble.classify_devices` : classe d'appareil, profils audio, porteur
  BR/EDR), donc ni sa connexion, ni son départ, ni son appairage ne
  déclenchent de reconstruction ; une relance réellement due attend 20 s
  de calme du côté classique (`CLASSIC_QUIET_S`). bless réécrivait l'alias
  de l'adaptateur (`Adapter1.Alias`, le nom Bluetooth classique) à chaque
  annonce : `ble.freeze_alias` l'en empêche, le nom vu par le Mac vient de
  l'annonce elle-même.
- **Relance = serveur reconstruit** (essais de 7067ed02e) : relancer
  seulement l'annonce sur le même serveur bless la laissait « active » pour
  BlueZ (`ActiveInstances: 0x01`) mais invisible pour le Mac (« service non
  vu ») jusqu'au redémarrage du service. La relance refait donc ce que fait
  un redémarrage, sans quitter pi-sim : l'ancien serveur est retiré
  (annonce, application GATT, connexion D-Bus fermée, ce qui fait tout
  oublier à BlueZ), un serveur neuf est construit, et son annonce est
  vérifiée (UUID du service, nom, type connectable). Avec le service
  (UUID 128 bits) et les drapeaux, le nom tient dans les 31 octets s'il a
  8 caractères au plus (`NUM-xxxx` : tout juste). Le Mac prend un Pi qui
  annonce le service sous un autre nom s'il est seul, et dit sinon ce qu'il
  voit ; `pisim scan --bluetooth` liste les appareils et leurs UUID.
- **`num bluetooth arret`** éteint l'adaptateur tout de suite (`bluetoothctl
  power off`, après avoir relancé le service sans `--bluetooth`) et pour
  les démarrages suivants (`AutoEnable=false`, marque
  `/etc/num-link/bluetooth-coupe` que install-pi.sh respecte) ; `marche`
  défait tout. Labo > Sans-fil > Bluetooth rallume l'adaptateur s'il le faut.
- **Adaptateur bloqué** : pi-sim lit `/sys/class/rfkill` avant d'annoncer et
  dit « Bluetooth bloqué (rfkill : Soft blocked) : sudo rfkill unblock
  bluetooth… » ; il allume l'adaptateur par D-Bus s'il est éteint.
  install-pi.sh et `num bluetooth marche` font `rfkill unblock`,
  `AutoEnable=true` dans `/etc/bluetooth/main.conf` et `power on` ; le
  service redébloque à chaque lancement. L'erreur BlueZ 0x0b (« Rejected »)
  est expliquée.
- **La session USB reste ouverte** : un pair qui se connecte (Wi-Fi ou
  Bluetooth, appairage compris) ne ferme plus la session du Pi avec la
  calculatrice ; elle n'est cédée qu'au premier message du pair.
- **Contrôle de flux adapté au BLE** (bench --link ble coupait la liaison au
  test « débit Pi → calculatrice ») : les fenêtres Wi-Fi (48 trames du canal
  3, 24 du canal 1) faisaient plusieurs secondes de file dans la radio ; le
  PING de session et les crédits attendaient derrière et la session expirait
  (5 s). En Bluetooth : fenêtre du canal 3 de 6 trames (`BLE_FAST_WINDOW`)
  **dans les deux sens** (le Mac annonce aussi la sienne par `REC_FLOW` et
  rend un `REC_CREDIT` par trame du canal 3 reçue ; au-delà, le Pi jette :
  `RelayLink.dropped_down`), fenêtre du canal 1 de 4 (`BLE_WINDOW`), délai de
  perte de 10 s (`BLE_LOST_S`). Les paquets restent ceux de l'ATT MTU négocié
  (notification ≤ MTU − 3) ; l'intervalle de connexion est choisi par macOS
  (15 à 30 ms), pas réglable depuis bleak ni bless. Un Pi d'avant ignore le
  `REC_FLOW` du Mac (comportement d'avant). Débit réel : à mesurer avec
  `pisim bench --link ble` (non mesuré sans le Pi).
- **Mesures du 14 décembre et réglages (points 26 à 28).** `bench --link ble`
  sur le vrai Pi : 30 Ko/s vers la calculatrice, fichiers 18-20 Ko/s,
  latence 62 ms ; calculatrice → Pi 433 trames reçues sur 19 816 ; canal 3
  31,6 % de pertes seul, 55,6 % pendant un fichier (173 puis 516 trames
  jetées par la fenêtre de 6). Trois causes, trois corrections :
  1. *Fenêtre en trames* (27). L'écho du banc envoie 100 trames/s de
     25 octets ; à ~62 ms d'aller-retour, plus les crédits rendus par
     paquets de 4, 6 trames en route ne suffisaient pas. La fenêtre se compte
     maintenant en tranches de 128 octets de trame (`FLOW_UNIT`,
     `BLE_FAST_WINDOW` = 32 tranches = 4 Ko ; `REC_FLOW` porte la tranche
     après la fenêtre, un pi-sim d'avant compte en trames) : 32 petites
     trames ou 6 grosses (comme avant), donc la même file dans la radio au
     pire. Pong (30 ÉTAT/s de 41 octets et 30 RAQUETTE/s de 25) tient
     largement : il faudrait plus d'une seconde d'aller-retour pour jeter
     une trame. **Pong en BLE est réaliste**, avec la raquette d'en face
     affichée ~100 ms en retard (`PaddleTrack` vise un retard de 30 à
     150 ms) ; les pics de la radio (> 200 ms) se verront comme de petits
     sauts. À confirmer : `bench --link ble`, lignes du canal 3.
  2. *Calculatrice → Pi sans contrôle de flux* (26). La calculatrice
     envoyait aussi vite que l'USB (~1 Mo/s) et le Pi jetait tout ce qui
     dépassait la fenêtre. Le banc donne maintenant une fenêtre à la
     calculatrice (`03` + durée + fenêtre u16, §8.5 du protocole) et
     accuse ce qu'il reçoit (`05` + trames u32, trous de numérotation
     compris) : elle n'envoie jamais plus que ce que la radio porte. Seul le
     banc envoie en masse dans ce sens (Pong et Discussion restent petits).
  3. *Une écriture GATT à la fois, un paquet par enregistrement* (28). Le
     Mac attendait la fin de chaque écriture avant de rendre la main à la
     session, et chaque enregistrement chiffré (crédit, PING, écho) partait
     seul dans un paquet. `PacketPipe(writer=True)` a maintenant un fil
     d'envoi qui remplit les paquets (jusqu'à l'ATT MTU − 3) pendant que le
     précédent part, des deux côtés (Mac et Pi). Le MTU ATT et l'écriture
     sans réponse étaient déjà au maximum que macOS donne ; l'intervalle de
     connexion n'est pas réglable. Gain attendu : 2 à 4 fois en débit
     (intervalle de 15 à 30 ms, 4 à 6 paquets par intervalle) ; à mesurer.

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
- **Identifiant stable (point 29)** : chaque machine a un identifiant de
  16 octets, clé de ses pairs chez les autres. Celui d'un Pi vient
  maintenant de son numéro de série (SHA-256 de `serial-number`, sinon de
  l'adresse MAC du Wi-Fi) quand son identité est créée : une
  réinstallation, un autre compte de service ou un renommage le gardent, et
  un nouvel appairage remplace l'ancien au lieu de s'y ajouter. Une identité
  déjà créée n'est jamais changée (les Mac appairés la connaissent). Le
  14 décembre, le Mac gardait NUM-2423 (ancien identifiant, `48e996ee…`) à
  côté de NUM-5B12 (`0f7e0b15…`) et le prenait en premier : il cherche
  maintenant d'abord le pair vu le plus récemment, et `pisim sans-fil
  nettoyer` oublie un pair pas vu depuis 14 jours (`--jours N`) quand un
  autre a été vu depuis. Pour l'oublier tout de suite : `pisim sans-fil
  oublier NUM-2423`.

## 5. Mobilité : réseaux Wi-Fi et réseau du Pi

Tout passe par `num-wifi` (`pi/num_wifi.py`, installé par `install-pi.sh`
dans `/usr/local/lib/num`, lancé par `/usr/local/sbin/num-wifi`, à root,
bibliothèque standard seulement). Les mots de passe ne sont jamais sur une
ligne de commande (visible dans `ps`), ni dans l'historique, ni dans git :
`connecter` les demande (ou les lit sur l'entrée standard) et les écrit
dans un fichier de connexion NetworkManager en mode 600.

```sh
num-wifi scan                     # réseaux visibles (signal, sécurité, mémorisé)
sudo num-wifi connecter "Box"     # mot de passe demandé
sudo num-wifi oublier "Box"
sudo num-wifi creer               # réseau NUM-xxxx du Pi, toujours le même mot de passe (affiché)
sudo num-wifi creer --nouveau-mot-de-passe   # seulement pour changer de mot de passe (au hasard)
sudo num-wifi mot-de-passe-reseau --stdin    # choisir le mot de passe (lu sur l'entrée)
sudo num-wifi nettoyer            # un seul profil par réseau (supprime les doublons)
sudo num-wifi arreter             # retour aux réseaux mémorisés
num-wifi etat                     # client, point d'accès ou aucun ; adresse
num-wifi connus                   # réseaux mémorisés
```

- **Réseaux connus** : `num-wifi` reconnaît un réseau par le SSID de chaque
  profil NetworkManager (pas par le nom du profil : celui d'Imager
  s'appelle « preconfigured »). `connecter` sur un réseau connu monte le
  profil enregistré ; le mot de passe n'est demandé que pour un réseau
  protégé inconnu ou si le mot de passe enregistré est refusé (RÉSULTAT
  état 4, `docs/protocole.md` §8.8), et un nouveau mot de passe ne remplace
  l'ancien profil que s'il marche. **Un seul profil par SSID** : `connecter`,
  `connus` (en root), `auto` et `nettoyer` suppriment les doublons (le
  profil actif, sinon le dernier, reste) ; le journal du 14 décembre en
  montrait trois pour NUM-061C, un par saisie. Labo > Sans-fil marque « (connu) » et
  « (connecté) ».
- **Réseau du Pi** (`creer`) : connexion NetworkManager `NUM-secours`,
  SSID `NUM-xxxx`, mode `shared` : le Pi est en 10.42.0.1 et
  donne les adresses. Réglages réécrits à chaque `creer`, UUID gardé :
  **canal 6** fixe (1, 6 ou 11 dans `/etc/num-link/canal`), bande bg,
  **WPA2-PSK seul** (`proto=rsn`, CCMP, pas de TKIP ni WPA3), **PMF
  coupée** (`pmf=1` ; la PMF facultative est mal gérée par brcmfmac et
  faisait refuser macOS), **pays FR** appliqué (`iw reg set`) avant de
  démarrer le point d'accès (`/etc/num-link/pays` pour un autre pays ;
  install-pi.sh le rend durable : `cfg80211 ieee80211_regdom`,
  raspi-config). Ces réglages sont ceux que macOS et iOS acceptent sans
  avertissement (iOS signale seulement « sécurité faible » pour du WPA/TKIP
  ou un réseau ouvert, pas pour WPA2-AES). Mot de passe dans `/etc/num-link/point-acces`
  (12 caractères sans l, i, o, 0, 1 ; root seulement) ; `creer` garde
  **toujours** le même (un camarade qui a déjà rejoint `NUM-xxxx` s'y
  reconnecte sans rien retaper ; avant, chaque « Créer un réseau » en tirait
  un nouveau, d'où les « 4-Way Handshake failed – WRONG_KEY » du 14
  décembre) ; le mot de passe se choisit sur la calculatrice (Labo >
  Connexions > Module > Changer le mot de passe du réseau, tapé deux fois,
  8 caractères au moins : `num-wifi mot-de-passe-reseau --stdin`, appliqué
  tout de suite si le réseau est allumé) ; `creer --nouveau-mot-de-passe`
  en tire encore un au hasard depuis le Pi ; `--garder` reste accepté.
  Pendant que le Pi partage son réseau, la puce ne peut pas chercher
  (« Reject scan trigger », `brcmf_escan_timeout`) : `scan` répond
  « partage son réseau » sans lancer de recherche, et la calculatrice
  l'affiche au lieu de redemander. Le Mac ou un autre Pi
  rejoint `NUM-xxxx` ; mDNS y marche, et `pisim pair` essaie 10.42.0.1
  si mDNS ne répond pas : aucun réglage à la main.
- **Point d'accès de secours** (service `num-wifi-secours`, inchangé) : au
  démarrage, si aucun réseau connu n'est joint en 45 s, `num-wifi auto` crée
  le réseau du Pi avec le mot de passe gardé. `num-wifi-secours
  marche|arret|etat` reste accepté.
- **Depuis la calculatrice** : Labo > Sans-fil (§8).

**Si macOS ou l'iPhone refuse encore le réseau du Pi :**

1. Sur le Pi : `sudo num-wifi creer`, puis `sudo num-wifi
   diagnostic` : pays (doit être FR, pas 00/WORLD), canal, PMF, sécurité du
   profil, mode de l'interface (`type AP`), et les dernières lignes
   d'association. Il dit quoi corriger.
2. Sur le Mac : Réglages > Wi-Fi > « … » à côté de `NUM-xxxx` > Oublier ce
   réseau (un ancien profil mémorisé avec une autre sécurité fait échouer
   sans message), puis rejoindre en tapant le mot de passe.
3. Pendant la tentative, sur le Pi : `journalctl -f -u NetworkManager -u
   wpa_supplicant`. Rien du tout → le Mac ne voit pas le bon réseau (canal
   ou pays : `iw reg get`, `iw dev wlan0 info`) ; « 4-Way Handshake
   failed » ou « WRONG_KEY » → mot de passe (`sudo cat
   /etc/num-link/point-acces`) ; « deauthenticated … reason 2/15 » →
   sécurité, essayer `echo 1 | sudo tee /etc/num-link/canal` puis `creer`.
4. Sur le Mac, `sudo wdutil diagnose` ou le journal
   (`log stream --predicate 'subsystem == "com.apple.wifi"'`) donne la
   raison du refus côté Apple.
5. Le message « nl80211 driver interface is not designed to be used with
   ap_scan=2 » de wpa_supplicant est normal avec NetworkManager.

### 5.1 Wi-Fi et Bluetooth sur la même puce : blocages et gardien

**Incident (essais de 27260731f).** Pendant l'appairage d'AirPods en
Bluetooth classique (A2DP), le Wi-Fi du Pi est tombé : SSH coupé, puis
Labo > Sans-fil répondait « connexion impossible (Hint: use journalctl…) :
mot de passe… » alors que le mot de passe enregistré était bon. Après un
redémarrage du Pi, la Livebox est revenue seule. La puce était bloquée.

**Pourquoi.** Le Pi Zero 2 W a une seule puce radio, CYW43436 (2,4 GHz
seulement, une antenne), partagée dans le temps entre le Wi-Fi et le
Bluetooth par son micrologiciel (coexistence). L'A2DP demande du temps
d'antenne en continu et son appairage enchaîne recherche BR/EDR et
négociation de profils ; le Wi-Fi n'a plus assez de créneaux, la poignée
de main WPA expire (NetworkManager la prend pour un mauvais mot de passe :
« Secrets were required »), et le micrologiciel brcmfmac peut se bloquer
(« firmware has halted », « bus is down », « resumed on timeout » dans
`journalctl -k`). Côté logiciel, pi-sim a aggravé les choses : il prenait
le casque pour un central BLE et reconstruisait son serveur à son départ,
en réécrivant l'alias de l'adaptateur (corrigé : §3, « Bluetooth classique
jamais touché »).

**Ce qui est garanti, ce qui ne l'est pas.** Aucun réglage accessible ne
garantit qu'un casque Bluetooth classique ne bloquera jamais le Wi-Fi sur
cette puce : la coexistence est dans le micrologiciel fermé de Broadcom
et Cypress, les blocages du micrologiciel brcmfmac sur les Pi sont connus
et ne se corrigent pas depuis Linux, et il n'existe pas de bande 5 GHz où
fuir. Ce qui est fait : économie d'énergie Wi-Fi coupée (`wifi.powersave =
2`, déjà en place), pi-sim ne touche plus jamais au Bluetooth classique,
bluealsa n'est lancé que quand le son sert (`num son marche`), et surtout
**le Wi-Fi bloqué revient seul** (gardien ci-dessous). Pour du son sans
risque pour le Wi-Fi, il faudrait une seconde radio (clé Bluetooth USB),
impossible ici puisque l'unique port USB du Pi sert à la calculatrice.

**Gardien** (service `num-wifi-garde`, `num-wifi surveiller`, root, toutes
les 20 s après 90 s de démarrage). « Bloqué » veut dire : erreurs graves
du pilote ou interface inutilisable pendant 30 s, ou réseau connu visible
mais jamais rejoint pendant 2 min, ou plus aucun réseau vu (puce sourde).
Il ne fait rien en point d'accès, radio coupée exprès, ou dans les 2 min
qui suivent une action de l'utilisateur (connexion, création…). Il
répare par étapes, une par minute, de la plus douce à la plus forte :

1. radio coupée puis rallumée (`nmcli radio wifi off/on`) ;
2. interface relancée (`ip link set wlan0 down/up`) ;
3. pilote rechargé (`modprobe -r brcmfmac`, puis `modprobe brcmfmac`) ;
4. puce réinitialisée : l'hôte SDIO (`3f300000.mmcnr` sur le Pi Zero 2 W,
   trouvé par l'identifiant Broadcom 0x02d0 et retenu dans
   `/run/num-wifi`) est détaché puis rattaché à son pilote.

Ensuite il conseille de redémarrer le Pi (Labo > Sans-fil l'affiche en
rouge et propose « Redémarrer le Pi ») et recharge le pilote toutes les
10 min. Son état est dans `/run/num-wifi/garde.json`, lu par
`num-wifi etat` ; `num-wifi sante` montre interface, radio, réseaux vus,
erreurs du pilote et gardien ; `sudo num-wifi redemarrer-wifi` (ou Labo >
Sans-fil > Redémarrer le Wi-Fi du Pi) enchaîne les mêmes étapes tout de
suite. Journal : `num journal` (le gardien y écrit chaque étape).

**Messages de la calculatrice.** Le texte de nmcli n'est jamais affiché
(il reste dans le journal de pi-sim) ; trois causes : « Mot de passe
refusé par « X » », « Réseau « X » introuvable (hors de portée ?) », « Wi-Fi
du Pi indisponible : essayez « Redémarrer le Wi-Fi du Pi » ». Une puce
bloquée (erreurs du pilote, interface inutilisable, aucun réseau vu) donne
toujours la troisième, même si nmcli parle de mot de passe, et le mot de
passe enregistré n'est alors plus redemandé.

**Historique des incidents (point 23).** `num wifi historique [--jours N]`
(7 jours par défaut, sans sudo) lit le journal persistant de tous les
démarrages de la période : noyau (`_TRANSPORT=kernel`, plus `-k`, qui se
limitait au démarrage en cours) et NetworkManager, wpa_supplicant, gardien
et num-link (`journalctl -o short-iso`), deux requêtes fusionnées par heure ;
si l'utilisateur ne voit pas le journal du système, num-wifi se relance
lui-même par `sudo -n` ; il
résume chaque incident sur une ligne : date, cause, nombre (incidents de
même cause à moins de 90 s fusionnés), détail, réparation du gardien
rattachée. Causes : mot de passe refusé (WRONG_KEY, avec le réseau),
association refusée (code), rôle (le Pi lance son réseau), recherche refusée
(point d'accès actif), bascule de point d'accès, puce bloquée. Le bruit
ordinaire de brcmfmac (`err:-52`, `txcap_blob`, `power save`, `vndr ie set
error`) n'est pas une panne ; seuls `-110`, `bus is down`, `firmware has
halted`, `rxctl: resumed on timeout` ou une erreur SDIO comptent. Sur le
journal du 14 décembre il retrouve les points 18 (mot de passe NUM-061C, ×4,
×2, ×2), 19 (deux lancements du réseau à 08:11 et 08:16, association refusée
code 16 ×3), 20 (recherches refusées ×21) et 21 (quatre allers-retours
demandés par la Livebox entre 18:19 et 18:43) ; le gardien n'a rien réparé.

**Bascules de la box (point 21).** Une box à deux points d'accès du même
nom (Livebox) envoie des « WNM: Disassociation Imminent » : le Pi part sur
l'autre borne et revient, avec une coupure et un DHCP à chaque fois, d'où
des pics sur le canal 3. Le Pi les signale : `num wifi etat` montre la borne
actuelle (BSSID), l'historique les compte (« demandé par la box » quand un
WNM précède), et la calculatrice reçoit la notification « Wi-Fi : autre
borne de X » (NOTIFY genre 9, icône Wi-Fi, ouvre Sans-fil). Pour les
supprimer : `num wifi scan --bornes` liste les bornes de chaque réseau
(signal, canal), puis `sudo num wifi fixer-borne "Livebox-XXXX" [BSSID]`
(sans BSSID : la borne actuelle) écrit `802-11-wireless.bssid` dans le
profil NetworkManager : le Pi ne s'associe plus qu'à cette borne et ignore
les demandes de bascule. `sudo num wifi liberer-borne "Livebox-XXXX"`
revient au comportement normal. Revers : loin de la borne fixée, le Pi ne
prend plus l'autre ; à réserver à un lieu fixe (maison).

Pour vérifier l'effet, `pisim bench --link wifi` (ou `ble`) se termine par
une ligne « Wi-Fi du Pi : « Box », borne …, fixée (…) / non fixée ; N
bascules de borne pendant la mesure ». Le Mac la demande au Pi au début et à
la fin du banc (enregistrement `REC_WIFI` 8, réponse JSON `borne`, `fixee`,
`bascules`) ; le Pi compte les bascules à chaque relevé de `num-wifi etat`
(toutes les 3 s), un aller-retour plus court peut donc lui échapper.

### 5.2 Protocole d'essai radio (casque Bluetooth classique), avant le point 10

À suivre avant de réessayer les AirPods. Il protège le Pi sans rien coder :
pi-sim ne touche plus la radio pendant l'essai, un redémarrage de secours
est armé et le gardien répare le Wi-Fi s'il se bloque. Tout se fait en SSH
**sur le Wi-Fi du Pi** ; si le SSH tombe, le Pi revient seul.

1. **État de départ** (noter les résultats) :
   `num wifi sante`, `num etat`, `num son`. Attendu : interface
   « connected », aucune erreur brcmfmac, gardien « ok ».
2. **Redémarrage de secours armé** (annulé à la fin si tout va bien) :
   `sudo systemd-run --on-active=15min --unit=num-essai-secours systemctl reboot`.
   Quoi qu'il arrive, le Pi redémarre dans 15 min et revient sur la Livebox
   avec le profil enregistré.
3. **pi-sim arrêté** : `sudo systemctl stop num-link`. Plus d'annonce BLE ni
   de reconstruction du serveur pendant l'essai, ce qui écarte la première
   cause soupçonnée. Le gardien (`num-wifi-garde`) reste actif : vérifier
   avec `systemctl is-active num-wifi-garde`.
4. **Son lancé à la main** : `sudo num son marche` (bluealsa et
   bluealsa-aplay).
5. **Appairage** dans `bluetoothctl` : `scan bredr`, `pair`, `trust`,
   `connect` ; répondre « yes » aux « Authorize service » (110d A2DP, 110e
   AVRCP). Dans un **second SSH**, laisser tourner
   `journalctl -f -u num-wifi-garde -k | grep -iE 'brcm|wlan|garde'`.
6. **Écoute** : `aplay -D bluealsa /usr/share/sounds/alsa/Front_Center.wav`,
   puis 2 min de son en continu, en vérifiant que le SSH répond
   (`ping -c 20` depuis le Mac dans un troisième terminal).
7. **Si le Wi-Fi se bloque** : ne rien toucher. Le gardien enchaîne radio →
   interface → pilote → puce (une étape par minute, voir 5.1) ; sinon, le
   redémarrage de secours de l'étape 2 ramène le Pi. Après son retour :
   `num erreurs` et `cat /run/num-wifi/garde.json`, à me transmettre.
8. **Fin de l'essai** : `bluetoothctl disconnect`, `sudo num son arret`,
   `sudo systemctl start num-link`, puis
   `sudo systemctl stop num-essai-secours.timer` (annule le redémarrage) et
   `num wifi sante`.
9. **Étape suivante, seulement si 6 a tenu** : refaire 4 à 8 avec num-link
   **lancé** (étape 3 sautée) et le Bluetooth BLE de pi-sim actif, pour voir
   si l'annonce BLE et le casque cohabitent.

Rien n'empêche la puce CYW43436 de se bloquer (voir 5.1) : le protocole
limite la durée de la coupure, il ne la rend pas impossible.

### 5.3 Son des vidéos : synchronisation, mesure de charge et de décalage

**Comme un lecteur vidéo classique, le son est l'horloge maître**
(`pisim/audio.py`, essais du 14 décembre : son en retard constant de plus
de 500 ms avec l'ancien `ffmpeg | aplay`, réglage plafonné à 500 ms) :

- Le son part à une position et ne s'arrête plus pour rattraper l'image.
  ffmpeg décode, pi-sim écrit lui-même le PCM dans ALSA (libasound par
  ctypes, `AlsaOutput`) avec un **tampon de 80 ms** (`AUDIO_BUFFER_MS`),
  par morceaux de 20 ms ; sans libasound, aplay avec un tube de 4 Ko.
- Après chaque écriture, pi-sim relève `snd_pcm_delay` : la position qui
  sort vraiment du casque = départ + (trames écrites − trames en attente)
  / 48 000 − retard annoncé par le casque (Delay BlueZ, 150 ms pour les
  AirPods), sauf si bluealsa le compte déjà (délai plus grand que notre
  tampon : il n'est pas retiré deux fois).
- La vidéo envoie l'image de cette position, plus le temps qu'une image
  met à s'afficher : file de la liaison (trames en attente à son débit),
  réception, décodage et dessin (40 ms). Elle attend ou saute des images ;
  le son part en avance d'autant, pour que l'image ne saute pas au départ.
- Pause, avance, recul, changement de vidéo : le son repart à la nouvelle
  position ; la vidéo l'attend (le temps que le premier échantillon sorte
  du casque, ~0,3 s) au lieu de partir sans lui. Son coupé ou fini : la
  vidéo reprend son horloge au bout de 1,5 s au plus.
- **Réglage fin** (±300 ms autour du calcul automatique), gardé pour
  chaque casque : Labo > Médias > Son > **Calibrer le son et l'image**
  (bips numérotés 1 à 4 dans le casque, chiffre éclairé au moment
  calculé ; + − ou ◄ ► par 10 ms jusqu'à ce qu'ils tombent ensemble,
  retard total affiché en ms à partir du retard annoncé par le casque,
  puis Valider), ou `num audio decalage N`. Aucun son dans les 6 s :
  message « Le casque ne joue pas le son » au lieu d'un écran figé
  (`num test calibrage` le vérifie depuis le Banc de test).
- **Sortie du casque**. Quand le Bluetooth affiche le casque connecté,
  BlueALSA peut encore être arrêté ou le profil audio A2DP indisponible.
  Le Pi démarre BlueALSA à la demande et ouvre la sortie A2DP du casque
  choisi pour le son d'essai, le calibrage et les vidéos. Si l'ouverture
  échoue, `num son` indique l'état du service et `bluealsa-cli list-pcms`
  indique les sorties audio disponibles sur le Pi.
- **Premier casque** : Labo > Médias > Son > **Ajouter un casque**, en
  5 étapes (mode appairage, choix dans la liste des casques trouvés,
  appairage et confiance, son d'essai `0x1B`, calibrage) ; le casque est
  alors mémorisé et choisi. Erreurs : rien trouvé, appairage refusé,
  casque déjà connu. **Casques connus** (`0x1A`) : choisir, recalibrer,
  oublier.
- **Volume** : Alpha + et Alpha − pendant la lecture, gardé pour ce
  casque. Volume absolu du casque (AVRCP) quand bluealsa l'accepte
  (SoftVolume coupé) : le son part à pleine échelle et le casque règle son
  niveau, comme sur le Mac ; sinon gain logiciel jusqu'à +4 dB à 100 %,
  avec un limiteur contre la saturation.

**Mesure avant / après** (à faire sur le vrai Pi, avec les AirPods) :

1. Mire : `num audio mire` écrit `videos/synchro-320x240-16bits.mp4`
   (10 min par défaut, `--secondes N` ; éclair blanc de 100 ms et bip de
   1 kHz au même instant, chaque seconde). Avant : la même commande sur
   l'ancienne version, ou les chiffres du 14 décembre (> 500 ms).
2. Casque connecté (`num audio etat`), Labo > Connexions > Casque audio >
   Calibrer : régler jusqu'à ce que l'éclair et le bip tombent ensemble.
3. Lancer la mire en 320x240 16 bits depuis Vidéo. Filmer l'écran au
   ralenti (240 i/s : une image = 4,2 ms), l'écouteur collé au micro, au
   **début** puis à la **fin** (10 min) ; compter les images entre l'éclair
   et le bip. Recommencer après une pause, une avance de 5 s et un
   changement de vidéo (le son doit se recaler en moins de 0,5 s).
4. Relever en fin de lecture, dans `num journal`, la ligne « son :
   horloge maître, lancé N fois ; retard du son X ms au début, Y ms à la
   fin (tampons + casque) ; avance sur l'image Z ms » et la ligne
   « charge : … » (ffmpeg et la lecture du son sont comptés).
5. Reporter les chiffres dans `docs/performances.md`.

## 6. Pi à Pi : deux calculatrices reliées

```
calculatrice A ─USB─ Pi A (relais habituel) ══Wi-Fi ou BLE══ Pi B (pont) ─USB─ calculatrice B
```

- Le Pi qui propose la session (B) se connecte au Pi A **comme le Mac** :
  même découverte (mDNS, ou BLE), même appairage par code, même
  chiffrement. Quand la calculatrice A ouvre Discussion, Fichiers ou Pong,
  le relais de A la confie à B. B confie de même sa propre calculatrice à
  un pair local (`bridge.LocalPeer`, sans réseau). Le pont
  (`pisim/bridge.py`) tient deux sessions NUM Link, une par calculatrice.
- **Discussion** : messages relayés tels quels (port 1). **Fichiers** :
  `/envoyer NOM.py` tapé dans Discussion copie ce script de cette
  calculatrice vers l'autre (service fichiers des deux côtés) ; `/aide`
  le rappelle. **Pong** : la première calculatrice qui envoie un ÉTAT mène
  la partie ; l'autre reçoit cet ÉTAT, passe en invitée (« Invitée
  (droite) »), joue la raquette de droite et répond par une RAQUETTE,
  comme pi-sim ; après 3 s sans ÉTAT, elle redevient hôte. La **vidéo**
  reste locale (la bibliothèque n'est pas relayée).
- **En arrière-plan** (Lot 2) : la liaison chiffrée entre les deux Pi
  reste ouverte quelle que soit l'app des calculatrices. Un message pour
  une calculatrice où Discussion est fermée attend dans le pont (dans
  l'ordre, rien n'est jeté) et elle reçoit une notification « X vous a
  envoyé : … » ; côté hôte (A), où le pont ne joint pas la calculatrice
  tant qu'elle n'est pas dans Discussion, Fichiers ou Pong, le pont envoie
  `REC_NOTICE` (9 : genre u8 + texte) et le relais de A la notifie
  lui-même. Même chose pour un fichier `/envoyer` (lu tout de suite,
  envoyé quand l'autre ouvre Discussion ou Fichiers, « X vous envoie
  NOM.py ») et pour l'invitation à Pong (au plus une par minute, dans les
  deux sens). Un Pi d'avant ignore `REC_NOTICE` : les deux modules
  doivent être à jour.
- **Réception en arrière-plan** (point 8) : une app NUM qui l'annonce dans
  son HELLO (capacités 8 chat et 9 fichiers, `apps/shared/link/inbox.h` :
  Labo chat + fichiers, Fichiers chat + fichiers, Vidéo, Pong, Sans-fil,
  Jeux du Pi chat) reçoit tout de suite messages et scripts : sa session
  range le chat dans l'historique de Discussion (même correspondant), son
  FileService écrit le script ; la notification part comme avant. Côté
  pont (B), le relais de B les remet lui-même (`RelayLink.deliver_chat`,
  `deliver_file`) ; côté hôte (A), le pont envoie `REC_INBOX` (10 : n° u32,
  op u8 : 1 message, 2 script nom u8 + nom + octets, ≤ 16 000 octets) et
  le relais de A répond `REC_INBOX_ACK` (11 : n° u32 + état : 0 remis,
  1 pas maintenant, 2 refusé) ; le message ne quitte le pont qu'à
  l'accusé « remis » (n° déjà remis : pas de doublon). Les apps relayées
  avec la boîte (Fichiers, Pong) reçoivent le chat directement du pont.
  Compatibilité : firmware d'avant (pas de capacité 8) ou Pi hôte d'avant
  (aucun accusé après 3 essais, `inbox_mute`) : le message attend
  Discussion, comme avant. Un script de plus de 16 000 octets pour A
  attend aussi Discussion ou Fichiers.
- **Appairage** : le code à 4 chiffres est tiré au hasard par le Pi A et
  affiché sur la calculatrice A (avis d'appairage, dans Discussion ou
  Sans-fil) ; on le tape sur la calculatrice B (Labo > Sans-fil > Modules
  NUM, écran « Code d'appairage »). Les deux Pi mémorisent ensuite la clé.
  Sans code, un module inconnu est refusé (`tests/test_bridge.py`).
- **Lancement** : Labo > Sans-fil > Modules NUM sur la calculatrice B, ou
  `pisim … --sans-fil --relier NUM-xxxx [--code NNNN] [--par-bluetooth]`.
- **Pi virtuel** (un seul vrai Pi) : sur le Mac, `pisim tcp --sans-fil
  --nom-module NUM-0F0F` joue un second module, le simulateur NUM sa
  calculatrice ; il se relie au vrai Pi exactement comme un second Pi
  (commandes : docs/pi.md §8).

### 6.1 Parcours idéal (points 10, 12, 13, 16 du 14 décembre)

Avant : choisir le Wi-Fi ou le Bluetooth soi-même, créer un réseau d'un
côté, retaper un mot de passe qui changeait à chaque création, rejoindre
de l'autre, puis relier ; un code à chaque nouvelle liaison ou presque, et
les deux Pi se disputaient le point d'accès. Maintenant :

1. **Première fois** (deux camarades, A et B) : sur B, Connexions > Se
   connecter à un module. La liste réunit tout ce qui est à portée, une
   ligne par module : même réseau Wi-Fi (mDNS, icône du Pi), réseau
   `NUM-xxxx` partagé par l'autre (icône Wi-Fi et signal), ou Bluetooth
   (icône Bluetooth) ; « appairé » à droite s'il est déjà connu, et une
   ligne « Actualiser ». Un clic :
   - module sur le même réseau ou en Bluetooth : appairage avec le code à
     4 chiffres affiché sur la calculatrice de A ;
   - seul le réseau `NUM-A` est visible : le Pi de B le rejoint (la
     première fois, B tape le mot de passe affiché chez A, Connexions >
     Partager le réseau du module), trouve A en mDNS et relie, sans autre
     action (`_link_via_network`).
2. **Ensuite, plus jamais de code ni de mot de passe** : la clé
   d'appairage est gardée par les deux Pi, le profil du réseau `NUM-A`
   aussi (un seul par SSID), et le réseau de A garde toujours le même mot
   de passe. Un module appairé se relie en **auto** : Wi-Fi s'il est
   joignable, sinon Bluetooth, à chaque essai (`WifiClientLink(transport=
   "auto")` ; Mac : `--link sans-fil`). Une liaison perdue se refait toute
   seule ; un module relié quand le Pi s'arrête est relié de nouveau au
   démarrage (`relie` dans `sans-fil.json`), sauf après « Délier ».
   Les deux modules étant « relie », chacun rouvre un pont vers l'autre :
   un **seul** reste, celui du module à l'identifiant le plus petit
   (`RelayLink._settle_crossed`) ; l'autre se retire sans erreur
   (`wireless.CROSSED_REASON`, `Bridge.stood_down`) et reste « relie ».
   Un module dont le pont tient déjà la calculatrice n'en ouvre pas un
   second (`WirelessService._held_by`). Une liaison fermée par le pair en
   moins de 5 s fait attendre l'essai suivant (pas de boucle). Replié en
   Bluetooth, « auto » réessaie le Wi-Fi toutes les 20 s (`WIFI_BACK_S`) ;
   s'il répond, la liaison y repasse et l'ancienne n'est fermée que 3 s
   après (`RETIRE_S`), une fois remplacée chez l'autre Pi.
3. **Rôles** : un seul module héberge. Celui qui partage déjà son réseau le
   garde ; l'autre le rejoint. Au démarrage sans réseau connu, `num-wifi
   auto` rejoint le réseau d'un module déjà connu plutôt que d'en créer un
   second (`choose_role`), attend un réseau connu visible (box), et tire un
   délai de 0 à 8 s avant de créer le sien (deux Pi allumés ensemble). Le
   point d'accès de secours ne démarre **jamais** pendant une liaison entre
   modules (pi-sim fait `num-wifi occupe` toutes les 30 s tant qu'un pont
   existe) ni dans les 2 min qui suivent une action de l'utilisateur.
4. **Ce qu'on voit** : l'icône de connexion à côté de la batterie (pair
   relié, Wi-Fi ou Bluetooth), une notification « NUM-A est relié » ou
   « est parti », la pastille verte dans Discussion.

Bluetooth entre deux Pi : `start_notify` est réessayé 3 fois (8, 12, 16 s,
pause croissante) ; après le dernier échec, une cause claire (« a accepté
la connexion Bluetooth mais n'ouvre pas ses notifications… ») au lieu
d'une trace, et le fil de connexion ne meurt plus sur une erreur bleak
(point 22).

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

## 8. Labo > Connexions (calculatrice)

App `apps/wireless` (LaboOnly, titre « Connexions »), service du port 6
(docs/protocole.md §8.8), servi par pi-sim (`pisim/wifi_service.py`) dans
le relais du Pi. L'onglet **Connexions** du Labo a trois entrées
distinctes (avant : quatre entrées qui ouvraient presque le même écran) :

- **Connexions** : une carte d'état en haut (module et USB, Wi-Fi avec
  barres de signal ou réseau partagé, appareil relié, casque), puis les
  actions : se connecter à un module, se connecter à un réseau Wi-Fi,
  partager le réseau du module (ou l'arrêter), casque audio, module.
- **Casque audio** : casque connecté et retard annoncé, rechercher (avec
  la consigne de mise en appairage des AirPods), reconnecter le dernier,
  déconnecter, oublier, volume et réglage fin du son de ce casque (◄ ►),
  Calibrer (§5.3). Pendant
  que le son joue, l'écran rappelle que le sans-fil du module est plus
  lent.
- **Module NUM** : réglages rares, à part : état du module, Bluetooth
  (activé / coupé), oublier un réseau, changer le mot de passe du réseau
  partagé, redémarrer le Wi-Fi, redémarrer ou éteindre le module (en USB).

Chaque ligne a son icône (bitmaps 14 x 14 de `apps/shared/link/num_icons`,
dessinés ×2 dans le menu du Labo), les listes montrent le signal en barres
et l'état à droite (connecté, connu, appairé, ouvert). Captures avant /
après : `docs/captures/refonte/`.

- **Se connecter à un réseau** : liste du scan du Pi ; mot de passe tapé
  sur la calculatrice (alpha), envoyé au Pi par la liaison, effacé de la
  mémoire dès l'envoi et en quittant l'app, jamais stocké. Un réseau
  ouvert ou déjà mémorisé ne demande rien.
- **Partager le réseau du module** : le Pi crée `NUM-xxxx` ; nom, mot de
  passe et adresse s'affichent.
- Hors du Pi (Mac, Pi virtuel), le Wi-Fi et les casques sont simulés
  (`PISIM_WIFI=simule`, `PISIM_AUDIO=simule`, par défaut hors Linux).

## 9. État

| | État |
|---|---|
| Canal sécurisé, appairage à 4 chiffres (`pisim/secure.py`) | fait, testé (`tests/test_secure.py`) |
| Relais du Pi (`--sans-fil` ; service num-link) | fait ; essayé sur le vrai Pi (compte rendu du 13 décembre) |
| `pisim pair`, `--link wifi` | fait ; essayé sur le vrai Pi |
| mDNS, nom unique NUM-xxxx, IPv4 seulement, repli sur la dernière adresse et 10.42.0.1 | fait ; nom et avahi à revérifier sur le Pi |
| Contrôle de flux du canal 3 (P2), fenêtre 24 du canal 1 en Wi-Fi (P3) | fait, testé en local (relais avec 10 ms de délai par sens) |
| `num-wifi` (scan, connecter, oublier, creer, arreter, etat) | écrit et testé sans NetworkManager ; à essayer sur le Pi |
| Labo > Sans-fil (port 6) | fait, essayé avec le simulateur (Wi-Fi simulé) |
| Deux modules reliés (Discussion, `/envoyer`, Pong) | fait, testé (`tests/test_bridge.py`) et essayé sur le Mac avec deux simulateurs et deux pi-sim |
| Bluetooth (BLE) : Mac ↔ Pi, Pi ↔ Pi, activation depuis le Labo et `num bluetooth` | essayé en radio (appairage, Discussion) ; annonce relancée et rfkill corrigés après les essais du 13 décembre, à refaire |
| MTU 2036 de bout en bout en Wi-Fi, petites trames du canal 3 en priorité | fait, testé en local ; à mesurer sur le Pi |

## 10. Mesures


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

**Vrai Pi, 13 décembre 2026** (compte rendu ; Pi Zero 2 WH, même box que
le Mac) : `bench --link wifi` : aller-retour 20,3 ms en moyenne (médiane
17,9, max 78,4), 0 perte sur 100 ; calculatrice → Pi 1035 Ko/s sans perte ;
Pi → calculatrice 319 Ko/s **avec 39 % de trames perdues** (4168 sur
10601) ; canal 3 en écho 22 ms, 1,9 % de pertes seul, 0 % pendant des
transferts ; fichiers 66,8 Ko/s en envoi, 52 Ko/s en lecture.


**Après P2 et P3, Mac seul** (relais local, `tests/delay_proxy.py` :
10 ms par sens, 31 ms d'aller-retour, plus lent que la box) :

| Mesure | Avant | Après |
|---|---|---|
| Pi → calculatrice (canal 3) | session perdue en local ; 319 Ko/s et 39 % de pertes sur le vrai Pi | 966 Ko/s, 0 perte |
| Fichiers, envoi | 56,5 Ko/s | 237 Ko/s |
| Fichiers, lecture | 41,7 Ko/s | 195 Ko/s |
| Canal 3 en écho | — | 0 % de pertes |

À refaire sur le vrai Pi (docs/pi.md §8) : la cible est ≥ 300 Ko/s sans
perte vers la calculatrice (l'USB plafonne vers 560–600 Ko/s) et
> 150 Ko/s pour les fichiers.

**Vrai Pi, essais de 48da59a** (13 décembre, avec UDP) : latence 17,2 ms ;
Pi → calculatrice 474 Ko/s (3 pertes sur 9447 : le banc dépassait les
crédits, corrigé) ; calculatrice → Pi 1036 Ko/s ; fichiers 248 / 134 Ko/s ;
canal 3 18,4 ms en UDP (23,8 en TCP), pics 104 ms seul et 238 ms pendant
un fichier. TCP seul : 411 Ko/s sans perte, fichiers 223 / 140 Ko/s. Pong :
30 états/s, 27,6 ms (max 111), 0 perte. Le plafond vers 470 Ko/s venait
du MTU de 512 annoncé par le Mac (48 crédits × 512 o par aller-retour) :
le Mac annonce maintenant 2036 (relais local 10,3 → 21,4 Mo/s). Les pics
pendant un fichier venaient de la file USB du Pi (trames de fichier
devant) : les petites trames du canal 3 passent maintenant devant. Pour
les pics sans transfert : comparer après `sudo iw wlan0 set power_save
off`, puis après `num bluetooth arret` (coexistence Wi-Fi / Bluetooth de
la CYW43436) ; le banc donne médiane, 95e, 99e centiles et pics > 50 ms.

**Vrai Pi, essais de 7067ed02e** : point d'accès du Pi rejoint par le Mac,
latence 11 ms, 0 pic > 50 ms ; par la box, Pi → calculatrice 860 à
920 Ko/s sans perte (le MTU 2036 a levé le plafond de ~470 Ko/s), fichiers
270-375 Ko/s en envoi et 150-180 Ko/s en lecture. Les pics du canal 3
n'apparaissent que par la box, jamais en point d'accès direct : ils
viennent de la box, pas du Pi. Réseau connu rejoint sans mot de passe
depuis le Labo.

**Deux modules, Mac seul** : deux simulateurs, deux pi-sim, Pong :
l'invitée reçoit 31 ÉTAT/s, aller-retour 19 ms (pont compris).

**Canal 3 en UDP, Mac seul, 13 décembre 2026** : simulateur (Discussion) ↔
Pi virtuel (`pisim tcp --sans-fil`) ↔ `tests/net_emulator.py` (Wi-Fi
imité : 10 ms par sens, gigue 0 à 5 ms ; une perte coûte en TCP une
reprise de 100 ms pour tout ce qui suit, en UDP le datagramme) ↔ `pisim
bench --link wifi`. L'écho traverse deux fois le Wi-Fi imité.

| Canal 3 en écho, 100 trames/s | TCP seul (avant) | UDP |
|---|---|---|
| 2 % de pertes, gigue 5 ms | 62,6 ms, max 237,6, 0 perte | **34,9 ms, max 44,3**, 6,6 % de trames absentes |
| idem, pendant des transferts | 72,3 ms, max 231,5 | **34,6 ms, max 50,5**, 7,5 % |
| sans pertes, gigue 5 ms | 34,8 ms, max 50,0, 0 perte | 35,0 ms, max 61,6, 3,4 % (croisées par la gigue) |
| sans pertes ni gigue | — | 29,6 ms, max 39,7, 0 perte |

En UDP, une trame perdue n'en retient plus aucune autre : le maximum suit
la moyenne. Les trames absentes sont les datagrammes perdus et ceux que
la gigue a fait passer derrière un plus récent ; le canal 3 ne garde de
toute façon que le plus récent (Pong redessine avec l'ÉTAT suivant, 33 ms
après). PING/PONG, fichiers et débits ne changent pas (TCP).

**Bluetooth** : rien de mesuré en radio (un Mac ne se connecte pas à
lui-même). Estimation, pas une mesure : BLE 4.2 du Pi Zero 2 W, écriture
sans réponse, paquets de 182 octets, intervalle de connexion 15 ms (macOS)
à 30 ms (BlueZ par défaut), 4 à 6 paquets par intervalle : 25 à 70 Ko/s,
aller-retour 30 à 90 ms avec de la gigue, et moins quand le Wi-Fi du même
circuit (antenne partagée) travaille. Verdict attendu : **Discussion oui**
(quelques octets) ; **fichiers oui pour des scripts** (10 Ko en moins d'une
seconde, mais 4 à 10 fois plus lent que le Wi-Fi) ; **Pong jouable mais
moins net** (30 ÉTAT/s de 29 octets passent, la gigue est absorbée par le
retard de `PaddleTrack` jusqu'à 150 ms) ; **vidéo non** (et elle reste
locale). Mesure : `pisim pair --bluetooth`, puis `pisim bench --link ble`
(docs/pi.md §8).
