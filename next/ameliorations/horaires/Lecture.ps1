# Outlook classique déjà ouvert, Windows PowerShell 5.1. Aucune action à l'import.
function Get-DocPilotOutlookNamespace {
    try {
        $app = [Runtime.InteropServices.Marshal]::GetActiveObject('Outlook.Application')
        return $app.GetNamespace('MAPI')
    } catch {
        throw 'Ouvrez Outlook classique sur ce poste avant de relancer la lecture.'
    }
}

function Find-DocPilotInboxFolder {
    param($Folder, [string]$StoreId, [hashtable]$Seen)
    if (-not $Folder -or $Folder.StoreID -cne $StoreId -or
        [string]::IsNullOrWhiteSpace($Folder.EntryID) -or $Seen.ContainsKey($Folder.EntryID)) { return }
    $Seen[$Folder.EntryID] = $true
    # Les racines Envoyés, Brouillons et Éléments supprimés sont hors de la
    # boîte de réception. Écarter également les copies locales de ces arbres.
    if ($Folder.Name -in @('Brouillons','Éléments supprimés','Éléments envoyés','Courrier indésirable',
        'Drafts','Deleted Items','Sent Items','Junk Email','Entwürfe','Gelöschte Elemente',
        'Gesendete Elemente','Bozze','Posta eliminata','Posta inviata')) { return }
    if ([string]::Equals($Folder.Name, 'Factures', [StringComparison]::Ordinal) -and
        $Folder.DefaultItemType -eq 0) {
        # Ne jamais émettre l'objet COM vers les commandes publiques.
        [pscustomobject]@{ Folder = $Folder }
    }
    foreach ($child in $Folder.Folders) {
        Find-DocPilotInboxFolder -Folder $child -StoreId $StoreId -Seen $Seen
    }
}

function Get-DocPilotInboxRoot {
    param($Store)
    # olFolderInbox = 6. Certains magasins, par exemple les archives, n'en ont pas.
    try { return $Store.GetDefaultFolder(6) } catch { return $null }
}

function Get-DocPilotOutlookFolders {
    [CmdletBinding()]
    param()
    $ErrorActionPreference = 'Stop'
    $session = Get-DocPilotOutlookNamespace
    try {
        $account = 0
        foreach ($store in $session.Stores) {
            $account++
            $storeKey = [string]$store.StoreID
            if ([string]::IsNullOrWhiteSpace($storeKey)) { continue }
            $inbox = Get-DocPilotInboxRoot $store
            if (-not $inbox -or $inbox.StoreID -cne $storeKey) { continue }
            $ordinal = 0
            $seen = @{}
            foreach ($child in $inbox.Folders) {
                foreach ($match in (Find-DocPilotInboxFolder $child $storeKey $seen)) {
                    $ordinal++
                    [pscustomobject]@{
                        StoreId = $storeKey
                        FolderId = [string]$match.Folder.EntryID
                        Label = "Compte $account · Réception / Factures ($ordinal)"
                    }
                }
            }
        }
    } catch {
        throw 'Impossible de lister les dossiers Factures dans Outlook classique.'
    }
}

function Test-DocPilotMailFolder {
    param($Folder, $Context)
    try {
        if (-not $Folder -or $Folder.StoreID -cne $Context.StoreId -or $Folder.DefaultItemType -ne 0) { return $false }
        $id = [string]$Folder.EntryID
        if ([string]::IsNullOrWhiteSpace($id) -or $Context.Skip.ContainsKey($id)) { return $false }
        $Context.Skip[$id] = $true
        # Les identifiants des dossiers système priment sur les libellés, qui
        # peuvent être localisés ou renommés. Repli pour les magasins IMAP.
        $label = ([string]$Folder.Name).Trim()
        if (-not $label -or $label -in @(
            'Brouillons','Éléments supprimés','Éléments envoyés','Courrier indésirable',"Boîte d’envoi",
            "Boîte d'envoi",'Corbeille','Envoyés','Indésirables','Dossiers de recherche','Problèmes de synchronisation',
            'Flux RSS','Historique des conversations','Boîte de départ','Courrier indésirable (spam)',
            'Drafts','Deleted Items','Sent Items','Sent','Sent Mail','Trash','Junk','Junk Email','Junk E-mail',
            'Spam','Outbox','Search Folders','Sync Issues','RSS Feeds','Conversation History','All Mail',
            'Entwürfe','Gelöschte Elemente','Gesendete Elemente','Gesendet','Papierkorb','Postausgang',
            'Suchordner','Synchronisierungsprobleme','Bozze','Posta eliminata','Posta inviata',
            'Posta in uscita','Posta indesiderata','Cestino','Cartelle ricerche','Problemi di sincronizzazione'
        )) { return $false }
        # PR_FOLDER_TYPE = 1 : dossier ordinaire, jamais une recherche virtuelle.
        $accessor = $Folder.PropertyAccessor
        $kind = Get-DocPilotAttachmentProperty $accessor '0x36010003'
        if (($null -ne $kind -and $kind -ne 1) -or
            (Get-DocPilotAttachmentProperty $accessor '0x10F4000B')) { return $false }
        return $true
    } catch {
        # Ne jamais sélectionner une branche dont le type n'est pas vérifiable.
        return $false
    }
}

