# Use the disposable beta 40 upgrade harness for both legacy and current installers.
param(
    [ValidateSet('26','48')][int]$From,
    [Parameter(Mandatory)][string]$ExpectedSha,
    [Parameter(Mandatory)][string]$ExpectedBundleSha,
    [switch]$Published
)
$ErrorActionPreference = 'Stop'
$harness = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'verify_naming40.ps1'))
function Update-UpgradeCheck([string]$marker, [string]$replacement, [int]$count = 1) {
    if ([regex]::Matches($script:harness, [regex]::Escape($marker)).Count -ne $count) {
        throw "Unexpected upgrade check marker: $marker"
    }
    $script:harness = $script:harness.Replace($marker, $replacement)
}
Update-UpgradeCheck "ValidateSet('0','26','39')" "ValidateSet('26','48')"
Update-UpgradeCheck "v0.1.0-beta.40" "v0.1.0-beta.49"
Update-UpgradeCheck "support-beta40.js" "support-beta49.js"
Update-UpgradeCheck "'dpName40Review')" "'dpName40Review','refreshDocumentList','documentListAlerts')"
Update-UpgradeCheck "39 = 'a36afe9829a9ab869ba28fb551c638f380bee045e180b9928919725d23bd1016'" "48 = '0cd292353a98f736c68f521b3c33eb744a6c19af7a0b808a733f318fc9ee3f0c'"
Update-UpgradeCheck '$From -eq 39' '$From -eq 48' 2
Update-UpgradeCheck 'Beta 39' 'Beta 48' 2
Update-UpgradeCheck 'beta 39' 'beta 48'
Update-UpgradeCheck '$work = Join-Path $root "$companyName/Fournisseurs-Créanciers"' '$work = Join-Path $env:USERPROFILE "SynologyDrive/$companyName/Fournisseurs-Créanciers"'
& ([scriptblock]::Create($harness)) @PSBoundParameters
