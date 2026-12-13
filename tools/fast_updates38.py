"""Speed up the integrity checks of the beta 37 Windows updater.

Keep both the original PowerShell hash loop for managed desktops that disallow
Add-Type and the full verified package fallback. Never accept partial results.
"""
import hashlib

BASE_UPDATER_SHA = "9c3bcf31f48fe1366a8b6714541e0f10a399d17b14e9a26a14d167472e45e791"

_DISPLAY = r"""function Reset-UpdateProgress {
    $script:overall=0
    $script:progressKind='full'
    $script:fallbackStart=5
}
function Start-FullRecovery {
    # Reserve the already earned progress, including a failure in the last hash batch.
    $script:fallbackStart=[Math]::Max(5,[int]$script:overall)
    $script:progressKind='fallback'
}
function Get-OverallProgress([string]$phase,[Nullable[int]]$fraction) {
    $part=[Math]::Min(100,[Math]::Max(0,[int]$fraction))
    $delta=$script:progressKind -eq 'delta'
    $fallback=$script:progressKind -eq 'fallback'
    # Delta archives are unpacked BEFORE the installed files are checked.
    # Full packages are checked BEFORE they are unpacked. No clock-based progress.
    switch ($phase) {
        'current' { $value=100 }
        'complete' { $value=100 }
        'waiting' { $value=if ($fallback) {93} else {85} }
        'installing' { $value=if ($fallback) {95} else {90} }
        'downloading' { $value=5+40*$part/100 }
        'verifying' { $value=if ($delta) {55+30*$part/100} else {45+20*$part/100} }
        'extracting' { $value=if ($delta) {45+10*$part/100} else {65+20*$part/100} }
        default { $value=$script:overall }
    }
    if ($fallback -and $phase -in @('downloading','verifying','extracting')) {
        $value=$script:fallbackStart+(92-$script:fallbackStart)*($value-5)/80
    }
    $script:overall=[Math]::Max([int]$script:overall,[int][Math]::Floor([double]$value))
    return $script:overall
}
function Get-StepTitle([string]$phase,[string]$advice) {
    switch ($phase) {
        'checking' { return 'Recherche de la mise à jour' }
        'downloading' { return 'Téléchargement' }
        'verifying' { return 'Vérification des fichiers' }
        'extracting' { return 'Préparation des fichiers' }
        'waiting' { return 'Fin des traitements en cours' }
        'installing' { return 'Installation' }
        'complete' { return 'Mise à jour terminée' }
        'current' { return 'DocPilot est à jour' }
        default { return $advice }
    }
}
function Show-UpdateFailure([string]$advice) {
    $percentage.Visible=$false
    $label.SetBounds(24,12,412,138)
    $label.Text=$advice
    $button.Visible=$true
    $button.Enabled=$true
}
Reset-UpdateProgress
$form=$null
if ($ShowProgress) {
    Add-Type -AssemblyName System.Windows.Forms
    Add-Type -AssemblyName System.Drawing
    [Windows.Forms.Application]::EnableVisualStyles()
    $form=New-Object Windows.Forms.Form
    $form.Text='DocPilot'
    $form.AutoScaleMode='Dpi'
    $form.ClientSize=[Drawing.Size]::new(460,218)
    $form.StartPosition='CenterScreen'
    $form.FormBorderStyle='FixedDialog'
    $form.MaximizeBox=$false
    $form.MinimizeBox=$false
    $form.ControlBox=$false
    $form.BackColor=[Drawing.Color]::White
    $percentage=New-Object Windows.Forms.Label
    $percentage.SetBounds(12,24,436,100)
    $percentage.Font=[Drawing.Font]::new('Segoe UI Semibold',48)
    $percentage.ForeColor=[Drawing.Color]::FromArgb(119,36,59)
    $percentage.TextAlign='MiddleCenter'
    $percentage.Text='0 %'
    $label=New-Object Windows.Forms.Label
    $label.SetBounds(12,122,436,54)
    $label.Font=[Drawing.Font]::new('Segoe UI',14)
    $label.ForeColor=[Drawing.Color]::FromArgb(38,42,54)
    $label.TextAlign='MiddleCenter'
    $label.Text=Get-StepTitle 'checking' ''
    $button=New-Object Windows.Forms.Button
    $button.Text='Fermer'
    $button.SetBounds(174,156,112,38)
    $button.Visible=$false
    $button.Enabled=$false
    $button.Add_Click({$form.Close()})
    $form.Controls.AddRange(@($percentage,$label,$button))
    $form.Show()
}
"""

