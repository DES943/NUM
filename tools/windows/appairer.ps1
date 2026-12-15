<#
.SYNOPSIS
Appaire ce PC avec le Pi NUM (pisim pair), en Wi-Fi ou en Bluetooth.

.DESCRIPTION
Le Pi affiche un code à 4 chiffres sur la calculatrice (Discussion ou
Connexions) : le taper ici. L'appairage est gardé ; ensuite
« pisim usb --link wifi » ou Discussion.bat (version portable) se connectent
sans code.

.EXAMPLE
.\appairer.ps1
.\appairer.ps1 -Pi num-5b12.local
.\appairer.ps1 -Bluetooth
#>
param(
    [string]$Pi = '',
    [switch]$Bluetooth
)

. (Join-Path $PSScriptRoot 'commun.ps1')

$pisimArgs = @('pair')
if ($Bluetooth) { $pisimArgs += '--bluetooth' }
if ($Pi) {
    # pisim pair attend un nom ou une adresse, sans utilisateur
    $pisimArgs += @('--pi', ($Pi -replace '^.*@', ''))
}
Invoke-Pisim $pisimArgs
