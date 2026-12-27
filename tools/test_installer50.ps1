# Run with pwsh on a disposable Windows runner. Never start DocPilot or connect to a NAS.
param([Parameter(Mandatory)][string]$Archive)
$ErrorActionPreference = 'Stop'
$PSNativeCommandUseErrorActionPreference = $false
if (-not $IsWindows -or $env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or -not $env:RUNNER_TEMP) {
    throw 'Use a disposable GitHub-hosted Windows runner.'
}
if (Get-Process DocPilot -ErrorAction SilentlyContinue) { throw 'Existing application detected.' }
$Archive = (Resolve-Path -LiteralPath $Archive).Path
$root = Join-Path $env:RUNNER_TEMP ('DP50-' + [guid]::NewGuid().ToString('N').Substring(0, 10))
$env:DOCPILOT_SUPPORT_URL = 'disabled'
$env:HTTP_PROXY = $env:HTTPS_PROXY = 'http://127.0.0.1:1'
$env:NO_PROXY = 'localhost,127.0.0.1'
$env:USERPROFILE = Join-Path $root 'Profile'
$env:APPDATA = Join-Path $root 'Roaming'
$env:LOCALAPPDATA = Join-Path $root 'Local'
$env:TEMP = $env:TMP = Join-Path $root 'Temp'
$extracted = Join-Path $root 'ZIP extrait'
$nas = Join-Path $root 'NAS test'
$program = Join-Path $env:LOCALAPPDATA 'Programs\DocPilot'
$data = Join-Path $env:LOCALAPPDATA 'DocPilot'
$profileReceipt = Join-Path $data 'profile-receipt.txt'
$marker = Join-Path $program 'version.json'
$launcher = 'Installer-DocPilot.ps1'
$archiveName = 'DocPilot-Windows-portable.zip'

function Invoke-Launcher([string]$Folder, [switch]$ExpectError, [switch]$NasRoot) {
    Push-Location -LiteralPath $Folder
    try {
        if ($NasRoot) {
            $logs = & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File ".\$launcher" -NasRoot 'Local QA' 2>&1
        } else {
            # Run the delivered .cmd, including quoted paths and its final pause.
            $logs = & cmd.exe /d /c 'Installer-DocPilot.cmd <nul' 2>&1
        }
        $code = $LASTEXITCODE
        if (($code -ne 0) -ne [bool]$ExpectError) {
            $logs | ForEach-Object { Write-Host "$_" }
            throw "Unexpected launcher result $code in $Folder"
        }
    } finally { Pop-Location }
}

function Assert-Installed {
    if ((Get-Content $marker -Raw | ConvertFrom-Json).version -ne 'v0.1.0-beta.50') { throw 'Unexpected installed version.' }
    foreach ($file in 'DocPilot.exe','docpilot-files.sha256','web/index.html','web/assets/index-CEFd-v_U.support-beta50.js','DocPilot-Update.ps1') {
        if ((Get-FileHash -LiteralPath (Join-Path $program $file)).Hash -ne (Get-FileHash -LiteralPath (Join-Path $extracted $file)).Hash) {
            throw "Wrong installed file: $file"
        }
    }
    if ((Test-Path (Join-Path $program 'deployment-profile')) -or (Test-Path (Join-Path $program 'private.txt'))) {
        throw 'A private file was copied to the program directory.'
    }
    if ((Get-Content (Join-Path $data 'keep.txt') -Raw) -ne 'keep') { throw 'Data not preserved.' }
    if (Get-Process DocPilot -ErrorAction SilentlyContinue) { throw 'Unexpected application launch.' }
}

