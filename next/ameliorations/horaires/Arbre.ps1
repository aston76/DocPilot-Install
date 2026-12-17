# No calls to Items or Attachments. Emit only the folder hierarchy.
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
[Console]::OutputEncoding = [Text.UTF8Encoding]::new($false)
try {
    . (Join-Path $PSScriptRoot 'Lecture.ps1')
    $tree = @(Get-DocPilotOutlookTree)
    [Console]::Write((ConvertTo-Json -InputObject $tree -Compress -Depth 3))
} catch {
    # Do not echo data from COM into service logs.
    exit 2
}
