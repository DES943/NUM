# NUM — liste des tâches

Mise à jour à chaque commit. Priorité P0 = la plus urgente.
Statut : **à faire**, **en cours** ou **fait**.

## En cours et à venir

### Démarrage et mise à jour par le module (16 décembre 2026)
- [x] Écran blanc après OK sur une image avec statut ou note. Les six lignes de confirmation tiennent au-dessus des touches et Kandinsky ignore les rectangles de dimension négative. Cas reproduit sur le binaire ARM de `9ea6f94`.
- [x] Phase 1 : étude du démarrage (`docs/demarrage.md`).
- [x] Phase 2, code : DFU de NUM limité au slot A, fin de mise à jour par un vrai reset ; `num flash` (`pisim/flash.py`) ; Labo > Outils > Mise à jour (port 25) ; `deploy-pi.sh --flash` ; `docs/pi.md` §12.
- [ ] **Flash à la main, une fois**, de l'image qui contient la phase 2 (webDFU, Windows), puis essais sur le module A, puis B : `num flash`, menu Mise à jour, refus d'une mauvaise image, `num flash --etat --sauver-bootloader` (octets d'option).
- [x] Phase 3 : bootloader de NUM (reset = slot B, 4 + reset = menu, demande « slot A » en RAM) installé le 16 décembre 2026 sur les calculatrices des modules A et B, chacune après son GO écrit (`docs/bootloader-num.md`, étiquette `bootloader-num-v1`).

### Retours du 15 décembre 2026 (lots 0 à 7)
- [x] Lot 0 : Strates fusionné, Veillées intégré comme Strates.
- [x] Lot 1 : son ouvert une fois par lecture, essais espacés ; vidéo sans son sur l'horloge système (« sans son ») ; .son.mka lu ; message de lecture clair ; nom + miniature.
- [x] Lot 2 : volume un cran par appui ; Calibrer au volume réglé ; calibrage numéroté sans ambiguïté.
- [x] Lot 3 : un module s'exclut partout ; pont espacé, « connecté » seulement établi ; notifications Wi-Fi stables 10 s ; num-wifi ne touche que ses profils ; moins de bruit sudo.
- [x] Lot 4 : Discussion sans messages système, livraison dans l'ordre ; Maj+OK rafraîchit ; Fichiers envoie ses scripts.
- [x] Lot 5 : icône du Labo après rallumage ; icônes centrées.
- [x] Lot 6 : « branché, batterie pleine » stable. Pas de limite à 90 % : aucune broche ne commande la puce de charge.
- [x] Lot 7 : app Banc de test + `num test` (docs/pi.md §11).
- [x] Jeux du Pi : Retour jeu → catalogue → menu ; multijoueur résilient (60 s) ; scripts Windows (`tools/windows`).
- [ ] **À vérifier sur le vrai matériel** : liste ordonnée dans le compte rendu du 15 décembre ; coupure SSH pendant le son (journal du Pi non consulté : Pi injoignable).
- [ ] Banc de test : bench Wi-Fi/BLE et `discussion --vers` depuis le Banc (aujourd'hui : depuis le Mac, Discussion ouverte).
- [ ] Scripts Windows : à essayer sur un vrai PC Windows (seulement vérifiés sur Mac).

### P0 — Corrections rapides (retours de tests sur la vraie calculatrice)
- [x] **Applications externes** (A1) — fait. Réglage « Afficher » désactivé : plus aucune icône, la grille se recalcule sans trou. Réglage activé : affichées, sélectionnables et ouvrables. Le changement est pris en compte en revenant à l'Accueil, sans redémarrer (`apps/home/grid.h`).
- [x] **Flèches plus lentes** (A2) — fait. Dans les apps NUM, la répétition d'une touche tenue passe à 125 ms au lieu de 50 (100 ms d'abord, puis 25 % plus lent après test sur la calculatrice) ; le délai avant la première répétition reste de 200 ms. Les apps d'origine d'Upsilon ne changent pas (`App::Descriptor::slowKeyRepeat`).

### P1 — Labo
- [x] **Labo** (partie B) — fait.
  - Activation : 3 appuis sur « Numéro de série » dans Paramètres > À propos.
  - Code 0123 (`apps/labo/labo_config.h`), avec blocage progressif.
  - Menu à onglets : Liaison (Discussion, Fichiers), Jeux (Pong), Médias (Vidéo), Outils (Diagnostic, Masquer Labo).
  - Discussion, Pong et Vidéo ne sont plus sur l'Accueil.
  - L'entrée Flash est prête dans la table du menu mais pas affichée (P3).

### P2 — Resets
- [x] **Étude des resets** (partie C) — fait : [docs/resets.md](docs/resets.md), sans rien flasher. Corrigée après test sur la calculatrice (bootloader 1.1.4) :
  - 1, 3 ou 4 tenus pendant le reset ne font rien : on choisit le slot dans le menu (1 NUM, 3 Epsilon).
  - 6 + reset (mode de secours) marche, mais il est géré par le bootloader 1.1.4, pas par le matériel : ne jamais flasher le bootloader (menu 4 → 2).
  - Différences 1.1.3 (dépôt) / 1.1.4 (Upsilon officiel) : section 5 de `docs/resets.md`.
- [x] **Décision** — fait : le bootloader n'est pas modifié. Choix du slot par le menu, flash du slot A par le menu Installation (4, puis 1), secours par 6 + reset, jamais de flash pendant qu'Epsilon tourne : dans le README (§1, §5, §8) et AIDE.md (5. Sécurité).

### P3 — App « Flash » dans Labo
- [x] **Flash** — fait : Labo > Outils > Flash ouvre le mode mise à jour (DFU, écran « MODE MISE À JOUR » : slot A, 0x90000000, webDFU, Retour, secours 6 + reset). Sans câble, le Labo attend le branchement. Brancher un PC ou le Pi n'ouvre plus ce mode : la calculatrice charge et continue. `NUM_USB_AUTO_DFU=1` rend l'ancien comportement.

### P4 — pi-sim plus efficace
- [x] **Module natif des tuiles** — fait : `pisim/native` (C, compilé au premier usage, repli numpy puis Python, sortie identique), `--natif`, tableau Python / numpy / natif dans `profile`. Tuiles + LZ4 ×2,2 à ×2,4 ; conversion complète ×1,2 à ×1,7 sur Mac (le décodage et la palette Pillow ne changent pas). Mesures : `docs/performances.md`.
- [x] **Mémoire bornée** — fait : la hausse d'un essai à l'autre venait des gros résultats sérialisés des processus de conversion ; images écrites au fil de l'eau, processus recyclés, mémoire rendue au système. `--profil pi` : 107 à 147 Mo sur Mac (pic 174) ; à mesurer sur le Pi.
- [x] **Décodage H.264 matériel sur le Pi** — fait : `h264_v4l2m2m` quand ffmpeg le propose et qu'il marche sur le fichier, sinon logiciel (`--materiel auto|oui|non`). Même sortie, vérifiée par le même chemin avec MPEG-4. Gain à mesurer sur le Pi.
- [x] **Adaptation plus fine de la cadence** — fait : écart par paliers de 1/8 (film à 11 i/s possibles : 10 i/s au lieu de 7,5).
- [x] **`--precalc`** — fait : bibliothèque convertie d'avance sur le disque (`.precalc/`, `.numv` v3 avec écarts), en pause pendant une lecture.
- [x] **`pisim selftest`** — fait : modules, moteurs, décodage matériel, images/s par format, mémoire, USB.
- [x] **`install-pi.sh`** — fait, pas encore lancé sur un Pi : paquets apt, venv, module natif, règle udev, service `num-link`, démarrage rapide ; procédure et vérifications dans `docs/pi.md`.

### P5 — Décodage vidéo plus léger sur la calculatrice
- [x] **Décodage plus léger** — fait, à mesurer sur la calculatrice : une tuile = un envoi à l'écran (16 fois moins d'envois), RGB565 sans conversion, YUV par paires de lignes avec `usat`, `-O2` sur la conversion et LZ4 ; sortie identique au bit près. Instructions par boucle : YUV 58 → 34 pour 2 pixels, RGB565 ×2 16 → 5. Temps de la calculatrice par image (décodage + écran + USB) dans le Bilan et la colonne « calc. » des bancs. Pas fait : ITCM (script de liens dans `ion/src/device/bootloader/`). Détails : `docs/performances.md`.

