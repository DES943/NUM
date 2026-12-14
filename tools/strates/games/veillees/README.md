# Veillées · Le port des lucioles

Le jour ne se lève plus à Port-Sureau. Un facteur attend une lettre, une navigatrice cherche sa boussole et le chat du port a très faim. Derrière le quai, le phare a quatre fenêtres éteintes. Pour les rallumer, il faudra apprivoiser les quatre dons, déchiffrer les indices des temples et découvrir ce qui dort au sommet.

Veillées est un jeu de rôle en vue de dessus, en français, pour le catalogue **Jeux du Pi** de NUM. Il se joue seul ou à plusieurs sur le réseau local. Chaque calculatrice utilise son propre Pi. Le monde conserve sa progression sur la machine qui l’héberge. Un serveur dédié peut aussi le garder ouvert entre les sessions.

## Démarrer

Sur la N0110, ouvre **Labo → Jeux → Jeux du Pi → Veillees - Le port des lucioles**. Le catalogue utilise le titre sans accent pour rester lisible avec sa police. Le jeu utilise la police 6 × 10 de NUM avec les accents.

1. Ouvre **Mes voyages**. Sélectionne une ligne libre, valide, puis choisis ton rôle, ta cape et la difficulté avec Gauche et Droite. Valide **Embarquer**. Pour une première visite, le Courrier en mode Douce permet de découvrir les temples à ton rythme.
2. Va à gauche jusqu’à la flèche dorée du bois. Maintiens EXE pour combattre. Lise porte un point d’interrogation. Parle-lui avec OK. La sortie du nord conduit au terrier de sa quête, celle de l’ouest au premier temple.
3. Dans les temples, lis les stèles avec OK. Les leviers remettent les mécanismes au départ. Après le combat de l’autel, utilise OK au centre pour apprendre le don. Lance-le près des prismes avec 0.
4. Si un gardien se protège, son bandeau indique le don qui brise le bouclier. Change avec + ou − puis utilise 0. Le point fait traverser brièvement les attaques. Le trait jaune en bas à droite indique quand l’esquive est de nouveau prête.
5. Le cercle au centre d’une arène libérée te ramène au port. Pour rejoindre la digue du nord, longe le côté gauche du phare. Le puits et l’auberge remplissent tes fioles. La boutique au toit bleu vend des améliorations permanentes.

## Commandes

| Action | N0110 | Simulateur Mac |
|---|---|---|
| Marcher | Flèches ou 8, 4, 5, 6 | Flèches ou ZQSD en AZERTY |
| Parler, lire, pêcher, relever un joueur | OK | Espace |
| Attaquer la cible proche | EXE maintenu | Entrée maintenue |
| Esquiver | Point | Ctrl gauche |
| Lancer le don | 0 | E |
| Changer de don | − ou +, ou parenthèses | A et R en AZERTY |
| Besace et réputation | 1 | I |
| Boire une tisane | 2 | C |
| Journal, objectifs et collections | 3 | H |
| Carte | Ans | Touche à droite de N |
| Envoyer un signal à la salle | 7 | 7 |
| Voyage rapide vers les lieux découverts | 9 | 9 |
| Escale, Wi-Fi, sauvegarde et sortie | Retour | Échap |

Le **Courrier** court et esquive plus souvent. La **Sentinelle** dispose de quatre points de vie supplémentaires. L’**Astronome** tire plus loin et recharge les dons plus vite. Le mode Douce réduit les dégâts reçus et élargit la cible de pêche.

## Les voyages

Chaque voyage dispose de son fichier dans `saves/veillees` sous le dossier de Strates. Le jeu garde quatre parties actives et leur dernière copie valide. Il enregistre à la création, environ deux secondes après les grandes étapes, toutes les 35 secondes et lors d’une sortie normale. **Retour → Enregistrer** force une écriture. **Sauver et quitter** rend la main au menu.

La progression, les pages, les dons, les achats, les énigmes en cours, les prises et le choix final sont conservés. Une rencontre inachevée recommence au chargement. Les monstres des routes reviennent. Dans la salle de la caisse, une reprise trop près du bloc replace le personnage à l’entrée. Si le fichier est illisible, le jeu tente sa copie de secours. La touche **−** dans Mes voyages puis **EXE** archive la partie dans `archives/` pour libérer une ligne. Pour la remettre, jeu fermé, recopie ses fichiers dans un emplacement libre avec le nom correspondant.

