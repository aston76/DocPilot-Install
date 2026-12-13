# Only run on disposable Windows hosts. No test uses a customer profile or a live NAS.
param(
    [ValidateSet('0','26','36','37')][int]$From = 0,
    [string]$ExpectedSha,
    [switch]$Published
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
    !$env:RUNNER_TEMP -or !$IsWindows) { throw 'Use an isolated GitHub-hosted Windows runner with pwsh' }
if ((Get-Process DocPilot -ErrorAction SilentlyContinue) -or
    (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)) { throw 'Existing application detected' }
$root = Join-Path $env:RUNNER_TEMP ('DocPilot-archive-' + [guid]::NewGuid().ToString('N'))
$env:LOCALAPPDATA = Join-Path $root 'Local'
$env:APPDATA = Join-Path $root 'Roaming'
$env:USERPROFILE = Join-Path $root 'Profile'
$env:DOCPILOT_SUPPORT_URL = 'disabled'
$env:TEMP = $env:TMP = Join-Path $root 'Temp'
$api = 'http://127.0.0.1:8765/api/v1'
$program = Join-Path $env:LOCALAPPDATA 'Programs/DocPilot'
$data = Join-Path $env:LOCALAPPDATA 'DocPilot'
$drive = Join-Path $env:USERPROFILE 'SynologyDrive/ViniWine Sàrl/Fournisseurs-Créanciers'
$folder = Join-Path $drive 'Factures/Domaine La Colombe/2026'
$catalogue = Join-Path $program 'archive-catalogue.json'
$exe = Join-Path $program 'DocPilot.exe'
$marker = Join-Path $program 'version.json'
$version = 'v0.1.0-beta.38'
$bundle = 'index-CEFd-v_U.support-beta38.js'
$archive = 'DocPilot-Windows-portable.zip'
$baseline = "v0.1.0-beta.$From"
$delta = "DocPilot-from-$baseline.zip"
$observed = @{delta=$false; full=$false}

function Wait-Version([string]$expected, [int]$seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    do {
        if ($Published) {
            foreach ($dir in (Get-ChildItem $env:TEMP -Directory -Filter 'DocPilot-Update-*')) {
                if ([IO.File]::Exists((Join-Path $dir.FullName 'incremental.zip'))) { $observed.delta = $true }
                if ([IO.File]::Exists((Join-Path $dir.FullName $archive))) { $observed.full = $true }
            }
        }
        try {
            $state = Invoke-RestMethod "$api/system/update" -TimeoutSec 2
            if ($state.current -eq $expected) { return }
        } catch {}
        Start-Sleep -Milliseconds 350
    } while ((Get-Date) -lt $deadline)
    throw "Expected $expected. Last version $($state.current), status $($state.status)"
}

function Wait-ArchiveState([bool]$ready) {
    $until = (Get-Date).AddSeconds(75)
    do {
        if ($server.HasExited) { throw 'Application exited' }
        try {
            $state = Invoke-RestMethod "$api/workspace" -TimeoutSec 3
            if ($state.synology -and $state.ready -eq $ready) { return $state }
        } catch {}
        Start-Sleep -Seconds 1
    } while ((Get-Date) -lt $until)
    throw "State unavailable: $($state.state) / $($state.mode)"
}

function Test-Installer {
    $original = Join-Path $PSScriptRoot 'beta28/test_installer_transaction.ps1'
    $test = Join-Path (Resolve-Path 'package').Path 'test_installer_transaction.ps1'
    Copy-Item $original $test
    & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $test
    if ($LASTEXITCODE) { throw 'Installer rollback regression' }
    # Apply the same locks and rollback tests to a full package. Only change the synthetic fixture.
    $source = [IO.File]::ReadAllText($original)
    $setup = @'
    foreach ($dir in $package,$target) {
        New-Item -ItemType Directory -Force -Path (Join-Path $dir 'tools') | Out-Null
        Set-Content (Join-Path $dir 'tools/stable.dat') 'unchanged'
    }
    $stableFile = Join-Path $target 'tools/stable.dat'
    $stableTime = [datetime]::new(2024,5,23,12,0,0,[DateTimeKind]::Utc)
    [IO.File]::SetLastWriteTimeUtc($stableFile,$stableTime)
    Set-Content (Join-Path $target 'tools/changed.dat') 'old-value'
    Set-Content (Join-Path $package 'tools/changed.dat') 'new-value'
'@
    $checks = @'
    Assert ([IO.File]::GetLastWriteTimeUtc($stableFile) -eq $stableTime) 'Identical file was replaced'
    Assert ((Get-Content (Join-Path $target 'tools/changed.dat') -Raw).Trim() -eq 'new-value') 'Same-length modified file was skipped'
'@
    $before = '    # Synthetic package:'
    $after = '    # Acquire a lock after preflight'
    if (!$source.Contains($before) -or !$source.Contains($after)) { throw 'Unknown transaction fixture' }
    $source = $source.Replace($before,$setup+[Environment]::NewLine+$before).Replace($after,$checks+[Environment]::NewLine+$after)
    [IO.File]::WriteAllText($test,$source,[Text.UTF8Encoding]::new($true))
    & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $test
    if ($LASTEXITCODE) { throw 'Full package staging or rollback regression' }
}

