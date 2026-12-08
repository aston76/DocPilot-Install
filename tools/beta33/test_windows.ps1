param(
    [Parameter(Mandatory)][string]$BaseZip,
    [Parameter(Mandatory)][string]$Output,
    [ValidateSet('32')][string]$From='32',
    [switch]$Published,
    [switch]$Clean
)
$ErrorActionPreference='Stop'
if ($env:GITHUB_ACTIONS -ne 'true' -or -not $env:RUNNER_TEMP -or [Environment]::OSVersion.Platform -ne 'Win32NT') { throw 'An isolated Windows runner is required' }
$base=(Resolve-Path -LiteralPath $BaseZip).Path
$build=(Resolve-Path -LiteralPath $Output).Path
$baseline='v0.1.0-beta.'+$From
$version='v0.1.0-beta.33'
$fixture=Join-Path $env:RUNNER_TEMP ('DocPilot-report-'+[Guid]::NewGuid().ToString('N'))
$env:LOCALAPPDATA=Join-Path $fixture 'local'
$env:APPDATA=Join-Path $fixture 'roaming'
$env:DOCPILOT_SUPPORT_URL='disabled'
$originalTemp=$env:TEMP
$originalTmp=$env:TMP
$scratch=Join-Path $fixture 'temp'
$env:TEMP=$scratch
$env:TMP=$scratch
$program=Join-Path $env:LOCALAPPDATA 'Programs/DocPilot'
$exe=Join-Path $program 'DocPilot.exe'
$data=Join-Path $env:LOCALAPPDATA 'DocPilot'
$api='http://127.0.0.1:8765/api/v1'
$winps=Join-Path $env:SystemRoot 'System32/WindowsPowerShell/v1.0/powershell.exe'
$archiveName='DocPilot-Windows-portable.zip'
$full=Join-Path $build $archiveName
$deltaName='DocPilot-from-v0.1.0-beta.32.zip'
$seen=[pscustomobject]@{Delta=$false;Full=$false}

function Wait-Version([string]$expected,[int]$seconds) {
    $deadline=(Get-Date).AddSeconds($seconds)
    do {
        foreach($job in @(Get-ChildItem $scratch -Directory -Filter 'DocPilot-Update-*' -ErrorAction SilentlyContinue)) {
            if ([IO.File]::Exists((Join-Path $job.FullName 'incremental.zip'))) { $seen.Delta=$true }
            if ([IO.File]::Exists((Join-Path $job.FullName $archiveName))) { $seen.Full=$true }
        }
        try {
            if ((Invoke-RestMethod "$api/system/update" -TimeoutSec 2).current -eq $expected) { return }
        } catch {}
        Start-Sleep -Milliseconds 300
    } while((Get-Date) -lt $deadline)
    throw "Windows application did not start on $expected"
}

