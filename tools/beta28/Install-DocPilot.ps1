param([string]$RecoverBackup)
# Installe ou met à jour le programme uniquement. Les données restent dans LOCALAPPDATA\DocPilot.
function File-Sha256([string]$path) {
    $algorithm=[Security.Cryptography.SHA256]::Create()
    $stream=[IO.File]::OpenRead($path)
    try {return [BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-','').ToLowerInvariant()}
    finally {$stream.Dispose();$algorithm.Dispose()}
}
$ErrorActionPreference = 'Stop'
$source = $PSScriptRoot
$target = Join-Path $env:LOCALAPPDATA 'Programs\DocPilot'
if(Test-Path -LiteralPath $target){$target=(Get-Item -LiteralPath $target).FullName}
$installedExe = Join-Path $target 'DocPilot.exe'
if (-not $RecoverBackup -and -not (Test-Path -LiteralPath (Join-Path $source 'DocPilot.exe'))) { throw 'Extrayez le paquet DocPilot avant installation.' }

function Initialize-ProcessImageApi {
    if(-not ('DocPilotSetup.ProcessImage' -as [type])){
            Add-Type -TypeDefinition @'
using System;
using System.Text;
using System.Runtime.InteropServices;
namespace DocPilotSetup {
    public static class ProcessImage {
        [DllImport("kernel32.dll", SetLastError=true)]
        private static extern IntPtr OpenProcess(uint access, bool inherit, int id);
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode, SetLastError=true, ExactSpelling=true)]
        private static extern bool QueryFullProcessImageNameW(IntPtr handle, int flags, StringBuilder name, ref int size);
        [DllImport("kernel32.dll", CharSet=CharSet.Unicode, ExactSpelling=true)]
        private static extern uint GetLongPathNameW(string path, StringBuilder result, uint size);
        public static string LongPath(string path) {
            var expanded=new StringBuilder(32768);
            uint written=GetLongPathNameW(path,expanded,(uint)expanded.Capacity);
            return written>0 && written<expanded.Capacity ? expanded.ToString() : null;
        }
        [DllImport("kernel32.dll")]
        private static extern bool CloseHandle(IntPtr handle);
        public static string Get(int id) {
            IntPtr handle=OpenProcess(0x1000, false, id);
            if (handle==IntPtr.Zero) return null;
            try {
                int size=32768;
                var name=new StringBuilder(size);
                return QueryFullProcessImageNameW(handle, 0, name, ref size) ? name.ToString() : null;
            } finally { CloseHandle(handle); }
        }
    }
}
'@
    }
}
function Get-NativeProcessImage([int]$processId) {
    # PROCESS_QUERY_LIMITED_INFORMATION is sufficient, including across process bitness.
    try {
        Initialize-ProcessImageApi
        return [DocPilotSetup.ProcessImage]::Get($processId)
    } catch { return $null }
}
function Get-ProcessImagePath([int]$processId) {
    if($processId -lt 1){return $null}
    $process=$null
    try {
        $process=Get-Process -Id $processId -ErrorAction SilentlyContinue
        if($process -and $process.Path){return $process.Path}
    } catch {} finally {
        if($process -is [Diagnostics.Process]){$process.Dispose()}
    }
    return Get-NativeProcessImage $processId
}
function Test-InstalledImage([string]$image) {
    if(-not $image){return $false}
    try {
        $actual=[IO.Path]::GetFullPath($image)
        $expected=[IO.Path]::GetFullPath($installedExe)
        if($actual.Equals($expected,[StringComparison]::OrdinalIgnoreCase)){return $true}
        if($actual -notmatch '~[0-9]' -and $expected -notmatch '~[0-9]'){return $false}
        Initialize-ProcessImageApi
        $actual=[DocPilotSetup.ProcessImage]::LongPath($actual)
        $expected=[DocPilotSetup.ProcessImage]::LongPath($expected)
        return $actual -and $expected -and $actual.Equals($expected,[StringComparison]::OrdinalIgnoreCase)
    } catch {return $false}
}
function Get-InstalledProcesses {
    # An inaccessible/disappeared PID is not evidence that this installation owns it.
    # Exclusive preflight and atomic File.Replace independently protect the files on disk.
    foreach($item in @(Get-CimInstance Win32_Process -Filter "Name = 'DocPilot.exe'" -ErrorAction SilentlyContinue)) {
        $image=$item.ExecutablePath
        if(-not $image){$image=Get-ProcessImagePath ([int]$item.ProcessId)}
        if(Test-InstalledImage $image){$item}
    }
}
function Test-InstalledListener($processes) {
    $ids=@($processes | ForEach-Object {[int]$_.ProcessId})
    $listeners=@(Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue | Where-Object {$_.LocalAddress -in @('127.0.0.1','0.0.0.0','::')})
    if(-not $listeners.Count){return $false}
    foreach($listener in $listeners){
        if($ids -notcontains [int]$listener.OwningProcess){return $false}
    }
    return $true
}
$running = @(Get-InstalledProcesses)
if ($running.Count -gt 0) {
    Write-Host 'Fermeture de DocPilot ; les traitements en cours doivent se terminer...'
    # Only send a shutdown request to a listener whose PID belongs to this install.
    $listenerDeadline=[DateTime]::UtcNow.AddSeconds(5)
    while ($running.Count -gt 0 -and -not (Test-InstalledListener $running)) {
        if([DateTime]::UtcNow -ge $listenerDeadline){throw 'Fermez cette instance de DocPilot puis relancez le programme d''installation. Le service local ne peut pas être identifié.'}
        Start-Sleep -Milliseconds 250
        $running=@(Get-InstalledProcesses)
    }
    if($running.Count -gt 0){
    try {
        $response = Invoke-RestMethod 'http://127.0.0.1:8765/api/v1/system/quit' -Method Post -ContentType 'application/json' -Body '{"quit":true}' -TimeoutSec 10
        if ($response.status -ne 'stopping') { throw 'Arrêt non confirmé.' }
    } catch { throw "Fermez DocPilot avec Quitter, puis relancez l'installation. Aucun fichier du programme n'a été remplacé. $($_.Exception.Message)" }
    $deadline = [DateTime]::UtcNow.AddSeconds(90)
    do {
        Start-Sleep -Milliseconds 250
        $running = @(Get-InstalledProcesses)
        if ([DateTime]::UtcNow -ge $deadline -and $running.Count -gt 0) { throw 'DocPilot termine encore un traitement. Réessayez une fois fermé.' }
    } while ($running.Count -gt 0)
    }
}

