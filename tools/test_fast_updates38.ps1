param(
    [Parameter(Mandatory=$true)][string]$BaselineArchive,
    [Parameter(Mandatory=$true)][string]$CandidateUpdater
)
# Exercise the real release archives without installing a program or querying GitHub.
$ErrorActionPreference='Stop'
Add-Type -AssemblyName System.IO.Compression.FileSystem
Add-Type -AssemblyName System.IO.Compression
$baseline=(Resolve-Path -LiteralPath $BaselineArchive).Path
$updater=(Resolve-Path -LiteralPath $CandidateUpdater).Path
$build=[IO.Path]::GetDirectoryName($updater)
$deltaName='DocPilot-from-v0.1.0-beta.37.zip'
$deltaPath=Join-Path $build $deltaName
$fullName='DocPilot-Windows-portable.zip'
$version='v0.1.0-beta.38'
$urlPrefix='https://github.com/aston76/DocPilot-Install/releases/download/'+$version+'/'
$assets=@(foreach ($name in @($deltaName,$fullName)) {
    @{name=$name;browser_download_url=$urlPrefix+$name;digest='sha256:'+(Get-FileHash -LiteralPath (Join-Path $build $name)).Hash.ToLowerInvariant()}
})
$release=[pscustomobject]@{tag_name=$version;assets=$assets}
$fixture=Join-Path $env:TEMP ('dp38-'+[guid]::NewGuid().ToString('N'))

function Read-ZipText([string]$archive,[string]$name) {
    $zip=[IO.Compression.ZipFile]::OpenRead($archive)
    try {
        $reader=[IO.StreamReader]::new($zip.GetEntry($name).Open())
        try { return $reader.ReadToEnd() } finally { $reader.Dispose() }
    } finally { $zip.Dispose() }
}

function Read-UpdaterFunctions([string]$source) {
    $tokens=$null;$issues=$null
    $ast=[Management.Automation.Language.Parser]::ParseInput($source,[ref]$tokens,[ref]$issues)
    if ($issues.Count) { throw ('Updater syntax error '+($issues[0].Message)) }
    $nodes=$ast.FindAll({param($element) $element -is [Management.Automation.Language.FunctionDefinitionAst]},$false)
    $functions=@(foreach ($node in $nodes) {
        if ($node.Name -ne 'Download-Archive') { $node.Extent.Text }
    })
    return [scriptblock]::Create(($functions -join [Environment]::NewLine))
}