function Invoke-CandidateDelta {
    # Execute the baseline's installed updater. Only its GitHub network reads use the local candidate.
    $updater=[IO.File]::ReadAllText((Join-Path $program 'DocPilot-Update.ps1'))
    $baseUrl='https://github.com/aston76/DocPilot-Install/releases/download/'+$version+'/'
    $assets=@(foreach($name in @($deltaName,$archiveName,($archiveName+'.sha256'))) {
        @{name=$name;browser_download_url=$baseUrl+$name;digest='sha256:'+(Get-FileHash (Join-Path $build $name)).Hash.ToLowerInvariant()}
    })
    $env:DOCPILOT_TEST_RELEASE=(@{tag_name=$version;draft=$false;assets=$assets}|ConvertTo-Json -Depth 4 -Compress)
    $env:DOCPILOT_TEST_PATCH=Join-Path $build $deltaName
    $env:DOCPILOT_TEST_USED=Join-Path $fixture 'delta-used'
    $needle="Invoke-RestMethod 'https://api.github.com/repos/aston76/DocPilot-Install/releases?per_page=20' -TimeoutSec 20"
    if(-not $updater.Contains($needle)){throw 'Unknown metadata transport in official beta.31 updater'}
    $updater=$updater.Replace($needle,'@(($env:DOCPILOT_TEST_RELEASE | ConvertFrom-Json))')
    $transport=@'
function Download-Archive([string]$url,[string]$destination) {
    if (-not $url.EndsWith('/DocPilot-from-v0.1.0-beta.32.zip')) { throw 'Unexpected full fallback in healthy beta.31 fixture' }
    [IO.File]::Copy($env:DOCPILOT_TEST_PATCH,$destination)
    [IO.File]::WriteAllText($env:DOCPILOT_TEST_USED,'delta')
}
'@
    $updater=$updater.Replace('function Version-Key(', $transport+[Environment]::NewLine+'function Version-Key(')
    $fixtureScript=Join-Path $fixture 'update.ps1'
    [IO.File]::WriteAllText($fixtureScript,$updater,(New-Object Text.UTF8Encoding($true)))
    & $winps -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $fixtureScript -Mode Update -Restart
    if($LASTEXITCODE -ne 0 -or -not (Test-Path $env:DOCPILOT_TEST_USED)){throw 'Candidate delta update failed'}
}
if(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue){throw 'Unexpected listener'}
try {
    New-Item -ItemType Directory -Force -Path $scratch,$data | Out-Null
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    if($Clean) {
        & $winps -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $build 'DocPilot-Update.ps1') -Mode Install -PortableArchive $full -Restart
        if($LASTEXITCODE -ne 0){throw 'Clean candidate install failed'}
        Wait-Version $version 180
        foreach($route in @('documents','legal-entities','creditors')) {
            if((Invoke-WebRequest "$api/$route" -UseBasicParsing).Content.Trim() -ne '[]'){throw "Unexpected data in clean installation: $route"}
        }
    } else {
    $old=Join-Path $fixture 'baseline'
    [IO.Compression.ZipFile]::ExtractToDirectory($base,$old)
    if((Get-Content (Join-Path $old 'version.json') -Raw | ConvertFrom-Json).version -ne $baseline){throw 'Incorrect baseline'}
    & $winps -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $old 'Install-DocPilot.ps1')
    if($LASTEXITCODE -ne 0){throw 'Baseline installation failed'}
    Set-Content -LiteralPath (Join-Path $data 'support-test.txt') -Value 'preserve'
    Set-Content -LiteralPath (Join-Path $program 'local-profile-test.txt') -Value 'preserve'
    if($Published){
        # No mocks. A real launch discovers the public version, downloads it and restarts itself.
        Start-Process $exe -WorkingDirectory $program -WindowStyle Hidden
        Wait-Version $version 850
        if($From -eq '31' -and (-not $seen.Delta -or $seen.Full)){throw 'Expected an actual incremental download and no full fallback'}
        if($From -ne '31' -and (-not $seen.Full -or $seen.Delta)){throw 'Expected the legacy full download'}
    } elseif($From -eq '31'){
        Start-Process $exe -WorkingDirectory $program -WindowStyle Hidden
        Wait-Version $baseline 100
        $entity = Invoke-RestMethod "$api/legal-entities" -Method Post -ContentType 'application/json' -Body '{"name":"Beta 31 upgrade test entity","identifiers":[]}'
        if(-not $entity.id){throw 'Failed to create baseline fixture entity'}
        Invoke-CandidateDelta
        Wait-Version $version 180
        $entities = Invoke-RestMethod "$api/legal-entities"
        if(-not ($entities | Where-Object { $_.id -eq $entity.id -and $_.name -eq 'Beta 31 upgrade test entity' })){throw 'Candidate update lost the fixture entity'}
    } else {
        # The older release has no delta mechanism. Exercise its own verified full installer.
        & $winps -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $program 'DocPilot-Update.ps1') -Mode Install -PortableArchive $full -Restart
        if($LASTEXITCODE -ne 0){throw 'Legacy candidate full update failed'}
        Wait-Version $version 180
    }
    if((Get-Content (Join-Path $data 'support-test.txt') -Raw).Trim() -ne 'preserve' -or (Get-Content (Join-Path $program 'local-profile-test.txt') -Raw).Trim() -ne 'preserve'){throw 'Local sentinels changed'}
    }
    $marker=Get-Content (Join-Path $program 'version.json') -Raw | ConvertFrom-Json
    if($marker.version -ne $version -or $marker.package_sha256 -ne (Get-FileHash $full).Hash.ToLowerInvariant()){throw 'Canonical full release marker incorrect'}
    $html=(Invoke-WebRequest 'http://127.0.0.1:8765/' -UseBasicParsing).Content
    $bundle='index-CEFd-v_U.support-beta33.js'
    if(-not $html.Contains($bundle)){throw 'The active frontend is not beta.32'}
    $served=Join-Path $fixture 'served.js'
    Invoke-WebRequest ('http://127.0.0.1:8765/assets/'+$bundle) -UseBasicParsing -OutFile $served
    if((Get-FileHash $served).Hash -ne (Get-FileHash (Join-Path $build $bundle)).Hash){throw 'The active bundle differs from the tested release'}
    $help=Invoke-RestMethod "$api/support/help" -Method Post -ContentType 'application/json' -Body '{"topic":"import","choice":"start"}'
    if(-not $help.message -or -not $help.step -or $help.topic -ne 'import' -or -not @($help.choices).Count){throw 'Packaged guided help unavailable'}
    $turn=@{topic=$help.topic;step=$help.step;choice=$help.choices[0].id}|ConvertTo-Json -Compress
    $reply=Invoke-RestMethod "$api/support/help" -Method Post -ContentType 'application/json' -Body $turn
    if(-not $reply.message -or -not $reply.step){throw 'Guided choice returned no answer'}
    $question=@{topic='import';step=$help.step;text="Le PDF s'ouvre dans le navigateur"}|ConvertTo-Json -Compress
    $answer=Invoke-RestMethod "$api/support/help" -Method Post -ContentType 'application/json' -Body $question
    if(-not $answer.message -or -not $answer.step -or -not $answer.category){throw 'Free-text help returned no guidance'}
    $uid=[guid]::NewGuid().ToString()
    $headers=@{'Idempotency-Key'=$uid}
    $signal='{"event":"import.pdf_link","stage":"import","code":"pdf_link","source":"drop","status":"blocked"}'
    $ticket=Invoke-RestMethod "$api/support/events" -Method Post -ContentType 'application/json' -Headers $headers -Body $signal
    $retry=Invoke-RestMethod "$api/support/events" -Method Post -ContentType 'application/json' -Headers $headers -Body $signal
    if($ticket.reference -notmatch '^DP-[A-F0-9]{12}$' -or $ticket.event_id -ne $uid -or $ticket.delivered -or $retry.reference -ne $ticket.reference -or $retry.event_id -ne $uid){throw 'Packaged support event failed to correlate idempotently'}
    $state=Invoke-RestMethod "$api/support/status?reference=$($ticket.reference)&event_id=$uid"
    if($state.reference -ne $ticket.reference -or $state.event_id -ne $uid -or $state.version -ne $version){throw 'Packaged local support trail is inconsistent'}
    # Locally generated empty template only; exercise Pillow and the compiled PNG codec in the actual exe.
    Add-Type -AssemblyName System.Drawing
    $bitmap=[Drawing.Bitmap]::new(800,500,[Drawing.Imaging.PixelFormat]::Format24bppRgb)
    $graphics=[Drawing.Graphics]::FromImage($bitmap)
    $stream=[IO.MemoryStream]::new()
    try {
        $graphics.Clear([Drawing.ColorTranslator]::FromHtml('#F4F6F7'))
        foreach($band in @(@(0,26,'#29444F'),@(480,1,'#B8C4CA'),@(481,19,'#E2ECEE'))){
            $brush=[Drawing.SolidBrush]::new([Drawing.ColorTranslator]::FromHtml($band[2]))
            try {$graphics.FillRectangle($brush,0,[int]$band[0],800,[int]$band[1])} finally {$brush.Dispose()}
        }
        $bitmap.Save($stream,[Drawing.Imaging.ImageFormat]::Png)
        $screens=@{event_id=$uid;frames=@(@{age_ms=0;image=[Convert]::ToBase64String($stream.ToArray())})}|ConvertTo-Json -Depth 5 -Compress
        $receipt=Invoke-RestMethod "$api/support/screens" -Method Post -ContentType 'application/json' -Body $screens
        if($receipt.event_id -ne $uid -or $receipt.stored -ne $true){throw 'Compiled Windows app did not persist the masked snapshot'}
    } finally {$stream.Dispose();$graphics.Dispose();$bitmap.Dispose()}
    & python tools/beta33/verify_recognition_api.py
    if ($LASTEXITCODE) {throw 'Compiled invoice recognition failed'}
    Write-Output "PASS. From $baseline to $version. Public=$Published. Clean=$Clean. Observed incremental=$($seen.Delta), full=$($seen.Full). Guided help, frontend and data integrity verified."
} catch {
    foreach($name in @('update-state.json','updater.log','installer-error.log','startup.log','runtime.log')){
        $path=Join-Path $data $name
        if(Test-Path $path){Write-Output $name;Get-Content -LiteralPath $path -Tail 10}
    }
    throw
} finally {
    try {$null=Invoke-RestMethod "$api/system/quit" -Method Post -ContentType 'application/json' -Body '{"quit":true}' -TimeoutSec 5} catch {}
    Start-Sleep -Seconds 2
    Get-Process -Name DocPilot -ErrorAction SilentlyContinue | Where-Object {$_.Path -eq $exe} | Stop-Process -Force
    $env:TEMP=$originalTemp
    $env:TMP=$originalTmp
    $deadline=(Get-Date).AddSeconds(15)
    while ((Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue) -and (Get-Date) -lt $deadline) {
        Start-Sleep -Milliseconds 300
    }
    if(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue) {
        throw 'Windows candidate did not stop; the next test cannot be isolated'
    }
    # This uniquely named RUNNER_TEMP fixture contains only synthetic test data.
    # The hosted runner is destroyed after the job. Leftover temp entries
    # must not be mistaken for an application failure if Windows locks them.
    if (Test-Path -LiteralPath $fixture) {
        try { [IO.Directory]::Delete($fixture, $true) } catch {
            if (Test-Path -LiteralPath $fixture) {
                Write-Warning 'The disposable Windows runner will remove its isolated test fixture.'
            }
        }
    }
}