_TELEMETRY = r"""
$script:updateClock=[Diagnostics.Stopwatch]::StartNew()
$script:updatePhase=''
$script:phaseAt=0
function Write-UpdateLog([string]$text) {
    try {
        $line=(Get-Date -Format o)+' [+'+$script:updateClock.ElapsedMilliseconds+' ms] '+$text
        [IO.File]::AppendAllText($log,$line+[Environment]::NewLine,[Text.Encoding]::UTF8)
    } catch {
        # A locked log must never interrupt an installation.
    }
}
function Write-UpdatePhase([string]$phase) {
    if ($phase -eq $script:updatePhase) { return }
    $labels=@{
        checking='Recherche de la dernière version'
        current='DocPilot est déjà à jour'
        downloading='Téléchargement'
        verifying='Contrôle des fichiers'
        extracting='Préparation des fichiers'
        waiting='Attente de la fin des traitements'
        installing='Installation'
        complete='Installation terminée'
        error='Mise à jour interrompue'
    }
    $now=$script:updateClock.ElapsedMilliseconds
    if ($script:updatePhase) {
        Write-UpdateLog ($labels[$script:updatePhase]+' en '+($now-$script:phaseAt)+' ms.')
    }
    $script:phaseAt=$now
    $script:updatePhase=$phase
    Write-UpdateLog ($labels[$phase]+'.')
}
function Get-UpdateAdvice {
    switch ($script:updatePhase) {
        'checking' { return 'La recherche a échoué. Vérifiez Internet puis relancez la mise à jour.' }
        'downloading' { return 'Téléchargement interrompu. Vérifiez Internet et l''espace libre puis réessayez.' }
        'verifying' { return 'Le paquet n''a pas pu être vérifié. Relancez la mise à jour pour le télécharger à nouveau.' }
        'extracting' { return 'Préparation impossible. Vérifiez l''espace libre puis relancez la mise à jour.' }
        'waiting' { return 'Attendez la fin du traitement des factures puis relancez la mise à jour.' }
        'complete' { return 'La mise à jour est installée. Ouvrez DocPilot depuis le menu Démarrer.' }
        default { return 'Installation interrompue. Fermez DocPilot et réessayez. Si le problème persiste, contactez le support.' }
    }
}
"""

_EXTRACT = r"""function Extract-Archive([string]$archive,[string]$destination) {
    Add-Type -AssemblyName System.IO.Compression.FileSystem
    $root=[IO.Path]::GetFullPath($destination).TrimEnd('\')+'\'
    [void][IO.Directory]::CreateDirectory($root)
    $zipFile=[IO.Compression.ZipFile]::OpenRead($archive)
    try {
        $count=0;$total=$zipFile.Entries.Count
        $lastDirectory=$root
        $clock=[Diagnostics.Stopwatch]::StartNew()
        foreach ($entry in $zipFile.Entries) {
            $name=$entry.FullName
            if ([IO.Path]::IsPathRooted($name) -or $name.Contains(':')) { throw 'Chemin invalide dans le paquet.' }
            $path=[IO.Path]::GetFullPath([IO.Path]::Combine($root,$name))
            if (-not $path.StartsWith($root,[StringComparison]::OrdinalIgnoreCase)) { throw 'Chemin invalide dans le paquet.' }
            if ($name.EndsWith('/') -or $name.EndsWith('\')) {
                [void][IO.Directory]::CreateDirectory($path)
            } else {
                $directory=[IO.Path]::GetDirectoryName($path)
                if ($directory -cne $lastDirectory) {
                    [void][IO.Directory]::CreateDirectory($directory)
                    $lastDirectory=$directory
                }
                [IO.Compression.ZipFileExtensions]::ExtractToFile($entry,$path,$true)
            }
            $count++
            if ($count -eq $total -or $clock.ElapsedMilliseconds -ge 250) {
                Update-Progress 'extracting' ('Préparation de '+$count+' fichiers sur '+$total+'…') ([int](100*$count/$total))
                $clock.Restart()
            }
        }
        Write-UpdateLog ($count.ToString()+' fichiers et dossiers préparés.')
    } finally { $zipFile.Dispose() }
}
"""

