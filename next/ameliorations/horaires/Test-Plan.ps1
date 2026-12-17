# Run the scheduled launcher against placeholder scripts in an isolated directory.
$ErrorActionPreference='Stop'
$temp=Join-Path ([IO.Path]::GetTempPath()) ('DocPilotPlan-'+[guid]::NewGuid().ToString('N'))
$null=New-Item -ItemType Directory -Path $temp
try {
    Copy-Item -LiteralPath (Join-Path $PSScriptRoot 'Outlook.ps1') -Destination $temp
    [IO.File]::WriteAllText((Join-Path $temp 'Lecture.ps1'),'# Offline')
    [IO.File]::WriteAllText((Join-Path $temp 'Import.ps1'),'function Invoke-DocPilotOutlookBatch { [pscustomobject]@{Imported=3;AlreadySeen=1} }')
    $cfg=Join-Path $temp 'configuration.json'
    $now=Get-Date
    $slot=$now.ToString('yyyy-MM-ddTHH:mm',[cultureinfo]::InvariantCulture)
    $fake=@{Enabled=$true;SinceUtc='2020-01-01T00:00:00Z';Folders=@(@{StoreId=('A'*32);FolderId=('B'*32)});Schedule=@{days=@((([int]$now.DayOfWeek+6)%7+1));times=@($slot.Substring(11))}}
    [IO.File]::WriteAllText($cfg,($fake|ConvertTo-Json -Depth 6))
    $hash=(Get-FileHash -LiteralPath $cfg).Hash.ToLowerInvariant()
    function Invoke-FakeJob($key,$time) {
        & "$PSHOME\powershell.exe" -NoProfile -NonInteractive -ExecutionPolicy RemoteSigned -File (Join-Path $temp 'Outlook.ps1') -Revision $key -Slot $time | ForEach-Object {$_ | ConvertFrom-Json}
    }
    $log=@(Invoke-FakeJob $hash $slot)
    if (($log.kind -join ',') -ne 'folder,summary' -or $log[-1].count -ne 3){throw 'Heure sélectionnée non reconnue'}
    if ((Invoke-FakeJob $hash '2020-01-01T10:00').kind -ne 'stopped'){throw 'Ancienne heure acceptée'}
    if ((Invoke-FakeJob ('A'*64) $slot).kind -ne 'stopped'){throw 'Ancien réglage accepté'}
    Write-Output 'OK lancement à heure fixe et refus hors créneau ou après modification'
    exit 0
} finally {
    foreach ($name in 'Outlook.ps1','Lecture.ps1','Import.ps1','configuration.json') {
        $f=Join-Path $temp $name
        if ([IO.File]::Exists($f)) {[IO.File]::Delete($f)}
    }
    [IO.Directory]::Delete($temp,$false)
}