# Stage and verify the entire program before replacing the installed folder.
# Data lives elsewhere; keep the previous program for rollback.
$parent=Split-Path $target -Parent
New-Item -ItemType Directory -Force -Path $parent | Out-Null
$parent=(Get-Item -LiteralPath $parent).FullName
$target=Join-Path $parent 'DocPilot'
$stage=Join-Path $parent ('DocPilot-stage-'+[Guid]::NewGuid().ToString('N'))
$backup=Join-Path $parent ('DocPilot-backup-'+[Guid]::NewGuid().ToString('N'))
$replaced=New-Object 'System.Collections.Generic.List[object]'
function Invoke-FileOperation([scriptblock]$operation) {
    for($attempt=0;$attempt -lt 40;$attempt++) {
        try { & $operation; return }
        catch {if($attempt -eq 39){throw};Start-Sleep -Milliseconds 250}
    }
}
function Restore-Program([string]$backupPath, $entries) {
    $failed=$false
    foreach($entry in @($entries | Sort-Object -Property order -Descending)) {
        $relative=[string]$entry.path
        $destination=[IO.Path]::GetFullPath((Join-Path $target $relative))
        if(-not $destination.StartsWith($target.TrimEnd([IO.Path]::DirectorySeparatorChar)+[IO.Path]::DirectorySeparatorChar,[StringComparison]::OrdinalIgnoreCase)){throw 'Chemin de restauration invalide.'}
        $saved=Join-Path $backupPath $relative
        try {
            if(Test-Path -LiteralPath $saved) {
                Invoke-FileOperation {
                    if(Test-Path -LiteralPath $destination){[IO.File]::Replace($saved,$destination,[NullString]::Value)}
                    else {[IO.File]::Move($saved,$destination)}
                }
            } elseif(-not $entry.existed -and (Test-Path -LiteralPath $destination)) {
                Invoke-FileOperation { [IO.File]::Delete($destination) }
            }
        } catch {$failed=$true;Write-Warning ('Restauration à terminer : '+$destination)}
    }
    return (-not $failed)
}
function Read-RecoveryPlan([string]$backupPath) {
    $journalFile=Join-Path $backupPath 'recovery.json'
    if(-not (Test-Path -LiteralPath $journalFile)){throw 'Ancienne sauvegarde sans journal : restauration automatique impossible.'}
    $plan=Get-Content -LiteralPath $journalFile -Raw | ConvertFrom-Json
    $known=@{}
    foreach($entry in @($plan)) {
        $path=[string]$entry.path
        if(-not $path -or [IO.Path]::IsPathRooted($path) -or $path -match '(^|[\\/])\.\.([\\/]|$)' -or $entry.existed -isnot [bool] -or $null -eq $entry.order -or $known.ContainsKey($path)){throw 'Journal de restauration invalide.'}
        $known[$path]=$true
    }
    return $plan
}
# Serialize direct installer invocations as well as the updater's child process.
# Windows releases this handle automatically even if PowerShell is terminated.
$installGuard=[IO.File]::Open((Join-Path $parent '.DocPilot-installer.lock'),'OpenOrCreate','ReadWrite','None')
try {
if($RecoverBackup) {
    $RecoverBackup=(Get-Item -LiteralPath $RecoverBackup).FullName
    if((Split-Path $RecoverBackup -Parent) -ne $parent -or (Split-Path $RecoverBackup -Leaf) -notmatch '^DocPilot-backup-[0-9a-f]{32}$'){throw 'Dossier de sauvegarde invalide.'}
    if(-not (Test-Path -LiteralPath (Join-Path $RecoverBackup 'recovery.json'))){throw 'Ancienne sauvegarde sans journal : restauration automatique impossible. Sauvegarde intacte ; faites vérifier le programme avant toute reprise.'}
    $journal=Read-RecoveryPlan $RecoverBackup
    if(-not (Restore-Program $RecoverBackup $journal)){throw "Restauration incomplète. Sauvegarde conservée : $RecoverBackup"}
    Remove-Item -LiteralPath $RecoverBackup -Recurse -Force
    Write-Host 'Programme précédent restauré.'
    return
}
# Older, unjournalled backups are retained for manual inspection.
$pending=@(Get-ChildItem -LiteralPath $parent -Filter 'DocPilot-backup-*' -Directory | Where-Object {
    $_.Name -match '^DocPilot-backup-[0-9a-f]{32}$' -and (Test-Path -LiteralPath (Join-Path $_.FullName 'recovery.json'))
} | Sort-Object CreationTimeUtc -Descending)
foreach($previous in $pending) {
    $previousPlan=Read-RecoveryPlan $previous.FullName
    if(-not (Restore-Program $previous.FullName $previousPlan)){throw ('Restauration à terminer avant installation : '+$previous.FullName)}
    Remove-Item -LiteralPath $previous.FullName -Recurse -Force
}
try {
    New-Item -ItemType Directory -Force -Path $stage | Out-Null
    $stage=(Get-Item -LiteralPath $stage).FullName
    Get-ChildItem -LiteralPath $source -Force | Where-Object {$_.Name -ne 'Install-DocPilot.ps1'} | ForEach-Object {
        Copy-Item -LiteralPath $_.FullName -Destination $stage -Recurse -Force
    }
    $sourceHash=(File-Sha256 (Join-Path $source 'DocPilot.exe'))
    if((File-Sha256 (Join-Path $stage 'DocPilot.exe')) -ne $sourceHash){throw 'Vérification du programme échouée.'}
    if(-not (Test-Path -LiteralPath (Join-Path $stage 'web\index.html'))){throw 'Interface absente du paquet.'}
    New-Item -ItemType Directory -Force -Path $target,$backup | Out-Null
    $marker=Join-Path $stage 'version.json'
    if(-not [IO.File]::Exists($marker)){throw 'Marqueur de version absent du paquet.'}
    $version=([IO.File]::ReadAllText($marker) | ConvertFrom-Json).version
    if([string]$version -notmatch '^v[0-9]+\.[0-9]+\.[0-9]+(?:-beta\.[0-9]+)?$'){throw 'Marqueur de version invalide.'}
    # A partial replacement never advertises the target version before web assets are present.
    $binary=Join-Path $stage 'DocPilot.exe'
    $files=@(Get-ChildItem -LiteralPath $stage -Recurse -File -Force | Where-Object {$_.FullName -ne $marker -and $_.FullName -ne $binary} | Sort-Object FullName)
    $files+=Get-Item -LiteralPath $binary
    $files+=Get-Item -LiteralPath $marker
    $plan=New-Object 'System.Collections.Generic.List[object]'
    # Reject existing locks before changing any file. Atomic replacement remains the final guard.
    foreach($file in $files) {
        $destination=Join-Path $target $file.FullName.Substring($stage.Length+1)
        $existed=Test-Path -LiteralPath $destination
        $plan.Add([pscustomobject]@{path=$file.FullName.Substring($stage.Length+1);existed=$existed;order=$plan.Count})
        if($existed) {
            Invoke-FileOperation { $handle=[IO.File]::Open($destination,'Open','ReadWrite','None');$handle.Dispose() }
        }
    }
    if(@(Get-InstalledProcesses).Count -gt 0){throw 'DocPilot a redémarré. Aucun fichier remplacé.'}
    # Persist the complete plan once: the package contains thousands of files.
    # A saved file proves that its atomic replacement committed; otherwise old files stay untouched.
    $journalFile=Join-Path $backup 'recovery.json'
    $journalTemp=$journalFile+'.pending'
    ConvertTo-Json -InputObject @($plan.ToArray()) | Set-Content -LiteralPath $journalTemp -Encoding UTF8
    [IO.File]::Move($journalTemp,$journalFile)
    Write-Host ('Remplacement de '+$files.Count+' fichiers du programme...')
    # Keep the root directory stable: an old updater can still use it as its cwd.
    # Replace only package files; unrelated private files remain untouched.
    foreach($file in $files) {
        $relative=$file.FullName.Substring($stage.Length+1)
        $destination=Join-Path $target $relative
        $saved=Join-Path $backup $relative
        [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($destination))
        [void][IO.Directory]::CreateDirectory([IO.Path]::GetDirectoryName($saved))
        $existed=Test-Path -LiteralPath $destination
        $replaced.Add([pscustomobject]@{path=$relative;existed=$existed;order=$replaced.Count})
        Invoke-FileOperation {
            if($existed){[IO.File]::Replace($file.FullName,$destination,$saved)}
            else {[IO.File]::Move($file.FullName,$destination)}
        }
    }
    # Atomic completion marker: a crash during subsequent cleanup must never trigger a rollback.
    $complete=Join-Path $parent ('DocPilot-complete-'+[IO.Path]::GetFileName($backup).Substring(16))
    [IO.Directory]::Move($backup,$complete)
} catch {
    $failure=$_
    if(-not (Restore-Program $backup $replaced.ToArray())){throw ('Installation interrompue. Sauvegarde conservée dans '+$backup+'. Relancez ce script avec -RecoverBackup "'+$backup+'". '+$failure.Exception.Message)}
    if(Test-Path -LiteralPath $backup){Remove-Item -LiteralPath $backup -Recurse -Force}
    throw $failure
} finally {
    if(Test-Path -LiteralPath $stage){Remove-Item -LiteralPath $stage -Recurse -Force -ErrorAction SilentlyContinue}
}
if($complete -and (Test-Path -LiteralPath $complete)){Remove-Item -LiteralPath $complete -Recurse -Force -ErrorAction SilentlyContinue}

try {
$shell = New-Object -ComObject WScript.Shell
$shortcutPaths = @(
    (Join-Path $env:APPDATA 'Microsoft\Windows\Start Menu\Programs\DocPilot.lnk'),
    (Join-Path ([Environment]::GetFolderPath('Desktop')) 'DocPilot.lnk')
)
foreach ($shortcutPath in $shortcutPaths) {
    $shortcut = $shell.CreateShortcut($shortcutPath)
    $shortcut.TargetPath = $installedExe
    $shortcut.WorkingDirectory = $target
    $shortcut.Description = 'DocPilot - classement des documents'
    $icon = Join-Path $target 'assets\docpilot.ico'
    if (Test-Path -LiteralPath $icon) { $shortcut.IconLocation = $icon }
    $shortcut.Save()
}
} catch { Write-Warning ('Programme installé ; raccourci indisponible : '+$_.Exception.Message) }
Write-Host "DocPilot installé : $target"
Write-Host 'Lancez DocPilot depuis le Bureau ou le menu Démarrer.'
Write-Host 'Vos documents et informations de connexion sont conservés.'
} finally {
    $installGuard.Dispose()
}
