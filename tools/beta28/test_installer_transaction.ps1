$ErrorActionPreference='Stop'
$repo=$PSScriptRoot
$root=Join-Path $env:TEMP ('DocPilot-transaction-test-'+[Guid]::NewGuid().ToString('N'))
$originalLocal=$env:LOCALAPPDATA
$originalApp=$env:APPDATA
function Assert([bool]$condition,[string]$message){if(-not $condition){throw $message}}
# Exercise the production identity helpers in isolation, with no real shutdown request.
& {
    $tokens=$null
    $errors=$null
    $tree=[Management.Automation.Language.Parser]::ParseFile((Join-Path $repo 'Install-DocPilot.ps1'),[ref]$tokens,[ref]$errors)
    Assert (-not $errors.Count) 'Invalid installer syntax'
    $helpers=@('Initialize-ProcessImageApi','Get-NativeProcessImage','Get-ProcessImagePath','Test-InstalledImage','Get-InstalledProcesses','Test-InstalledListener')
    foreach($name in $helpers){
        $ast=$tree.Find({param($node) $node -is [Management.Automation.Language.FunctionDefinitionAst] -and $node.Name -eq $name},$true)
        Assert ($null -ne $ast) ('Missing helper: '+$name)
        . ([scriptblock]::Create($ast.Extent.Text))
    }
    if([Environment]::OSVersion.Platform -eq [PlatformID]::Win32NT){
        $own=Get-NativeProcessImage $PID
        Assert ([string]::Equals($own,[Diagnostics.Process]::GetCurrentProcess().MainModule.FileName,[StringComparison]::OrdinalIgnoreCase)) 'Limited-rights native image lookup failed on this process'
        $installedExe=Join-Path $repo 'Install-DocPilot.ps1'
        $env:DOCPILOT_TEST_PATH=$installedExe
        try {
            $short=& $env:ComSpec /d /c 'for %I in ("%DOCPILOT_TEST_PATH%") do @echo %~sI'
            Assert (Test-InstalledImage ($short.Trim())) 'Short and long names for the same file were not matched'
        } finally { Remove-Item Env:DOCPILOT_TEST_PATH -ErrorAction SilentlyContinue }

    }
    $installedExe=Join-Path $repo 'expected/DocPilot.exe'
    $foreignExe=Join-Path $repo 'other/DocPilot.exe'
    $nativeCalls=[System.Collections.Generic.List[int]]::new()
    function Get-CimInstance {
        @([pscustomobject]@{ProcessId=71;ExecutablePath=$installedExe},
          [pscustomobject]@{ProcessId=72;ExecutablePath=$null},
          [pscustomobject]@{ProcessId=73;ExecutablePath=''},
          [pscustomobject]@{ProcessId=74;ExecutablePath=$null},
          [pscustomobject]@{ProcessId=75;ExecutablePath=$foreignExe})
    }
    function Get-Process {param([int]$Id) if($Id -eq 72){[pscustomobject]@{Path=$installedExe}}}
    function Get-NativeProcessImage {param([int]$processId) $nativeCalls.Add($processId);if($processId -eq 73){return $installedExe}}
    $found=@(Get-InstalledProcesses)
    Assert ((($found | ForEach-Object {$_.ProcessId}) -join ',') -eq '71,72,73') 'CIM, Get-Process, native fallback or vanished PID mismatch'
    Assert (($nativeCalls -join ',') -eq '73,74') 'Native fallback used for the wrong processes'
    $socket=[pscustomobject]@{Owner=73}
    function Get-NetTCPConnection {[pscustomobject]@{LocalAddress='127.0.0.1';OwningProcess=$socket.Owner}}
    Assert (Test-InstalledListener $found) 'Verified application listener was rejected'
    $socket.Owner=75
    Assert (-not (Test-InstalledListener $found)) 'Foreign listener would receive shutdown'
}
try {
    $env:LOCALAPPDATA=Join-Path $root 'local'
    $env:APPDATA=Join-Path $root 'roaming'
    $package=Join-Path $root 'package'
    $target=Join-Path $env:LOCALAPPDATA 'Programs\DocPilot'
    New-Item -ItemType Directory -Force -Path $package,$target,(Join-Path $package 'web') | Out-Null
    Copy-Item (Join-Path $repo 'Install-DocPilot.ps1') $package
    Set-Content (Join-Path $package '00-support.dat') 'first-support'
    Set-Content (Join-Path $package 'DocPilot.exe') 'new-executable'
    Set-Content (Join-Path $package 'web\index.html') 'new-web'
    Set-Content (Join-Path $package 'version.json') '{"version":"v0.1.0-beta.28"}'
    Set-Content (Join-Path $target 'version.json') '{"version":"v0.1.0-beta.27"}'
    Set-Content (Join-Path $target 'DocPilot.exe') 'old-executable'
    Set-Content (Join-Path $target 'private.txt') 'keep-private'
    $data=Join-Path $env:LOCALAPPDATA 'DocPilot'
    New-Item -ItemType Directory $data | Out-Null
    Set-Content (Join-Path $data 'document.txt') 'keep-document'
    # Synthetic package: never inspect or close the user's real processes.
    function Get-CimInstance { @() }
    function New-Object {
        param([string]$TypeName,[string]$ComObject)
        if($ComObject){throw 'Synthetic test skips shell shortcuts'}
        Microsoft.PowerShell.Utility\New-Object -TypeName $TypeName
    }
    $installer=Join-Path $package 'Install-DocPilot.ps1'
    $locked=[IO.File]::Open((Join-Path $target 'DocPilot.exe'),'Open','Read','None')
    try {
        $failed=$false
        try { & $installer } catch {$failed=$true}
        Assert $failed 'Locked destination must fail before mutation'
    } finally {$locked.Dispose()}
    Assert ((Get-Content (Join-Path $target 'DocPilot.exe') -Raw).Trim() -eq 'old-executable') 'Lock failure changed executable'
    Assert (@(Get-ChildItem (Split-Path $target) -Filter 'DocPilot-backup-*').Count -eq 0) 'Preflight left a backup'
    & $installer
    Assert ((Get-Content (Join-Path $target 'DocPilot.exe') -Raw).Trim() -eq 'new-executable') 'Successful replacement failed'
    Assert ((Get-Content (Join-Path $target 'private.txt') -Raw).Trim() -eq 'keep-private') 'Private file changed'
    Assert ((Get-Content (Join-Path $data 'document.txt') -Raw).Trim() -eq 'keep-document') 'Data changed'
    # Acquire a lock after preflight, after the installer rechecks process state.
    # 00-support.dat installs before web/index.html. The executable and marker are committed last.
    Set-Content (Join-Path $package 'DocPilot.exe') 'third-executable'
    Set-Content (Join-Path $package '00-support.dat') 'updated-support'
    Set-Content (Join-Path $package 'version.json') '{"version":"v0.1.0-beta.29"}'
    # The mock is called from the child installer script. Mutate a shared state object so
    # the outer test always owns and disposes the exact stream acquired in the child scope.
    $lockState=[pscustomobject]@{Queries=0;Stream=$null;Path=(Join-Path $target 'web\index.html')}
    function Get-CimInstance {
        $lockState.Queries++
        if($lockState.Queries -eq 2){$lockState.Stream=[IO.File]::Open($lockState.Path,'Open','Read','None')}
        @()
    }
    try {
        $failed=$false
        try { & $installer } catch {$failed=$true}
        Assert ($null -ne $lockState.Stream) 'Late sharing violation was never injected'
        Assert $failed 'Late lock must fail replacement'
    } finally {if($null -ne $lockState.Stream){$lockState.Stream.Dispose()}}
    $released=[IO.File]::Open($lockState.Path,'Open','ReadWrite','None')
    $released.Dispose()
    Assert ((Get-Content (Join-Path $target 'DocPilot.exe') -Raw).Trim() -eq 'new-executable') 'Partial rollback changed executable'
    Assert ((Get-Content (Join-Path $target '00-support.dat') -Raw).Trim() -eq 'first-support') 'Partial rollback did not restore earlier replaced file'
    Assert (@(Get-ChildItem (Split-Path $target) -Filter 'DocPilot-backup-*').Count -eq 0) 'Successful rollback left backup'
    Assert ((Get-Content (Join-Path $target 'version.json') -Raw | ConvertFrom-Json).version -eq 'v0.1.0-beta.28') 'Partial upgrade advanced version'
    function Get-CimInstance { @() }
    # Simulate an interrupted rollback: backup + durable journal, current file locked.
    $backup=Join-Path (Split-Path $target) ('DocPilot-backup-'+[Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory $backup | Out-Null
    Set-Content (Join-Path $backup 'DocPilot.exe') 'old-executable'
    '[{"path":"DocPilot.exe","existed":true,"order":0}]' | Set-Content (Join-Path $backup 'recovery.json')
    $locked=[IO.File]::Open((Join-Path $target 'DocPilot.exe'),'Open','Read','None')
    try {
        $failed=$false
        try { & $installer -RecoverBackup $backup } catch {$failed=$true}
        Assert $failed 'Locked recovery should fail'
        Assert (Test-Path (Join-Path $backup 'DocPilot.exe')) 'Failed recovery lost backup'
    } finally {$locked.Dispose()}
    & $installer -RecoverBackup $backup
    Assert ((Get-Content (Join-Path $target 'DocPilot.exe') -Raw).Trim() -eq 'old-executable') 'Recovery failed'
    Assert (-not (Test-Path $backup)) 'Completed recovery left backup'
    # Simulate power loss during replacement, followed by a normal full install.
    # The pending plan introduced an extra file absent from the new package.
    $pending=Join-Path (Split-Path $target) ('DocPilot-backup-'+[Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory $pending | Out-Null
    Set-Content (Join-Path $target 'partial-only.txt') 'incomplete bytes'
    '[{"path":"partial-only.txt","existed":false,"order":0}]' | Set-Content (Join-Path $pending 'recovery.json')
    & $installer
    Assert (-not (Test-Path (Join-Path $target 'partial-only.txt'))) 'Normal installer skipped unfinished transaction'
    Assert (-not (Test-Path $pending)) 'Successful journal recovery left pending transaction'
    Assert ((Get-Content (Join-Path $target 'version.json') -Raw | ConvertFrom-Json).version -eq 'v0.1.0-beta.29') 'Completed installation lacks marker'
    # Pre-journal backups do not prove which new files were introduced.
    # Reject without mutating either tree; never guess a rollback manifest.
    $legacy=Join-Path (Split-Path $target) ('DocPilot-backup-'+[Guid]::NewGuid().ToString('N'))
    New-Item -ItemType Directory $legacy | Out-Null
    Set-Content (Join-Path $legacy 'DocPilot.exe') 'legacy-executable'
    $failed=$false
    try { & $installer -RecoverBackup $legacy } catch {$failed=$true}
    Assert $failed 'Legacy backup must require an explicit recovery plan'
    Assert ((Get-Content (Join-Path $legacy 'DocPilot.exe') -Raw).Trim() -eq 'legacy-executable') 'Legacy backup changed'
    Assert ((Get-Content (Join-Path $target 'DocPilot.exe') -Raw).Trim() -eq 'third-executable') 'Legacy recovery changed installed program'
    Remove-Item -LiteralPath (Join-Path $target 'DocPilot.exe')
    & $installer
    Assert ((Get-Content (Join-Path $target 'DocPilot.exe') -Raw).Trim() -eq 'third-executable') 'Full reinstall did not recover missing executable'
    Assert ((Get-Content (Join-Path $legacy 'DocPilot.exe') -Raw).Trim() -eq 'legacy-executable') 'Full reinstall changed legacy backup'
    Assert ((Get-Content (Join-Path $data 'document.txt') -Raw).Trim() -eq 'keep-document') 'Recovery reinstall changed data'
    Write-Host 'PASS: legacy backup is preserved without guessing; full reinstall recovers missing executable; lock preflight, atomic replacement, retained recovery, resumed recovery and private data'
} finally {
    $env:LOCALAPPDATA=$originalLocal
    $env:APPDATA=$originalApp
    Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
}
