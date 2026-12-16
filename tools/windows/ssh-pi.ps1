<#
.SYNOPSIS
Ouvre une session SSH sur le Pi NUM, ou lance une commande ; -Cle installe une
clé pour ne plus taper le mot de passe.

.EXAMPLE
.\ssh-pi.ps1 -Pi pi@num-5b12.local     # première fois
.\ssh-pi.ps1                            # le dernier Pi utilisé
.\ssh-pi.ps1 -Commande "num etat"
.\ssh-pi.ps1 -Cle                       # crée ~\.ssh\id_ed25519 si besoin et l'installe sur le Pi
#>
param(
    [string]$Pi = '',
    [string]$Commande = '',
    [switch]$Cle
)

. (Join-Path $PSScriptRoot 'commun.ps1')
Test-Outil ssh
$cible = Get-PiCible $Pi

if ($Cle) {
    Test-Outil ssh-keygen
    $privee = Join-Path $env:USERPROFILE '.ssh\id_ed25519'
    if (-not (Test-Path $privee)) {
        New-Item -ItemType Directory -Force (Split-Path $privee) | Out-Null
        # Phrase de passe demandée par ssh-keygen : Entrée deux fois pour aucune
        # (un argument vide ne passe pas de la même façon en PowerShell 5 et 7)
        Invoke-Natif ssh-keygen @('-t', 'ed25519', '-f', $privee, '-C', "num-$env:COMPUTERNAME")
    }
    $publique = (Get-Content -Raw "$privee.pub").Trim()
    # Le mot de passe du Pi est demandé une dernière fois ; la clé n'est
    # ajoutée qu'une fois
    $ajout = "mkdir -p ~/.ssh && chmod 700 ~/.ssh && touch ~/.ssh/authorized_keys && " +
             "chmod 600 ~/.ssh/authorized_keys && " +
             "(grep -qxF $(ConvertTo-ShellArg $publique) ~/.ssh/authorized_keys || " +
             "echo $(ConvertTo-ShellArg $publique) >> ~/.ssh/authorized_keys)"
    Invoke-Natif ssh @($cible, $ajout)
    Set-PiCible $cible
    Write-Host "Clé installée : ssh $cible ne demande plus de mot de passe."
    return
}

if ($Commande) {
    & ssh -t $cible $Commande
} else {
    & ssh $cible
}
$statut = $LASTEXITCODE
# 255 : connexion impossible (nom, clé, réseau) : le Pi n'est pas retenu
if ($statut -ne 255) { Set-PiCible $cible }
exit $statut
