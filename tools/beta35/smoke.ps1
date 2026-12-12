# Disposable GitHub-hosted Windows worker only. No import, real invoice or NAS needed.
$ErrorActionPreference='Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or !$env:RUNNER_TEMP) {throw 'Run only in CI'}
if (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue) {throw 'Unexpected local server'}
$sandbox=Join-Path $env:RUNNER_TEMP ('DocPilot-'+[guid]::NewGuid().ToString('N'))
$env:LOCALAPPDATA=Join-Path $sandbox 'local'
$env:APPDATA=Join-Path $sandbox 'roaming'
$env:DOCPILOT_SUPPORT_URL='disabled'
$program=Join-Path $env:LOCALAPPDATA 'Programs/DocPilot'
[void][IO.Directory]::CreateDirectory($env:APPDATA)
[IO.Compression.ZipFile]::ExtractToDirectory((Resolve-Path 'package35/DocPilot-Windows-portable.zip').Path,$program)
$base='http://127.0.0.1:8765'
$exe=Join-Path $program 'DocPilot.exe'
$server=Start-Process -FilePath $exe -WorkingDirectory $program -WindowStyle Hidden -PassThru
try {
    $deadline=(Get-Date).AddSeconds(100)
    do {
        try {$v=Invoke-RestMethod "$base/api/v1/system/update" -TimeoutSec 5} catch {Start-Sleep -Seconds 2}
        if ($server.HasExited) {throw 'DocPilot exited unexpectedly'}
    } until ($v.current -or (Get-Date) -gt $deadline)
    if ($v.current -ne 'v0.1.0-beta.35') {throw 'Incorrect running version'}
    $mode=Invoke-RestMethod "$base/api/v1/local-filing/status"
    if ($mode.interrupted -isnot [bool] -or $mode.configured -isnot [bool]) {throw 'Invalid local status'}
    $html=(Invoke-WebRequest $base -UseBasicParsing).Content
    $asset='index-CEFd-v_U.support-beta35.js'
    if (!$html.Contains($asset)) {throw 'Incorrect UI'}
    $served=Join-Path $sandbox 'served.js'
    Invoke-WebRequest "$base/assets/$asset" -OutFile $served
    if ((Get-FileHash $served).Hash -ne (Get-FileHash "package35/$asset").Hash) {throw 'Different UI served'}
    Write-Host 'Windows application, version, local status and web bundle verified.'
} finally {
    if (!$server.HasExited) {
        Invoke-RestMethod "$base/api/v1/system/quit" -Method Post -ContentType 'application/json' -Body '{"quit":true}' -TimeoutSec 10 | Out-Null
        if (!$server.WaitForExit(30000)) {throw 'Application did not quit'}
    }
}