function Find-DocPilotMailNode {
    param($Folder, [string]$ParentId, $Context)
    if ($Context.Selected -or -not (Test-DocPilotMailFolder $Folder $Context)) { return }
    $id = [string]$Folder.EntryID
    if ($Context.Target) {
        if ($id -ceq $Context.Target) {
            $Context.Selected = $Folder
            return
        }
    } else {
        [pscustomobject]@{
            StoreId = $Context.StoreId
            FolderId = $id
            ParentId = $ParentId
            Label = [string]$Folder.Name
            Selectable = $true
        }
    }
    foreach ($child in $Folder.Folders) {
        Find-DocPilotMailNode $child $id $Context
        if ($Context.Selected) { break }
    }
}

function Get-DocPilotMailTree {
    param($Session, [string]$StoreId, [string]$FolderId)
    foreach ($store in $Session.Stores) {
        $key = [string]$store.StoreID
        if ([string]::IsNullOrWhiteSpace($key) -or ($StoreId -and $StoreId -cne $key)) { continue }
        try {
            $root = $store.GetRootFolder()
            $rootId = [string]$root.EntryID
            $label = [string]$store.DisplayName
            if (-not $rootId -or $root.StoreID -cne $key -or -not $label) { continue }
        } catch { continue }
        $context = @{StoreId=$key; Skip=@{}; Target=$FolderId; Selected=$null}
        $context.Skip[$rootId]=$true
        # olFolderDeletedItems, Outbox, SentMail, Drafts, Conflicts, SyncIssues,
        # LocalFailures, ServerFailures, Junk et RSS. Aucun accès à leurs messages.
        foreach ($code in 3,4,5,16,19,20,21,22,23,25) {
            try {
                $excluded = $store.GetDefaultFolder($code)
                if ($excluded -and $excluded.EntryID) { $context.Skip[$excluded.EntryID]=$true }
            } catch { continue }
        }
        if (-not $FolderId) {
            [pscustomobject]@{
                StoreId=$key; FolderId=$rootId; ParentId=''; Label=$label; Selectable=$false
            }
        }
        $inbox = Get-DocPilotInboxRoot $store
        if ($inbox) { Find-DocPilotMailNode $inbox $rootId $context }
        if (-not $context.Selected) {
            foreach ($child in $root.Folders) {
                Find-DocPilotMailNode $child $rootId $context
                if ($context.Selected) { break }
            }
        }
        if ($context.Selected) {
            # Objet interne à Read-DocPilotOutlook uniquement.
            [pscustomobject]@{Folder=$context.Selected}
            return
        }
    }
}

function Get-DocPilotOutlookTree {
    [CmdletBinding()]
    param()
    $ErrorActionPreference = 'Stop'
    $session = Get-DocPilotOutlookNamespace
    try {
        Get-DocPilotMailTree -Session $session
    } catch { throw 'Impossible de lister les dossiers de courrier dans Outlook classique.' }
}

function Get-DocPilotAttachmentProperty {
    param($Accessor, [string]$Tag)
    try {
        return $Accessor.GetProperty('http://schemas.microsoft.com/mapi/proptag/' + $Tag)
    } catch {
        # MAPI_E_NOT_FOUND est normal pour une propriété facultative absente.
        if ($_.Exception.GetBaseException().HResult -ne -2147221233) { throw }
        return $null
    }
}

