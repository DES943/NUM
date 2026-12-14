# Strates · Validation du 14 décembre 2026

**Cible** — 320 × 240 pixels natifs à 15 images/s au minimum sur une N0110 reliée en USB à un Pi Zero 2 WH. Le moteur vise 20 images/s pour garder une marge. Les essais suivants ont eu lieu sur Mac arm64. La tenue de la cadence sur le matériel cible reste à vérifier.

## Résultats mesurés

- **Rotation automatique avec le simulateur NUM et le moteur séparés.** Pendant 16 secondes, au MTU 2 036 sur TCP local, les trois relevés de cinq secondes donnent 20,0 images/s envoyées et 19 images/s reçues sur la dernière fenêtre de chaque relevé. Le minimum échantillonné après démarrage est de 19. Les débits moyens sont de 778, 790 et 753 ko/s et le temps de rendu et d’encodage lissé varie de 2,5 à 3,0 ms.
- **Deux simulateurs, deux moteurs.** En six secondes, 173 états chiffrés ont été échangés. L’écran de l’hôte indiquait 20 images/s et celui de l’invité 19. Le plus bas relevé sur les deux était de 18. Les images des deux points de vue diffèrent. Le script a joué les touches et saisi le code sur la boucle locale. Ces tests ne mesurent ni les délais radio, ni la découverte mDNS, ni l’USB.
- **Compilation du système.** Image N0110 slot A de 1 223 092 octets. Les symboles de début et fin de la table des constructeurs statiques sont identiques, comme demandé par le démarrage NUM. Les avertissements LTO et de segment RWX de la base restent présents lors de l’édition de liens. L’image n’a pas été démarrée sur calculatrice.
- **Contrôles logiciels.** Le test C++ a également été exécuté avec AddressSanitizer et UndefinedBehaviorSanitizer. Il couvre les palettes, les pertes et troncatures, les MTU 512 et 2 036, le retour à zéro des numéros d’image, les fluides, les 47 recettes, les portails, la victoire, la mort par souffle et l’esquive. Il contrôle les quantités après 5 000 transferts et échanges de piles, le ramassage simultané, la fabrication 2 × 2, le mode créatif et les trois niveaux de difficulté. Les six tests Python couvrent notamment l’appairage NUMW, la synchronisation du catalogue et du curseur de l’invité, les mondes, les sauvegardes illisibles et la réaffectation des touches. Une sauvegarde de la version précédente a été convertie et rechargée séparément. Les six types d’objets et leurs quantités ont été comparés.
- **Terrain et mémoire.** Sur la graine 71203, on compte 24 ateliers, 17 tours et 23 puits. Trois tableaux d’un octet par bloc pour trois dimensions de 384 × 384 × 48 occupent ensemble 60,75 Mio. Cette valeur exclut les maillages, les tampons et la mémoire du service Python. Le moteur libère les maillages hors du voisinage de 9 × 9 secteurs. Un enregistrement complet contient la graine et les secteurs modifiés de 16 × 16 sur toute la hauteur. Une modification réseau courante envoie seulement les blocs modifiés et l’état des entités. Le monde de test neuf occupe 695 octets après compression. La conversion de l’ancien monde avec ses 192 secteurs conservés occupe 197 995 octets.

Le banc `make bench` génère 240 images par scène. Les temps sont ceux du code natif sur le Mac. Les débits à 15 images/s sont calculés d’après les octets encodés, en-têtes NUM inclus, avec une image complète toutes les 45 images. La colonne de droite retient les 15 images successives les plus lourdes.

| Scène | Temps moyen | 95e centile | Octets moyens par image | Débit projeté à 15 i/s | Pic sur 15 images |
|---|---:|---:|---:|---:|---:|
| Caméra fixe, animaux mobiles | 0,49 ms | 0,57 ms | 12 299 | 185 ko/s | 266 ko |
| Rotation aux Rives | 0,68 ms | 0,78 ms | 37 540 | 563 ko/s | 615 ko |
| Rotation dans la Caldeira | 0,62 ms | 0,68 ms | 33 452 | 502 ko/s | 586 ko |
| Rotation au Zénith | 0,26 ms | 0,49 ms | 25 737 | 386 ko/s | 517 ko |
| Livre de recettes | 0,23 ms | 0,27 ms | 5 684 | 85 ko/s | 98 ko |