function Test-Archive {
    New-Item -ItemType Directory -Path $folder,(Join-Path $drive 'Contrats') -Force | Out-Null
    Test-Installer
    # Offline NTFS metadata + locally readable fixture bytes simulate successful recall, not an actual NAS.
    foreach ($n in 1..17) {
        $sample = Join-Path $folder "synthetic-invoice-$n.txt"
        [IO.File]::WriteAllText($sample,"Facture fictive $n, sans valeur commerciale.")
        [IO.File]::SetAttributes($sample,[IO.FileAttributes]::Offline)
        if (!([IO.File]::GetAttributes($sample) -band [IO.FileAttributes]::Offline)) { throw 'Missing Windows offline attribute' }
    }
    [IO.Compression.ZipFile]::ExtractToDirectory((Resolve-Path "package/$archive").Path,$program)
    @{root=$drive;company='ViniWine Sàrl';entries=@()} | ConvertTo-Json | Set-Content -LiteralPath $catalogue -Encoding utf8
    $server = Start-Process -FilePath $exe -WorkingDirectory $program -PassThru -WindowStyle Hidden
    $state = Wait-ArchiveState $true
    if ($state.root -ne $drive -or $state.mode -notlike 'Synology Drive*') { throw 'Wrong Drive path' }
    if ((Invoke-RestMethod "$api/system/update").current -ne $version) { throw 'Wrong version' }
    $js = (Invoke-WebRequest "http://127.0.0.1:8765/assets/$bundle").Content
    if (!$js.Contains('https://quickconnect.to/viniserveur')) { throw 'Missing diagnostic link' }
    Invoke-RestMethod "$api/local-filing/status" | Out-Null
    $log = Join-Path $data 'archive.log'
    $verified = 'Archive vérifiée.*17 fichiers récupérés'
    $until = (Get-Date).AddSeconds(60)
    while ((Get-Date) -lt $until -and (!(Test-Path $log) -or !(Select-String -Path $log -Pattern $verified -Quiet))) {
        Start-Sleep -Seconds 1
    }
    if (!(Test-Path $log) -or !(Select-String -Path $log -Pattern $verified -Quiet)) { throw 'Archive did not automatically recover all 17 files' }
    if (Select-String -Path $log -Pattern 'synthetic-invoice|La Colombe' -Quiet) { throw 'Archive log contains document details' }
    Rename-Item -LiteralPath (Join-Path $drive 'Contrats') -NewName 'Indisponible'
    Invoke-RestMethod "$api/workspace/check" -Method Post | Out-Null
    Wait-ArchiveState $false | Out-Null
    Rename-Item -LiteralPath (Join-Path $drive 'Indisponible') -NewName 'Contrats'
    Invoke-RestMethod "$api/workspace/check" -Method Post | Out-Null
    $restored = Wait-ArchiveState $true
    if ($restored.root -ne $drive -or !(Test-Path $folder)) { throw 'Archive not restored' }
    Write-Host 'PASS: Windows beta 38, Drive path, log, unavailable archive, recovery and diagnostic link.'
}