function Test-DocPilotPdfAttachment {
    param($Attachment)
    # olByValue = 1. Exclure les liens, objets OLE et messages incorporés.
    if ($Attachment.Type -ne 1 -or $Attachment.FileName -notmatch '\.pdf\z') { return $false }
    $props = $Attachment.PropertyAccessor
    if (Get-DocPilotAttachmentProperty $props '0x7FFE000B') { return $false } # hidden
    if (([int](Get-DocPilotAttachmentProperty $props '0x37140003')) -band 7) { return $false }
    $pos = Get-DocPilotAttachmentProperty $props '0x370B0003'
    if ($null -ne $pos -and [long]$pos -notin @(-1,4294967295)) { return $false }
    if (Get-DocPilotAttachmentProperty $props '0x3713001F') {return $false}
    # Outlook can assign Content-ID to ordinary PDF attachments too. For a
    # CID, require a non-rendered, explicitly typed PDF with no inline flags.
    if (Get-DocPilotAttachmentProperty $props '0x3712001F') {
        $mime = [string](Get-DocPilotAttachmentProperty $props '0x370E001F')
        if ($null -eq $pos -or $mime -notmatch '^\s*application/pdf\s*(;|$)') {return $false}
    }
    $disposition = Get-DocPilotAttachmentProperty $props '0x3716001F'
    return ($disposition -notmatch '^\s*inline\b')
}

function Get-DocPilotAttachmentKey {
    param([string]$StoreId, [string]$EntryId, [int]$Index)
    $inputKey = '{0}:{1}|{2}:{3}|{4}' -f $StoreId.Length,$StoreId,$EntryId.Length,$EntryId,$Index
    $hash = [Security.Cryptography.SHA256]::Create()
    try {
        $digest = $hash.ComputeHash([Text.Encoding]::UTF8.GetBytes($inputKey))
        return [BitConverter]::ToString($digest).Replace('-','').ToLowerInvariant()
    } finally { $hash.Dispose() }
}

function Save-DocPilotPdfCopy {
    param($Attachment, [string]$Directory)
    if ($Attachment.Size -gt 25MB) {throw 'Pièce jointe trop volumineuse.'}
    $name = [guid]::NewGuid().ToString('N') + '.pdf'
    $path = [IO.Path]::Combine($Directory, $name)
    if (Test-Path -LiteralPath $path) { throw 'Collision de nom local.' }
    $keep = $false
    try {
        $null = $Attachment.SaveAsFile($path)
        $file = Get-Item -LiteralPath $path -Force -ErrorAction Stop
        if ($file.PSIsContainer -or ($file.Attributes -band [IO.FileAttributes]::ReparsePoint)) {
            throw 'Fichier local non valide.'
        }
        $stream = [IO.File]::OpenRead($path)
        try {
            $bytes = New-Object byte[] 5
            if ($stream.Read($bytes,0,5) -ne 5 -or [Text.Encoding]::ASCII.GetString($bytes) -cne '%PDF-') { return }
        } finally { $stream.Dispose() }
        $keep = $true
        return $name
    } finally {
        # Nettoyage limité à notre propre copie temporaire incomplète.
        if (-not $keep -and [IO.File]::Exists($path)) { [IO.File]::Delete($path) }
    }
}

