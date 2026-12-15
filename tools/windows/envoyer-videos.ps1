<#
.SYNOPSIS
Envoie des vidéos sur le Pi NUM (dossier ~/videos, servi par l'app Vidéo).

.DESCRIPTION
Copie chaque fichier avec scp. Pour un .numv, le son à côté
(NOM.son.mka) part aussi s'il existe. Le Pi précalcule ensuite les vidéos
ordinaires (~/videos/.precalc) ; un .numv se lit tel quel.

.EXAMPLE
.\envoyer-videos.ps1 C:\Videos\film.numv
.\envoyer-videos.ps1 C:\Videos\*.mp4 -Pi pi@num-5b12.local
#>
param(
    [Parameter(Mandatory = $true, Position = 0, ValueFromRemainingArguments = $true)]
    [string[]]$Fichiers,
    [string]$Pi = '',
    [string]$Dossier = 'videos'
)

. (Join-Path $PSScriptRoot 'commun.ps1')
Test-Outil ssh
Test-Outil scp

$liste = @()
foreach ($motif in $Fichiers) {
    $trouves = @(Get-ChildItem -Path $motif -File -ErrorAction SilentlyContinue)
    if ($trouves.Count -eq 0) { throw "Fichier introuvable : $motif" }
    foreach ($f in $trouves) {
        $liste += $f.FullName
        if ($f.Extension -eq '.numv') {
            $son = Join-Path $f.DirectoryName ($f.BaseName + '.son.mka')
            if (Test-Path $son) { $liste += $son }
        }
    }
}
$cible = Get-PiCible $Pi
Invoke-Natif ssh @($cible, "mkdir -p -- $(ConvertTo-ShellArg $Dossier)")
foreach ($f in $liste) {
    $ko = [int]((Get-Item $f).Length / 1024)
    Write-Host "==> $(Split-Path -Leaf $f) ($ko Ko)"
    Invoke-Natif scp @($f, "${cible}:$Dossier/")
}
Set-PiCible $cible
Write-Host "$($liste.Count) fichier(s) dans ${cible}:~/$Dossier (l'app Vidéo les liste à sa prochaine ouverture)"
