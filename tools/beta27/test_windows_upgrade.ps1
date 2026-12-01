param(
    [Parameter(Mandatory = $true)][string]$Beta26Archive,
    [Parameter(Mandatory = $true)][string]$CandidateArchive,
    [switch]$Published
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
if ($env:GITHUB_ACTIONS -ne 'true' -or -not $env:RUNNER_TEMP -or [Environment]::OSVersion.Platform -ne 'Win32NT') {
    throw 'The upgrade fixture must run on an isolated GitHub Actions Windows runner.'
}

$beta26 = (Resolve-Path -LiteralPath $Beta26Archive).ProviderPath
$candidate = (Resolve-Path -LiteralPath $CandidateArchive).ProviderPath
$beta26Hash = '206ab0b114b2e625b02a801ba7efaff945a48af4f24d6d1707af3b16873075ad'
if ((Get-FileHash -LiteralPath $beta26 -Algorithm SHA256).Hash -ne $beta26Hash) {
    throw 'Unexpected official beta.26 archive checksum.'
}
$candidateChecksum = ((Get-Content -LiteralPath ($candidate + '.sha256') -Raw).Trim() -split '\s+')[0]
if ($candidateChecksum -notmatch '^[a-f0-9]{64}$' -or
    (Get-FileHash -LiteralPath $candidate -Algorithm SHA256).Hash -ne $candidateChecksum) {
    throw 'Candidate archive checksum mismatch.'
}

$api = 'http://127.0.0.1:8765'
if (Get-Process -Name DocPilot -ErrorAction SilentlyContinue) {
    throw 'The fixture requires a runner with no DocPilot process.'
}
if (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue) {
    throw 'The fixture requires an unused DocPilot port.'
}

$fixture = Join-Path $env:RUNNER_TEMP ('docpilot-beta27-upgrade-' + [Guid]::NewGuid().ToString('N'))
$originalLocalData = $env:LOCALAPPDATA
$originalRoamingData = $env:APPDATA
$env:LOCALAPPDATA = Join-Path $fixture 'local-app-data'
$env:APPDATA = Join-Path $fixture 'roaming-app-data'
$program = Join-Path $env:LOCALAPPDATA 'Programs/DocPilot'
$exe = Join-Path $program 'DocPilot.exe'
$data = Join-Path $env:LOCALAPPDATA 'DocPilot'
$scannerPath = Join-Path $data 'scanner/preferences.json'
$oldSource = Join-Path $fixture 'beta26'
$windowsPowerShell = Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe'
$updater = $null

function Get-FixtureProcesses {
    Get-Process -Name DocPilot -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe }
}

function Wait-DocPilotVersion([string]$expected, [switch]$WaitForCurrent, [int]$TimeoutSeconds = 90) {
    $deadline = (Get-Date).AddSeconds($TimeoutSeconds)
    $last = $null
    while ((Get-Date) -lt $deadline) {
        try {
            $health = Invoke-RestMethod "$api/api/v1/health" -TimeoutSec 2
            $last = Invoke-RestMethod "$api/api/v1/system/update" -TimeoutSec 2
            if ($health.status -eq 'ok' -and $last.current -eq $expected -and
                (-not $WaitForCurrent -or ($last.status -eq 'current' -and -not $last.available))) {
                return $last
            }
        } catch {
            $last = $_.Exception.Message
        }
        Start-Sleep -Milliseconds 750
    }
    throw "DocPilot did not start on $expected. Last response: $($last | ConvertTo-Json -Compress)"
}

function Stop-DocPilotGracefully {
    $quit = Invoke-RestMethod "$api/api/v1/system/quit" -Method Post -ContentType 'application/json' -Body '{"quit":true}' -TimeoutSec 10
    if ($quit.status -ne 'stopping') {
        throw 'The updated application refused to quit gracefully.'
    }
    $deadline = (Get-Date).AddSeconds(90)
    while ((Get-Date) -lt $deadline) {
        if (-not @(Get-FixtureProcesses).Count) { return }
        Start-Sleep -Milliseconds 750
    }
    throw 'The updated application did not exit after the graceful shutdown request.'
}