_CHECK = r"""function Initialize-HashBatch {
    if ('DocPilot38.HashBatch' -as [type]) { return $true }
    try {
        Add-Type -ErrorAction Stop -TypeDefinition @'
using System;
using System.IO;
using System.Security.Cryptography;
using System.Threading.Tasks;

namespace DocPilot38 {
    public static class HashBatch {
        public static void Verify(string root, string[] paths, string[] digests, int first, int last) {
            var options = new ParallelOptions { MaxDegreeOfParallelism = Math.Min(4, Environment.ProcessorCount) };
            Parallel.For(first, last, options, i => {
                string path = Path.GetFullPath(Path.Combine(root, paths[i]));
                if (!path.StartsWith(root, StringComparison.OrdinalIgnoreCase) || !File.Exists(path))
                    throw new InvalidDataException();
                using (SHA256 sha = SHA256.Create())
                using (FileStream stream = File.OpenRead(path)) {
                    string digest = BitConverter.ToString(sha.ComputeHash(stream)).Replace("-", "").ToLowerInvariant();
                    if (!String.Equals(digest, digests[i], StringComparison.Ordinal))
                        throw new InvalidDataException();
                }
            });
        }
    }
}
'@
        return $true
    } catch { return $false }
}
function Confirm-ExistingFiles([string]$root, $manifest) {
    $entries=$manifest.unchanged
    if ($entries -isnot [array] -or $entries.Count -eq 0) { throw 'Liste de fichiers absente.' }
    $total=$entries.Count
    $paths=[string[]]::new($total)
    $digests=[string[]]::new($total)
    for ($i=0;$i -lt $total;$i++) {
        $entry=$entries[$i]
        if ($entry -isnot [array] -or $entry.Count -ne 2 -or $entry[0] -isnot [string] -or
                $entry[1] -isnot [string] -or $entry[1] -cnotmatch '^[a-f0-9]{64}$' -or
                [IO.Path]::IsPathRooted($entry[0]) -or $entry[0].Contains(':')) { throw 'Entrée invalide' }
        $paths[$i]=$entry[0]
        $digests[$i]=$entry[1]
    }
    if (Initialize-HashBatch) {
        $clock=[Diagnostics.Stopwatch]::StartNew()
        for ($first=0;$first -lt $total;$first+=128) {
            $last=[Math]::Min($total,$first+128)
            [DocPilot38.HashBatch]::Verify($root,$paths,$digests,$first,$last)
            if ($last -eq $total -or $clock.ElapsedMilliseconds -ge 250) {
                Update-Progress 'verifying' ('Contrôle de '+$last+' fichiers sur '+$total+'…') ([int](100*$last/$total))
                $clock.Restart()
            }
        }
    } else {
        Write-UpdateLog 'Vérification classique des fichiers. Le contrôle parallèle est indisponible.'
__SERIAL__
    }
    Write-UpdateLog ($total.ToString()+' fichiers installés vérifiés par SHA-256.')
}
"""


