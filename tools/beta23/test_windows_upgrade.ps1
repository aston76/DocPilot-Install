param(
    [Parameter(Mandatory = $true)][string]$Beta22Archive,
    [Parameter(Mandatory = $true)][string]$CandidateArchive
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
if ($env:GITHUB_ACTIONS -ne 'true' -or -not $env:RUNNER_TEMP -or [Environment]::OSVersion.Platform -ne 'Win32NT') {
    throw 'The upgrade fixture must run on an isolated GitHub Actions Windows runner.'
}

$beta22 = (Resolve-Path -LiteralPath $Beta22Archive).ProviderPath
$candidate = (Resolve-Path -LiteralPath $CandidateArchive).ProviderPath
$beta22Hash = 'f33e75d00715388433adc58cdb5e2c66fad0dc08fffb6057e9a06d42038befff'
if ((Get-FileHash -LiteralPath $beta22 -Algorithm SHA256).Hash -ne $beta22Hash) {
    throw 'Unexpected official beta.22 archive checksum.'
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

$fixture = Join-Path $env:RUNNER_TEMP ('docpilot-beta23-upgrade-' + [Guid]::NewGuid().ToString('N'))
$originalLocalData = $env:LOCALAPPDATA
$originalRoamingData = $env:APPDATA
$env:LOCALAPPDATA = Join-Path $fixture 'local-app-data'
$env:APPDATA = Join-Path $fixture 'roaming-app-data'
$program = Join-Path $env:LOCALAPPDATA 'Programs/DocPilot'
$exe = Join-Path $program 'DocPilot.exe'
$data = Join-Path $env:LOCALAPPDATA 'DocPilot'
$scannerPath = Join-Path $data 'scanner/preferences.json'
$oldSource = Join-Path $fixture 'beta22'
$windowsPowerShell = Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe'
$testPrinter = $null
$addedPrinterDriver = $null
$changedSpoolerStartType = $false
$startedSpooler = $false
$updater = $null

function Get-FixtureProcesses {
    Get-Process -Name DocPilot -ErrorAction SilentlyContinue | Where-Object { $_.Path -eq $exe }
}

function Wait-DocPilotVersion([string]$expected, [switch]$WaitForCurrent) {
    $deadline = (Get-Date).AddSeconds(90)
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
    Expand-Archive -LiteralPath $beta22 -DestinationPath $oldSource
    & $windowsPowerShell -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $oldSource 'Install-DocPilot.ps1')
    if ($LASTEXITCODE -ne 0 -or -not (Test-Path -LiteralPath $exe)) {
        throw 'The official beta.22 installer failed.'
    }

    $oldProcess = Start-Process -FilePath $exe -WorkingDirectory $program -WindowStyle Hidden -PassThru
    $null = $oldProcess.Handle
    $null = Wait-DocPilotVersion 'v0.1.0-beta.22'
    $scannerChoice = 'fixture-beta22-wia-preference'
    $preference = @{action = 'select'; device = $scannerChoice} | ConvertTo-Json -Compress
    $null = Invoke-RestMethod "$api/api/v1/scanner" -Method Post -ContentType 'application/json' -Body $preference -TimeoutSec 10
    $scannerPreferenceHash = (Get-FileHash -LiteralPath $scannerPath -Algorithm SHA256).Hash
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
        throw 'The installed beta.22 updater timed out.'
    }
    if ($updater.ExitCode -ne 0) {
        throw "The installed beta.22 updater failed with exit code $($updater.ExitCode)."
    }
    if (-not $oldProcess.HasExited) {
        throw 'The old DocPilot process is still running after the upgrade.'
    }

    $marker = Get-Content -LiteralPath (Join-Path $program 'version.json') -Raw | ConvertFrom-Json
    $progress = Get-Content -LiteralPath (Join-Path $data 'update-state.json') -Raw | ConvertFrom-Json
    if ($marker.version -ne 'v0.1.0-beta.23' -or $marker.package_sha256 -ne $candidateChecksum -or
        $progress.version -ne $marker.version -or $progress.status -ne 'complete' -or $progress.percent -ne 100 -or $progress.window_handle) {
        throw 'The updater did not record a silent, verified beta.23 installation.'
    }
    $null = Wait-DocPilotVersion 'v0.1.0-beta.23' -WaitForCurrent
    if ((Get-FileHash -LiteralPath $scannerPath -Algorithm SHA256).Hash -ne $scannerPreferenceHash -or
        (Get-Content -LiteralPath $dataSentinel -Raw).Trim() -ne 'keep-local-data' -or
        (Get-Content -LiteralPath $programSentinel -Raw).Trim() -ne 'keep-local-profile') {
        throw 'The upgrade did not preserve scanner preferences and the two local sentinels.'
    }

    $scanner = Invoke-RestMethod "$api/api/v1/scanner" -TimeoutSec 5
    $scannerInventory = Invoke-RestMethod "$api/api/v1/scanner/devices?refresh=true" -TimeoutSec 40
    if (-not $scanner.supported -or $scanner.running -or $scanner.pages -ne 0 -or
        -not $scannerInventory.supported -or $scannerInventory.default_device_id -ne $scannerChoice -or
        -not @($scannerInventory.devices | Where-Object { $_.id -eq $scannerChoice }).Count) {
        throw 'The frozen scanner API did not retain the beta.22 selection.'
    }

    $spooler = Get-Service -Name Spooler
    if ($spooler.Status -ne 'Running') {
        if ($spooler.StartType -eq 'Disabled') {
            Set-Service -Name Spooler -StartupType Manual
            $changedSpoolerStartType = $true
        }
        Start-Service -Name Spooler
        $startedSpooler = $true
    }
    $windowsPrinters = @(Get-CimInstance -ClassName Win32_Printer -OperationTimeoutSec 10)
    if (-not $windowsPrinters.Count) {
        $driver = Get-PrinterDriver | Select-Object -First 1 -ExpandProperty Name
        if (-not $driver) {
            $driver = 'Generic / Text Only'
            Add-PrinterDriver -Name $driver
            $addedPrinterDriver = $driver
        }
        $testPrinter = 'DocPilot fixture ' + [Guid]::NewGuid().ToString('N')
        Add-Printer -Name $testPrinter -DriverName $driver -PortName 'FILE:'
        $windowsPrinters = @(Get-CimInstance -ClassName Win32_Printer -OperationTimeoutSec 10)
    }
    $printInventory = Invoke-RestMethod "$api/api/v1/printers?refresh=true" -TimeoutSec 20
    if (-not $printInventory.supported -or -not $printInventory.detected -or -not @($printInventory.devices).Count) {
        throw "The frozen printer API did not successfully enumerate Windows queues: $($printInventory | ConvertTo-Json -Compress)"
    }
    $expectedPrinter = if ($testPrinter) { $testPrinter } else { $windowsPrinters[0].Name }
    $selected = @($printInventory.devices | Where-Object { $_.name -eq $expectedPrinter }) | Select-Object -First 1
    if (-not $selected.id) {
        throw 'The real Windows printer queue is missing from the DocPilot API.'
    }
    $chosen = Invoke-RestMethod "$api/api/v1/printers" -Method Post -ContentType 'application/json' -Body (@{device = $selected.id} | ConvertTo-Json -Compress) -TimeoutSec 10
    if ($chosen.preferred_device_id -ne $selected.id -or
        (Get-FileHash -LiteralPath $scannerPath -Algorithm SHA256).Hash -ne $scannerPreferenceHash) {
        throw 'Printer selection was not persisted independently of the scanner.'
    }

    $panel = Invoke-WebRequest "$api/assets/index-CEFd-v_U.js" -TimeoutSec 10
    if ($panel.Content -notmatch 'printer-device' -or $panel.Content -notmatch 'scanner-device' -or
        $panel.Content -notmatch '/api/v1/printers') {
        throw 'The installed frontend does not contain both device controls.'
    }
    Stop-DocPilotGracefully
    Write-Output 'PASS: official beta.22 updater installed and restarted beta.23 with local preferences and data preserved. Both native inventory routes and graceful shutdown passed.'
} catch {
    $diagnostics = Join-Path $env:RUNNER_TEMP 'docpilot-beta23-diagnostics'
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
    if ($testPrinter) { Remove-Printer -Name $testPrinter -ErrorAction SilentlyContinue }
    if ($addedPrinterDriver) { Remove-PrinterDriver -Name $addedPrinterDriver -ErrorAction SilentlyContinue }
    if ($startedSpooler) { Stop-Service -Name Spooler -ErrorAction SilentlyContinue }
    if ($changedSpoolerStartType) { Set-Service -Name Spooler -StartupType Disabled -ErrorAction SilentlyContinue }
    $env:LOCALAPPDATA = $originalLocalData
    $env:APPDATA = $originalRoamingData
    if (Test-Path -LiteralPath $fixture) {
        Remove-Item -LiteralPath $fixture -Recurse -Force -ErrorAction SilentlyContinue
    }
}
