function Get-VerifiedDelta($releaseInfo, [string]$installed, [string]$program, [string]$scratch, [string]$files) {
    $name='DocPilot-from-'+$installed+'.zip'
    $delta=@($releaseInfo.assets | Where-Object { $_.name -ceq $name })
    $full=@($releaseInfo.assets | Where-Object { $_.name -ceq 'DocPilot-Windows-portable.zip' })
    if ($delta.Count -ne 1 -or $full.Count -ne 1) { return $false }
    $asset=$delta[0]
    $expectedUrl='https://github.com/aston76/DocPilot-Install/releases/download/'+$releaseInfo.tag_name+'/'+$name
    if ($asset.browser_download_url -cne $expectedUrl -or $asset.digest -cnotmatch '^sha256:[a-f0-9]{64}$' -or $full[0].digest -cnotmatch '^sha256:[a-f0-9]{64}$') { return $false }
    # The installer may need to finish a previous rollback before its base is trustworthy.
    $parent=Split-Path $program -Parent
    foreach ($backup in [IO.Directory]::EnumerateDirectories($parent,'DocPilot-backup-*')) {
        if ([IO.File]::Exists([IO.Path]::Combine($backup,'recovery.json'))) { return $false }
    }
    $package=Join-Path $scratch 'incremental.zip'
    $stage=Join-Path $scratch 'incremental'
    try {
        Update-Progress 'downloading' 'Téléchargement des fichiers modifiés…'
        Download-Archive $asset.browser_download_url $package
        if ((File-Sha256 $package) -cne $asset.digest.Substring(7)) { throw 'Empreinte différentielle invalide' }
        Extract-Archive $package $stage
        $manifestPath=Join-Path $stage 'docpilot-delta.json'
        $manifest=[IO.File]::ReadAllText($manifestPath) | ConvertFrom-Json
        if ($manifest.schema -ne 1 -or $manifest.source -cne $installed -or $manifest.target -cne $releaseInfo.tag_name -or $manifest.full_sha256 -cne $full[0].digest.Substring(7)) { throw 'Manifeste incompatible' }
        $newVersion=[IO.File]::ReadAllText((Join-Path $stage 'version.json')) | ConvertFrom-Json
        if ($newVersion.version -cne $releaseInfo.tag_name) { throw 'Version incompatible' }
        Update-Progress 'verifying' 'Vérification des fichiers déjà installés…'
        $root=[IO.Path]::GetFullPath($program).TrimEnd('\')+'\'
        foreach ($entry in $manifest.unchanged) {
            if ($entry.Count -ne 2 -or $entry[1] -cnotmatch '^[a-f0-9]{64}$') { throw 'Entrée invalide' }
            $local=[IO.Path]::GetFullPath([IO.Path]::Combine($root,$entry[0]))
            if (-not $local.StartsWith($root,[StringComparison]::OrdinalIgnoreCase) -or -not [IO.File]::Exists($local) -or (File-Sha256 $local) -cne $entry[1]) { throw 'Programme local à restaurer' }
        }
        [IO.File]::Delete($manifestPath)
        [IO.Directory]::Move($stage,$files)
        return $true
    } catch {
        Update-Progress 'downloading' 'Passage au paquet complet vérifié…'
        return $false
    }
}
