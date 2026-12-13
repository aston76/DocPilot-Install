# Execute only in an isolated Windows validation job.
$ErrorActionPreference = 'Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or !$env:RUNNER_TEMP) { throw 'CI only' }
$root = Join-Path $env:RUNNER_TEMP ('DocPilot-synology-' + [guid]::NewGuid().ToString('N'))
$env:LOCALAPPDATA = Join-Path $root 'Local'
$env:APPDATA = Join-Path $root 'Roaming'
$env:USERPROFILE = Join-Path $root 'Profile'
$env:DOCPILOT_SUPPORT_URL = 'disabled'
$api = 'http://127.0.0.1:8765/api/v1'
$program = Join-Path $env:LOCALAPPDATA 'Programs/DocPilot'
$drive = Join-Path $env:USERPROFILE 'SynologyDrive/ViniWine Sàrl/Fournisseurs-Créanciers'
$folder = Join-Path $drive 'Factures/Domaine La Colombe/2026'
$catalogue = Join-Path $program 'archive-catalogue.json'
try {
    New-Item -ItemType Directory -Path $folder,(Join-Path $drive 'Contrats'),$env:APPDATA -Force | Out-Null
    [IO.Compression.ZipFile]::ExtractToDirectory((Resolve-Path 'package/DocPilot-Windows-portable.zip').Path,$program)
    @{root=$drive;company='ViniWine Sàrl';entries=@()} | ConvertTo-Json | Set-Content -LiteralPath $catalogue -Encoding utf8
    $exe = Join-Path $program 'DocPilot.exe'
    $server = Start-Process -FilePath $exe -WorkingDirectory $program -PassThru -WindowStyle Hidden
    function Wait-ArchiveState([bool]$ready) {
        $until = (Get-Date).AddSeconds(75)
        do {
            if ($server.HasExited) {throw 'Application exited'}
            try {
                $state = Invoke-RestMethod "$api/workspace" -TimeoutSec 3
                if ($state.synology -and $state.ready -eq $ready) {return $state}
            } catch {}
            Start-Sleep -Seconds 1
        } while ((Get-Date) -lt $until)
        throw "State unavailable: $($state.state) / $($state.mode)"
    }
    $state = Wait-ArchiveState $true
    if ($state.root -ne $drive -or $state.mode -notlike 'Synology Drive*') {throw 'Wrong Drive path'}
    if ((Invoke-RestMethod "$api/system/update").current -ne 'v0.1.0-beta.37') {throw 'Wrong version'}
    $js = (Invoke-WebRequest 'http://127.0.0.1:8765/assets/index-CEFd-v_U.support-beta37.js').Content
    if (!$js.Contains('https://quickconnect.to/viniserveur')) {throw 'Missing diagnostic link'}
    Rename-Item -LiteralPath (Join-Path $drive 'Contrats') -NewName 'Indisponible'
    Invoke-RestMethod "$api/workspace/check" -Method Post | Out-Null
    Wait-ArchiveState $false | Out-Null
    Rename-Item -LiteralPath (Join-Path $drive 'Indisponible') -NewName 'Contrats'
    Invoke-RestMethod "$api/workspace/check" -Method Post | Out-Null
    $restored = Wait-ArchiveState $true
    if ($restored.root -ne $drive -or !(Test-Path $folder)) {throw 'Archive not restored'}
    Write-Host 'PASS: Windows beta 37, Drive path, unavailable archive, recovery and diagnostic link.'
} finally {
    if ($server -and !$server.HasExited) {
        try {
            Invoke-RestMethod "$api/system/quit" -Method Post -ContentType 'application/json' -Body '{"quit":true}' -TimeoutSec 5 | Out-Null
        } catch {}
        if (!$server.WaitForExit(10000)) {Stop-Process -Id $server.Id -Force -ErrorAction SilentlyContinue}
    }
    # This disposable hosted Windows runner opens Edge under the test profile.
    if ($env:GITHUB_ACTIONS -eq 'true' -and $env:RUNNER_ENVIRONMENT -eq 'github-hosted') {
        Get-Process msedge,msedgewebview2 -ErrorAction SilentlyContinue |
            Stop-Process -Force -ErrorAction SilentlyContinue
    }
    for ($attempt=0; $attempt -lt 10 -and (Test-Path $root); $attempt++) {
        Start-Sleep -Seconds 2
        Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path $root) {
        Get-ChildItem -LiteralPath $root -Recurse -File -Force | Select-Object -First 5 -ExpandProperty Name
        throw 'Temporary application profile still exists'
    }
    Write-Host 'PASS: temporary profile removed.'
}
