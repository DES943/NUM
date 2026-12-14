# Veillées · Mesures sur NUM

Essais du 14 décembre 2026. La bibliothèque C++17 a été compilée avec `g++ -O3 -mtune=cortex-a53 -fPIC -shared` sur le Pi Zero 2, sous Linux ARM64. Les tests ont utilisé un répertoire temporaire, hors du catalogue en service.

## Rendu et liaison

Le parcours du banc `tests/check.cpp` comprend 480 images par MTU, en passant par le village, le bois, l’arène de givre et le phare. Chaque image traverse le code d’encodage Strates puis le récepteur de la N0110. Le banc vérifie l’acquittement et la taille des fragments. Le chronomètre mesure la préparation de la vue, le dessin et l’encodage natif. La colonne du débit inclut les en-têtes de jeu et NUM Link.

| MTU | Médiane | 95e centile | Octets moyens par image | Pic | Débit projeté à 24 i/s |
|---|---:|---:|---:|---:|---:|
| 512 | 0,782 ms | 1,139 ms | 6 117 | 38 917 | 147 ko/s |
| 2 036 | 0,801 ms | 1,227 ms | 6 062 | 37 097 | 146 ko/s |

Le moteur s’appuie sur la [mesure USB de NUM](../../../../docs/performances.md) et le [codec de Strates](../../PERFORMANCES.md). Les pixels restent en RGB565. Les salles fixes évitent un déplacement du fond à chaque pas. Les animations modifient quelques tuiles de 32 × 16 pixels. Le codec conserve au plus seize nuances locales par tuile. Un changement de salle ou de lumière peut faire partir une image entière. Le Pi adapte le plafond de rendu entre 15 et 24 i/s selon le temps de calcul et la cadence que la calculatrice lui renvoie. La physique reste à 30 Hz avec rattrapage limité. Les menus d’accueil visent 12,5 i/s.

La structure du monde occupe 86 432 octets et la vue d’un joueur 4 020 octets avant compression. Ces chiffres ne comprennent ni les images, ni l’encodeur, ni le service Python. Les autres Pi reçoivent uniquement la vue nécessaire pour dessiner leur salle. La réputation des autres profils reste sur l’hôte.

## Contrôles effectués

- Le test de campagne emprunte les portes avec le clavier simulé, résout neuf mécanismes, rend les quatre souvenirs, pêche les cinq espèces, ouvre douze coffres, lit vingt pages, terrasse les gardiens et déclenche les deux fins à partir de la dernière décision. Il vérifie la première Nuit de l’astre et la restitution des positions de puzzle.
- Les huit tests Python sur le Pi et le Mac couvrent la séparation des voyages, l’archivage, une interruption de sauvegarde, une restauration, les touches brèves, la liaison, quatre invités et la reprise du serveur dédié. Les tests historiques de Strates passent aussi sur Mac. Les tests natifs sur Mac sous AddressSanitizer et UndefinedBehaviorSanitizer comportent en plus 33 480 pas dans les 31 salles avec les trois rôles.
- Le simulateur NUM a affiché le titre et confirmé le catalogue des deux jeux au MTU 2 036.
- Un hôte temporaire sur le Pi et un invité Mac se sont trouvés par mDNS et ont joué via NUMW avec l’écran calculé sur le Mac. Sur cinq secondes, 93 états reçus, dont 69 distincts, soit environ 18,6 réponses par seconde.
- Sur la boucle locale du Mac, le banc `tests/foule.py --invites 63` a maintenu 64 participants avec 63 vues clientes distinctes. Sur cinq secondes après connexion, il a relevé 18,6 réponses/s par invité en moyenne, avec un minimum de 18,5. Certaines réponses peuvent réutiliser le dernier état publié. Le nombre de joueurs soutenable sur le Pi dépend de la charge et du réseau.

## Ce qui reste à mesurer sur le matériel

Ces essais n’établissent ni la cadence LCD, ni la latence des touches sur le câble USB, ni le nombre maximal de calculatrices physiques simultanées. Après installation, `journalctl -fu num-link` affiche toutes les cinq secondes le débit, le temps de préparation et la cadence acquittée. Pour un essai représentatif, comparer une minute au port, une minute en combat et une minute en groupe, avec des changements de salle.
