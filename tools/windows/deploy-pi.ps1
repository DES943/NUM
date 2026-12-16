<#
.SYNOPSIS
Installe ou met à jour le Pi NUM depuis un PC Windows (équivalent de
scripts/deploy-pi.sh sur Mac).

.DESCRIPTION
Prépare la même archive que le Mac : tools\pi-sim (sans venv, caches, vidéos,
version portable), Jeux du Pi (tools\strates + apps\strates\wire.h dans jeux\),
un fichier VERSION et le manifeste des fichiers copiés. L'envoie avec scp,
la décompresse sur le Pi, efface les fichiers retirés du dépôt, puis lance
pi/install-pi.sh (paquets, venv, service num-link…). Le mot de passe sudo du
Pi est demandé dans cette fenêtre. Relancer ne refait que ce qui manque.

Sans rsync sur Windows, toute l'archive part à chaque fois (quelques centaines
de Ko) : c'est le mode « --complet » du Mac.

La cible donnée avec -Pi est prioritaire. Le nom court num-xxxx reprend le
compte connu pour ce Pi sur ce PC (%APPDATA%\num-link\deploy-comptes). Le
dernier Pi n'est retenu qu'après un déploiement réussi ; une erreur SSH, scp
ou sudo arrête la commande sans essayer un autre Pi. Si le game.json de
Veillées installé diffère de celui du dépôt, install-pi.sh garde l'édition
installée et le signale dans son résumé.

.EXAMPLE
.\deploy-pi.ps1 -Pi pi@num-5b12.local   # première installation
.\deploy-pi.ps1 -Pi alice@num-abcd.local
.\deploy-pi.ps1 -Pi num-abcd            # réutilise alice@num-abcd.local
.\deploy-pi.ps1                       # le dernier Pi mis à jour avec succès
.\deploy-pi.ps1 -Redemarrer           # copie, puis redémarre seulement num-link
.\deploy-pi.ps1 -Essai C:\temp\essai  # ne se connecte pas : montre ce qui partirait
.\deploy-pi.ps1 -Options --selftest   # options passées à install-pi.sh
.\deploy-pi.ps1 -Flash                # puis envoie builds\device\slotA\epsilon.A.bin et lance « num flash »
.\deploy-pi.ps1 -Flash -Statut stable -Note "liaison USB sans WFI"   # statut (test par défaut) et note de l'image
#>
param(
    [string]$Pi = '',
    [switch]$CopieSeule,
    [switch]$Redemarrer,
    [string]$Dossier = 'NUM/tools/pi-sim',
    [string]$Essai = '',
    [string[]]$Options = @(),
    # Après la mise à jour du Pi : l'image du slot A part dans ~/NUM-firmware/
    # et « num flash » l'écrit (slot A seulement, docs/pi.md §12)
    [switch]$Flash,
    # Avec -Flash : statut et courte description (60 caractères) notés à côté de l'image
    [ValidateSet('stable', 'test', 'bug', 'obsolete', 'obsolète')]
    [string]$Statut = 'test',
    [string]$Note = ''
)

. (Join-Path $PSScriptRoot 'commun.ps1')

Test-Outil tar
if (-not (Test-Path (Join-Path $PiSim 'pisim\__main__.py'))) {
    throw "tools\pi-sim introuvable dans $NumRoot"
}

# -Flash : seules les images construites depuis upsilon-dev partent (le commit
# inscrit dans l'en-tête de l'image, en +0x14, doit être dans son historique)
$image = Join-Path $NumRoot 'builds\device\slotA\epsilon.A.bin'
$imageCommit = ''
if (-not $Flash -and ($PSBoundParameters.ContainsKey('Statut') -or $Note)) { throw "-Statut et -Note vont avec -Flash" }
if ($Note.Length -gt 60) { throw "-Note : 60 caractères au plus" }
if ($Statut -eq 'obsolète') { $Statut = 'obsolete' }
if ($Flash) {
    if (-not (Test-Path $image)) { throw "-Flash : image absente ($image)" }
    $octets = [IO.File]::ReadAllBytes($image)
    $imageCommit = (-join ($octets[20..27] | Where-Object { $_ -ne 0 } | ForEach-Object { [char]$_ })) -replace '[^0-9a-f]', ''
    if (-not $imageCommit) { throw "-Flash : pas de commit dans l'en-tête de l'image" }
    Test-Outil git
    & git -C $NumRoot merge-base --is-ancestor $imageCommit upsilon-dev 2>$null
    if ($LASTEXITCODE -ne 0) { throw "-Flash refusé : l'image vient du commit $imageCommit, qui n'est pas dans upsilon-dev." }
}