### P9 — Retours de tests de 688549e57
- [x] **Images sautées sans raison** (1) — fait : coût moyen sur la dernière seconde, écart qui redescend d'un coup, morceaux coupés à 4 s entre images clés espacées, précalcul limité à un processus ; temps par étape dans les bancs. À mesurer sur la calculatrice : ≥ 28 i/s sur l'enregistrement d'écran en 320x240, ≥ 16 i/s sur les GIF en palette.
- [x] **Mémoire bornée** (2) — fait : le décodeur de l'analyse (bandes noires) restait ouvert toute la conversion (~90 Mo par vidéo 1080p). Pic d'un banc enchaîné sur Mac : 1 108 → 532 Mo par défaut ; profil pi 131–150 Mo jusqu'à 720p, 176 Mo en 1080p logiciel. À mesurer sous Windows et sur le Pi.

### Améliorations de performances (13 décembre 2026) — à reflasher et mesurer
- [x] **memcpy par mots** (1) — fait. `liba` copie par mots de 32 bits (petites copies et chevauchement « destination après la source » inchangés, octet par octet) ; `put2` et lz4.c n'appellent plus `memcpy`. Décodage (émulateur ARM, instructions par image) : 320x240-16bits −73 %, 160x120-16bits −75 %, YUV 320x240 −50 %. L'essai de P10 avait été annulé avec le reste du travail non commité (changement de plan), pas pour un défaut.
- [x] **Réception USB** (2) — fait. Mesure (émulateur, `tools/decode-bench/link.sh`) : 8,6 M instructions par image 320x240-16bits, 66 % pour le CRC-16 bit à bit. CRC par l'unité du STM32 (table en repli), décodeur sans memmove, FIFO sans `memcpy`, repérage des PING corrigé : 1,5 M avec la table, moins encore avec l'unité. Trames de 2036 octets négociées (LOTS de tuiles), envoi pi-sim 2,4 → 0,4 ms par image (Mac). BILAN @49 : réception par image.
- [x] **Canal 3 en UDP** (4) — fait. Petites trames du canal 3 en datagrammes chiffrés quand le Pi répond, sinon TCP. Wi-Fi imité (2 % de pertes) : écho 62,6 → 34,9 ms, maximum 237,6 → 44,3 ms.
- [ ] **À mesurer en vrai** : `pisim library --bench` sur le Pi (320x240-16bits : 7,3 i/s et 579 Ko/s avant ; colonnes décodage et calc., ligne « réception » du bilan), `PISIM_MTU=512` pour comparer les trames ; `pisim bench --link wifi` (canal 3 : 22 ms et 115 ms au maximum avant ; `PISIM_UDP=0` pour comparer) ; Pong entre le Mac et la calculatrice en Wi-Fi.
- [ ] **Ensuite, selon les mesures** : si le 320x240 reste loin de ~12 i/s avec une réception de quelques ms, regarder le bus (FIFO de réception de 512 octets, réarmement de l'endpoint) et `pyusb` côté Pi ; envoi à l'écran par DMA (piste 3) ; YUV : tables de conversion.

### P14 — Retours des essais réels de 48da59a (13 décembre 2026)
- [x] **Bluetooth : annonce relancée** (1) — fait : après chaque départ du Mac, après un échec (2 s, 4, 8… 30 s) et toutes les 60 s si elle a disparu ; pair, bench, send, pair enchaînés sur radio simulée. À refaire en radio.
- [x] **Bluetooth bloqué à l'installation** (2) — fait : `rfkill unblock`, `AutoEnable=true`, `power on` (install-pi.sh, `num bluetooth marche`, à chaque lancement du service) ; pi-sim dit « Bluetooth bloqué (rfkill…) » et le selftest le signale.
- [x] **Le sans-fil ne coupe plus l'USB** (3) — fait : la session est cédée au premier message du pair, pas à sa connexion.
- [x] **Point d'accès refusé par macOS** (4) — fait : canal 6 fixe, PMF coupée, WPA2-PSK CCMP, pays FR avant le démarrage, UUID gardé ; `sudo num-wifi diagnostic` ; procédure dans `docs/sans-fil.md` §5. À essayer avec le Mac et un iPhone.
- [x] **Réseau connu sans mot de passe** (5) — fait, à reflasher : profil enregistré d'abord, mot de passe demandé seulement si inconnu ou refusé (état 4), « (connu) » dans la liste.
- [x] **USB Pi → calculatrice** (6) — fait, à mesurer : plus d'attente à vide (GIL), écritures de 64 Ko (plusieurs URB en vol), ligne « USB côté pi-sim », `bench --lots`. Avant : 7,1-7,2 i/s en 320x240-16bits ; objectif ≥ 12 i/s.
- [x] **Wi-Fi** (7) — fait, à mesurer : MTU 2036 de bout en bout, banc sans boucle à vide, petites trames du canal 3 devant la file USB, centiles. Pics sans transfert : essayer `power_save off` et `num bluetooth arret`.
- [x] **Démarrage** (8) — fait, à mesurer : USB ouvert avant tout, reste en arrière-plan, `Type=notify`, NetworkManager après num-link avec `--demarrage-rapide`, étapes dans `num demarrage`. Avant : USB à 24,5 s ; objectif < 10 s.
- [x] **deploy-pi.sh** (9) — fait : ligne « bilan selftest », fichiers non commités listés.
- [x] **Avance rapide** — fait, à reflasher : ←/→ bref = 5 s, tenu = curseur sur la barre qui accélère (10 s de vidéo par seconde, doublé chaque seconde, 160 au plus), saut au relâchement.
- [x] **Nom dans le bootloader** — fait, à reflasher : l'en-tête du slot A porte « NUM 1.0.0 » ; le mot « Upsilon » devant est écrit dans le bootloader lui-même (non modifié).
- [x] **Bluetooth : Pi invisible après la relance** (essais de 7067ed02e) — fait, à vérifier en radio : la relance reconstruit le serveur bless (nouvelle connexion D-Bus, GATT, annonce vérifiée), `pisim scan --bluetooth`, enchaînement pair → bench → send ×3 en radio simulée.
- [x] **Démarrage : swap.target et réglages perdus** (essais de 7067ed02e) — fait, à remesurer : num-link n'attend plus `local-fs.target` (→ `tmp.mount` → `swap.target`, 13,8 s), TMPDIR dans `/run/num-link` ; `--demarrage-rapide` mémorisé (`/etc/num-link/demarrage-rapide`), `rpi-resize-swap-file` masqué, `--demarrage-normal`.
- [x] **Résultats de 7067ed02e** : 320x240-16bits 9,8-12,3 i/s (USB ~970 Ko/s, plafond du bus atteint), Wi-Fi par la box 860-920 Ko/s sans perte, point d'accès OK (11 ms, aucun pic), réseau connu OK. Pics du canal 3 : seulement par la box.
- [x] **`num bluetooth arret` coupait seulement au prochain démarrage** — fait : adaptateur éteint tout de suite et au démarrage, gardé par install-pi.sh.
- [ ] **Son des vidéos en Bluetooth** (10) — étude de faisabilité faite (voir le compte rendu), code pas commencé : à décider.

### P17 — Coopération Strates sur le lien Pi ↔ Pi (plus tard, branche feature/strates-integration)

Aujourd'hui `tools/strates/coop.py` a son propre réseau : port TCP 47529, annonce mDNS `_strates._tcp`, code à 4 chiffres par salon, magasin d'appairage à part (`saves/pairs.json`, nom « Strates »), chiffrement NUMW. À remplacer par le lien que les modules ont déjà entre eux (`pisim/bridge.py`), pour un seul appairage, le choix Wi-Fi ou Bluetooth, et rien d'ouvert en plus sur le réseau.

1. **Transport.** Pendant une partie, `Network` ne parle plus TCP : il passe ses messages au `Bridge` du module (`relay.bridge`, déjà relié par Labo > Sans-fil > Relier, avec le magasin `sans-fil.json`). Nouveau port applicatif réservé à la coopération (24, canal 2 pour les états fiables et les blocs modifiés, canal 3 « dernier seulement » pour les touches et positions, comme Pong). `Bridge._forward_fast` / `_forward_normal` relaient ce port tel quel entre `self.local` et `self.remote` ; le chiffrement est celui du lien (secure.py), NUMW disparaît. Messages > MTU sans fil (512) : découper (l'état initial du monde, zlib, ~200 Ko pour un monde modifié, part par blocs sur le canal 1, comme `/envoyer`).
2. **Pas de code par salon.** L'appairage des modules (`pisim pair`, code affiché une fois dans Connexions) suffit : deux Pi reliés se font confiance. `PairingGuard`, `show()`/`enter()` et la saisie du code dans le jeu sont retirés ; le salon est « le module relié ». Sans module relié : la ligne « Jouer à deux » du jeu renvoie vers Labo > Sans-fil > Relier.
3. **Élection de l'hôte, comme Pong.** Le premier côté qui envoie un état de monde (`STATE` de la coopération) devient l'hôte (`Bridge.coop_host`, même règle que `pong_host` : repris par l'autre si l'hôte se tait plus de `HOST_TIMEOUT`). L'hôte simule les deux joueurs (inchangé) ; l'invité envoie ses touches. Invitation : NOTIFY genre 10 (comme `_invite_to_pong`, nouveau genre « invitation à Strates ») quand l'autre calculatrice ouvre une partie à deux ; Maj+OK ouvre Jeux du Pi.
4. **Wi-Fi ou Bluetooth.** Rien à faire de plus : le `Bridge` passe déjà par `WifiClientLink(transport="wifi" | "ble")`. En BLE, le débit (≈ 25 Ko/s) suffit aux états (quelques Ko/s) mais pas à l'envoi du monde : prévenir (« chargement du monde, n % ») et compresser davantage ; en Wi-Fi, utiliser l'UDP du canal 3 déjà en place pour les touches.
5. **À retirer ensuite.** `coop.Network.discover`/`connect` (zeroconf, socket, port 47529), `SERVICE = "_strates._tcp.local."`, le magasin `pairs.json` de Strates, les options `--host`/`--join` de `strates.py` (gardées pour le Mac seul, ou remplacées par `--relier NUM-xxxx` comme le Pi virtuel), et `tests/test_pair.py` (remplacé par un test pont + deux sessions factices, sur le modèle de `tests/test_wireless.py` et `tests/fake_calc.py`).
6. **Mesures.** Les deux Pi à 15 i/s pendant une partie à deux (journal `Strates | … i/s`), délai des touches de l'invité (< 150 ms en Wi-Fi, < 300 ms en BLE), et que la discussion et les fichiers continuent pendant la partie.

### P16 — Retours des essais de 564d7956f (14 décembre 2026)
Validé en vrai : Flash et Diagnostic sans module, écran Connexions, appairage Mac par code, un seul profil NUM-061C, Wi-Fi par la box (933 Ko/s, fichiers 396 / 181 Ko/s, canal 3 20,2 ms), son dans les AirPods.

**A — Son**
- [x] **Synchronisation son/image** (1) — fait, testé sur le simulateur (casque simulé) : le son est l'horloge maître (position qui sort du casque = écrit − `snd_pcm_delay` − Delay BlueZ), tampon ALSA de 80 ms écrit par pi-sim (libasound par ctypes), image envoyée pour cette position + retard de l'image (file USB, réception, dessin) ; réglage fin ±300 ms par casque ; Labo > Connexions > Casque audio > Calibrer (bip + pavé éclairé). À mesurer avec les AirPods : mire de 10 min filmée à 240 i/s, début et fin (`docs/sans-fil.md` §5.3).
- [x] **Volume trop faible** (2) — fait, à vérifier à l'oreille : volume absolu du casque (AVRCP, SoftVolume coupé dans bluealsa) ; sinon gain logiciel jusqu'à +4 dB avec limiteur.
- [x] **Volume mémorisé par casque** (3) — fait : le Pi garde le dernier volume de chaque casque et l'envoie à la calculatrice au départ.
- [x] **Alpha + / Alpha −** (4) — fait (0 reste muet).
- [x] **Un seul fichier par vidéo** (5) — fait : `pisim prepare` range la piste audio dans le `.numv` (section, sans réencodage, lue par ffmpeg `subfile`) ; anciens `.numv` (sans son ou avec `NOM.son.mka`) toujours lus.

**B — Vidéo**
- [x] **Miniatures dans la liste** (6) — fait, testé sur le simulateur (`docs/captures/video-miniatures.png`) : `prepare --miniature INSTANT_OU_IMAGE`, sinon choix automatique parmi 7 instants (contraste + détails, noire/blanche/unie écartée), section 2 du `.numv` ; vidéos ordinaires : calculée une fois, cache disque. 40×30 dessinée directement à l'écran (aucune mémoire en plus), redemandée au défilement. À voir en vrai : vitesse d'arrivée sur le Pi (décodage des 7 instants à la première liste).
- [x] **Nom donné par --name** (7) — fait : section titre du `.numv` (nom complet), sinon le nom de l'en-tête.
- [x] **Plus d'écran de compte rendu** (8) — fait (`docs/captures/video-fin-retour-liste.png`) : retour direct à la liste, le BILAN part toujours en silence (num banc).

**C — Labo et interface**
- [x] **Icônes de la barre du haut** (9) — fait (`docs/captures/barre-icones.png`) : mini-icônes de 9 pixels collées en haut contre la batterie (shift/alpha passe à leur gauche) ; le titre est centré sur l'écran s'il tient, sinon dans la place libre, jamais recouvert (titres les plus longs : DISCUSSION, CONNEXIONS).
- [x] **Diagnostic : version de NUM** (10) — fait (`docs/captures/labo-diagnostic.png`) : « NUM 1.0.0 (commit) » comme dans À propos.
- [x] **Écran d'attente et animations** (11) — fait (`docs/captures/connexions-en-cours.png`, `connexions-animation.gif`, `connexions-recherche-wifi.png`) : « Patientez... » remplacé par le nom de l'action (Connexion au Wi-Fi, Création du réseau, Appairage…) et un anneau de 12 points qui tourne autour de son icône (`NumIcons::DrawActivity`, un tour par seconde, seul son carré est redessiné) ; aussi pendant les recherches (Wi-Fi, modules, casque), l'attente de l'appairage et l'arrêt du Pi. `PISIM_WIFI_DELAI` ralentit le Wi-Fi simulé pour voir ces écrans.
- [x] **Chargement des réglages venus du Pi** (12) — fait (`docs/captures/connexions-chargement.png`) : Connexions, Module et Casque audio affichent « Chargement des réglages du Pi... » avec l'anneau tant que l'état du Pi n'est pas arrivé, sans action choisissable ; volume et décalage n'apparaissent que pour un casque connu (connecté ou dernier), plus de « 0 % » inventé.
- [x] **Labo caché à l'extinction** (13) — fait (`docs/captures/labo-cache-a-l-extinction.png`) : `AppsContainer::suspend` (On/Off ou veille automatique) efface `labo.sys` et ferme une app du Labo ouverte ; au réveil, l'Accueil sans le Labo.
- [x] **Code du Labo au build** (14) — fait : `NUM_LABO_CODE = 4567` dans `build/config.local.mak` (ignoré par git) ou `make NUM_LABO_CODE=4567` ; 0123 par défaut ; l'image ne garde qu'une empreinte (les chiffres ne sont dans aucun fichier commité, image comprise). Testé : code 8642 accepté dans le simulateur, absent des binaires.

**D — Notifications**
- [x] **Notifications partout dans le Labo** (15) — fait : Labo, Discussion, Fichiers, Pong, Connexions et Vidéo (plein écran : bandeau dessiné par Vidéo, en lecture comme dans ses listes et réglages ; `docs/captures/video-notification*.png`) ; rien hors du Labo. Textes du Pi : « X vous a envoyé : … », « X vous invite à Pong » (nouveau genre 10), demande d'appairage.
- [x] **Notifications plus belles** (16) — fait (`docs/captures/labo-notification-bandeau.png`) : toute la largeur de la barre, icône et couleur du genre, texte en grande police lisible, « Maj+OK » à droite, glissement à l'entrée et à la sortie, 5 s.
- [x] **Ne s'ouvrent plus toutes seules** (17) — fait : la demande d'appairage (code) ne prend plus l'écran de Connexions ; seul Maj + OK l'ouvre (même Connexions déjà ouverte). Sinon le bandeau s'efface et la notification reste dans Labo > Outils > Notifications. À vérifier en vrai avec `pisim pair` sur le Mac.

**E — Wi-Fi**
- [x] **Mot de passe du réseau du Pi** (18) — fait (`docs/captures/connexions-mot-de-passe*.png`) : Connexions > Module > Changer le mot de passe du réseau : saisie, 8 caractères au moins, confirmation ; `num-wifi mot-de-passe-reseau --stdin` (appliqué si le réseau est allumé). « Partager le réseau » ne tire plus jamais de mot de passe : il reprend toujours celui en place.
- [x] **num wifi historique** (19) — fait, à vérifier sur le Pi : `-k` impliquait `-b` (seulement le démarrage en cours) ; le noyau (`_TRANSPORT=kernel`) et les services sont lus à part sur toute la période, tous démarrages confondus, puis fusionnés ; sans droit de lire le journal du système, num-wifi se relance par `sudo -n` (règle sudoers existante). Le résultat donne aussi `lignes_lues`.
- [x] **Bascules de borne dans le bench** (20) — fait, testé sur Mac (relais simulé) : en Wi-Fi ou Bluetooth, le bench finit par « Wi-Fi du Pi : « Box », borne aa:bb…, fixée / non fixée ; N bascules de borne pendant la mesure » (enregistrement `REC_WIFI` 8 ; le Pi compte les bascules toutes les 3 s, une bascule plus courte peut échapper). Un pi-sim ancien sur le Pi : « inconnu ».

**F — Bluetooth**
- [x] **Liaison BLE cassée pendant les fichiers** (21) — fait, testé sur Mac avec une fausse radio qui perd, double et inverse des paquets (fichiers enchaînés + canal 3) : cause probable, bleak écrit « sans réponse » sans attendre `canSendWriteWithoutResponse` et CoreBluetooth jette alors l'écriture en silence ; un octet perdu casse tout le flux chiffré. Le Mac attend maintenant cette place, et les paquets BLE sont numérotés, accusés et renvoyés (`docs/sans-fil.md` §3). « pas de réponse » au bench suivant : c'était l'adaptateur éteint (point 23). À refaire en vrai : `bench --link ble` (Pi et Mac à jour tous les deux).
- [x] **Latence du canal 3 et débit calculatrice → Pi en BLE** (22) — fait, testé sur Mac (fausse radio), à mesurer en vrai : en Bluetooth, crédits, PING et petites trames du canal 3 passent devant les données (deux voies avant le chiffrement ; le reste n'entre dans le tuyau BLE que presque vide, par morceaux de 512 octets) ; file de notifications du Pi 64 → 16 paquets ; fenêtre du canal 3 4 → 8 Ko (12 trames de 512 octets au lieu de 6 : débit calculatrice → Pi attendu ~×2). Pertes et retards de la radio rattrapés par les paquets numérotés (21). Franchement : la latence de base (intervalle de connexion choisi par macOS, 15 à 30 ms par sens, et D-Bus/bless sur le Pi) ne bouge pas ; ce qui est gagné, ce sont les files devant les petites trames.
- [x] **Adaptateur éteint après plantage** (23) — fait, testé sur Mac (faux BlueZ) : BlueZ n'utilise pas polkit pour allumer l'adaptateur, donc l'équivalent est `num-wifi bluetooth-allumer`, en root par la règle sudo de num-wifi (installée par install-pi.sh), jamais si `num bluetooth arret` l'a coupé. pi-sim l'appelle quand D-Bus refuse, et sa boucle d'annonce vérifie l'adaptateur toutes les 2 s (éteint : liaison fermée, rallumage, annonce relancée). pi-sim n'éteint jamais l'adaptateur. À vérifier en vrai : `sudo bluetoothctl power off` pendant que num-link tourne → rallumé en ~2 s (`num journal`).

**G — Pi, mémoire, outils**
- [x] **Swap zram perdu avec --demarrage-rapide** (24) — fait : `--demarrage-rapide` masquait `rpi-resize-swap-file.service`, dont dépend le zram de Raspberry Pi OS. Il n'est plus masqué (install-pi.sh le démasque sur un Pi déjà installé) ; `num-swap.service` crée un zram de la taille de la mémoire s'il n'y a toujours aucun swap après `swap.target` ; `pisim selftest` affiche le swap (« !! » sans swap). À vérifier en vrai : `./scripts/deploy-pi.sh`, redémarrer, `free -m` (Swap ~414), `num selftest`.
- [x] **Test 1080p facultatif et borné** (25) — fait, testé sur Mac : seulement avec `num selftest --complet` (`--memoire` accepté) ; pas lancé sous 180 Mo disponibles ; arrêté dès que la mémoire disponible passe sous 100 Mo (encodage interrompu, ou processus de mesure tué avec ses processus de conversion), ligne « !! test 1080p interrompu ».
- [x] **Selftest et num-link** (26) — fait, testé sur Mac (faux /proc, vrais signaux) : le selftest met num-link et ses processus de conversion en pause (SIGSTOP) pendant les mesures, puis les relance ; un processus de garde les relance si le selftest meurt ; sinon (autre compte) il prévient que les mesures sont faussées. À vérifier sur le Pi : `num selftest` pendant que num-link tourne, puis la calculatrice retrouve le module.
- [x] **Démarrage** (27) — bilan franc dans `docs/pi.md` (tableau « Ce qui reste gagnable ») : fait sans risque avec `--demarrage-rapide`, ni caméra ni écran cherchés par le firmware et son HDMI coupé (0,2 à 0,5 s) ; zeroconf dans un fil (Mac seulement). Pas fait, car risqué : sans initramfs (1 à 2 s, Pi qui peut ne plus démarrer) et `initial_turbo` (0,5 à 1,5 s, plus de courant au boot). À mesurer : `num demarrage` après `./scripts/deploy-pi.sh` et un redémarrage.
- [x] **Échantillons retirés** (28) — fait : les trois fichiers étaient déjà retirés du dépôt (79d142584) ; tests, bancs, selftest et `tools/decode-bench` n'en dépendent pas (seuls restent des noms dans des tableaux de mesures anciens et un test de `format_from_name`). `deploy-pi.sh` efface maintenant sur le Pi les fichiers retirés du dépôt : manifeste des fichiers copiés, plus `pi/retires.txt` pour cette première fois ; vidéos et caches jamais touchés (testé avec `--essai`).
- [x] **« ce Pi » renommé** (29) — fait : `pisim sans-fil liste` affiche « Pi virtuel de ce Mac : « NUM-1DF3 » » hors d'un vrai Pi (« ce PC » sous Windows), « ce Pi » sur le Pi.

### P15 — Retours des essais réels de 79d142584 (14 décembre 2026)
- [x] **Son des vidéos en Bluetooth** (1, 2) — fait, testé avec la radio simulée : `num audio`, agent qui n'accepte que le casque demandé, trust, reconnexion, bluealsa à la demande, piste audio du .mp4 et du .numv, synchro avec le Delay BlueZ + décalage. À tester avec les AirPods.
- [x] **Casque côté calculatrice** (3) — fait, à reflasher : Connexions > Casque audio, volume sur + et −, muet sur 0, Vidéo > Réglages > Son.
- [x] **Mesure du son** (4) — outils faits (`pisim audio mire`, charge du son comptée) ; mesure à faire sur le Pi (`docs/sans-fil.md` §5.3).
- [x] **Labo sans le Pi** (5) — fait, à reflasher : « Module NUM non branché », seuls Flash et Diagnostic.
- [x] **Refonte des connexions** (6) — fait, à reflasher : un seul écran Connexions (état en haut, actions dessous), icônes.
- [x] **Écrans d'attente** (7) — fait, à reflasher : plus aucune ligne de commande ; Pong joue contre le module tout seul.
- [x] **Notifications** (8) — fait, à reflasher : bandeau de 4 s dans la barre du haut, Labo > Outils > Notifications, **Maj + OK** ouvre l'app de la dernière (Maj + OK ne sert ailleurs qu'à la boîte à outils, hors Labo). Le refus/acceptation d'un appairage arrive avec la partie C.
- [x] **Icônes de connexion** (9) — fait, à reflasher : à côté de la batterie, dans le Labo et ses apps seulement (le Labo reste discret ailleurs).
- [x] **Même réseau du Pi** (11) — fait : « Créer un réseau » garde le mot de passe ; « Changer le mot de passe du réseau » (Module NUM) seulement en tire un nouveau.
- [x] **Liste des Wi-Fi** (14) — fait, à reflasher : rafraîchie toutes les 2 s, « Actualiser », message clair pendant que le Pi partage son réseau.
- [x] **Pastille de Discussion** (15) — fait, à reflasher : verte aussi quand le Pi branché annonce un pair (pont Wi-Fi ou Bluetooth vers un autre module) ; testé avec deux Pi virtuels reliés.
- [x] **Un profil par réseau** (18) — fait : doublons supprimés (`num-wifi nettoyer`, et à chaque connexion) ; à vérifier sur le Pi : `nmcli connection` ne doit plus montrer qu'un NUM-061C.
- [x] **Appairage une fois, reconnexion auto** (10) — fait, testé avec Pi virtuels et radio simulée : module appairé relié en Wi-Fi sinon Bluetooth, sans code ; liaison refaite au démarrage ; Mac `--link sans-fil`.
- [x] **Rôles entre modules** (12, 19) — fait : `num-wifi auto` rejoint un réseau de module connu au lieu d'en créer un second ; jamais de point d'accès de secours pendant une liaison (`num-wifi occupe`) ni après une action. À vérifier avec deux Pi allumés ensemble.
- [x] **Modules à proximité** (13) — fait, à reflasher : mDNS, réseaux NUM-xxxx visibles et Bluetooth dans une liste ; un clic rejoint le réseau si besoin puis relie.
- [x] **Parcours sans fil** (16) — proposé et fait (`docs/sans-fil.md` §6.1).
- [x] **BLE Pi ↔ Pi** (22) — fait : start_notify réessayé, cause claire ; à refaire en vrai.
- [x] **Historique de Discussion** (17) — fait, à reflasher : gardé en RAM jusqu'au reset, un fil par correspondant (4 fils de 768 octets, ~3,2 Ko de RAM), les plus anciens messages tombent en premier.
- [x] **Heure du Pi supprimée** (24) — fait, à reflasher.
- [x] **Recherches en point d'accès** (20) — réglé par le point 14 : le Pi dit qu'il partage son réseau au lieu de relancer des recherches vouées à l'échec.
- [x] **Bascules de la box** (21) — fait : `num wifi etat` montre la borne, notification « Wi-Fi : autre borne de X » (à reflasher), `num wifi scan --bornes`, `sudo num wifi fixer-borne "Livebox-XXXX"` / `liberer-borne`. À essayer à la maison : plus de pics du canal 3 une fois la borne fixée ?
- [x] **Historique Wi-Fi** (23) — fait : `num wifi historique [--jours N]`, causes et réparations ; vérifié sur le journal du 14 décembre (points 18 à 21 retrouvés, aucune réparation du gardien).
- [x] **deploy-pi.sh sans selftest** (25) — fait : `./scripts/deploy-pi.sh -- --selftest` l'ajoute ; `--sans-selftest` accepté (c'est le défaut).
- [x] **BLE calculatrice → Pi** (26) — fait, à reflasher : le banc donne une fenêtre à la calculatrice et accuse ce qu'il reçoit ; plus aucune trame jetée par le Pi dans ce sens.
- [x] **BLE canal 3** (27) — fait : fenêtre comptée en octets (32 × 128 = 4 Ko : 32 petites trames ou 6 grosses). Pong en BLE : réaliste (raquette d'en face ~100 ms en retard). À mesurer : `bench --link ble`, pertes du canal 3 seul et pendant un fichier.
- [x] **BLE débit** (28) — fait : fil d'envoi qui remplit les paquets GATT des deux côtés, le Mac n'attend plus chaque écriture. À mesurer (30 Ko/s, fichiers 18-20 Ko/s, 62 ms avant).
- [x] **Pair en double sur le Mac** (29) — fait : identifiant d'un Pi neuf tiré de son numéro de série ; le Mac essaie d'abord le pair vu le plus récemment ; `pisim sans-fil nettoyer` oublie les pairs pas vus depuis 14 jours quand un autre l'a été (ou tout de suite : `pisim sans-fil oublier NUM-2423`).
- [x] **num demarrage** (30) — fait : l'écart 10,56 s / 5,6 s n'était pas un saut d'horloge (tout est en temps monotone) mais deux repères : depuis le noyau et depuis systemd ; l'écart est le temps du noyau (~5 s). Les deux colonnes sont affichées, plus le vrai total (pi-sim prêt à 13,2 s depuis le noyau ≈ 15-16 s depuis la mise sous tension). À relancer sur le Pi.
- [x] **Appairage : accepter / refuser** (8, fin) — fait, à reflasher : notification « X demande l'appairage » ; Maj + OK ouvre Sans-fil, qui montre le code avec « OK : accepter   Retour : refuser » ; le refus coupe la poignée de main sur le Pi (captures `sansfil-appairage-code.png`, `sansfil-appairage-refuse.png`).

### P10 — À faire plus tard (retours de tests de 688549e57)
- [x] **YUV 320x240 sur la calculatrice** (3) — fait (13 décembre 2026, voir « Améliorations de performances » plus bas), à mesurer sur la calculatrice. Avant : décodage à ramener sous 15 ms par image (mesuré 17,4 à 26,5 ms ; 320x240-16bits : 3,0 ms).
  - Cause probable trouvée dans `epsilon.A.elf` : le Makefile compile en `-ffreestanding`, donc GCC n'écrit jamais `memcpy` en ligne, et le `memcpy` de liba copie octet par octet. `put2` (`apps/video/stream.cpp`) appelait donc `memcpy` pour chaque paire de pixels : 38 400 appels par image 320x240, plus des registres sauvés sur la pile. LZ4 (`ion/src/external/lz4/lz4.c`) l'appelait 11 fois dans sa boucle (copies de 8 octets), et le doublement des lignes ×2 copiait 640 octets octet par octet.
  - Piste essayée puis annulée, non mesurée sur la calculatrice : écritures `uint32_t` non alignées (`typedef uint32_t __attribute__((aligned(1), may_alias))`, le Cortex-M7 les accepte), `copyWords` par mots pour les copies variables, et dans lz4.c `memcpy` → `__builtin_memcpy` si la taille est constante, sinon copie par mots. Résultat dans l'ELF : plus aucun appel `memcpy` dans `ExpandRows` ni `LZ4_decompress_safe` ; boucle YUV par paires ~75 instructions pour 4 pixels sources, tout en registres. Gain estimé : ~1 M cycles (~5 ms) par image, plus LZ4 plus rapide pour tous les formats. Quiz et simulateur passaient (sortie identique au bit près).
  - Ensuite, si besoin : tables de conversion (R, G, B déjà décalés, indexés par Y + terme de chrominance), le code en RAM ou ITCM (script de liens), et un `memcpy` de liba par mots (profiterait à tout l'OS).
- [ ] **Format maître** (4) — à faire plus tard : chaque vidéo décodée une seule fois en 320x240 RGB565 LZ4 (bandes noires retirées, index des images), tous les formats en dérivent sans redécoder ; gain et place disque mesurés dans `pisim profile`.
- [ ] **Précalcul par formats** (5) — à faire plus tard : `--precalc` ajoute le format choisi sur la calculatrice et les formats lus récemment ; `--precalc-format`, `--precalc-maitre`, `--precalc-all` ; lecture précalcul → maître → source ; état « prête / maître / à convertir » dans la liste de la calculatrice ; `pisim precalc --nettoyer`, place affichée au lancement.

### P11 — Retours de tests de b95dd9119 et ee1fb091d (Windows, bulk)
- [ ] **Bilan absent dans les bancs** (A1) — non reproduit, à confirmer une fois sous Windows. Le BILAN arrive sur le simulateur en TCP (7 sur 7) et sur le vrai Pi en bulk (premiers tests, même calculatrice). L'essai Windows (ee1fb091d) date d'avant ecf7298b5 (3 s en tout pour la FIN et le BILAN, au lieu de 3 s pour la confirmer puis 4 s pour le BILAN) et d'avant le CRC-16 en C (dd8e4a7f6, envoi deux fois plus lent sous Windows) ; aucun chemin propre à Windows trouvé dans le code (priorités des fils, paquet vide de maintien, lecture bulk). Pour trancher : `pisim library --bench` sous Windows. La ligne « pas de bilan reçu : … » dit l'étape manquante (FIN pas envoyée, non confirmée, liaison fermée, ou confirmée sans BILAN avec les messages reçus), et l'écran Bilan de la calculatrice dit « Bilan envoyé à pi-sim » si son envoi a réussi (sinon, sa file du canal 2 était pleine).

- [x] **Images sautées en 160x120-16bits** (A2) — fait. Chaque image coûtait 28 ms d'« envoi » : le CRC-16 de chaque trame était calculé bit par bit en Python. Il passe par `binascii.crc_hqx` (C, même résultat) : 80 trames 14,3 → 0,1 ms sur Mac (×2 sous Windows). La marge de descente de l'écart passe de 15 à 8 % : avec 29 à 31 ms pour 33, l'écart restait bloqué à 1,125-1,25 (24 i/s). Le 320x240-16bits devrait aussi aller plus vite : ses 110 à 230 ms d'« envoi » venaient surtout du CRC (~100 ms), pas de l'USB. À mesurer sous Windows.

- [ ] **Profil pi : 258 Mo sur l'enregistrement d'écran** (A3) — à mesurer sur le vrai Pi (objectif < 150 Mo). Pas de correction simple sans la vidéo ni Windows sous la main. Le chiffre Windows additionne le *working set* des 3 processus (principal + 2 de conversion) : les pages des DLL partagées (FFmpeg de PyAV, numpy, Pillow) y sont comptées une fois par processus, alors que macOS mesure l'empreinte privée (131 à 176 Mo sur Mac). Sous Linux, `VmRSS` compte aussi les bibliothèques partagées. Pistes, dans l'ordre :
  - mesurer avec `pisim selftest` puis `library --bench --profil pi` sur le Pi (décodage H.264 matériel, module natif, `malloc_trim`) ;
  - si le chiffre reste haut : compter la mémoire privée (`PrivateUsage` de `PROCESS_MEMORY_COUNTERS_EX` sous Windows, `RssAnon` sous Linux), à décider car les mesures passées ne seraient plus comparables ;
  - ensuite seulement : un seul processus de conversion en profil pi pour les sources plus grandes que 720p, ou ne pas importer numpy dans les processus quand le module natif est là.

- [x] **Mode examen retiré de NUM** (B4) — fait, à reflasher. Plus d'entrée « Mode examen » dans Paramètres, plus d'activation, de LED rouge, d'icône dans la barre de titre ni de restrictions (Accueil, Calculs, Équations, apps externes, Labo). Les examens se font sur le slot B (Epsilon). `Ion::ExamMode` et la zone `.exam_mode_buffer` restent (disposition du slot), sans être lus.

- [x] **Icône du Labo** (B5) — fait, à reflasher. Son carré faisait 55×52 (2 px de blanc en haut et en bas, coins moins arrondis) ; il reprend maintenant exactement le carré de Paramètres (55×56, même couleur, mêmes coins, même ombre), flacon inchangé et centré. L'icône de Fichiers a le même défaut, mais elle n'apparaît pas sur l'Accueil.
- [x] **Paramètres > À propos** (B6) — fait, à reflasher. Lignes Epsilon, Omega, µPython et Upsilon retirées ; nouvelle ligne « Version de NUM » = `NUM_VERSION` (`build/config.mak`, 1.0.0) + hash court du commit au moment du build. Batterie, mémoire, numéro de série et FCC ID gardés ; le triple OK sur le numéro de série ajoute toujours le Labo. Capture : `docs/captures/a-propos.png`.

### P12 — Premiers tests sur le vrai Pi Zero 2 WH (partie A)
- [x] **Mémoire sur le Pi** (A1) — fait, à mesurer sur le Pi. Profil pi automatique sous 1 Go de mémoire (`--profil auto`, par défaut ; service compris) : 1 processus de conversion au lieu de 3, cache 32 Mo au lieu de ~100. Sous Linux, mémoire mesurée en Pss (bibliothèques partagées divisées entre processus) au lieu de VmRSS. `pisim selftest` donne le coût de chaque module et le pic pendant la conversion d'une vidéo 1080p générée (objectif 150 Mo). Mac, 1080p logiciel, 320x240 16 bits, cache plein : 227 Mo (3 processus) → 121 Mo. Détails : `docs/pi.md` §6.
- [x] **Nombre de processus de conversion** (A2) — fait. Machine de moins de 1 Go : 1 processus (sur le Pi, 2 allaient moins vite : 31,1 contre 44,6 i/s en 160x120-16bits). `pisim selftest` compare 1, 2 et le choix par défaut sur la machine, et signale « !! » si un autre nombre va plus de 10 % plus vite.
- [x] **Conversion 320x240 sur le Pi** (A3) — fait, à mesurer sur le Pi. PNG animés et GIF vers 16 bits ou YUV convertis par ffmpeg dans le processus de conversion, plus par le fil Pillow du processus principal (qui gênait l'envoi USB) : CPU du principal 4,2 → 0,1 ms par image, conversion jusqu'à 27 % plus rapide (Mac). Précalcul des réglages lus récemment (2 au plus) quand le Pi ne lit rien. Écartés : LZ4 rapide (+3 à 8 % d'octets, le 320x240 est limité par l'USB), mise à l'échelle matérielle (pas de filtre dans ffmpeg). `docs/performances.md`.
- [x] **Python 3.13 : plantage à l'arrêt des processus** (A4) — fait. `Cache._shutdown` n'appelle plus `shutdown(wait=False)` (le pool oubliait ses processus pendant que son fil de gestion tournait : `TypeError … NoneType has no len()` avant le correctif gh-132969 de CPython).
- [x] **Installation** (A5) — fait. `install-pi.sh` installe `python3-venv` et `python3-dev`, refait un `.venv` cassé, se lance de n'importe quel dossier et rend le dossier au compte du service ; profil pi automatique dans le service. `scripts/deploy-pi.sh UTILISATEUR@NOM.local [--installer]` copie `tools/pi-sim` du Mac par tar et ssh (sans caches, venv, vidéos, `.numv` ni version portable), `--essai DOSSIER` pour voir ce qui partirait.
- [ ] **Bilan absent sous Windows** (A6) — non reproduit ; voir P11 A1 (le Pi reçoit le BILAN avec le code actuel).

### P13 — Sans fil : calculatrice ↔ Pi ↔ Mac (partie B)
- [x] **Conception** (B7) — fait : `docs/sans-fil.md`. Le Pi relaie les trames NUM Link entre l'USB et un TCP chiffré ; le Mac fait tourner la session hôte (tous les outils de pi-sim marchent à travers le Pi). mDNS `_numlink._tcp`, reconnexion automatique, appairage par code à 4 chiffres affiché sur la calculatrice, BLE plutôt que RFCOMM, point d'accès de secours `NUM-xxxx`, service « requête » (port 5) décrit.
- [x] **Wi-Fi** (B8) — fait et essayé sur le Mac (simulateur ↔ relais ↔ `pisim pair`, trois processus) : `--sans-fil` (service num-link), `pisim pair`, `--link wifi`, `pisim sans-fil liste|oublier`, mDNS, reconnexion, contre-pression, point d'accès de secours `num-wifi-secours`. Banc local : 8,6 ms d'aller-retour (comme en direct), 4,5 Mo/s vers la calculatrice, fichier 208 Ko/s. Calculatrice inchangée.
- [x] **Wi-Fi sur le vrai Pi** — essayé : appairage, Discussion, fichiers, reconnexion en ~15 s, banc (20,3 ms, calculatrice → Pi 1035 Ko/s). Mesures dans `docs/sans-fil.md` §10 et `docs/performances.md`.
- [x] **Retours des essais réels** (P1 à P9) — fait et testé sur Mac, à refaire sur le Pi (`docs/pi.md` §8) :
  - P1 BILAN renvoyé sur demande (BILAN ? `0x13`) ; P9 clavier sans rebond ni touche fantôme (« tonst ») ;
  - P2 contrôle de flux de bout en bout (966 Ko/s sans perte en banc local) ; P3 fenêtre de 24 trames en Wi-Fi (fichiers 237 / 195 Ko/s) ;
  - P4 à P7 : `deploy-pi.sh` en une commande idempotente (avahi sans IPv6, journal persistant, chemins réécrits, ancien `~/pi-sim` supprimé, venv vérifié), `pair` se rabat sur la dernière IP connue ;
  - P8 conversion en processus (forkserver, calibration par `selftest`).
- [x] **Nom unique NUM-xxxx et commande `num`** — fait : nom tiré du numéro de série, nom d'hôte `num-xxxx`, `num aide`.
- [x] **`num-wifi` et Labo > Sans-fil** — fait, testé sur le simulateur : scan, connecter (mot de passe jamais en argument ni stocké sur la calculatrice), oublier, créer NUM-xxxx, arrêter, état ; service du port 6 (`docs/protocole.md` §8.8).
- [x] **Deux modules reliés** — fait, testé avec le Pi virtuel : Pi ↔ Pi par code à 4 chiffres, Discussion, `/envoyer` d'un script, Pong à deux. À essayer avec le vrai Pi.
- [x] **Bluetooth entre modules** — codé et testé sur radio simulée ; à mesurer en vrai (`pisim bench --link ble`).
- [x] **Bluetooth** (B9) — codé : BLE (`pisim/ble.py`), `--bluetooth` sur le Pi (bless, BlueZ), `pair --bluetooth` et `--link ble` sur le Mac (bleak), même canal chiffré que le Wi-Fi ; testé sans radio (`tests/test_ble.py`).
- [ ] **Bluetooth en radio** — à faire : essai réel Pi ↔ Mac (`docs/pi.md` §7, point 6) ; mesurer aller-retour et débit (attendu 30–90 ms, 50–150 Ko/s), reporter dans `docs/sans-fil.md` §9. Si BlueZ perd des notifications à plein débit, ralentir `BlePeripheral._notify`.
- [ ] **Extension météo** — à faire après le Wi-Fi : service « requête » (port 5, `docs/sans-fil.md` §7), d'abord la météo d'une ville.

### P6 — Internet
- [ ] **Accès à Internet via le Pi** — à faire.

### P7 — Apps en ligne
- [ ] **App ChatGPT** — à faire : API OpenAI avec une clé stockée sur le Pi, pas de connexion au compte.
- [ ] **App YouTube** — à étudier, en particulier les conditions d'utilisation de YouTube.

### Idées (après les essais réels)
- [x] **État du Pi** (partie F) — fait, testé sur le simulateur : Labo > Sans-fil > État du Pi (température, CPU, charge, mémoire, pi-sim, alimentation et chauffe, allumé depuis, version, modèle), redemandé toutes les 2 s (port 6, `0x0D`/`0x86`). À voir sur le vrai Pi.
- [x] **Nom du Pi** (partie F) — fait : message de contrôle MODULE (`0x19`) à chaque session ; la calculatrice affiche `NUM-xxxx` dans À propos > Module NUM et le Diagnostic du Labo. L'heure n'est plus envoyée (point 24 du 14 décembre : pas de RTC sur le Pi, note DS3231 dans docs/pi.md).
- [x] **Démarrage rapide** (partie F) — fait, à mesurer sur le Pi (`num demarrage`) : sondages des vidéos gardés sur le disque (plus aucune vidéo décodée avant l'USB), `--demarrage-rapide` coupe cloud-init, les services inutiles et apt automatique, noyau en `quiet`.
- [x] **Lecture seule** (partie F) — étudié (`docs/pi.md` §9) : overlayfs seul déconseillé (appairages et réseaux perdus, mémoire) ; racine en lecture seule + partition `/data` si besoin. `num lecture-seule` donne l'état.
- [ ] `/envoyer` entre calculatrices sans bloquer le pont ; liste des pairs dans le Labo.

### P8 — Plus tard
- [ ] **Son** — à faire : Bluetooth ou carte I2S sur le Pi.
- [ ] **Démarrage du Pi** — script et service faits (`tools/pi-sim/pi/`, `docs/pi.md`) ; à vérifier sur le Pi : démarrage en moins de 10 s.
- [ ] **Système en lecture seule sur le Pi** — à faire.
- [ ] **C++ sur le Pi** — à faire : réécrire en C++ (le H.264 matériel est fait en P4).

## Fait

Du plus ancien au plus récent.

### Base de l'OS
- **Fork d'Upsilon**
  - NUM tourne dans le slot A du bootloader, et Epsilon officiel reste dans le slot B pour les examens.
  - `build-simu.sh` et `build-device.sh` fabriquent les images, sans push sauf avec `--push`.
- **Allègement et interface**
  - OS en français seul.
  - Thème Epsilon, menu NUMΠ avec les raccourcis 1–9 et 0, sans date ni heure.
  - App Éléments.
  - Polices Source Pixel, sans italique.
- **Grapheur comme Epsilon**
  - Édition sur place, modèles, dérivées première et seconde.
  - Plus fluide, avec des barres d'édition fines.

### NUM Link et la liaison avec le Pi
- **Protocole NUM Link** (`docs/protocole.md`)
  - Trames et CRC, session à 4 canaux.
  - pi-sim en Python, qui simule le Pi en TCP pour le simulateur et en USB pour la calculatrice.
- **Liaison USB par l'endpoint 0**
  - Trames regroupées.
  - Latence et débit corrigés.
  - Câble branché après l'ouverture de l'app.
  - Touches toujours actives (boucle d'événements à 1 ms).
  - Un seul appui sur Home, Retour ou On/Off pour quitter.
- **Liaison USB v2 en bulk**
  - Endpoints servis par interruption, avec l'endpoint 0 en secours.
  - Tampon de réception de 24 Ko et lots de 16 Ko.
  - Pas de pause tant que l'hôte envoie.
- **Banc de mesure** (`pisim bench`) : latence, débit, fichiers et canal 3.

### Apps
- **Discussion**
  - Chat avec le Pi.
  - Petite police 6×10 avec les accents.
  - « Message non remis » quand un message n'est pas acquitté.
  - Aucun clignotement.
- **Fichiers** (canal 1 fiable, port 2) : `pisim send`, `get`, `ls` et `rm` pour les scripts Python. Fins de ligne normalisées en LF.
- **Pong** (canal 3 rapide)
  - Démo contre pi-sim, à cadence fixe.
  - Raquette du Pi rejouée selon l'heure du Pi.
- **Vidéo**
  - Flux d'images en tuiles.
  - Formats 160x120 et 320x240, en 256 couleurs (palette adaptative), en 16 bits et en YUV 4:2:0.
  - Compression LZ4.
  - Bibliothèque de vidéos sur le Pi.
  - Pause, avance et recul, fichiers `.numv`.
  - Conversion à la demande, en mémoire et sur plusieurs processus.
  - Lecture en temps réel.
- **Réglages de lecture**
  - Taille, couleurs, images/s, delta, tramage et bandeau, envoyés dans LIRE.
  - Vidéos grisées quand elles sont illisibles.
- **Barre de lecture comme YouTube**
  - Position, partie convertie, épinglage.
  - Textes sur plusieurs lignes au lieu de déborder.
- **Mesures**
  - Charge du Pi (CONSO) : CPU, mémoire, cache.
  - Mesures sous Windows sans plantage.
  - Ctrl+C propre.
- **Touches tenues**
  - Flèches qui se répètent même dans les apps à liaison.
  - Vidéo en 2x tant qu'OK est tenu.
  - Cercle de chargement.

### Outils et documentation
- **Clé portable Windows** (`build_portable.py`) : Python embarqué, aucune installation, mise à jour rapide `--maj`.
- **Aide-mémoire** (`tools/pi-sim/AIDE.md`, `AIDE.txt` sur la clé).
- **Workflows GitHub hérités** retirés.

- **Labo**
  - App cachée, avec code et menu à onglets.
  - App Fichiers : écran d'attente et suivi des transferts.
  - Diagnostic : câble, liaison, version, mémoire, dernier banc.
  - Raccourcis protégés.
  - EE ouvre de nouveau les Paramètres.

### Corrections
- **Slot A** : il ne revient plus au bootloader au démarrage (constructeur statique interdit). `build-device.sh` refuse désormais une telle image.
- **Applications externes masquées** : leurs icônes ne restent plus affichées.
- **Flèches plus lentes** dans les apps NUM.
- **Captures du simulateur** : `scripts/sim-capture.py` enregistre une capture d'écran après une suite de touches rejouées.