try {
    New-Item -ItemType Directory -Force -Path @($fixture, (Join-Path $env:APPDATA 'Microsoft/Windows/Start Menu/Programs')) | Out-Null
    Expand-Archive -LiteralPath $beta26 -DestinationPath $oldSource
    & $windowsPowerShell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $oldSource 'Install-DocPilot.ps1')
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $exe)) {
        throw 'The official beta.26 installer failed.'
    }

    if ($Published) {
        $baseline = Get-Content -LiteralPath (Join-Path $program 'version.json') -Raw | ConvertFrom-Json
        if ($baseline.version -ne 'v0.1.0-beta.26') { throw 'The baseline marker is not beta.26.' }
        New-Item -ItemType Directory -Force -Path $data | Out-Null
        $sentinel = Join-Path $data 'automatic-upgrade-data.txt'
        Set-Content -LiteralPath $sentinel -Value 'preserved-through-startup'
        $starting = Start-Process -FilePath $exe -WorkingDirectory $program -WindowStyle Hidden -PassThru
        $null = $starting.Handle
        $null = Wait-DocPilotVersion 'v0.1.0-beta.27' -TimeoutSeconds 480
        $installed = Get-Content -LiteralPath (Join-Path $program 'version.json') -Raw | ConvertFrom-Json
        if (-not $starting.HasExited -or $installed.version -ne 'v0.1.0-beta.27' -or
            $installed.package_sha256 -ne $candidateChecksum -or
            (Get-Content -LiteralPath $sentinel -Raw).Trim() -ne 'preserved-through-startup') {
            throw 'The public automatic installation did not preserve the expected marker and local data.'
        }
        $html = Invoke-WebRequest "$api/" -UseBasicParsing -TimeoutSec 10
        if (-not $html.Content.Contains('/assets/index-CEFd-v_U.filing-beta27.js')) {
            throw 'The automatically upgraded app is not serving the beta.27 filing asset.'
        }
        Stop-DocPilotGracefully
        Write-Output 'PASS: opening the official beta.26 automatically downloaded the published beta.27, restarted and preserved local data.'
        return
    }
    $oldProcess = Start-Process -FilePath $exe -WorkingDirectory $program -WindowStyle Hidden -PassThru
    $null = $oldProcess.Handle
    $null = Wait-DocPilotVersion 'v0.1.0-beta.26'
    $scannerChoice = 'fixture-beta26-wia-preference'
    $preference = @{action = 'select'; device = $scannerChoice} | ConvertTo-Json -Compress
    $null = Invoke-RestMethod "$api/api/v1/scanner" -Method Post -ContentType 'application/json' -Body $preference -TimeoutSec 10
    $scannerPreferenceHash = (Get-FileHash -LiteralPath $scannerPath -Algorithm SHA256).Hash
    $database = Join-Path $data 'docpilot.db'
    python -c "import sqlite3,sys; db=sqlite3.connect(sys.argv[1]); db.execute('CREATE TABLE upgrade_fixture (value TEXT NOT NULL)'); db.execute('INSERT INTO upgrade_fixture VALUES (?)', ('beta26-data-preserved',)); db.commit()" $database
    if ($LASTEXITCODE -ne 0) { throw 'Could not seed the isolated DocPilot database.' }
    $dataSentinel = Join-Path $data 'peripheral-upgrade-data.txt'
    $programSentinel = Join-Path $program 'peripheral-upgrade-local-profile.txt'
    Set-Content -LiteralPath $dataSentinel -Value 'keep-local-data'
    Set-Content -LiteralPath $programSentinel -Value 'keep-local-profile'

    $oldUpdater = Join-Path $program 'DocPilot-Update.ps1'
    $updaterOut = Join-Path $fixture 'updater-stdout.log'
    $updaterErr = Join-Path $fixture 'updater-stderr.log'
    # The old application stays open. The candidate installer must ask it to shut down.
    $updater = Start-Process -FilePath $windowsPowerShell -ArgumentList @(
        '-STA', '-NoProfile', '-NonInteractive', '-ExecutionPolicy', 'Bypass', '-File', ('"' + $oldUpdater + '"'),
        '-Mode', 'Install', '-PortableArchive', ('"' + $candidate + '"'), '-Restart'
    ) -WorkingDirectory $fixture -WindowStyle Hidden -PassThru -RedirectStandardOutput $updaterOut -RedirectStandardError $updaterErr
    $null = $updater.Handle
    if (-not $updater.WaitForExit(480000)) {
        throw 'The installed beta.26 updater timed out.'
    }
    if ($updater.ExitCode -ne 0) {
        throw "The installed beta.26 updater failed with exit code $($updater.ExitCode)."
    }
    if (-not $oldProcess.HasExited) {
        throw 'The old DocPilot process is still running after the upgrade.'
    }

    $marker = Get-Content -LiteralPath (Join-Path $program 'version.json') -Raw | ConvertFrom-Json
    $progress = Get-Content -LiteralPath (Join-Path $data 'update-state.json') -Raw | ConvertFrom-Json
    if ($marker.version -ne 'v0.1.0-beta.27' -or $marker.package_sha256 -ne $candidateChecksum -or
        $progress.version -ne $marker.version -or $progress.status -ne 'complete' -or $progress.percent -ne 100 -or $progress.window_handle) {
        throw 'The updater did not record a silent, verified beta.27 installation.'
    }
    $null = Wait-DocPilotVersion 'v0.1.0-beta.27' -WaitForCurrent
    if ((Get-FileHash -LiteralPath $scannerPath -Algorithm SHA256).Hash -ne $scannerPreferenceHash -or
        (Get-Content -LiteralPath $dataSentinel -Raw).Trim() -ne 'keep-local-data' -or
        (Get-Content -LiteralPath $programSentinel -Raw).Trim() -ne 'keep-local-profile') {
        throw 'The upgrade did not preserve scanner preferences and the two local sentinels.'
    }

    $verifiedDatabase = python -c "import sqlite3,sys; db=sqlite3.connect(sys.argv[1]); print(db.execute('SELECT value FROM upgrade_fixture').fetchone()[0])" $database
    if ($LASTEXITCODE -ne 0 -or $verifiedDatabase -ne 'beta26-data-preserved') { throw 'The upgrade did not preserve the synthetic database row.' }

    $scanner = Invoke-RestMethod "$api/api/v1/scanner" -TimeoutSec 5
    if (-not $scanner.supported -or $scanner.running -or $scanner.pages -ne 0) {
        throw 'The updated scanner endpoint did not return its idle state.'
    }

    $html = Invoke-WebRequest "$api/" -UseBasicParsing -TimeoutSec 10
    $asset = '/assets/index-CEFd-v_U.filing-beta27.js'
    if (-not $html.Content.Contains($asset)) { throw 'The upgraded page is not using the new asset.' }
    $panel = Invoke-WebRequest "$api$asset" -UseBasicParsing -TimeoutSec 10
    if ($panel.Content -notmatch 'import\.drop' -or $panel.Content -notmatch 'filing\.proposal' -or
        $panel.Content -notmatch 'archiveDuplicateConfirmed') {
        throw 'The upgraded page is missing the import and filing fixes.'
    }
    Stop-DocPilotGracefully
    Write-Output 'PASS: official beta.26 updater installed and restarted beta.27 with local preferences and data preserved. The served patch and graceful shutdown passed.'
} catch {
    $diagnostics = Join-Path $env:RUNNER_TEMP 'docpilot-beta27-diagnostics'
    New-Item -ItemType Directory -Force -Path $diagnostics | Out-Null
    foreach ($log in @(
        (Join-Path $fixture 'updater-stdout.log'), (Join-Path $fixture 'updater-stderr.log'),
        (Join-Path $data 'updater.log'), (Join-Path $data 'installer-error.log'),
        (Join-Path $data 'installer-output.log'), (Join-Path $data 'update-state.json'),
        (Join-Path $data 'startup.log'), (Join-Path $data 'runtime.log')
    )) {
        if (Test-Path -LiteralPath $log) {
            Copy-Item -LiteralPath $log -Destination $diagnostics -Force
            Write-Output "Diagnostics: $log"
            Get-Content -LiteralPath $log -Tail 60
        }
    }
    throw
} finally {
    if ($updater -and -not $updater.HasExited) { $updater.Kill() }
    Get-FixtureProcesses | Stop-Process -Force -ErrorAction SilentlyContinue

    $env:LOCALAPPDATA = $originalLocalData
    $env:APPDATA = $originalRoamingData
    if (Test-Path -LiteralPath $fixture) {
        Remove-Item -LiteralPath $fixture -Recurse -Force -ErrorAction SilentlyContinue
    }
}