function Invoke-CandidateDelta {
    # Keep the installed updater and its checks intact. Supply only the GitHub responses locally.
    $scriptText = [IO.File]::ReadAllText((Join-Path $program 'DocPilot-Update.ps1'))
    $prefix = "https://github.com/aston76/DocPilot-Install/releases/download/$version/"
    $assets = @(foreach ($name in $delta,$archive,"$archive.sha256") {
        @{ name=$name; browser_download_url=$prefix+$name; digest='sha256:'+(Get-FileHash "package/$name").Hash.ToLowerInvariant() }
    })
    $env:DOCPILOT_TEST_RELEASE = @{tag_name=$version; draft=$false; assets=$assets} | ConvertTo-Json -Depth 4 -Compress
    $env:DOCPILOT_TEST_DELTA = (Resolve-Path "package/$delta").Path
    $env:DOCPILOT_TEST_USED = Join-Path $root 'delta-used'
    $request = "Invoke-RestMethod 'https://api.github.com/repos/aston76/DocPilot-Install/releases?per_page=20' -TimeoutSec 20"
    $anchor = 'function Version-Key('
    if (!$scriptText.Contains($request) -or !$scriptText.Contains($anchor)) { throw 'Unknown updater transport' }
    $scriptText = $scriptText.Replace($request,'@(($env:DOCPILOT_TEST_RELEASE | ConvertFrom-Json))')
    $download = @'
function Download-Archive([string]$url,[string]$destination) {
    if (!$url.EndsWith('/'+[IO.Path]::GetFileName($env:DOCPILOT_TEST_DELTA))) { throw 'Unexpected candidate download' }
    [IO.File]::Copy($env:DOCPILOT_TEST_DELTA,$destination)
    [IO.File]::WriteAllText($env:DOCPILOT_TEST_USED,'delta')
}
'@
    $fixture = Join-Path $root 'offline-updater.ps1'
    [IO.File]::WriteAllText($fixture,$scriptText.Replace($anchor,$download+[Environment]::NewLine+$anchor),[Text.UTF8Encoding]::new($true))
    & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $fixture -Mode Update -Restart
    if ($LASTEXITCODE -or !(Test-Path $env:DOCPILOT_TEST_USED)) { throw 'Candidate delta update failed' }
}

