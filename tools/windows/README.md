# NUM depuis un PC Windows

Scripts PowerShell équivalents aux scripts Mac, pour préparer et mettre à jour
le Raspberry Pi NUM. Ils utilisent `ssh`, `scp` et `tar`, fournis avec
Windows 10 (1803 et plus récent) et Windows 11. Rien n'est envoyé ailleurs
que sur le Pi.

| Mac | Windows |
|---|---|
| `./scripts/deploy-pi.sh` | `.\deploy-pi.ps1` |
| `scp film.numv pi@…:videos/` | `.\envoyer-videos.ps1 film.numv` |
| `python -m pisim prepare …` | `.\preparer-video.ps1 film.mp4 -Nom "…"` |
| `python -m pisim pair` | `.\appairer.ps1` |
| `ssh pi@num-xxxx.local` | `.\ssh-pi.ps1` |

## 1. Une seule fois

1. **OpenSSH** : ouvrir PowerShell et taper `ssh -V`. Si la commande est
   inconnue : Paramètres > Applications > Fonctionnalités facultatives >
   Ajouter > « Client OpenSSH ».
2. **Autoriser les scripts** (pour cet utilisateur seulement) :
   ```powershell
   Set-ExecutionPolicy -Scope CurrentUser RemoteSigned
   ```
   Si Windows bloque un fichier venu d'Internet ou d'une clé USB :
   `Get-ChildItem tools\windows | Unblock-File`.
3. **Le dépôt NUM** sur le PC (copie ou `git clone`). Git n'est pas
   obligatoire ; sans lui, la version envoyée au Pi s'appelle « ? ».
4. **Python, pour préparer des vidéos et s'appairer** (pas pour déployer) :
   la version portable, construite une fois avec
   `py tools\pi-sim\build_portable.py` (voir `tools\pi-sim\AIDE.md`), ou un
   Python de python.org avec `py -m venv tools\pi-sim\.venv` puis
   `tools\pi-sim\.venv\Scripts\pip install -r tools\pi-sim\requirements.txt`.

Toutes les commandes se lancent depuis le dossier `tools\windows` :

```powershell
cd C:\chemin\vers\NUM\tools\windows
```

## 2. Préparer le Raspberry Pi (première installation)

1. Graver Raspberry Pi OS Lite (64 bits) avec Raspberry Pi Imager : nom
   d'utilisateur, mot de passe, Wi-Fi et **SSH activé** dans les réglages.
2. Démarrer le Pi, attendre une à deux minutes, puis :
   ```powershell
   .\ssh-pi.ps1 -Pi pi@raspberrypi.local -Cle
   ```
   (remplacer `pi` par l'utilisateur choisi). Le mot de passe est demandé une
   dernière fois ; ensuite plus aucun mot de passe SSH.
3. Installer NUM :
   ```powershell
   .\deploy-pi.ps1 -Pi pi@raspberrypi.local
   ```
   Le mot de passe **sudo** du Pi est demandé dans la fenêtre. À la fin, le
   Pi prend son nom unique `num-xxxx.local` : le script le retient.
4. Redémarrer le Pi : `.\ssh-pi.ps1 -Commande "sudo reboot"`.

## 3. Mettre à jour le Pi

```powershell
.\deploy-pi.ps1 -Pi num-abcd    # nom court : reprend le compte connu pour ce Pi
.\deploy-pi.ps1                 # le dernier Pi mis à jour avec succès
.\deploy-pi.ps1 -Redemarrer     # copie, puis redémarre seulement le service
.\deploy-pi.ps1 -CopieSeule     # copie sans rien installer
.\deploy-pi.ps1 -Options --selftest
.\deploy-pi.ps1 -Essai C:\temp\essai   # ne se connecte pas : montre ce qui partirait
```

Sans rsync sur Windows, toute l'archive part à chaque fois (quelques
centaines de Ko). Le venv, le module natif, les vidéos et les réglages du Pi
restent ; un fichier retiré du dépôt est effacé du Pi.

## 4. Vidéos

```powershell
.\preparer-video.ps1 C:\Videos\film.mp4 -Nom "Mon film"              # crée film.numv
.\preparer-video.ps1 C:\Videos\film.mp4 -Miniature 42 -Envoyer        # vignette à 42 s, puis envoi
.\envoyer-videos.ps1 C:\Videos\film.numv C:\Videos\autre.mp4
```

- `-Miniature` : un instant en secondes ou un numéro d'image ; par défaut une
  image vers 10 % de la durée. Le nom (`-Nom`) est gardé avec la miniature.
- Le son à côté d'un `.numv` (`film.son.mka`) part avec lui.
- Une vidéo ordinaire (`.mp4`…) envoyée telle quelle est précalculée par le
  Pi ; un `.numv` se lit tout de suite.
- Autres options de `pisim prepare` : `-Autres --fps,12,--sans-son`.

## 5. Appairer le PC (Discussion, Fichiers, vidéos en Wi-Fi)

```powershell
.\appairer.ps1                  # Wi-Fi, Pi trouvé tout seul
.\appairer.ps1 -Pi num-5b12.local
.\appairer.ps1 -Bluetooth
```

Taper le code à 4 chiffres affiché sur la calculatrice.

## 6. Se connecter au Pi

```powershell
.\ssh-pi.ps1                         # session interactive
.\ssh-pi.ps1 -Commande "num etat"    # une commande (voir docs\pi.md)
.\ssh-pi.ps1 -Commande "num test tout"
```

## En cas de problème

| Message | Que faire |
|---|---|
| `ssh introuvable` | installer « Client OpenSSH » (étape 1) |
| `… n'est pas signé numériquement` | `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned`, puis `Unblock-File` |
| `Could not resolve hostname num-xxxx.local` | le PC et le Pi doivent être sur le même réseau ; essayer l'adresse IP (`-Pi pi@192.168.1.42`) |
| `Python introuvable` | étape 1.4 |
| `REMOTE HOST IDENTIFICATION HAS CHANGED` | Pi réinstallé : `ssh-keygen -R num-xxxx.local` |
