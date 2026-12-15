<#
.SYNOPSIS
Prépare une vidéo pour l'app Vidéo (pisim prepare → fichier .numv), puis
l'envoie sur le Pi si -Envoyer est donné.

.DESCRIPTION
Un .numv se lit sans décodage sur le Pi (rien à convertir pendant la
lecture). Le nom affiché (-Nom) et la miniature (-Miniature : un instant en
secondes ou un numéro d'image ; par défaut une image vers 10 % de la durée)
sont rangés dans le fichier.

Python : la version portable (tools\pi-sim\dist\NUM-Link-Portable), sinon le
venv tools\pi-sim\.venv, sinon « py ». Les autres options de pisim prepare
passent après -Autres (voir « pisim prepare --help »).

.EXAMPLE
.\preparer-video.ps1 C:\Videos\film.mp4 -Nom "Mon film"
.\preparer-video.ps1 C:\Videos\film.mp4 -Format 160x120-16bits -Miniature 42 -Envoyer
.\preparer-video.ps1 film.mp4 -Autres --fps,12,--sans-son
#>
param(
    [Parameter(Mandatory = $true, Position = 0)]
    [string]$Video,
    [string]$Nom = '',
    [string]$Miniature = '',
    [string]$Format = '',
    [string]$Sortie = '',
    [switch]$Envoyer,
    [string]$Pi = '',
    [string[]]$Autres = @()
)

. (Join-Path $PSScriptRoot 'commun.ps1')

$source = (Resolve-Path $Video).Path
if (-not $Sortie) {
    $Sortie = Join-Path (Split-Path $source) ([IO.Path]::GetFileNameWithoutExtension($source) + '.numv')
}
$pisimArgs = @('prepare', $source, '-o', $Sortie)
if ($Nom) { $pisimArgs += @('--name', $Nom) }
if ($Miniature) { $pisimArgs += @('--miniature', $Miniature) }
if ($Format) { $pisimArgs += @('--format', $Format) }
$pisimArgs += $Autres
Invoke-Pisim $pisimArgs
Write-Host "prêt : $Sortie"
if ($Envoyer) {
    & (Join-Path $PSScriptRoot 'envoyer-videos.ps1') -Fichiers $Sortie -Pi $Pi
}
