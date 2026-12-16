# Fonctions partagées par les scripts NUM pour Windows (chargé avec « . »).
# Windows 10/11 fournit ssh, scp et tar : rien d'autre à installer pour le Pi.

$ErrorActionPreference = 'Stop'

# Racine du dépôt NUM (tools\windows\..\..)
$NumRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$PiSim = Join-Path $NumRoot 'tools\pi-sim'

# Même rôle que ~/.config/num-link sur Mac : deploy-cible garde le dernier
# Pi mis à jour avec succès, deploy-comptes\num-xxxx.local le compte SSH de
# chaque nom unique NUM (jamais de mot de passe).
$ConfigNum = Join-Path $env:APPDATA 'num-link'
$CibleFichier = Join-Path $ConfigNum 'deploy-cible'
$ComptesDossier = Join-Path $ConfigNum 'deploy-comptes'
$Utf8SansBom = New-Object Text.UTF8Encoding $false

function Read-PetitFichier([string]$Chemin) {
    if (Test-Path -LiteralPath $Chemin) { return ([IO.File]::ReadAllText($Chemin)).Trim() }
    return ''
}

# « num-abcd », « NUM-ABCD.local » ou « alice@num-abcd.local » donnent
# num-abcd.local ; tout autre nom (IP, alias SSH) donne une chaîne vide :
# un compte n'est jamais associé à une adresse qui peut changer.
function Get-PiHote([string]$Cible) {
    if (-not $Cible -or $Cible.StartsWith('-') -or $Cible -match '\s') { return '' }
    $hote = ($Cible -split '@')[-1].ToLowerInvariant()
    if ($hote -match '^(num-[0-9a-f]{4})(\.local)?$') { return "$($Matches[1]).local" }
    return ''
}

# La cible donnée en argument est prioritaire, sinon le dernier Pi utilisé.
# Le nom court num-xxxx reprend le compte connu pour ce Pi.
function Get-PiCible([string]$Pi) {
    $precedent = Read-PetitFichier $CibleFichier
    $origine = 'argument'
    $cible = $Pi
    if (-not $cible) {
        $cible = $precedent
        $origine = 'le dernier utilisé'
    }
    if (-not $cible) {
        throw "Première fois : donner l'adresse du Pi, par exemple -Pi pi@num-5b12.local"
    }
    if ($cible.StartsWith('-') -or $cible.StartsWith('@') -or $cible.EndsWith('@') -or $cible -match '\s') {
        throw "adresse du Pi invalide : $cible"
    }
    $hote = Get-PiHote $cible
    if ($hote) {
        if ($cible -match '@') {
            $cible = $cible.Substring(0, $cible.LastIndexOf('@')) + "@$hote"
        } else {
            $compte = Read-PetitFichier (Join-Path $ComptesDossier $hote)
            # Avant la gestion multi-Pi, seul deploy-cible existait.
            if ($precedent -match '@' -and (Get-PiHote $precedent) -eq $hote -and
                $precedent.EndsWith("@$hote", [StringComparison]::OrdinalIgnoreCase)) {
                $compte = $precedent.Substring(0, $precedent.LastIndexOf('@'))
            }
            if ($compte -and $compte -match '^[a-zA-Z0-9_.][a-zA-Z0-9_.-]*$') { $cible = "$compte@$hote" } else { $cible = $hote }
        }
    }
    Write-Host "Pi : $cible ($origine)"
    return $cible
}

function Save-PiCompte([string]$Cible) {
    if ($Cible -notmatch '@') { return }
    $hote = Get-PiHote $Cible
    if (-not $hote) { return }
    New-Item -ItemType Directory -Force $ComptesDossier | Out-Null
    [IO.File]::WriteAllText((Join-Path $ComptesDossier $hote), $Cible.Substring(0, $Cible.LastIndexOf('@')) + "`n", $Utf8SansBom)
}

# À appeler seulement après une commande réussie.
function Set-PiCible([string]$Pi) {
    New-Item -ItemType Directory -Force $ConfigNum | Out-Null
    Save-PiCompte (Read-PetitFichier $CibleFichier)
    Save-PiCompte $Pi
    [IO.File]::WriteAllText($CibleFichier, "$Pi`n", $Utf8SansBom)
}

function Test-Outil([string]$Nom) {
    if (-not (Get-Command $Nom -ErrorAction SilentlyContinue)) {
        throw "$Nom introuvable. Paramètres > Applications > Fonctionnalités facultatives > « Client OpenSSH » (ssh, scp) ; tar est fourni avec Windows 10 1803 et plus récent."
    }
}

# Lance un programme et s'arrête s'il échoue (les programmes natifs ne lèvent
# pas d'exception en PowerShell 5.1)
function Invoke-Natif([string]$Programme, [string[]]$Arguments) {
    & $Programme @Arguments
    if ($LASTEXITCODE -ne 0) {
        throw "$Programme a échoué (code $LASTEXITCODE)"
    }
}

# Argument pour le shell du Pi : entre apostrophes, apostrophes échappées
function ConvertTo-ShellArg([string]$Texte) {
    return "'" + $Texte.Replace("'", "'\''") + "'"
}

# Écrit un fichier texte pour le Pi : UTF-8 sans BOM, fins de ligne LF
function Write-TexteUnix([string]$Chemin, [string[]]$Lignes) {
    $texte = ($Lignes -join "`n") + "`n"
    [IO.File]::WriteAllText($Chemin, $texte, (New-Object Text.UTF8Encoding $false))
}

# Python pour pisim : la version portable (build_portable.py), sinon le venv
# du dépôt, sinon le lanceur py de python.org
function Get-PythonPisim {
    $candidats = @(
        (Join-Path $PiSim 'dist\NUM-Link-Portable\python\python.exe'),
        (Join-Path $PiSim '.venv\Scripts\python.exe')
    )
    foreach ($c in $candidats) {
        if (Test-Path $c) { return @($c) }
    }
    if (Get-Command py -ErrorAction SilentlyContinue) { return @('py', '-3') }
    if (Get-Command python -ErrorAction SilentlyContinue) { return @('python') }
    throw "Python introuvable : construire la version portable (py tools\pi-sim\build_portable.py) ou installer Python depuis python.org"
}

# python -m pisim ARGUMENTS…, depuis tools\pi-sim (pisim importable)
function Invoke-Pisim([string[]]$Arguments) {
    $python = Get-PythonPisim
    $exe = $python[0]
    $avant = @()
    if ($python.Count -gt 1) { $avant = $python[1..($python.Count - 1)] }
    Push-Location $PiSim
    try {
        & $exe @avant -m pisim @Arguments
        if ($LASTEXITCODE -ne 0) { throw "pisim a échoué (code $LASTEXITCODE)" }
    } finally {
        Pop-Location
    }
}