function Test-Upgrade {
    if ($ExpectedSha -notmatch '^[a-f0-9]{64}$') { throw 'Expected candidate digest missing' }
    $baseZip = Join-Path $root 'baseline.zip'
    $source = Join-Path $root 'baseline'
    gh release download $baseline -p $archive -O $baseZip
    if ($LASTEXITCODE) { throw 'Baseline download failed' }
    $hashes = @{
        26 = '206ab0b114b2e625b02a801ba7efaff945a48af4f24d6d1707af3b16873075ad'
        36 = 'ec12a3c31c018850e35de74ee5774262c74834ebc6c0cebf9489ef8de286f30c'
        37 = '26acc2a9bedeee122b9f49acbedc794fca9fe818638f75d7afd76819c9410dd5'
    }
    if ((Get-FileHash $baseZip).Hash -ne $hashes[$From]) { throw 'Baseline hash mismatch' }
    Remove-Item Env:GH_TOKEN -ErrorAction SilentlyContinue
    [IO.Compression.ZipFile]::ExtractToDirectory($baseZip,$source)
    & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $source 'Install-DocPilot.ps1')
    if ($LASTEXITCODE -or (Get-Content $marker -Raw | ConvertFrom-Json).version -ne $baseline) { throw 'Baseline installation failed' }
    $sentinel = Join-Path $data 'test-data.txt'
    $profileTest = Join-Path $program 'test-profile.txt'
    'preserved' | Set-Content $sentinel
    'profile' | Set-Content $profileTest
    if (!$Published) {
        # Stay offline so beta 26 cannot migrate to an unrelated public version during setup.
        $env:HTTPS_PROXY = $env:HTTP_PROXY = 'http://127.0.0.1:1'
        $env:NO_PROXY = 'localhost,127.0.0.1'
        $full = (Resolve-Path "package/$archive").Path
        if ((Get-FileHash $full).Hash -ne $ExpectedSha) { throw 'Unexpected candidate' }
    }
    $elapsed = [Diagnostics.Stopwatch]::StartNew()
    $old = Start-Process $exe -WorkingDirectory $program -WindowStyle Hidden -PassThru
    $null = $old.Handle
    if (!$Published) {
        Wait-Version $baseline 100
        if ($From -eq 26) {
            $legacy = Join-Path $env:LOCALAPPDATA 'ViniWine Sàrl/Fournisseurs-Créanciers'
            New-Item -ItemType Directory -Force -Path (Join-Path $legacy 'Factures/QA/2026'),(Join-Path $legacy 'Contrats') | Out-Null
            Invoke-RestMethod "$api/workspace/select" -Method Post -ContentType 'application/json; charset=utf-8' -Body (@{root=$legacy} | ConvertTo-Json) | Out-Null
            Invoke-RestMethod "$api/settings" -Method Put -ContentType 'application/json' -Body '{"auto_classify_enabled":false}' | Out-Null
            $pdf = Join-Path $root 'invoice-fixture.pdf'
            python -c "import sys,pymupdf; d=pymupdf.open(); d.new_page().insert_text((40,60),'Supplier QA SA\nFacture No QA-260038\nDate facture: 01.12.2026\nTotal CHF 321.45'); d.save(sys.argv[1]); d.close()" $pdf
            if ($LASTEXITCODE) { throw 'Synthetic invoice generation failed' }
            $pdfHash = (Get-FileHash $pdf).Hash
            $created = Invoke-RestMethod "$api/documents/upload" -Method Post -Form @{file=(Get-Item $pdf)} -TimeoutSec 100
            if (!$created.id) { throw 'Beta 26 invoice upload failed' }
            $elapsed.Restart()
            & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $program 'DocPilot-Update.ps1') -Mode Install -PortableArchive $full -Restart
            if ($LASTEXITCODE) { throw 'Legacy full update failed' }
        } else {
            $elapsed.Restart()
            Invoke-CandidateDelta
        }
    }
    Wait-Version $version 720
    $elapsed.Stop()
    $seconds = [math]::Round($elapsed.Elapsed.TotalSeconds,1)
    $installed = Get-Content $marker -Raw | ConvertFrom-Json
    if (!$old.HasExited -or $installed.version -ne $version -or $installed.package_sha256 -ne $ExpectedSha) {
        throw 'Unexpected installed version, package digest or old process still running'
    }
    if ((Get-Content $sentinel) -ne 'preserved' -or (Get-Content $profileTest) -ne 'profile') { throw 'Data or profile lost' }
    if ((Invoke-RestMethod "$api/health").status -ne 'ok') { throw 'Unhealthy API' }
    if (!(Invoke-WebRequest 'http://127.0.0.1:8765/').Content.Contains($bundle)) { throw 'Wrong active frontend' }
    if ($Published) {
        if ($From -eq 26 -and (!$observed.full -or $observed.delta)) { throw 'Full update not observed' }
        if ($From -ne 26 -and (!$observed.delta -or $observed.full)) { throw 'Differential update not observed or full fallback' }
    } elseif ($From -eq 26) {
        $url = "$api/documents/$($created.id)"
        $found = Invoke-RestMethod $url
        if ($found.id -ne $created.id -or $found.original_filename -ne 'invoice-fixture.pdf') { throw 'Invoice metadata changed' }
        $restored = Join-Path $root 'restored.pdf'
        Invoke-WebRequest "$url/pdf" -OutFile $restored
        if ((Get-FileHash $restored).Hash -ne $pdfHash) { throw 'Migrated PDF differs' }
        Invoke-RestMethod $url -Method Delete | Out-Null
        if (@((Invoke-RestMethod "$api/documents")).Count) { throw 'Synthetic invoice was not deleted' }
        Write-Host 'PASS: synthetic invoice metadata and PDF preserved, then removed.'
    }
    $mode = if ($Published) { 'Public launch' } else { 'Local candidate' }
    $method = if ($From -eq 26) { 'full' } else { 'differential' }
    $report = "$mode $baseline -> $version ($method) in $seconds s. Restart, API, frontend, profile and package SHA-256 verified."
    Write-Host "PASS: $report"
    $report >> $env:GITHUB_STEP_SUMMARY
}

try {
    New-Item -ItemType Directory -Force -Path $data,$env:TEMP,$env:USERPROFILE,(Join-Path $env:APPDATA 'Microsoft/Windows/Start Menu/Programs') | Out-Null
    if ($From) { Test-Upgrade } else { Test-Archive }
} catch {
    foreach ($name in 'updater.log','update-state.json','installer-error.log','archive.log','runtime.log') {
        $file = Join-Path $data $name
        if (Test-Path $file) { Get-Content $file -Tail 10 }
    }
    throw
} finally {
    try {
        Invoke-RestMethod "$api/system/quit" -Method Post -ContentType 'application/json' -Body '{"quit":true}' -TimeoutSec 5 | Out-Null
    } catch {}
    Start-Sleep -Seconds 2
    Get-Process DocPilot -ErrorAction SilentlyContinue | Where-Object Path -eq $exe | Stop-Process -Force -ErrorAction SilentlyContinue
    # The disposable hosted runner opens Edge using the test profile.
    Get-Process msedge,msedgewebview2 -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    for ($attempt=0; $attempt -lt 10 -and (Test-Path $root); $attempt++) {
        Start-Sleep -Seconds 2
        Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path $root) { throw 'Temporary application profile still exists' }
    Write-Host 'PASS: temporary profile removed.'
}
