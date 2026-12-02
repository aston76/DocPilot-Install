# Exercises the actual delta loader without a network request or an installed application.
$ErrorActionPreference = 'Stop'
if ([Environment]::OSVersion.Platform -ne [PlatformID]::Win32NT) {
    throw 'The delta loader uses Windows filesystem semantics. Run this test on Windows.'
}
. (Join-Path $PSScriptRoot 'Get-VerifiedDelta.ps1')
Add-Type -AssemblyName System.IO.Compression.FileSystem
$fixture = Join-Path ([IO.Path]::GetTempPath()) ('docpilot-delta-' + [Guid]::NewGuid().ToString('N'))
$baseline = 'v0.1.0-beta.27'
$targetTag = 'v0.1.0-beta.28'
$deltaName = 'DocPilot-from-' + $baseline + '.zip'
$baseUrl = 'https://github.com/aston76/DocPilot-Install/releases/download/' + $targetTag + '/'
$program = Join-Path $fixture 'existing'
$original = Join-Path $program 'stable.dat'
$marker = Join-Path $program 'version.json'

function File-Sha256([string]$path) {
    return (Get-FileHash -LiteralPath $path -Algorithm SHA256).Hash.ToLowerInvariant()
}
function Update-Progress { }
function Download-Archive([string]$url, [string]$destination) {
    if ($url -cne ($baseUrl + $deltaName)) { throw 'Unexpected network URL' }
    $script:downloads += 1
    [IO.File]::Copy($script:archive, $destination)
}
function Extract-Archive([string]$archive, [string]$destination) {
    $script:extractions += 1
    [IO.Compression.ZipFile]::ExtractToDirectory($archive, $destination)
}

try {
    $null = [IO.Directory]::CreateDirectory($program)
    [IO.File]::WriteAllText($original, 'verified stable sample')
    [IO.File]::WriteAllText($marker, '{"version":"v0.1.0-beta.27"}')
    $fullSource = Join-Path $fixture 'full-source'
    $null = [IO.Directory]::CreateDirectory($fullSource)
    [IO.File]::WriteAllText((Join-Path $fullSource 'version.json'), '{"version":"v0.1.0-beta.28"}')
    [IO.File]::WriteAllText((Join-Path $fullSource 'changed.dat'), 'replacement bytes')
    [IO.File]::Copy($original, (Join-Path $fullSource 'stable.dat'))
    $fullArchive = Join-Path $fixture 'full.zip'
    [IO.Compression.ZipFile]::CreateFromDirectory($fullSource, $fullArchive)
    $fullDigest = File-Sha256 $fullArchive
    $initialDigest = File-Sha256 $original
    $markerDigest = File-Sha256 $marker

    foreach ($scenario in @('valid', 'old_version', 'manifest_version', 'stable_digest', 'package_digest')) {
        $case = Join-Path $fixture $scenario
        $payload = Join-Path $case 'delta-payload'
        $scratch = Join-Path $case 'temp'
        $staged = Join-Path $case 'staged'
        $null = [IO.Directory]::CreateDirectory($payload)
        $null = [IO.Directory]::CreateDirectory($scratch)
        $script:archive = Join-Path $case $deltaName
        $script:extractions = 0
        $script:downloads = 0
        $claimed = $baseline
        $installed = $baseline
        $stableDigest = $initialDigest
        if ($scenario -eq 'old_version') { $installed = 'v0.1.0-beta.26' }
        if ($scenario -eq 'manifest_version') { $claimed = 'v0.1.0-beta.26' }
        if ($scenario -eq 'stable_digest') { $stableDigest = '0' * 64 }
        # Nested pairs in the manifest use the same JSON shape as the Python release builder.
        $manifest = '{"schema":1,"source":"' + $claimed + '","target":"' + $targetTag +
            '","full_sha256":"' + $fullDigest + '","unchanged":[["stable.dat","' + $stableDigest + '"]]}'
        [IO.File]::WriteAllText((Join-Path $payload 'docpilot-delta.json'), $manifest)
        foreach ($name in @('version.json', 'changed.dat')) {
            [IO.File]::Copy((Join-Path $fullSource $name), (Join-Path $payload $name))
        }
        [IO.Compression.ZipFile]::CreateFromDirectory($payload, $script:archive)
        $deltaDigest = File-Sha256 $script:archive
        if ($scenario -eq 'package_digest') { $deltaDigest = '0' * 64 }
        $release = @{tag_name=$targetTag;assets=@(
            @{name=$deltaName; browser_download_url=$baseUrl+$deltaName; digest='sha256:'+$deltaDigest},
            @{name='DocPilot-Windows-portable.zip'; digest='sha256:'+$fullDigest}
        )}
        $accepted = Get-VerifiedDelta $release $installed $program $scratch $staged
        if ($scenario -eq 'valid') {
            if ($accepted -ne $true -or $script:downloads -ne 1 -or $script:extractions -ne 1) {
                throw 'A healthy delta was rejected'
            }
            if ((File-Sha256 (Join-Path $staged 'changed.dat')) -cne (File-Sha256 (Join-Path $fullSource 'changed.dat')) -or
                (Test-Path (Join-Path $staged 'docpilot-delta.json'))) {
                throw 'The accepted stage has the wrong contents'
            }
        } else {
            if ($accepted -ne $false -or (Test-Path $staged)) { throw "Invalid delta staged ($scenario)" }
            if ($scenario -eq 'old_version' -and $script:downloads -ne 0) { throw 'Unnecessary download' }
            if ($scenario -eq 'package_digest' -and $script:extractions -ne 0) { throw 'Unverified ZIP extracted' }
            # The fallback can extract the verified full archive into the same, still-unused stage.
            if ((File-Sha256 $fullArchive) -cne $fullDigest) { throw 'Full archive integrity lost' }
            [IO.Compression.ZipFile]::ExtractToDirectory($fullArchive, $staged)
            if ((File-Sha256 (Join-Path $staged 'stable.dat')) -cne $initialDigest -or
                (File-Sha256 (Join-Path $staged 'changed.dat')) -cne (File-Sha256 (Join-Path $fullSource 'changed.dat'))) {
                throw "Full fallback contents incorrect ($scenario)"
            }
        }
        if ((File-Sha256 $original) -cne $initialDigest -or (File-Sha256 $marker) -cne $markerDigest -or
            @(Get-ChildItem -LiteralPath $program -File).Count -ne 2) {
            throw "Installed files changed during verification ($scenario)"
        }
    }
    Write-Output 'PASS: healthy stage, incompatible versions, unchanged-file mismatch, tampered ZIP, full fallback.'
} finally {
    if ([IO.Directory]::Exists($fixture)) { [IO.Directory]::Delete($fixture, $true) }
}
