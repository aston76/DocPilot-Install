# Windows PowerShell 5.1. Scheduled imports only when explicitly enabled.
param([string]$Revision='', [string]$Slot='')
# Python can inherit PowerShell 7 modules. The Windows PowerShell 5.1
# worker needs the built-in modules of its own runtime, only in this process.
if ($MyInvocation.InvocationName -ne '.' -and $PSVersionTable.PSEdition -eq 'Desktop') {
    $env:PSModulePath=[IO.Path]::Combine($PSHOME,'Modules')
}
$script:dpWatch=$null

function Write-PilotEvent {
    param([string]$Kind,[hashtable]$Info=@{})
    if (!$script:dpWatch) {return}
    $Info.kind=$Kind
    $Info.folder=$script:dpWatch.position
    [Console]::WriteLine((ConvertTo-Json -InputObject $Info -Compress -Depth 5))
}

function Assert-PilotRevision {
    if (!$script:dpWatch) {return}
    $sha=[Security.Cryptography.SHA256]::Create()
    try {
        $actual=[BitConverter]::ToString($sha.ComputeHash([IO.File]::ReadAllBytes($script:dpWatch.path))).Replace('-','')
    } finally {$sha.Dispose()}
    if ($actual -ne $script:dpWatch.rev) {
        $script:dpWatch.stopped=$true
        Write-PilotEvent stopped
        throw 'Les réglages ont changé.'
    }
}

function ConvertFrom-DocPilotOutlookConfig {
    param([string]$Json)
    # Windows PowerShell preserves ISO strings. Newer PowerShell can do so
    # explicitly, keeping the UTC spelling stable for the existing cursors.
    $options=@{}
    if ((Get-Command ConvertFrom-Json).Parameters.ContainsKey('DateKind')) {
        $options.DateKind='String'
    }
    $Json | ConvertFrom-Json @options
}

function Invoke-DocPilotOutlookSelection {
    param($Config,[string]$State,[datetime]$UntilUtc=[datetime]::UtcNow)
    $ErrorActionPreference='Stop'
    if ($Config.Enabled -isnot [bool] -or !$Config.Enabled) {return 'Import Outlook désactivé.'}

    # A present but empty or invalid list must never revive an earlier choice.
    if ($null -eq $Config.PSObject.Properties['Folders']) {
        return Invoke-DocPilotOutlookBatch -Config $Config -State $State -UntilUtc $UntilUtc
    }
    if ($Config.Folders -isnot [array] -or $Config.Folders.Count -lt 1) {
        throw 'Choisissez au moins un dossier Outlook.'
    }
    if ($Config.SinceUtc -isnot [string] -or
        $Config.SinceUtc -cnotmatch '\A\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ\z') {
        throw 'Indiquez une date de début UTC avant la relève.'
    }
    $since=[datetime]::Parse($Config.SinceUtc,[Globalization.CultureInfo]::InvariantCulture,
        [Globalization.DateTimeStyles]::RoundtripKind)
    if ($since -ge $UntilUtc) {return 'Pas de nouvelle période à vérifier.'}

    # Keep the shared PDF receipts and the cursor keyed by store, folder and
    # start date. Changes to the order or size of the list never reset a cursor.
    $seen=[Collections.Generic.HashSet[string]]::new([StringComparer]::Ordinal)
    $failed=[Collections.Generic.List[int]]::new()
    $completed=0
    $imported=0
    $known=0
    $position=0
    foreach ($entry in $Config.Folders) {
        $position++
        if ($script:dpWatch) {
            $script:dpWatch.position=$position
            Assert-PilotRevision
            Write-PilotEvent folder
        }
        if ($entry.StoreId -isnot [string] -or $entry.FolderId -isnot [string] -or
            $entry.StoreId -notmatch '\A[0-9a-f]{16,2048}\z' -or
            $entry.FolderId -notmatch '\A[0-9a-f]{16,2048}\z') {
            Write-PilotEvent folderError
            $failed.Add($position)
            continue
        }
        if (!$seen.Add("$($entry.StoreId)/$($entry.FolderId)")) {continue}
        $selection=[pscustomobject]@{
            Enabled=$Config.Enabled
            SinceUtc=$Config.SinceUtc
            StoreId=$entry.StoreId
            FolderId=$entry.FolderId
        }
        try {
            $batch=Invoke-DocPilotOutlookBatch -Config $selection -State $State -UntilUtc $UntilUtc
            $imported+=$batch.Imported
            $known+=$batch.AlreadySeen
            $completed++
        } catch {
            if ($script:dpWatch -and $script:dpWatch.stopped) {throw}
            Write-PilotEvent folderError
            # Keep the next selected folder independent. Neither Outlook IDs
            # nor attachment and service details belong in the public summary.
            $failed.Add($position)
        }
    }
    # Counts refer only to completed folders. A failed folder may have
    # partial receipts, which Import.ps1 checks on the next pass.
    [pscustomobject]@{
        Imported=$imported
        AlreadySeen=$known
        CompletedFolders=$completed
        FailedFolders=$failed.Count
        FailedPositions=$failed.ToArray()
    }
}

# Dot-sourcing exposes the functions for isolated tests without reading config.
if ($MyInvocation.InvocationName -eq '.') {return}
$ErrorActionPreference='Stop'
$configFile=Join-Path $PSScriptRoot 'configuration.json'
$bytes=[IO.File]::ReadAllBytes($configFile)
$config=ConvertFrom-DocPilotOutlookConfig -Json ([Text.Encoding]::UTF8.GetString($bytes).TrimStart([char]0xfeff))
if ($Revision) {
    [Console]::OutputEncoding=[Text.UTF8Encoding]::new($false)
    $script:dpWatch=@{rev=$Revision;path=$configFile;position=0;files=@{};errors=0;stopped=$false}
    $hash=[BitConverter]::ToString([Security.Cryptography.SHA256]::Create().ComputeHash($bytes)).Replace('-','')
    $now=Get-Date
    if ($hash -ne $Revision -or $config.Enabled -ne $true -or
        $Slot -cne $now.ToString('yyyy-MM-ddTHH:mm',[cultureinfo]::InvariantCulture) -or
        $config.Schedule.times -notcontains $Slot.Substring(11) -or
        $config.Schedule.days -notcontains (([int]$now.DayOfWeek+6)%7+1)) {
        Write-PilotEvent stopped
        exit 1
    }
} elseif ($config.Enabled -and $config.Schedule) {
    throw 'Utilisez les horaires de DocPilot.'
}
if ($config.Enabled -isnot [bool] -or !$config.Enabled) {
    Write-Output 'Import Outlook désactivé.'
    return
}
. (Join-Path $PSScriptRoot 'Lecture.ps1')
. (Join-Path $PSScriptRoot 'Import.ps1')
$result=Invoke-DocPilotOutlookSelection -Config $config -State (Join-Path $env:LOCALAPPDATA 'DocPilotOutlook')
if ($script:dpWatch) {
    Write-PilotEvent summary @{count=[int]$result.Imported;known=[int]$result.AlreadySeen;failed=([int]$result.FailedFolders+$script:dpWatch.errors)}
    if ($result.FailedFolders -or $script:dpWatch.errors) {exit 1}
    return
}
$result
if ($result.FailedFolders) {
    throw ("Relève incomplète pour les dossiers n° " + ($result.FailedPositions -join ', ') +
        ". Vérifiez ces dossiers et les imports en attente dans DocPilot. Les compteurs concernent les autres dossiers.")
}