## Budget USB et compromis

Une image RGB565 brute contient 153 600 octets. À 15 images/s, cela demanderait 2 304 ko/s. Le dernier test USB de la base NUM dans `docs/performances.md`, lignes 818 à 827 de la révision 01fc6fa, rapporte environ 970 ko/s utiles sur le Pi.

Le codec de Strates suit les choix de l’application Vidéo pour les tuiles, les mises à jour différentielles, les lots et l’écriture directe à l’écran. Chaque tuile de 32 × 16 pixels embarque sa propre palette RGB565. Les indices utilisent zéro, un, deux ou quatre bits. Au-delà de 16 teintes locales, une quantification pondérée choisit 16 représentants. Elle peut produire des aplats dans les dégradés. Les 76 800 pixels du rendu sont conservés.

Au MTU 2 036, chaque tuile occupe au plus 290 octets. Sept tuiles maximales tiennent dans une trame. Une image complète est donc bornée à 150 × 290 + 22 × 17 = **43 874 octets** en incluant les en-têtes de jeu et NUM Link. À 15 images/s, le budget maximal du flux d’images est de **658,1 ko/s**, avant les échanges de contrôle, le coût USB et les délais du logiciel.

Le moteur calcule la physique à 30 Hz et conserve les faces exposées par zones de 16 × 16 blocs. Une modification invalide les zones concernées. Le rayon visible peut descendre de 33 à 16 blocs si le moteur ou l’écran prend du retard. Le nombre de pixels reste constant. Une seule image préparée peut attendre dans la file. Le Pi laisse le transport vider ses lots avant de transmettre la suivante.

## Protocole local

- Session **NUM Jeux** ou **NUM Strates** sur NUM Link, canal rapide 3, port applicatif 23. Le câble relie chaque écran à son Pi. Le récepteur valide les limites, la séquence des fragments et l’ordre des tuiles. Il affiche directement une tuile avec `Ion::Display::pushRect`. La mémoire de pixels temporaire du décodeur est de 1 024 octets plus 32 octets de palette.
- L’application renvoie le masque clavier, le dernier numéro d’image reçu, une demande de resynchronisation et son compteur d’images complètes par seconde. Une perte déclenche le rappel complet. Un rappel périodique intervient aussi environ toutes les trois secondes. Les mises à jour vides signalent une image inchangée. Le compteur mesure les mises à jour complètes, y compris celles sans changement visible. Il ne mesure pas directement le balayage LCD.
- La coopération utilise un autre canal TCP chiffré NUMW, port 47529. L’hôte simule les deux participants. L’invité transmet ses commandes et reçoit le premier monde complet puis les états des joueurs, créatures, postes et blocs modifiés, comprimés par zlib. Chaque Pi rend son propre point de vue. Les fichiers d’état utilisent un format binaire versionné avec le même agencement mémoire sur les deux appareils. Les deux Pi doivent utiliser la même compilation 64 bits.

## Mesurer sur les montages

1. Vérifier la révision des deux Pi et exécuter `make bench` sur chacun. Conserver la sortie pour comparer les temps natifs.
2. Connecter une N0110 par le port de données du Pi. Avec le service éteint pour libérer le câble, lancer `~/NUM/tools/pi-sim/.venv/bin/python strates.py --link bulk --rotation` depuis le dossier du jeu. La rotation ignore la sauvegarde et ne modifie aucun monde.
3. Ouvrir Strates et enregistrer les mesures pendant au moins une minute. Examiner le minimum relevé par l’écran après le démarrage, les décrochages visibles et la latence des touches. Redémarrer le service après la commande.
4. Refaire le test en partie normale à deux, avec déplacement simultané, eau, lave et dragon. Sur chaque Pi, observer `journalctl -fu num-link`. Pour retenir la cible, contrôler au moins 15 images/s sur les deux appareils sur toute la séquence. Le minimum échantillonné donne une première indication. Une mesure indépendante du LCD et de la latence reste utile pour certifier le résultat.