$stage = Join-Path ([IO.Path]::GetTempPath()) ("num-pi-" + [Guid]::NewGuid().ToString('N').Substring(0, 8))
New-Item -ItemType Directory $stage | Out-Null
try {
    # VERSION : commit, « +modifs » si des fichiers non commités partent
    $hash = '?'
    $modifs = @()
    if (Get-Command git -ErrorAction SilentlyContinue) {
        $h = & git -C $NumRoot rev-parse --short HEAD
        if ($h) { $hash = "$h".Trim() }
        $modifs = @(& git -C $NumRoot status --porcelain --untracked-files=all -- tools/pi-sim tools/strates apps/strates/wire.h)
        if ($modifs.Count -gt 0) {
            $hash = "$hash+modifs"
            Write-Warning "$($modifs.Count) fichier(s) non commité(s) partent sur le Pi (version « +modifs ») :"
            $modifs | ForEach-Object { Write-Host "    $_" }
        }
    }
    $meta = Join-Path $stage 'meta'
    New-Item -ItemType Directory $meta | Out-Null
    Write-TexteUnix (Join-Path $meta 'VERSION') @("$hash $(Get-Date -Format 'yyyy-MM-dd HH:mm')")

    # Jeux du Pi : tools\strates sans moteur compilé, sauvegardes ni outils du Mac
    $jeux = Join-Path $meta 'jeux'
    New-Item -ItemType Directory $jeux | Out-Null
    $jeuxTar = Join-Path $stage 'jeux.tar'
    Invoke-Natif tar @('-C', (Join-Path $NumRoot 'tools\strates'), '-cf', $jeuxTar,
        '--exclude', 'build', '--exclude', './dist', '--exclude', 'saves',
        '--exclude', '__pycache__', '--exclude', '*.pyc', '--exclude', '*.log',
        '--exclude', '*.so', '--exclude', '*.dylib', '--exclude', '*.dll',
        '--exclude', '.DS_Store', '--exclude', './Jouer.command', '.')
    Invoke-Natif tar @('-xf', $jeuxTar, '-C', $jeux)
    Remove-Item $jeuxTar
    Copy-Item (Join-Path $NumRoot 'apps\strates\wire.h') (Join-Path $jeux 'wire.h')

    $exclusions = @('__pycache__', '*.pyc', '*.so', '*.dylib', '*.dll', '.pytest_cache', '.DS_Store',
        './.venv', './dist', './videos', './pisim/native/build', '.precalc', '.cache',
        '*.numv', '*.numv.part', '*.mp4', '*.mkv', '*.mov', '*.webm', '*.avi', './NUM-Link-Portable*')
    function New-Archive([string]$Sortie, [string[]]$Contenu) {
        $tarArgs = @('-C', $PiSim, '-czf', $Sortie)
        foreach ($e in $exclusions) { $tarArgs += @('--exclude', $e) }
        $tarArgs += @('.', '-C', $meta) + $Contenu
        Invoke-Natif tar $tarArgs
    }

    # Manifeste : la liste exacte des fichiers copiés (le Pi efface ceux qui
    # ont quitté le dépôt depuis la dernière fois)
    $brouillon = Join-Path $stage 'brouillon.tgz'
    New-Archive $brouillon @('jeux')
    $liste = & tar -tzf $brouillon
    if ($LASTEXITCODE -ne 0) { throw "tar -t a échoué" }
    $manifeste = $liste | ForEach-Object { $_ -replace '^\./', '' } |
        Where-Object { $_ -and $_ -ne '.' -and -not $_.EndsWith('/') } | Sort-Object -CaseSensitive -Unique
    Write-TexteUnix (Join-Path $meta '.num-deploy-manifest') $manifeste
    Remove-Item $brouillon
    $archive = Join-Path $stage 'num-deploy.tgz'
    New-Archive $archive @('jeux', 'VERSION', '.num-deploy-manifest')
    $taille = [int]((Get-Item $archive).Length / 1024)

    # Sur le Pi : anciens .py retirés, archive décompressée, fichiers retirés du
    # dépôt effacés (jamais un chemin absolu, avec « .. » ou un dossier), puis
    # installation. Le journal de l'installation garde le nouveau nom du Pi.
    $distant = @(
        'set -e',
        'archive=$1; dest=$2; mode=$3; shift 3',
        'mkdir -p "$dest"',
        'cd "$dest"',
        'for d in pisim tests; do',
        '    [ -d "$d" ] && find "$d" -path "$d/native/build" -prune -o -name "*.py" -type f -exec rm -f {} +',
        'done',
        '[ -f .num-deploy-manifest ] && cp .num-deploy-manifest .num-deploy-manifest.old',
        'tar -xzf "$archive" -C .',
        'rm -f "$archive"',
        'echo "pi-sim copié dans $(pwd)"',
        'gone=""',
        'if [ -f .num-deploy-manifest.old ] && [ -f .num-deploy-manifest ]; then',
        '    # comm veut deux listes triées octet par octet : le tri de Windows ne l''est pas',
        '    LC_ALL=C sort -u .num-deploy-manifest > .num-deploy-manifest.tri',
        '    gone=$(LC_ALL=C sort -u .num-deploy-manifest.old | LC_ALL=C comm -23 - .num-deploy-manifest.tri)',
        '    rm -f .num-deploy-manifest.tri',
        'fi',
        'retired=""',
        '[ -f pi/retires.txt ] && retired=$(sed -e "/^#/d" -e "/^[[:space:]]*$/d" pi/retires.txt)',
        'printf "%s\n%s\n" "$gone" "$retired" | while IFS= read -r f; do',
        '    case "$f" in ""|/*|*..*) continue ;; esac',
        '    if [ -f "$f" ] || [ -L "$f" ]; then',
        '        rm -f -- "$f" && echo "retiré du Pi (plus dans le dépôt) : $f"',
        '    fi',
        'done',
        'rm -f .num-deploy-manifest.old',
        'case "$mode" in',
        '    install)',
        '        { sudo sh pi/install-pi.sh "$@"; echo $? > /tmp/num-install.status; } 2>&1 | tee /tmp/num-install.log',
        '        exit "$(cat /tmp/num-install.status)" ;;',
        '    restart) sudo systemctl restart num-link ;;',
        'esac'
    )
    $script = Join-Path $stage 'num-deploy.sh'
    Write-TexteUnix $script $distant

    if ($Essai) {
        New-Item -ItemType Directory -Force $Essai | Out-Null
        Invoke-Natif tar @('-xzf', $archive, '-C', $Essai)
        Write-Host "essai : rien n'est parti sur le Pi ; contenu dans $Essai ($taille Ko compressés)"
        return
    }

    Test-Outil ssh
    Test-Outil scp
    $cible = Get-PiCible $Pi
    Write-Host "copie de tools\pi-sim vers ${cible}:$Dossier ($taille Ko compressés)"
    Invoke-Natif scp @('-q', $archive, $script, "${cible}:/tmp/")

    $mode = 'install'
    if ($CopieSeule) { $mode = 'copie' } elseif ($Redemarrer) { $mode = 'restart' }
    $commande = "sh /tmp/num-deploy.sh /tmp/num-deploy.tgz $(ConvertTo-ShellArg $Dossier) $mode"
    foreach ($o in $Options) { $commande += ' ' + (ConvertTo-ShellArg $o) }
    $commande += '; status=$?; rm -f /tmp/num-deploy.sh; exit $status'
    # -t : sudo peut demander le mot de passe dans cette fenêtre
    & ssh -t $cible $commande
    $statut = $LASTEXITCODE
    if ($statut -ne 0) { throw "Installation interrompue sur $cible (code $statut)" }

    $prochaine = $cible
    if ($mode -eq 'install') {
        # Le Pi a pris son nom unique : la prochaine fois, num-xxxx.local
        $nom = (& ssh $cible "sed -n 's/^NUM-NOM-HOTE=\([a-z0-9-]*\).*/\1/p' /tmp/num-install.log | tail -1") -join ''
        $nom = $nom.Trim()
        if ($nom) {
            if ($cible -match '@') { $prochaine = ($cible -split '@')[0] + "@$nom.local" } else { $prochaine = "$nom.local" }
            Write-Host "Le Pi s'appelle maintenant $nom.local : prochaine cible $prochaine"
            Write-Host "(effet complet après redémarrage du Pi : sudo reboot)"
        }
    } elseif ($mode -eq 'copie') {
        Write-Host "copie seule : pour installer ou mettre à jour le service, relancer sans -CopieSeule"
    }
    Set-PiCible $prochaine

    if ($Flash) {
        $nomImage = "epsilon.A-$imageCommit.bin"
        Write-Host "image du slot A ($imageCommit) vers ${cible}:NUM-firmware/$nomImage"
        & ssh $cible 'mkdir -p "$HOME/NUM-firmware"'
        if ($LASTEXITCODE -ne 0) { throw "dossier NUM-firmware impossible à créer sur $cible" }
        # Nom provisoire : le Labo ne liste jamais une image à moitié copiée
        Invoke-Natif scp @('-q', $image, "${cible}:NUM-firmware/.envoi.part")
        & ssh $cible "mv NUM-firmware/.envoi.part NUM-firmware/$nomImage"
        if ($LASTEXITCODE -ne 0) { throw "image impossible à ranger sur $cible" }
        # Statut et note ; la note voyage en base64 (aucun guillemet à protéger)
        $note64 = [Convert]::ToBase64String([Text.Encoding]::UTF8.GetBytes($Note))
        & ssh $cible "num flash --noter $nomImage --statut $Statut --note-base64 '$note64'"
        if ($LASTEXITCODE -ne 0) { throw "statut et note non écrits sur $cible (code $LASTEXITCODE)" }
        & ssh -t $cible "num flash $nomImage --oui"
        if ($LASTEXITCODE -ne 0) { throw "num flash a échoué sur $cible (code $LASTEXITCODE)" }
    }
} finally {
    Remove-Item -Recurse -Force $stage -ErrorAction SilentlyContinue
}
