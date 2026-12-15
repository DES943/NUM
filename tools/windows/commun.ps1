# Fonctions partagées par les scripts NUM pour Windows (chargé avec « . »).
# Windows 10/11 fournit ssh, scp et tar : rien d'autre à installer pour le Pi.

$ErrorActionPreference = 'Stop'

# Racine du dépôt NUM (tools\windows\..\..)
$NumRoot = (Resolve-Path (Join-Path $PSScriptRoot '..\..')).Path
$PiSim = Join-Path $NumRoot 'tools\pi-sim'

# Le dernier Pi utilisé (même rôle que ~/.config/num-link/deploy-cible sur Mac)
$CibleFichier = Join-Path $env:APPDATA 'num-link\deploy-cible'

function Get-PiCible([string]$Pi) {
    if ($Pi) { return $Pi }
    if (Test-Path $CibleFichier) {
        $memo = (Get-Content -Raw $CibleFichier).Trim()
        if ($memo) {
            Write-Host "Pi : $memo (le dernier utilisé)"
            return $memo
        }
    }
    throw "Première fois : donner l'adresse du Pi, par exemple -Pi pi@num-5b12.local"
}

function Set-PiCible([string]$Pi) {
    New-Item -ItemType Directory -Force (Split-Path $CibleFichier) | Out-Null
    [IO.File]::WriteAllText($CibleFichier, "$Pi`n", (New-Object Text.UTF8Encoding $false))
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
