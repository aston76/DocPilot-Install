param([string]$NasRoot)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'

function Get-DocPilotHash([string]$Path) {
    $stream = [IO.File]::OpenRead($Path)
    $algorithm = [Security.Cryptography.SHA256]::Create()
    try { return [BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-', '').ToLowerInvariant() }
    finally { $stream.Dispose(); $algorithm.Dispose() }
}

function Get-DocPilotVersion([string]$Marker) {
    $tag = ([IO.File]::ReadAllText($Marker) | ConvertFrom-Json).version
    if ($tag -notmatch '^v?(\d+)\.(\d+)\.(\d+)(?:-beta\.(\d+))?$') { throw 'Version DocPilot invalide.' }
    $revision = if ($Matches[4]) { [int]$Matches[4] } else { [int]::MaxValue }
    return [version]::new([int]$Matches[1], [int]$Matches[2], [int]$Matches[3], $revision)
}

function Install-ExtractedDocPilot([string]$Manifest, [string]$Stage, [string]$Target) {
    if (-not [IO.File]::Exists($Manifest)) { throw 'Manifeste absent. Extrayez le ZIP complet dans un dossier vide.' }
    # The inner installer copies its entire source. Only stage verified files,
    # never an adjacent private deployment profile or unrelated documents.
    $stagedManifest = Join-Path $Stage 'docpilot-files.sha256'
    [IO.File]::Copy($Manifest, $stagedManifest, $false)
    $files = @{}
    foreach ($line in [IO.File]::ReadLines($stagedManifest)) {
        if ($line -cnotmatch '^([0-9a-fA-F]{64})  (.+)$') { throw 'Manifeste DocPilot invalide.' }
        $hash = $Matches[1]
        $name = $Matches[2]
        if ($name -match '[\\:*?"<>|\x00-\x1f]|^/|//|[. ](/|$)' -or $files.ContainsKey($name) -or
            $name -eq 'docpilot-files.sha256' -or $name -like 'deployment-profile/*') {
            throw 'Chemin invalide dans le manifeste DocPilot.'
        }
        $files[$name] = $hash
    }
    foreach ($name in 'DocPilot.exe','Install-DocPilot.ps1','DocPilot-Update.ps1','version.json','web/index.html','_internal/python312.dll','tools/LibreOffice/program/soffice.exe') {
        if (-not $files.ContainsKey($name)) { throw "Manifeste incomplet : $name" }
    }
    $current = Join-Path $Target 'version.json'
    $candidate = Join-Path $PSScriptRoot 'version.json'
    if ((Get-DocPilotHash $candidate) -ne $files['version.json']) { throw 'Version du paquet endommagee.' }
    if ([IO.File]::Exists($current) -and (Get-DocPilotVersion $candidate) -lt (Get-DocPilotVersion $current)) {
        throw 'Ce paquet est plus ancien que la version installee.'
    }
    Write-Host 'Verification des fichiers DocPilot extraits...'
    foreach ($name in $files.Keys) {
        $source = [IO.Path]::Combine($PSScriptRoot, $name)
        $copy = [IO.Path]::Combine($Stage, $name)
        [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($copy))
        [IO.File]::Copy($source, $copy, $false)
        if ((Get-DocPilotHash $copy) -ne $files[$name]) { throw "Fichier DocPilot endommage : $name" }
    }
    $html = [IO.File]::ReadAllText((Join-Path $Stage 'web\index.html'))
    if ($html -notmatch 'src="/(assets/[^"]+\.js)"' -or -not $files.ContainsKey('web/' + $Matches[1])) {
        throw 'Interface DocPilot incomplete.'
    }
    # Preserve the packaged installer's lock, rollback and graceful close.
    & (Join-Path $Stage 'Install-DocPilot.ps1')
}

function Export-DocPilotUpdater([string]$Archive, [string]$Destination) {
    # Keep the same file open from digest verification through extraction.
    $expected = ([IO.File]::ReadAllText($Archive + '.sha256').Trim() -split '\s+')[0]
    Add-Type -AssemblyName System.IO.Compression
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $stream = [IO.File]::OpenRead($Archive)
    try {
        $algorithm = [Security.Cryptography.SHA256]::Create()
        try { $actual = [BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-', '') }
        finally { $algorithm.Dispose() }
        if ($expected -notmatch '^[0-9a-f]{64}$' -or $actual -ne $expected) {
            throw 'Empreinte SHA-256 incorrecte. Installation interrompue.'
        }
        $stream.Position = 0
        $zip = [IO.Compression.ZipArchive]::new($stream, [IO.Compression.ZipArchiveMode]::Read)
        try {
            $entry = $zip.GetEntry('DocPilot-Update.ps1')
            if (-not $entry) { throw 'Programme de mise a jour absent du ZIP.' }
            [IO.Compression.ZipFileExtensions]::ExtractToFile($entry, $Destination)
        } finally { $zip.Dispose() }
    } finally { $stream.Dispose() }
}

$portable = Join-Path $PSScriptRoot 'DocPilot-Windows-portable.zip'
$manifest = Join-Path $PSScriptRoot 'docpilot-files.sha256'
$target = Join-Path $env:LOCALAPPDATA 'Programs\DocPilot'
$hasArchive = [IO.File]::Exists($portable)
$extracted = $PSScriptRoot -ne $target -and ([IO.File]::Exists($manifest) -or
    [IO.File]::Exists((Join-Path $PSScriptRoot 'DocPilot.exe')) -or [IO.File]::Exists((Join-Path $PSScriptRoot 'version.json')))
$tempFolder = Join-Path $env:TEMP ('DP-' + [guid]::NewGuid().ToString('N'))
try {
    if ($extracted -and -not $hasArchive) {
        $mutex = [Threading.Mutex]::new($false, 'Local\DocPilotUpdate')
        $held = $false
        try {
            $held = $mutex.WaitOne(0)
            if (-not $held) { throw 'Une mise a jour est deja en cours.' }
            New-Item -ItemType Directory -Path $tempFolder | Out-Null
            Install-ExtractedDocPilot $manifest $tempFolder $target
        } finally {
            if ($held) { $mutex.ReleaseMutex() }
            $mutex.Dispose()
        }
    } else {
        $updater = Join-Path $PSScriptRoot 'DocPilot-Update.ps1'
        if (-not [IO.File]::Exists($updater)) {
            New-Item -ItemType Directory -Path $tempFolder | Out-Null
            $updater = Join-Path $tempFolder 'DocPilot-Update.ps1'
            if ($hasArchive) { Export-DocPilotUpdater $portable $updater }
            else {
                Invoke-WebRequest 'https://raw.githubusercontent.com/aston76/DocPilot-Install/main/DocPilot-Update.ps1' -UseBasicParsing -OutFile $updater -TimeoutSec 30
            }
        }
        if ($hasArchive) { & $updater -Mode Install -PortableArchive $portable }
        else { & $updater -Mode Install }
    }
} finally {
    if ([IO.Directory]::Exists($tempFolder)) { Remove-Item -LiteralPath $tempFolder -Recurse -Force -ErrorAction SilentlyContinue }
}
$profileScript = Join-Path $PSScriptRoot 'deployment-profile\Importer-Profil-DocPilot.ps1'
if ([IO.File]::Exists($profileScript)) {
    if ($NasRoot) { & $profileScript -NasRoot $NasRoot } else { & $profileScript }
}
Write-Host 'Installation terminee. Lancez DocPilot depuis le Bureau.'