def patch_updater(original: bytes) -> bytes:
    """Patch only the reviewed script. Preserve Windows PowerShell encoding."""
    if hashlib.sha256(original).hexdigest() != BASE_UPDATER_SHA:
        raise ValueError("Programme de mise à jour source inattendu")
    script = original.decode("utf-8-sig").replace("\r\n", "\n")

    def replace(old, new):
        nonlocal script
        if script.count(old) != 1:
            raise ValueError("Hook du programme de mise à jour absent ou ambigu " + old[:48])
        script = script.replace(old, new)

    def region(start, stop):
        i = script.index(start)
        return script[i:script.index(stop, i)]

    replace(region("$form=$null", "function Update-Progress("), _DISPLAY + _TELEMETRY + "\n")
    replace("    $payload=@{status=$phase;", """    Write-UpdatePhase $phase
    $percent=Get-OverallProgress $phase $percent
    $message=Get-StepTitle $phase $message
    $payload=@{status=$phase;progress_scope='overall';""")
    replace("    $temporary=$statusFile+", """    if (($Restart -or $ShowProgress) -and $phase -eq 'complete') { $payload.acknowledged=$true }
    $temporary=$statusFile+""")
    replace(region("        $label.Text=$message", "        [Windows.Forms.Application]::DoEvents()"),
            """        if ($phase -eq 'error') { Show-UpdateFailure $message }
        else {
            $percentage.Text=([string]$percent)+' %'
            $label.Text=$message
        }
""")
    replace("    } finally {$output.Dispose();$stream.Dispose();$response.Dispose()}",
            """        Write-UpdateLog ($received.ToString()+' octets téléchargés.')
    } finally {$output.Dispose();$stream.Dispose();$response.Dispose()}""")
    replace("        Update-Progress 'downloading' 'Téléchargement des fichiers modifiés…'",
            """        $script:progressKind='delta'
        Update-Progress 'downloading' 'Téléchargement des fichiers modifiés…'""")

    serial = region("        foreach ($entry in $manifest.unchanged)", "        [IO.File]::Delete($manifestPath)")
    replace(serial, "        Confirm-ExistingFiles $root $manifest\n")
    replace(region("function Extract-Archive(", "function Get-VerifiedDelta("),
            _EXTRACT + "\n" + _CHECK.replace("__SERIAL__", serial.rstrip()) + "\n")

    # All values entering updater.log are fixed phrases, counters or validated version tags.
    for anchor, reason in (
        ("if ($delta.Count", "Mise à jour rapide indisponible pour cette version."),
        ("if ($asset.browser_download_url", "Source ou empreinte du paquet rapide non reconnue."),
        ("if ([IO.File]::Exists([IO.Path]::Combine($backup", "Restauration précédente à terminer."),
    ):
        line = region(anchor, "\n")
        replace(line, line.replace("return $false", "Write-UpdateLog '" + reason + " Utilisation du paquet complet.'; return $false"))
    for line, reason in (
        ("Download-Archive $asset.browser_download_url $package", "Téléchargement du paquet rapide interrompu."),
        ("if ((File-Sha256 $package)", "Empreinte du paquet rapide incorrecte."),
        ("Extract-Archive $package $stage", "Le paquet rapide ne peut pas être extrait."),
        ("$manifestPath=Join-Path $stage", "La liste des fichiers ne correspond pas à cette version."),
        ("Confirm-ExistingFiles $root $manifest", "Le contrôle des fichiers installés a échoué."),
        ("[IO.File]::Delete($manifestPath)", "Préparation du paquet rapide impossible."),
    ):
        replace("        " + line, "        $reason='" + reason + "'\n        " + line)
    replace("        Update-Progress 'downloading' 'Passage au paquet complet vérifié…'",
            """        Start-FullRecovery
        Write-UpdateLog ($reason+' Utilisation du paquet complet.')
        Update-Progress 'downloading' 'DocPilot télécharge le paquet complet pour terminer la mise à jour…'""")
    replace("        $expected=$archive.digest.Substring(7)",
            "        Write-UpdateLog 'Mise à jour rapide vérifiée.'\n        $expected=$archive.digest.Substring(7)")

    # A restart runs unattended. Publish the acknowledgement atomically, before opening DocPilot.
    wait = "if($form){$button.Enabled=$true;while($form.Visible){[Windows.Forms.Application]::DoEvents();Start-Sleep -Milliseconds 100}}"
    replace("100; " + wait + "; return", "100; if($form){$form.Close()}; return")
    replace(region("    Update-Progress 'complete'", "    if ($Restart) { Start-Process"),
            "    Update-Progress 'complete' 'Mise à jour terminée' 100\n")
    replace("    Add-Content -LiteralPath $log -Value ((Get-Date -Format o)+' installed '+$release.tag_name)",
            "    if ($form) { $form.Close() }\n    Write-UpdateLog ('Version '+$release.tag_name+' installée.')")
    replace(region("    if($owned){Update-Progress 'error'", "} finally {\n    if (Test-Path -LiteralPath $temp)"),
            """    if ($owned) {
        $advice=Get-UpdateAdvice
        Write-UpdateLog $advice
        Update-Progress 'error' $advice
    } elseif ($form) { Show-UpdateFailure 'Une mise à jour est déjà en cours.' }
    if($form){$button.Enabled=$true;while($form.Visible){[Windows.Forms.Application]::DoEvents();Start-Sleep -Milliseconds 100}}
    throw
""")
    return script.replace("\n", "\r\n").encode("utf-8-sig")