Le journal comporte quatre pages. Il recense **31 salles**, **9 énigmes**, **12 coffres**, **20 pages de carnet**, les quatre quêtes de souvenirs et les cinq espèces à pêcher. La capture des cinq espèces permet de recruter Miette. Avec les deux fins, tu peux continuer à explorer. La pierre tombée du ciel près du puits ouvre les Nuits de l’astre, une succession chronométrée de gardiens de plus en plus difficiles.

## Monde partagé

Sur un même réseau Wi-Fi de confiance, l’hôte ouvre un voyage et choisit **Retour → Monde partagé**. Sur les autres appareils, personnalise ton avatar dans **Mon personnage**, puis choisis **Rejoindre en Wi-Fi**. Tape les quatre chiffres de l’hôte. L’hôte peut appuyer sur OK pour jouer. Le code est valable cinq minutes. Pour inviter d’autres personnes, rouvre Monde partagé. Retour depuis l’écran d’invitation ferme le monde aux invités et les déconnecte. Préviens-les avant de quitter.

Chaque joueur explore, combat et consulte ses menus séparément. La carte montre la présence des autres joueurs. Les monstres, dons, énigmes, quêtes, achats, ambres, niveaux et la décision finale sont communs. Les personnes de la même salle gagnent de la réputation en aidant. Chaque tranche de 180 points donne un rang personnel et un point de force, jusqu’au rang 4. Le serveur conserve la réputation de 128 profils invités par monde. Le fichier `personnage.bin` du Pi invité permet de retrouver son rang. La connexion exige toujours une invitation. Un invité revient au port lorsqu’il rejoint le monde.

Le serveur accepte 63 invités. Avec le joueur hôte, la simulation contient jusqu’à 64 personnages. La découverte mDNS prend le premier monde annoncé. Pour le jeu entre amis, ouvre un seul monde par réseau. Le serveur utilise NUMW sur TCP 47538 et rend les images sur chaque Pi. Aucune redirection de port Internet n’est nécessaire.

### Serveur dédié facultatif

Depuis `tools/strates` sur un Pi ou un Mac disposant de l’environnement pi-sim et du jeu compilé, lance la commande suivante. Le code s’affiche dans le terminal. Ctrl+C enregistre le monde puis ferme le serveur. Les quatre voyages du serveur sont séparés de ceux de la calculatrice, dans `saves/veillees/serveur`.

```sh
PYTHONPATH=../pi-sim ../pi-sim/.venv/bin/python -m games.veillees.serveur --monde 1
```

## Installer et compiler

Si Strates fonctionne déjà sur le Pi, ferme Jeux du Pi. Depuis la racine du dépôt NUM sur le Mac, exécute la commande suivante en remplaçant le compte et le nom du Pi.

```sh
tools/strates/tools/install-veillees.sh utilisateur@num-xxxx.local
```

Le script retrouve le catalogue dans `~/NUM/tools/strates` ou `~/MINECRAFT-NUM`. Il compile Veillées sur le Pi, vérifie le moteur, deux trames et la présence du jeu dans le catalogue. Le paquet précompilé pour ARM64 effectue les mêmes vérifications. Le script garde les données des deux jeux et ne modifie aucun service système. Une première installation apparaît en rouvrant Jeux du Pi. Si une ancienne version de Veillées a déjà été ouverte depuis le dernier démarrage, relance num-link après avoir fermé les jeux pour charger le nouveau module Python.

Si le catalogue est absent, commence par [installer Jeux du Pi](../../README.md). Le firmware existant de Strates sait déjà afficher Veillées. La compilation du slot A est indépendante. Aucun flash n’est requis pour ajouter un titre au catalogue.

### Sur le Mac

Depuis `tools/strates`, avec les deux environnements Python de NUM disponibles, lance `./Jouer.command --veillees`. Sans option, le simulateur ouvre le catalogue. La partie Mac reste sur le Mac. Les tests emploient leurs propres répertoires temporaires.

```sh
make all
make test
make -C games/veillees views
PYTHONPATH=../pi-sim:. ../pi-sim/.venv/bin/python games/veillees/tests/foule.py --invites 63
```

Le banc de foule tourne exclusivement en boucle locale. Il mesure la cadence des états réseau. Le banc C++ mesure le rendu et l’encodage pour les MTU 512 et 2 036. Les douze captures de `games/veillees/build/veillees.ppm` sont décodées par le récepteur de la calculatrice. Les pixels sont calculés en RGB565, les décors fixes sont gardés en mémoire et les tuiles 32 × 16 inchangées restent sur l’écran. La physique avance à 30 Hz, le rendu vise 15 à 24 images/s avec une seule image en attente et un rappel complet toutes les trois secondes.

Les mesures et limites sont détaillées dans [PERFORMANCES.md](PERFORMANCES.md).
