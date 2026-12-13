    # An old updater can supply the entire package even when only a handful of
    # files changed. Keep the transaction, rollback and lock checks on all writes.
    $fullPackage = [IO.Directory]::Exists((Join-Path $source 'tools'))
    if ($fullPackage -and [IO.File]::Exists($installedExe)) {
        $staged = 0
        $unchanged = 0
        $prefix = [IO.Path]::GetFullPath($source).TrimEnd('\') + '\'
        $sha = [Security.Cryptography.SHA256]::Create()
        try {
            foreach ($file in [IO.Directory]::EnumerateFiles($prefix, '*', [IO.SearchOption]::AllDirectories)) {
                $relative = $file.Substring($prefix.Length)
                if ($relative -eq 'Install-DocPilot.ps1') {continue}
                $installed = [IO.Path]::Combine($target, $relative)
                if ($relative -notin @('DocPilot.exe','version.json','web\index.html') -and
                    [IO.File]::Exists($installed) -and
                    ([IO.FileInfo]::new($installed)).Length -eq ([IO.FileInfo]::new($file)).Length) {
                    $inputFile = [IO.File]::OpenRead($file)
                    try {$expectedHash = [Convert]::ToBase64String($sha.ComputeHash($inputFile))}
                    finally {$inputFile.Dispose()}
                    $existing = [IO.File]::OpenRead($installed)
                    try {$actualHash = [Convert]::ToBase64String($sha.ComputeHash($existing))}
                    finally {$existing.Dispose()}
                    if ($expectedHash -ceq $actualHash) {
                        $unchanged++
                        continue
                    }
                }
                $stagedFile = [IO.Path]::Combine($stage, $relative)
                [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($stagedFile))
                [IO.File]::Copy($file, $stagedFile, $false)
                $staged++
            }
        } finally {$sha.Dispose()}
        Write-Host "Fichiers identiques vérifiés et conservés · $unchanged. Fichiers à installer · $staged."
    } else {
        Get-ChildItem -LiteralPath $source -Force | Where-Object {$_.Name -ne 'Install-DocPilot.ps1'} | ForEach-Object {
            Copy-Item -LiteralPath $_.FullName -Destination $stage -Recurse -Force
        }
    }
