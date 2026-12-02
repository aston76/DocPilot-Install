param([string]$BaseZip,[string]$Output,[switch]$Published)
$ErrorActionPreference='Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or -not $env:RUNNER_TEMP -or [Environment]::OSVersion.Platform -ne 'Win32NT') { throw 'Isolated Windows runner required.' }
$base=(Resolve-Path $BaseZip).Path
$build=(Resolve-Path $Output).Path
$fixture=Join-Path $env:RUNNER_TEMP ('DocPilot-support-'+[Guid]::NewGuid().ToString('N'))
$env:LOCALAPPDATA=Join-Path $fixture 'local'
$env:APPDATA=Join-Path $fixture 'roaming'
$env:DOCPILOT_SUPPORT_URL='disabled'
$api='http://127.0.0.1:8765/api/v1'
$program=Join-Path $env:LOCALAPPDATA 'Programs/DocPilot'
$old=Join-Path $fixture 'base'
$exe=Join-Path $program 'DocPilot.exe'
$data=Join-Path $env:LOCALAPPDATA 'DocPilot'
$winps=Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe'
function Wait-Version([string]$version,[int]$seconds) {
    $deadline=(Get-Date).AddSeconds($seconds)
    do {
        try {
            if ((Invoke-RestMethod "$api/system/update" -TimeoutSec 2).current -eq $version) { return }
        } catch {}
        Start-Sleep -Milliseconds 500
    } while ((Get-Date) -lt $deadline)
    throw "Windows application did not start on $version"
}
if (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue) { throw 'Unexpected listener' }
try {
    New-Item -ItemType Directory -Force -Path $fixture,$data | Out-Null
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    [IO.Compression.ZipFile]::ExtractToDirectory($base,$old)
    & $winps -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $old 'Install-DocPilot.ps1')
    if ($LASTEXITCODE -ne 0) { throw 'Installation of baseline failed' }
    Set-Content (Join-Path $data 'support-test.txt') 'preserve'
    $process=Start-Process $exe -WorkingDirectory $program -WindowStyle Hidden -PassThru
    if (-not $Published) {
        Wait-Version 'v0.1.0-beta.27' 90
        # Use the normal release-selection, patch, installer and restart path. Redirect only its network reads to the published-format fixture.
        $deltaName='DocPilot-from-v0.1.0-beta.27.zip'
        $baseUrl='https://github.com/aston76/DocPilot-Install/releases/download/v0.1.0-beta.28/'
        $assets=@(foreach($name in @($deltaName,'DocPilot-Windows-portable.zip','DocPilot-Windows-portable.zip.sha256')){
            @{name=$name;browser_download_url=$baseUrl+$name;digest='sha256:'+(Get-FileHash (Join-Path $build $name)).Hash.ToLowerInvariant()}
        })
        $env:DOCPILOT_TEST_RELEASE=(@{tag_name='v0.1.0-beta.28';draft=$false;assets=$assets} | ConvertTo-Json -Depth 4 -Compress)
        $env:DOCPILOT_TEST_PATCH=Join-Path $build $deltaName
        $env:DOCPILOT_TEST_USED=Join-Path $fixture 'delta-used'
        $updater=[IO.File]::ReadAllText((Join-Path $build 'DocPilot-Update.ps1'))
        $needle="Invoke-RestMethod 'https://api.github.com/repos/aston76/DocPilot-Install/releases?per_page=20' -TimeoutSec 20"
        if (-not $updater.Contains($needle)) { throw 'Unsupported metadata transport' }
        $updater=$updater.Replace($needle,'@(($env:DOCPILOT_TEST_RELEASE | ConvertFrom-Json))')
        $transport=@'
function Download-Archive([string]$url,[string]$destination) {
    if (-not $url.EndsWith('/DocPilot-from-v0.1.0-beta.27.zip')) { throw 'Unexpected full download' }
    [IO.File]::Copy($env:DOCPILOT_TEST_PATCH,$destination)
    [IO.File]::WriteAllText($env:DOCPILOT_TEST_USED,'delta')
}
'@
        $updater=$updater.Replace('function Version-Key(', $transport + [Environment]::NewLine + 'function Version-Key(')
        $fixtureScript=Join-Path $fixture 'update.ps1'
        [IO.File]::WriteAllText($fixtureScript,$updater,(New-Object Text.UTF8Encoding($true)))
        & $winps -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $fixtureScript -Mode Update -Restart
        if ($LASTEXITCODE -ne 0 -or -not (Test-Path $env:DOCPILOT_TEST_USED)) { throw 'Incremental update failed' }
    }
    Wait-Version 'v0.1.0-beta.28' 480
    if ((Get-Content (Join-Path $data 'support-test.txt') -Raw).Trim() -ne 'preserve') { throw 'Data not preserved' }
    $full=(Get-FileHash (Join-Path $build 'DocPilot-Windows-portable.zip')).Hash.ToLowerInvariant()
    if ((Get-Content (Join-Path $program 'version.json') -Raw|ConvertFrom-Json).package_sha256 -ne $full) { throw 'Invalid full package marker' }
    $html=(Invoke-WebRequest 'http://127.0.0.1:8765/' -UseBasicParsing).Content
    if ($html -notmatch 'support-beta28.js') { throw 'Old frontend after upgrade' }
    $gate=Invoke-RestMethod "$api/system/action-update" -Method Post -ContentType 'application/json' -Body '{}'
    if ($gate.current -ne 'v0.1.0-beta.28' -or $gate.required) { throw 'Action version guard unavailable in the packaged app' }
    $r=Invoke-RestMethod "$api/support/events" -Method Post -ContentType 'application/json' -Body '{"event":"support.manual","source":"manual","stage":"support","code":"user_report"}'
    if ($r.reference -notmatch '^DP-[A-F0-9]{12}$' -or $r.delivered) { throw 'Local report did not queue' }
    $status=Invoke-RestMethod "$api/support/status?reference=$($r.reference)"
    if ($status.reference -ne $r.reference -or $status.resolved) { throw 'Support correlation failed' }
    $resolved=Invoke-RestMethod "$api/support/resolve" -Method Post -ContentType 'application/json' -Body (@{reference=$r.reference}|ConvertTo-Json -Compress)
    if (-not (Invoke-RestMethod "$api/support/status?reference=$($r.reference)").resolved) { throw 'Retest not recorded' }
    Write-Output "PASS: update, canonical marker, data, support queue and retest. Public upgrade: $Published"
} catch {
    Write-Output 'Windows test failure: inspecting the isolated installation'
    foreach ($name in @('update-state.json','installer-error.log','updater.log','startup.log','runtime.log')) {
        $file=Join-Path $data $name
        if (Test-Path -LiteralPath $file) { Write-Output $name; Get-Content -LiteralPath $file -Tail 12 }
    }
    $clientProcesses=@(Get-Process -Name DocPilot -ErrorAction SilentlyContinue)
    foreach($child in $clientProcesses){ Write-Output "DocPilot PID $($child.Id), target matches: $($child.Path -eq $exe)" }
    throw
} finally {
    try { $null=Invoke-RestMethod "$api/system/quit" -Method Post -ContentType 'application/json' -Body '{"quit":true}' -TimeoutSec 5 } catch {}
    Start-Sleep -Seconds 2
    Get-Process -Name DocPilot -ErrorAction SilentlyContinue | Where-Object {$_.Path -eq $exe} | Stop-Process -Force
}
