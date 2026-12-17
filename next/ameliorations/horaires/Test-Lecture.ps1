# 100 % local, aucune session Outlook. Windows PowerShell 5.1 et PowerShell 7.
$ErrorActionPreference = 'Stop'
$source = Join-Path $PSScriptRoot 'Lecture.ps1'
$text = [IO.File]::ReadAllText($source)
# Exécuter les fonctions métier sans charger la fonction d'accès à Outlook.
$start = $text.IndexOf('function Find-DocPilotInboxFolder')
if ($start -lt 0) { throw 'Script inattendu' }
$functions = $text.Substring($start)
if ($functions -match 'GetActiveObject|New-Object\s+-ComObject|Start-Process') { throw 'Accès réel interdit' }
. ([scriptblock]::Create($functions))
function Get-DocPilotOutlookNamespace { return $script:mockSession }
function Assert-DocPilotTest($ok, $why) {
    if (-not $ok) { throw $why }
}
function New-TestOutlookFolder($name,$id,$store) {
    $props=[pscustomobject]@{Kind=1;Hidden=$false}
    $props | Add-Member ScriptMethod GetProperty {
        param($uri)
        if ($uri.EndsWith('0x36010003')) { return $this.Kind }
        if ($uri.EndsWith('0x10F4000B')) { return $this.Hidden }
        throw 'Attribut inattendu'
    }
    [pscustomobject]@{Name=$name;EntryID=$id;StoreID=$store;DefaultItemType=0;Folders=@();Items=$null;PropertyAccessor=$props}
}
function New-TestOutlookStore($id,$inbox) {
    $root = New-TestOutlookFolder 'Root' ('mailbox-'+$id) $id
    if ($inbox) { $root.Folders=@($inbox) }
    $s=[pscustomobject]@{StoreID=$id;Inbox=$inbox;Root=$root;DisplayName=('Compte fictif '+$id);Special=@{}}
    $s | Add-Member ScriptMethod GetRootFolder { return $this.Root }
    $s | Add-Member ScriptMethod GetDefaultFolder {
        param($code)
        if ($code -eq 6) { return $this.Inbox }
        return $this.Special[$code]
    }
    return $s
}
function New-TestOutlookAttachment($index,$name,$properties,$data='%PDF-1.7') {
    $props=[pscustomobject]@{Map=$properties}
    $props | Add-Member ScriptMethod GetProperty {
        param($uri)
        $tag = $uri.Split('/')[-1]
        if ($this.Map.ContainsKey($tag)) { return $this.Map[$tag] }
        throw [Runtime.InteropServices.COMException]::new('Absent',-2147221233)
    }
    $a=[pscustomobject]@{Index=$index;FileName=$name;Type=1;PropertyAccessor=$props;Data=$data;Size=$data.Length}
    $a | Add-Member ScriptMethod SaveAsFile {
        param($dest)
        if ($this.Data -eq 'fail') { throw 'objet-confidentiel' }
        [IO.File]::WriteAllText($dest,$this.Data,[Text.Encoding]::ASCII)
        $null=$script:saved.Add($this.Index)
    }
    return $a
}
function New-TestOutlookMessage($entry,$date,$folder,$attachments) {
    $m=[pscustomobject]@{Class=43;EntryID=$entry;Parent=$folder;ReceivedTime=$date;Sent=$true;UnRead=$true;Attachments=$attachments}
    foreach ($property in 'Body','HTMLBody','Subject','SenderEmailAddress') {
        $m | Add-Member ScriptProperty $property { throw 'Accès interdit à un champ privé' }
    }
    return $m
}
function Assert-DocPilotReadRefused($parameters,$errorText) {
    $blocked=$false
    try { $null=Read-DocPilotOutlook @parameters } catch {
        $blocked=$true
        Assert-DocPilotTest ($_.Exception.Message -notmatch 'objet-confidentiel|savon-secret') 'Fuite de données'
    }
    Assert-DocPilotTest $blocked $errorText
}
function New-TestPrivateDirectory {
    $name=[guid]::NewGuid().ToString('N')
    $path=[IO.Path]::Combine($PSScriptRoot,$name)
    $null=[IO.Directory]::CreateDirectory($path)
    $null=$script:tempFolders.Add($path)
    return $path
}
$script:tempFolders=New-Object 'Collections.Generic.List[string]'
$script:saved=New-Object 'Collections.Generic.List[int]'
try {
    $inbox=New-TestOutlookFolder 'Réception' 'root' 's-1'
    $inbox2=New-TestOutlookFolder 'Réception' 'root2' 's-2'
    $chosen=New-TestOutlookFolder 'Factures' 'f-1' 's-1'
    $other=New-TestOutlookFolder 'Factures' 'f-2' 's-2'
    $copied=New-TestOutlookFolder 'Brouillons' 'draft' 's-1'
    $copied.Folders=@(New-TestOutlookFolder 'Factures' 'bad' 's-1')
    $wrong=New-TestOutlookFolder 'factures' 'lowercase' 's-1'
    $sub=New-TestOutlookFolder 'savon-secret' 'sub' 's-1'
    $sub.Folders=@($chosen)
    $inbox.Folders=@($wrong,$copied,$sub)
    $inbox2.Folders=@($other)
    $script:mockSession=[pscustomobject]@{Stores=@(
        (New-TestOutlookStore 's-1' $inbox),
        (New-TestOutlookStore 's-2' $inbox2),
        (New-TestOutlookStore 's-3' $null)
    )}
    $found=@(Get-DocPilotOutlookFolders)
    Assert-DocPilotTest ($found.Count -eq 2 -and $found[0].FolderId -eq 'f-1' -and $found[1].StoreId -eq 's-2') 'Dossiers mal sélectionnés'
    Assert-DocPilotTest (($found[0].PSObject.Properties.Name -join ',') -ceq 'StoreId,FolderId,Label') 'Propriétés inattendues'
    Assert-DocPilotTest (($found.Label -join ' ') -notmatch 'savon-secret') 'Nom de dossier privé divulgué'
    $storeOne=$script:mockSession.Stores[0]
    $custom=New-TestOutlookFolder 'Comptabilité 2026' 'custom' 's-1'
    $child=New-TestOutlookFolder 'Fournisseurs' 'child' 's-1'
    $custom.Folders=@($child)
    $search=New-TestOutlookFolder 'Vue virtuelle' 'search' 's-1'
    $search.PropertyAccessor.Kind=2
    $hidden=New-TestOutlookFolder 'Masqué' 'hidden' 's-1'
    $hidden.PropertyAccessor.Hidden=$true
    $calendar=New-TestOutlookFolder 'Agenda' 'calendar' 's-1'
    $calendar.DefaultItemType=1
    $storeOne.Root.Folders=@($custom,$calendar,$search,$inbox,$hidden)
    foreach ($code in 3,4,5,16,19,20,21,22,23,25) {
        $special=New-TestOutlookFolder 'Nom renommé' ('special-'+$code) 's-1'
        $special.Folders=@(New-TestOutlookFolder 'Factures' ('invalid-'+$code) 's-1')
        $storeOne.Special[$code]=$special
        $storeOne.Root.Folders+=$special
    }
    $tree=@(Get-DocPilotOutlookTree)
    $one=@($tree | Where-Object { $_.StoreId -eq 's-1' })
    Assert-DocPilotTest (($one.FolderId -join ',') -ceq 'mailbox-s-1,root,lowercase,sub,f-1,custom,child') 'Liste, ordre ou exclusions incorrects'
    Assert-DocPilotTest (($one[0].PSObject.Properties.Name -join ',') -ceq 'StoreId,FolderId,ParentId,Label,Selectable') 'Contrat de sortie incorrect'
    Assert-DocPilotTest (-not $one[0].Selectable -and $one[0].ParentId -ceq '' -and $one[0].Label -ceq $storeOne.DisplayName) 'Racine incorrecte'
    Assert-DocPilotTest ($one[1].Selectable -is [bool] -and $one[1].Selectable -and $one[1].ParentId -ceq $one[0].FolderId) 'Réception incorrecte'
    Assert-DocPilotTest ($one[-1].Label -ceq 'Fournisseurs' -and $one[-1].ParentId -ceq 'custom') 'Dossier personnel absent'
    $t=[datetime]::new(2026,1,16,12,0,1,[DateTimeKind]::Utc)
    $end=$t.AddHours(1)
    $good=New-TestOutlookAttachment 1 'savon-secret.PDF' @{}
    $second=New-TestOutlookAttachment 2 '..\..\nom.pdf' @{'0x370B0003'=-1}
    $badLink=New-TestOutlookAttachment 3 'lien.pdf' @{}
    $badLink.Type=5
    $attachments=@(
        $good,$second,$badLink,
        (New-TestOutlookAttachment 4 'faux.pdf' @{} 'non-pdf'),
        (New-TestOutlookAttachment 5 'faux.pdf.exe' @{}),
        (New-TestOutlookAttachment 6 'inline.pdf' @{'0x3716001F'='inline; filename=test.pdf'}),
        (New-TestOutlookAttachment 7 'cid.pdf' @{'0x3712001F'='cid'}),
        (New-TestOutlookAttachment 8 'image.pdf' @{'0x3713001F'='image'}),
        (New-TestOutlookAttachment 9 'hidden.pdf' @{'0x7FFE000B'=$true}),
        (New-TestOutlookAttachment 10 'html.pdf' @{'0x37140003'=4}),
        (New-TestOutlookAttachment 11 'rtf.pdf' @{'0x370B0003'=0})
    )
    $cidPdf=New-TestOutlookAttachment 12 'facture.pdf' @{'0x3712001F'='cid';'0x370B0003'=-1;'0x370E001F'='application/pdf'}
    $inlinePdf=New-TestOutlookAttachment 13 'image.pdf' @{'0x3712001F'='cid';'0x370B0003'=-1;'0x370E001F'='application/pdf';'0x3716001F'='inline'}
    Assert-DocPilotTest ((Test-DocPilotPdfAttachment $cidPdf) -and !(Test-DocPilotPdfAttachment $inlinePdf)) 'PDF ordinaire avec Content-ID non reconnu ou confusion avec pièce intégrée'
    $active=New-TestOutlookMessage 'm-1' $t $chosen $attachments
    $draft=New-TestOutlookMessage 'draft' $t $chosen @($good)
    $draft.Sent=$false
    $task=New-TestOutlookMessage 'notmail' $t $chosen @($good)
    $task.Class=48
    $items=[pscustomobject]@{Data=@(
        $active,$draft,$task,
        (New-TestOutlookMessage 'm-2' $end.AddTicks(-1).ToLocalTime() $chosen @($good)),
        (New-TestOutlookMessage 'm-3' $t.AddTicks(-1) $chosen @($good)),
        (New-TestOutlookMessage 'm-4' $end $chosen @($good)),
        (New-TestOutlookMessage 'm-5' $t $other @($good))
    )}
    $items | Add-Member ScriptMethod Restrict {
        param($query)
        if ($query -notmatch 'ReceivedTime.*AND.*ReceivedTime') { throw 'Fenêtre temporelle absente' }
        return $this.Data
    }
    $chosen.Items=$items
    $argsRead=@{StoreId='s-1';FolderId='f-1';SinceUtc=$t;UntilUtc=$end;Directory=New-TestPrivateDirectory}
    $first=@(Read-DocPilotOutlook @argsRead)
    Assert-DocPilotTest ($first.Count -eq 3 -and ($script:saved -join ',') -eq '1,2,4,1') 'Mauvaise sélection des pièces'
    Assert-DocPilotTest (@(Get-ChildItem -LiteralPath $argsRead.Directory -Force).Count -eq 3) 'Faux PDF conservé'
    Assert-DocPilotTest ($active.UnRead -and $first[0].ReceivedUtc -ceq $t.ToString('o')) 'Message ou date modifiés'
    Assert-DocPilotTest (@($first.Key | Sort-Object -Unique).Count -eq 3) 'Collision entre pièces'
    foreach ($entry in $first) {
        Assert-DocPilotTest (($entry.PSObject.Properties.Name -join ',') -ceq 'Key,File,ReceivedUtc') 'Données privées émises'
        Assert-DocPilotTest ($entry.Key -cmatch '^[a-f0-9]{64}$' -and $entry.File -cmatch '^[a-f0-9]{32}\.pdf$') 'Format non conforme'
    }
    Assert-DocPilotReadRefused $argsRead 'Dossier non vide accepté'
    $argsRead.Directory=New-TestPrivateDirectory
    $active.UnRead=$false
    $repeat=@(Read-DocPilotOutlook @argsRead)
    Assert-DocPilotTest (!$active.UnRead -and $repeat.Count -eq 3) 'Mail lu perdu ou modifié'
    Assert-DocPilotTest (($repeat.Key -join ',') -ceq ($first.Key -join ',') -and $repeat[0].File -cne $first[0].File) 'Clé instable'
    $argsRead.Directory=New-TestPrivateDirectory
    $argsRead.StoreId='s-2'
    Assert-DocPilotReadRefused $argsRead 'Autre compte accepté'
    $argsRead.StoreId='s-1'
    foreach ($fid in 'mailbox-s-1','bad','f-2','not-found','search','hidden','calendar','special-5','invalid-3') {
        $argsRead.FolderId=$fid
        Assert-DocPilotReadRefused $argsRead 'Dossier non autorisé accepté'
    }
    # Le choix d'un dossier n'autorise pas ses enfants. Le simulateur de
    # Restrict retourne volontairement un résultat provenant du sous-dossier.
    $custom.Items=$items
    $items.Data=@(
        (New-TestOutlookMessage 'm-6' $t $custom @($good)),
        (New-TestOutlookMessage 'm-7' $t $child @($second))
    )
    $argsRead.FolderId='custom'
    $copies=@(Read-DocPilotOutlook @argsRead)
    Assert-DocPilotTest ($copies.Count -eq 1 -and $copies[0].Key -ceq (Get-DocPilotAttachmentKey 's-1' 'm-6' 1)) 'Mauvais dossier lu'
    $argsRead.Directory=New-TestPrivateDirectory
    $custom.PropertyAccessor.Hidden=$true
    Assert-DocPilotReadRefused $argsRead 'Changement de droits ignoré'
    $custom.PropertyAccessor.Hidden=$false
    $items.Data=@($active)
    $argsRead.FolderId='f-1'
    $argsRead.UntilUtc=$t
    Assert-DocPilotReadRefused $argsRead 'Intervalle vide accepté'
    $argsRead.UntilUtc=$end
    $good.Size=26MB
    Assert-DocPilotReadRefused $argsRead 'PDF trop volumineux accepté'
    $good.Size=$good.Data.Length
    $good.Data='fail'
    Assert-DocPilotReadRefused $argsRead 'Échec de copie ignoré'
    $argsRead.Directory='\\invalid.example\not-local'
    Assert-DocPilotReadRefused $argsRead 'Chemin distant accepté'
    Write-Output 'OK Outlook simulé, sélection, dates, confidentialité, doublons et refus.'
} finally {
    foreach ($path in $script:tempFolders) {
        if ([IO.Path]::GetDirectoryName($path) -ne $PSScriptRoot -or [IO.Path]::GetFileName($path) -notmatch '^[a-f0-9]{32}$') { throw 'Test path' }
        foreach ($file in [IO.Directory]::GetFiles($path)) {
            if ([IO.Path]::GetFileName($file) -match '^[a-f0-9]{32}\.pdf$') { [IO.File]::Delete($file) }
        }
        [IO.Directory]::Delete($path,$false)
    }
}
