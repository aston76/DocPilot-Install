# Mock Outlook and the upload endpoint. No COM, no mailboxes or network.
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'Outlook.ps1')
. (Join-Path $PSScriptRoot 'Lecture.ps1')
. (Join-Path $PSScriptRoot 'Import.ps1')
function Assert-ImportTest([bool]$Ok,[string]$What) {if (!$Ok) {throw $What}}
$cfg=[pscustomobject]@{Enabled=$false;StoreId=('A'*50);FolderId=('B'*50);SinceUtc='2026-12-14T10:00:00Z'}
$limit=([datetime]'2026-12-15T10:00:00Z').ToUniversalTime()
$root=[IO.Path]::GetFullPath([IO.Path]::GetTempPath())
$state=[IO.Path]::Combine($root,('DocPilotTest-'+[guid]::NewGuid().ToString('N')))
$script:sent=0
$script:fail=$false
$script:reads=0
function Assert-DocPilotLocalService {}
function Test-PilotArchived {return $false}
function Send-DocPilotLocalPdf {
    param([byte[]]$Bytes)
    Assert-ImportTest ([Text.Encoding]::ASCII.GetString($Bytes).StartsWith('%PDF-1.7')) 'PDF attendu'
    $script:sent++
    if ($script:fail) {throw 'Coupure simulée'}
    if ($script:dpWatch) {
        $script:dpWatch.receipt=[pscustomobject]@{id=$script:sent;status='TO_VALIDATE';confidence=@{naming_review=@{method='verify_amount'}}}
    }
    return [int]$script:sent
}
function New-SampleMessage([int]$Hours,[string]$Body,[string]$Ext='pdf') {
    $props=[pscustomobject]@{}
    $props | Add-Member ScriptMethod GetProperty {param($Tag) return $null}
    $part=[pscustomobject]@{Index=1;Type=1;FileName="Facture.$Ext";PropertyAccessor=$props;Raw=$Body}
    $part | Add-Member ScriptMethod SaveAsFile {param($Path) [IO.File]::WriteAllText($Path,$this.Raw,[Text.Encoding]::ASCII)}
    [pscustomobject]@{Sent=$true;Class=43;Parent=$selected;EntryID=[guid]::NewGuid().ToString('N');ReceivedTime=$limit.AddHours($Hours);Attachments=@($part)}
}
$items=[pscustomobject]@{}
$items | Add-Member ScriptMethod Restrict {param($filter) return $script:mails}
$selected=[pscustomobject]@{Name='Factures';StoreID=$cfg.StoreId;EntryID=$cfg.FolderId;DefaultItemType=0;Folders=@();Items=$items}
$store=[pscustomobject]@{StoreID=$cfg.StoreId;Inbox=[pscustomobject]@{StoreID=$cfg.StoreId;Folders=@($selected)}}
$store | Add-Member NoteProperty DisplayName 'Essai'
$store.Inbox | Add-Member NoteProperty EntryID ('C'*50)
$store.Inbox | Add-Member NoteProperty Name 'Réception'
$store.Inbox | Add-Member NoteProperty DefaultItemType 0
$props=[pscustomobject]@{}
$props | Add-Member ScriptMethod GetProperty {param($Tag) return $null}
$selected | Add-Member NoteProperty PropertyAccessor $props
$store.Inbox | Add-Member NoteProperty PropertyAccessor $props
$store | Add-Member ScriptMethod GetDefaultFolder {param($id) if($id -eq 6){return $this.Inbox}}
$store | Add-Member ScriptMethod GetRootFolder {return [pscustomobject]@{EntryID=('D'*50);StoreID=$this.StoreID;Folders=@($this.Inbox)}}
function Get-DocPilotOutlookNamespace {
    $script:reads++
    return [pscustomobject]@{Stores=@($store)}
}
try {
    $null=Invoke-DocPilotOutlookBatch $cfg $state $limit
    Assert-ImportTest ($script:reads -eq 0 -and !(Test-Path -LiteralPath $state)) 'Désactivation sans effet de bord'
    $cfg.Enabled=$true
    $script:mails=@(
        (New-SampleMessage -1 '%PDF-1.7 Test ABC')
        (New-SampleMessage -3 '%PDF-1.7 Test ABC')
        (New-SampleMessage -2 '%PDF-1.7 Test XYZ')
        (New-SampleMessage -25 '%PDF-1.7 ancien')
        (New-SampleMessage 0 '%PDF-1.7 futur')
        (New-SampleMessage -1 'faux pdf')
        (New-SampleMessage -1 '%PDF-1.7 autre format' 'zip')
    )
    $first=Invoke-DocPilotOutlookBatch $cfg $state $limit
    Assert-ImportTest ($first.Imported -eq 2 -and $first.AlreadySeen -eq 1 -and $script:sent -eq 2) 'Deux imports pour trois PDF'
    $second=Invoke-DocPilotOutlookBatch $cfg $state $limit
    Assert-ImportTest ($second.Imported -eq 0 -and $second.AlreadySeen -eq 3 -and $script:sent -eq 2) 'Rejeu sans doublon'
    $script:mails=@(New-SampleMessage -1 '%PDF-1.7 Test interruption')
    $script:fail=$true
    try {Invoke-DocPilotOutlookBatch $cfg $state $limit;throw 'Échec attendu'} catch {if ($_.Exception.Message -notlike '*simulée*'){throw}}
    $script:fail=$false
    try {Invoke-DocPilotOutlookBatch $cfg $state $limit;throw 'Blocage attendu'} catch {if ($_.Exception.Message -notlike '*incertain*'){throw}}
    Assert-ImportTest ($script:sent -eq 3 -and @(Get-ChildItem -LiteralPath $state -Directory).Count -eq 0) 'Pas de double envoi ni copie résiduelle'
    'OK désactivé, 7 mails fictifs, 2 PDF distincts, 1 doublon, 4 exclusions, rejeu et coupure sans double envoi'
    $script:dpWatch=@{rev=(Get-FileHash -LiteralPath $PSCommandPath).Hash;path=$PSCommandPath;position=1;files=@{};errors=0;stopped=$false}
    $big=New-SampleMessage -1 '%PDF-1.7 big'
    $big.Attachments[0]|Add-Member NoteProperty Size 30000000
    $script:mails+=@($big,(New-SampleMessage -1 'faux'),(New-SampleMessage -1 '%PDF-1.7 receipt'))
    $capture=[IO.StringWriter]::new()
    $writer=[Console]::Out
    try {
        [Console]::SetOut($capture)
        $batch=Invoke-DocPilotOutlookBatch $cfg $state $limit
    } finally {[Console]::SetOut($writer)}
    $log=@($capture.ToString().Trim() -split "\r?\n" | ForEach-Object {$_|ConvertFrom-Json})
    Assert-ImportTest (($log.kind -join ',') -eq 'large,invalid,pending,received,file') 'Journal incomplet'
    Assert-ImportTest ($batch.Imported -eq 1 -and $log[-1].issues -contains 'amount' -and $log[-1].file -eq 'Facture.pdf') 'Erreur de montant'
    $delayed=New-SampleMessage -1 '%PDF-1.7 delayed'
    $delayed|Add-Member NoteProperty UnRead $false
    $script:mails=@($delayed)
    $later=$limit.AddDays(5)
    $script:mails=@()
    $null=Invoke-DocPilotOutlookBatch $cfg $state $later
    $script:mails=@($delayed)
    $batch=Invoke-DocPilotOutlookBatch $cfg $state $later.AddMinutes(10)
    Assert-ImportTest ($batch.Imported -eq 1 -and !$delayed.UnRead) 'Mail déjà lu et synchronisé en retard'
    $batch=Invoke-DocPilotOutlookBatch $cfg $state $later.AddMinutes(15)
    Assert-ImportTest ($batch.Imported -eq 0 -and $batch.AlreadySeen -eq 0 -and $script:sent -eq 5) 'PDF déjà traité recopié'
    function Test-PilotArchived {return $true}
    $script:mails=@(New-SampleMessage -1 '%PDF-1.7 archive')
    $batch=Invoke-DocPilotOutlookBatch $cfg $state $later.AddMinutes(20)
    Assert-ImportTest ($batch.AlreadySeen -eq 1 -and $batch.Imported -eq 0 -and $script:sent -eq 5) 'Doublon du NAS renvoyé'
    $script:dpWatch.rev='changed'
    try {Assert-PilotRevision;throw 'échec'} catch {if (!$script:dpWatch.stopped) {throw}}
    'OK journal des incidents, arrêt sur changement et poursuite après PDF en erreur'
} finally {
    if (Test-Path -LiteralPath $state) {
        $dir=Get-Item -LiteralPath $state
        if ($dir.Parent.FullName.TrimEnd('\') -ne $root.TrimEnd('\') -or $dir.Name -notmatch '^DocPilotTest-[0-9a-f]{32}$' -or ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint)) {throw 'Dossier de test non reconnu.'}
        foreach ($p in $dir.GetFiles()) {
            if ($p.Name -match '^(lecture\.lock|[0-9A-F-]{64}\.(cursor|done|pending|seen))$') {Remove-Item -LiteralPath $p.FullName}
        }
        [IO.Directory]::Delete($state,$false)
    }
}