try {
    New-Item -ItemType Directory -Force -Path $env:USERPROFILE,$env:TEMP,$data,$nas,(Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs') | Out-Null
    [IO.File]::WriteAllText((Join-Path $data 'keep.txt'), 'keep')
    [IO.Compression.ZipFile]::ExtractToDirectory($Archive, $extracted)
    $manifest = Join-Path $extracted 'docpilot-files.sha256'
    $launchProfile = Join-Path $extracted 'deployment-profile'
    New-Item -ItemType Directory -Path $launchProfile | Out-Null
    [IO.File]::WriteAllText((Join-Path $extracted 'private.txt'), 'private')
    @'
param([string]$NasRoot)
$marker = Join-Path $env:LOCALAPPDATA 'Programs\DocPilot\version.json'
if (-not (Test-Path -LiteralPath $marker)) { throw 'Profile imported before installation.' }
[IO.File]::WriteAllText((Join-Path $env:LOCALAPPDATA 'DocPilot\profile-receipt.txt'), "ok-$NasRoot")
'@ | Set-Content -LiteralPath (Join-Path $launchProfile 'Importer-Profil-DocPilot.ps1') -Encoding ascii

    Move-Item -LiteralPath $manifest -Destination "$manifest.saved"
    Invoke-Launcher $extracted -ExpectError
    Move-Item -LiteralPath "$manifest.saved" -Destination $manifest
    $index = Join-Path $extracted 'web/index.html'
    $original = [IO.File]::ReadAllBytes($index)
    [IO.File]::AppendAllText($index, 'damaged')
    Invoke-Launcher $extracted -ExpectError
    [IO.File]::WriteAllBytes($index, $original)
    if ((Test-Path $marker) -or (Test-Path $profileReceipt)) { throw 'Incomplete package was installed.' }

    New-Item -ItemType Directory -Force -Path $program | Out-Null
    [IO.File]::WriteAllText($marker, '{"version":"v0.1.0-beta.51"}')
    Invoke-Launcher $extracted -ExpectError
    if ((Get-Content $marker -Raw | ConvertFrom-Json).version -ne 'v0.1.0-beta.51' -or (Test-Path $profileReceipt)) { throw 'Downgrade was accepted.' }
    Remove-Item -LiteralPath $marker
    Invoke-Launcher $extracted
    Assert-Installed
    if ((Get-Content $profileReceipt -Raw) -ne 'ok-' -or (Test-Path (Join-Path $data 'updater.log'))) {
        throw 'The extracted launcher did not use the offline installer and optional profile.'
    }
    Write-Host 'PASS extracted .cmd, offline install, profile isolation, corrupt package, missing manifest and downgrade refusal.'

    # Exactly three files, no updater script on the share. The launcher must
    # authenticate the ZIP before loading the copy of the updater inside it.
    Copy-Item -LiteralPath (Join-Path $extracted $launcher) -Destination $nas
    $zip = Join-Path $nas $archiveName
    Copy-Item -LiteralPath $Archive -Destination $zip
    [IO.File]::WriteAllText("$zip.sha256", ('0' * 64))
    Invoke-Launcher $nas -NasRoot -ExpectError
    if ((Get-Content $profileReceipt -Raw) -ne 'ok-') { throw 'Profile changed after invalid NAS digest.' }
    [IO.File]::WriteAllText("$zip.sha256", (Get-FileHash $Archive).Hash + "  $archiveName")
    Copy-Item -LiteralPath $launchProfile -Destination $nas -Recurse
    Invoke-Launcher $nas -NasRoot
    Assert-Installed
    if ((Get-Content $profileReceipt -Raw) -ne 'ok-Local QA') { throw 'Explicit NAS root lost.' }
    if ((Get-Content $marker -Raw | ConvertFrom-Json).package_sha256 -ne (Get-FileHash $Archive).Hash) {
        throw 'NAS installation did not use the supplied archive.'
    }
    Write-Host 'PASS NAS ZIP, digest check, local updater extraction, profile override, installed package hash and data preservation.'
} finally {
    if (Test-Path -LiteralPath $root) { Remove-Item -LiteralPath $root -Recurse -Force }
}