function Invoke-Measurement([string]$caseName,[string]$source) {
    # Import just the function definitions. Windows, networking and the installer never run.
    $definitions=Read-UpdaterFunctions $source
    . $definitions
    function Download-Archive([string]$url,[string]$destination) {
        if ($url -cne ($urlPrefix+$deltaName)) { throw 'Unexpected asset' }
        [IO.File]::Copy($deltaPath,$destination)
    }
    $script:updateClock=[Diagnostics.Stopwatch]::StartNew()
    $script:updatePhase=''
    $script:phaseAt=0
    $work=Join-Path $fixture $caseName
    [void][IO.Directory]::CreateDirectory($work)
    $statusFile=Join-Path $work 'update-state.json'
    $log=Join-Path $work 'updater.log'
    $form=$null;$Restart=$true;$ShowProgress=$false
    $program=Join-Path $work 'DocPilot'
    if ($caseName -eq 'candidate') { Reset-UpdateProgress }
    $watch=[Diagnostics.Stopwatch]::StartNew()
    Extract-Archive $baseline $program
    $extractMs=$watch.ElapsedMilliseconds
    $files=[IO.Directory]::GetFiles($program,'*',[IO.SearchOption]::AllDirectories).Length
    if ($files -ne 14928) { throw 'Incomplete extraction of baseline archive' }
    if ($caseName -eq 'candidate') { Reset-UpdateProgress }
    $watch.Restart()
    $stage=Join-Path $work 'result'
    $used=Get-VerifiedDelta $release 'v0.1.0-beta.37' $program $work $stage
    $deltaMs=$watch.ElapsedMilliseconds
    if ($used -isnot [bool] -or -not $used -or -not [IO.File]::Exists((Join-Path $stage 'DocPilot.exe'))) {
        if ([IO.File]::Exists($log)) { Write-Host ([IO.File]::ReadAllText($log)) }
        throw ('Healthy delta rejected by '+$caseName)
    }
    if ($caseName -eq 'candidate') {
        $messages=[IO.File]::ReadAllText($log)
        if (-not $messages.Contains('vérifiés par SHA-256') -or $messages.Contains('Vérification classique')) {
            throw 'Accelerated verification did not run'
        }
        $manifest=Read-ZipText $deltaPath 'docpilot-delta.json' | ConvertFrom-Json
        if ($manifest.unchanged.Count -ne 14923) { throw 'Test manifest is unexpectedly small' }
        $last=$manifest.unchanged[-1]
        [IO.File]::AppendAllText((Join-Path $program $last[0]),'changed')
        $scratch=Join-Path $work 'corrupt'
        [void][IO.Directory]::CreateDirectory($scratch)
        $refused=Join-Path $scratch 'result'
        Reset-UpdateProgress
        if ((Get-VerifiedDelta $release 'v0.1.0-beta.37' $program $scratch $refused) -or [IO.Directory]::Exists($refused)) {
            throw 'A corrupted final item must force the full verified package'
        }
        $messages=[IO.File]::ReadAllText($log)
        if (-not $messages.Contains('contrôle des fichiers installés a échoué') -or
                -not $messages.Contains('paquet complet') -or -not $messages.Contains(' ms') -or
                $messages.Contains($work) -or $messages.Contains($last[0])) { throw 'Unexpected fallback diagnostic' }

        $outside=Join-Path $work 'outside.txt'
        $trap=Join-Path $work 'invalid.zip'
        $zip=[IO.Compression.ZipFile]::Open($trap,[IO.Compression.ZipArchiveMode]::Create)
        try { [void]$zip.CreateEntry('../outside.txt') } finally { $zip.Dispose() }
        $rejected=$false
        try { Extract-Archive $trap $scratch } catch { $rejected=$true }
        if (-not $rejected -or [IO.File]::Exists($outside)) { throw 'A path outside the package was accepted' }

        # If compiling the optional helper is unavailable, every hash must still be checked.
        function Initialize-HashBatch { return $false }
        $root=[IO.Path]::GetFullPath($program).TrimEnd('\')+'\'
        $sample=@{unchanged=@(,$manifest.unchanged[0])}
        Confirm-ExistingFiles $root $sample
        $sample.unchanged[0]=$last
        $rejected=$false
        try { Confirm-ExistingFiles $root $sample } catch { $rejected=$true }
        if (-not $rejected) { throw 'Classic checks accepted corrupt contents' }

        if ($source -match 'ProgressBar|Marquee|\$bar\.') { throw 'Indeterminate or duplicate progress control' }
        if ($script:progressKind -ne 'fallback') { throw 'No transition to full recovery' }
        function Assert-Step([string]$phase,[Nullable[int]]$part,[int]$expected,[string]$title) {
            $previous=$script:overall
            Update-Progress $phase 'Technical detail must stay out of the interface' $part
            $state=Get-Content -LiteralPath $statusFile -Raw | ConvertFrom-Json
            if ($state.progress_scope -ne 'overall' -or $state.status -ne $phase -or
                    $state.message -cne $title -or $state.version -ne $version -or
                    $state.percent -ne $expected -or $state.percent -lt $previous -or
                    ($state.percent -ge 100 -and $phase -notin @('complete','current'))) {
                throw "Incorrect $phase percentage or title at $part (expected $expected, got $($state.percent))"
            }
        }
        Reset-UpdateProgress
        Assert-Step checking $null 0 'Recherche de la mise à jour'
        Assert-Step downloading 50 25 'Téléchargement'
        Assert-Step downloading 25 25 'Téléchargement'
        Assert-Step downloading 100 45 'Téléchargement'
        Assert-Step verifying $null 45 'Vérification des fichiers'
        Assert-Step extracting 50 75 'Préparation des fichiers'
        Assert-Step extracting 100 85 'Préparation des fichiers'
        Assert-Step waiting $null 85 'Fin des traitements en cours'
        Assert-Step installing $null 90 'Installation'
        Assert-Step complete 100 100 'Mise à jour terminée'
        Reset-UpdateProgress
        $script:progressKind='delta'
        Assert-Step downloading 100 45 'Téléchargement'
        Assert-Step extracting 100 55 'Préparation des fichiers'
        Assert-Step verifying 50 70 'Vérification des fichiers'
        Assert-Step verifying 100 85 'Vérification des fichiers'
        Assert-Step installing $null 90 'Installation'
        Update-Progress error 'Fermez DocPilot et réessayez.'
        $state=Get-Content -LiteralPath $statusFile -Raw | ConvertFrom-Json
        if ($state.status -ne 'error' -or $state.percent -ne 90 -or $state.message -ne 'Fermez DocPilot et réessayez.' -or
                $state.acknowledged) { throw 'Error state or action was lost' }
        Reset-UpdateProgress
        $script:progressKind='delta'
        Assert-Step checking $null 0 'Recherche de la mise à jour'
        Assert-Step verifying 50 70 'Vérification des fichiers'
        Start-FullRecovery
        Assert-Step downloading $null 70 'Téléchargement'
        Assert-Step downloading 100 81 'Téléchargement'
        Assert-Step verifying 100 86 'Vérification des fichiers'
        Assert-Step extracting 100 92 'Préparation des fichiers'
        Assert-Step waiting $null 93 'Fin des traitements en cours'
        Assert-Step installing $null 95 'Installation'

        # Exercise the actual success branch with an inert window and an inert restart.
        Add-Type -AssemblyName System.Windows.Forms
        $ShowProgress=$true
        $form=[pscustomobject]@{Handle=[IntPtr]::Zero;Visible=$false;Closed=$false}
        $form | Add-Member -MemberType ScriptMethod -Name Close -Value { $this.Closed=$true }
        $label=[pscustomobject]@{Text=''}
        $percentage=[pscustomobject]@{Text=''}
        $button=[pscustomobject]@{Enabled=$false}
        $script:launches=0
        $target=$work
        function Start-Process($FilePath,$WorkingDirectory,$WindowStyle) { $script:launches++ }
        $start=$source.IndexOf("    Update-Progress 'complete'")
        $end=$source.IndexOf("} catch {",$start)
        if ($start -lt 0 -or $end -le $start) { throw 'Missing completion branch' }
        . ([scriptblock]::Create($source.Substring($start,$end-$start)))
        $state=Get-Content -LiteralPath $statusFile -Raw | ConvertFrom-Json
        if ($state.status -ne 'complete' -or $state.percent -ne 100 -or -not $state.acknowledged -or
                $percentage.Text -cne '100 %' -or $label.Text -cne 'Mise à jour terminée' -or
                -not $form.Closed -or $button.Enabled -or $script:launches -ne 1) { throw 'Unattended restart failed' }
        Write-Host "SHA-256 files checked: $($manifest.unchanged.Count). Corruption, fallback, path and restart checks passed."
    }
    [IO.Directory]::Delete($work,$true)
    return [pscustomobject]@{files=$files;extraction=$extractMs;delta=$deltaMs}
}
try {
    [void][IO.Directory]::CreateDirectory($fixture)
    $old=Read-ZipText $baseline 'DocPilot-Update.ps1'
    $new=[IO.File]::ReadAllText($updater)
    if ((Read-ZipText (Join-Path $build $fullName) 'DocPilot-Update.ps1') -cne $new -or
            (Read-ZipText $deltaPath 'DocPilot-Update.ps1') -cne $new) { throw 'Unexpected embedded updater' }
    $before=Invoke-Measurement 'baseline' $old
    $after=Invoke-Measurement 'candidate' $new
    if ($before.files -ne $after.files) { throw 'Extraction file counts differ' }
    Write-Host "Windows PowerShell benchmark ($($after.files) files): extraction $($before.extraction) -> $($after.extraction) ms, delta preparation and SHA-256 $($before.delta) -> $($after.delta) ms."
} finally {
    if ([IO.Directory]::Exists($fixture)) { [IO.Directory]::Delete($fixture,$true) }
}