function Read-DocPilotOutlook {
    [CmdletBinding()]
    param(
        [Parameter(Mandatory)][ValidateNotNullOrEmpty()][string]$StoreId,
        [Parameter(Mandatory)][ValidateNotNullOrEmpty()][string]$FolderId,
        [Parameter(Mandatory)][datetime]$SinceUtc,
        [Parameter(Mandatory)][datetime]$UntilUtc,
        [Parameter(Mandatory)][ValidateNotNullOrEmpty()][string]$Directory
    )
    $ErrorActionPreference = 'Stop'
    if ($SinceUtc.Kind -eq 'Unspecified') { $SinceUtc = [datetime]::SpecifyKind($SinceUtc,'Utc') }
    if ($UntilUtc.Kind -eq 'Unspecified') { $UntilUtc = [datetime]::SpecifyKind($UntilUtc,'Utc') }
    $start = $SinceUtc.ToUniversalTime()
    $end = $UntilUtc.ToUniversalTime()
    if ($start -ge $end) { throw 'Période de lecture invalide.' }
    try {
        # Le lanceur fournit un dossier privé créé pour cette lecture uniquement.
        if ($Directory -notmatch '^[a-z]:[\\/]') { throw 'Chemin non local.' }
        $drive = [IO.DriveInfo]::new($Directory.Substring(0,3))
        if ($drive.DriveType -ne 'Fixed') { throw 'Disque non local.' }
        $directoryInfo = Get-Item -LiteralPath $Directory -Force
        if (-not $directoryInfo.PSIsContainer) { throw 'Dossier requis.' }
        for ($node=$directoryInfo; $node; $node=$node.Parent) {
            if ($node.Attributes -band [IO.FileAttributes]::ReparsePoint) { throw 'Chemin redirigé.' }
        }
        if (Get-ChildItem -LiteralPath $directoryInfo.FullName -Force | Select-Object -First 1) {
            throw 'Dossier déjà utilisé.'
        }
    } catch { throw 'Choisissez un dossier de préparation local, privé et vide.' }
    $watch=Get-Variable dpWatch -Scope Script -ValueOnly -ErrorAction SilentlyContinue
    try { $session = Get-DocPilotOutlookNamespace }
    catch { if ($watch) {Write-PilotEvent outlookClosed}; throw }
    try {
        $node = Get-DocPilotMailTree -Session $session -StoreId $StoreId -FolderId $FolderId
        $selected = if ($node) { $node.Folder } else { $null }
    } catch { throw 'Impossible de vérifier le dossier de courrier dans Outlook.' }
    if (-not $selected) { throw 'Sélectionnez un dossier de courrier disponible dans Outlook.' }
    try {
        # ReceivedTime est l'heure locale Outlook. Filtre large à la minute,
        # puis contrôle UTC exact par message avant tout accès aux pièces.
        $from = $start.ToLocalTime().AddMinutes(-1).ToString('g')
        $to = $end.ToLocalTime().AddMinutes(1).ToString('g')
        $items = $selected.Items.Restrict("[ReceivedTime] >= '$from' AND [ReceivedTime] < '$to'")
        foreach ($message in $items) {
            if ($watch) {Assert-PilotRevision}
            if ($message.Class -ne 43 -or -not $message.Sent -or
                $message.Parent.StoreID -cne $StoreId -or $message.Parent.EntryID -cne $FolderId) { continue }
            if ($message.ReceivedTime -isnot [datetime]) { continue }
            $received = $message.ReceivedTime.ToUniversalTime()
            if ($received -lt $start -or $received -ge $end) { continue }
            $entry = [string]$message.EntryID
            if ([string]::IsNullOrWhiteSpace($entry)) { continue }
            foreach ($attachment in $message.Attachments) {
                if ($attachment.Index -lt 1 -or -not (Test-DocPilotPdfAttachment $attachment)) { continue }
                $key = Get-DocPilotAttachmentKey $StoreId $entry $attachment.Index
                if ($watch) {
                    if ($watch.seen -and $watch.seen.ContainsKey($key) -and
                        [IO.File]::Exists((Join-Path $watch.state "$($watch.seen[$key]).done"))) {continue}
                    $name=[string]$attachment.FileName
                    if ($attachment.Size -gt 25MB) {
                        Write-PilotEvent large @{file=$name}
                        $watch.errors++
                        continue
                    }
                }
                try { $copy = Save-DocPilotPdfCopy $attachment $directoryInfo.FullName }
                catch {
                    if (!$watch) {throw}
                    Write-PilotEvent readError @{file=$name}
                    $watch.errors++
                    $watch.retry=$true
                    continue
                }
                if ($watch) {
                    if (!$copy) {Write-PilotEvent invalid @{file=$name};$watch.errors++;continue}
                    $watch.files[$copy]=$name
                }
                if ($copy) {
                    [pscustomobject]@{
                        Key = $key
                        File = $copy
                        ReceivedUtc = $received.ToString('o',[cultureinfo]::InvariantCulture)
                    }
                }
            }
        }
    } catch { throw 'Lecture Outlook interrompue. Vérifiez que le dossier et les pièces jointes sont accessibles.' }
}
