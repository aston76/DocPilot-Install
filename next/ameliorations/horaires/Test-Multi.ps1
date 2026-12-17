# Windows PowerShell 5.1. All Outlook and service calls are simulated.
$ErrorActionPreference='Stop'
. (Join-Path $PSScriptRoot 'Outlook.ps1')
. (Join-Path $PSScriptRoot 'Import.ps1')

function Assert-DocPilotMultiTest([bool]$Condition,[string]$Message) {
    if (!$Condition) {throw $Message}
}
function New-DocPilotTestSelection([array]$Folders,[string]$SinceUtc='2026-12-01T00:00:00Z') {
    $json=[pscustomobject]@{Enabled=$true;SinceUtc=$SinceUtc;Folders=$Folders} | ConvertTo-Json -Depth 5
    ConvertFrom-DocPilotOutlookConfig -Json $json
}

$tempRoot=[IO.Path]::GetFullPath([IO.Path]::GetTempPath())
$state=Join-Path $tempRoot ('DocPilotMulti-'+[guid]::NewGuid().ToString('N'))
$end=([datetime]'2026-12-05T00:00:00Z').ToUniversalTime()
$one=[pscustomobject]@{StoreId='A'*40;FolderId='B'*40}
$two=[pscustomobject]@{StoreId='C'*40;FolderId='B'*40}
$three=[pscustomobject]@{StoreId='A'*40;FolderId='D'*40}
$script:reads=[Collections.Generic.List[object]]::new()
$script:sends=[Collections.Generic.List[string]]::new()
$script:failRead=''
$script:failSend=''
$script:payloads=@{}
function Assert-DocPilotLocalService {}
function Send-DocPilotLocalPdf {
    param([byte[]]$Bytes)
    $message=[Text.Encoding]::ASCII.GetString($Bytes)
    $script:sends.Add($message)
    if ($script:failSend -and $message -eq $script:failSend) {throw 'Envoi simulé interrompu.'}
    return [int]$script:sends.Count
}
function Read-DocPilotOutlook {
    param([string]$StoreId,[string]$FolderId,[datetime]$SinceUtc,[datetime]$UntilUtc,[string]$Directory)
    $pair=$StoreId+'/'+$FolderId
    $script:reads.Add([pscustomobject]@{Pair=$pair;Start=$SinceUtc;End=$UntilUtc})
    if ($script:failRead -eq $pair) {throw 'Lecture simulée interrompue.'}
    if (!$script:payloads.ContainsKey($pair)) {throw 'Dossier imprévu.'}
    foreach ($body in $script:payloads[$pair]) {
        $name=[guid]::NewGuid().ToString('N')+'.pdf'
        [IO.File]::WriteAllText((Join-Path $Directory $name),$body,[Text.Encoding]::ASCII)
        [pscustomobject]@{File=$name;Key='a'*64;ReceivedUtc=$UntilUtc.AddMinutes(-1).ToString('o')}
    }
}
$first=$one.StoreId+'/'+$one.FolderId
$second=$two.StoreId+'/'+$two.FolderId
$third=$three.StoreId+'/'+$three.FolderId
$script:payloads[$first]=@('%PDF-1.7 partagé')
$script:payloads[$second]=@('%PDF-1.7 partagé','%PDF-1.7 B')
$script:payloads[$third]=@('%PDF-1.7 C')
try {
    foreach ($json in @(
        '{"Enabled":false,"SinceUtc":"","Folders":[]}',
        '{"Enabled":"true","SinceUtc":"","Folders":[]}',
        '{"Enabled":false,"SinceUtc":"","StoreId":"","FolderId":""}'
    )) {
        $cfg=ConvertFrom-DocPilotOutlookConfig $json
        $off=Invoke-DocPilotOutlookSelection $cfg $state $end
        Assert-DocPilotMultiTest ($off -eq 'Import Outlook désactivé.') 'Activation involontaire'
    }
    foreach ($cfg in @(
        (New-DocPilotTestSelection @($one) ''),
        (New-DocPilotTestSelection @($one) '2026-12-01T00:00:00'),
        ([pscustomobject]@{Enabled=$true;Folders=@();SinceUtc='2026-12-01T00:00:00Z';StoreId=$one.StoreId;FolderId=$one.FolderId}),
        ([pscustomobject]@{Enabled=$true;Folders=$one;SinceUtc='2026-12-01T00:00:00Z'})
    )) {
        $refused=$false
        try {$null=Invoke-DocPilotOutlookSelection $cfg $state $end} catch {$refused=$true}
        Assert-DocPilotMultiTest $refused 'Sélection incomplète acceptée'
    }
    $future=New-DocPilotTestSelection @($one) '2026-12-06T00:00:00Z'
    $null=Invoke-DocPilotOutlookSelection $future $state $end
    Assert-DocPilotMultiTest ($script:reads.Count -eq 0 -and !(Test-Path -LiteralPath $state)) 'Lecture sans activation valide'

    $old=[pscustomobject]@{Enabled=$true;SinceUtc='2026-12-01T00:00:00Z';StoreId=$one.StoreId;FolderId=$one.FolderId}
    $initial=Invoke-DocPilotOutlookSelection $old $state $end
    Assert-DocPilotMultiTest ($initial.Imported -eq 1 -and $script:reads[0].Pair -ceq $first) 'Ancienne sélection'

    $script:reads.Clear()
    $cfg=New-DocPilotTestSelection @($two,$one,$two)
    $result=Invoke-DocPilotOutlookSelection $cfg $state $end.AddHours(1)
    Assert-DocPilotMultiTest ($script:reads.Count -eq 2 -and $script:reads[0].Pair -ceq $second -and
        $script:reads[1].Pair -ceq $first) 'Lecture hors sélection ou dossier répété'
    Assert-DocPilotMultiTest ($result.CompletedFolders -eq 2 -and $result.FailedFolders -eq 0 -and
        $result.Imported -eq 1 -and $result.AlreadySeen -eq 2 -and $script:sends.Count -eq 2) 'Déduplication intercomptes'
    Assert-DocPilotMultiTest ($script:reads[1].Start -eq $end.AddHours(-24) -and
        $script:reads[0].Start -eq $end.AddDays(-4) -and $script:reads[0].End -eq $script:reads[1].End) 'Curseurs ou heure de fin'

    $script:reads.Clear()
    $script:failRead=$second
    $cfg=New-DocPilotTestSelection @($two,$three)
    $result=Invoke-DocPilotOutlookSelection $cfg $state $end.AddHours(2)
    Assert-DocPilotMultiTest ($result.Imported -eq 1 -and $result.FailedFolders -eq 1 -and
        $result.FailedPositions[0] -eq 1 -and $script:reads[1].Pair -ceq $third -and
        $script:reads.Count -eq 2 -and $script:sends.Count -eq 3) 'Le premier dossier en erreur bloque le suivant'
    $script:failRead=''
    $script:reads.Clear()
    $cfg=New-DocPilotTestSelection @($three,$two)
    $result=Invoke-DocPilotOutlookSelection $cfg $state $end.AddHours(3)
    Assert-DocPilotMultiTest ($result.Imported -eq 0 -and $script:reads[0].Start -eq $end.AddHours(-22) -and
        $script:reads[1].Start -eq $end.AddHours(-23)) 'Le dossier en erreur a avancé son curseur'

    $script:reads.Clear()
    $bad=[pscustomobject]@{StoreId=$one.StoreId;FolderId='*'}
    $cfg=New-DocPilotTestSelection @($bad,$one) '2026-12-05T03:00:00Z'
    $result=Invoke-DocPilotOutlookSelection $cfg $state $end.AddHours(4)
    Assert-DocPilotMultiTest ($result.FailedFolders -eq 1 -and $result.CompletedFolders -eq 1 -and
        $script:reads.Count -eq 1 -and $script:reads[0].Start -eq $end.AddHours(3) -and
        $script:sends.Count -eq 3) 'Date de reprise, choix invalide ou renvoi après changement'

    $script:failSend='%PDF-1.7 uncertain'
    $script:payloads[$first]=@($script:failSend)
    $script:payloads[$second]=@($script:failSend)
    $script:payloads[$third]=@('%PDF-1.7 independent')
    $cfg=New-DocPilotTestSelection @($one,$two,$three)
    $result=Invoke-DocPilotOutlookSelection $cfg $state $end.AddHours(5)
    Assert-DocPilotMultiTest ($result.FailedFolders -eq 2 -and $result.Imported -eq 1 -and
        $script:sends.Count -eq 5 -and @(Get-ChildItem -LiteralPath $state -Filter '*.pending').Count -eq 1) 'Renvoi incertain ou échec propagé'
    $script:failSend=''
    $result=Invoke-DocPilotOutlookSelection $cfg $state $end.AddHours(6)
    Assert-DocPilotMultiTest ($result.FailedFolders -eq 2 -and $script:sends.Count -eq 5 -and
        @(Get-ChildItem -LiteralPath $state -Directory).Count -eq 0) 'Renvoi après coupure ou copie temporaire résiduelle'
    'OK, activation stricte, sélection exacte, curseurs distincts, reçus partagés et erreurs indépendantes.'
} finally {
    if (Test-Path -LiteralPath $state) {
        $dir=Get-Item -LiteralPath $state
        if ($dir.Parent.FullName.TrimEnd('\') -ne $tempRoot.TrimEnd('\') -or
            $dir.Name -notmatch '^DocPilotMulti-[a-f0-9]{32}$' -or ($dir.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Dossier de test non reconnu.'
        }
        foreach ($p in $dir.GetFiles()) {
            if ($p.Name -match '^(lecture\.lock|[0-9A-F]{64}\.(cursor|done|pending))$') {Remove-Item -LiteralPath $p.FullName}
        }
        [IO.Directory]::Delete($state,$false)
    }
}
