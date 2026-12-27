# Use the disposable beta 40 upgrade harness for both legacy and current installers.
param(
    [ValidateSet('26','49')][int]$From,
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
Update-UpgradeCheck "ValidateSet('0','26','39')" "ValidateSet('26','49')"
Update-UpgradeCheck "v0.1.0-beta.40" "v0.1.0-beta.50"
Update-UpgradeCheck "support-beta40.js" "support-beta50.js"
Update-UpgradeCheck "'dpName40Review')" "'dpName40Review','refreshDocumentList','documentListAlerts','dpInvoiceReview50','filed50','listRequests50')"
Update-UpgradeCheck "39 = 'a36afe9829a9ab869ba28fb551c638f380bee045e180b9928919725d23bd1016'" "49 = '302397b56c390f5d8179432f15e260ab8c251d4ee09b8237f81d749c5210096f'"
Update-UpgradeCheck '$From -eq 39' '$From -eq 49' 2
Update-UpgradeCheck 'Beta 39' 'Beta 49' 2
Update-UpgradeCheck 'beta 39' 'beta 49'
Update-UpgradeCheck '$work = Join-Path $root "$companyName/Fournisseurs-Créanciers"' '$work = Join-Path $env:USERPROFILE "SynologyDrive/$companyName/Fournisseurs-Créanciers"'
Update-UpgradeCheck '        Invoke-RestMethod $url -Method Delete | Out-Null' @'
        python -X utf8 -B tools/verify_invoice50_api.py $created.id
        if ($LASTEXITCODE) { throw 'Windows invoice confirmation failed' }
        Invoke-RestMethod $url -Method Delete | Out-Null
'@
& ([scriptblock]::Create($harness)) @PSBoundParameters
