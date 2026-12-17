# Windows PowerShell 5.1. Dot-sourcing only defines functions.
function Assert-DocPilotLocalService {
    $owner = @(Get-NetTCPConnection -State Listen -LocalPort 8765 -LocalAddress 127.0.0.1 -ErrorAction Stop | Select-Object -ExpandProperty OwningProcess -Unique)
    if ($owner.Count -ne 1 -or (Get-Process -Id $owner[0] -ErrorAction Stop).Path -ne (Join-Path $env:LOCALAPPDATA 'Programs\DocPilot\DocPilot.exe')) {
        throw 'Service DocPilot local non reconnu.'
    }
}

function Get-PilotIssues {
    param($Receipt)
    $rule=$Receipt.confidence.naming_review.method
    if ($Receipt.confidence.archive_duplicate.detail) {
        try {
            $proof=$Receipt.confidence.archive_duplicate.detail | ConvertFrom-Json
            if ($proof.matches.Count -gt 0) {'duplicate';return}
        } catch {'check';return}
    }
    $codes=@{verify_invoice_number='number';verify_amount='amount';verify_currency='currency';
             verify_supplier='supplier';verify_recipient='company';verify_document_type='type';outgoing_invoice='outgoing'}
    if ($rule -and $codes[$rule]) {$codes[$rule]}
    if ($Receipt.status -match 'DUPLICATE') {'duplicate';return}
    if ($Receipt.status -match 'ERROR|FAIL') {'check';return}
    if ($Receipt.status -match 'TO_VALIDATE|REVIEW|VALIDAT(E|ION)_REQUIRED|TO_CHECK') {
        if (!$Receipt.legal_entity_id) {'supplier'}
        if (!$Receipt.creditor_id) {'company'}
        if (!$Receipt.invoice_number) {'number'}
        if (!$Receipt.invoice_date) {'date'}
        if (!$Receipt.amount_minor) {'amount'}
        if (!$Receipt.currency) {'currency'}
        if (!$Receipt.proposed_path) {'folder'}
    }
}

function Test-PilotArchived {
    param([string]$Digest)
    $headers=@{Origin='http://127.0.0.1:8765';'X-DocPilot-Outlook'='picker';'Sec-Fetch-Site'='same-origin'}
    $body=@{action='knownPdf';version=$script:dpWatch.rev.ToLowerInvariant();digest=$Digest} | ConvertTo-Json -Compress
    $result=Invoke-RestMethod -UseBasicParsing -Uri 'http://127.0.0.1:8765/api/v1/outlook/sources' -Method Post -ContentType 'application/json' -Headers $headers -Body $body -TimeoutSec 15 -MaximumRedirection 0
    return ($result.archived -is [bool] -and $result.archived)
}

function Send-DocPilotLocalPdf {
    param([byte[]]$Bytes)
    Assert-DocPilotLocalService
    Add-Type -AssemblyName System.Net.Http
    $handler = [Net.Http.HttpClientHandler]::new()
    $handler.UseProxy = $false
    $handler.AllowAutoRedirect = $false
    $client = [Net.Http.HttpClient]::new($handler)
    $client.Timeout = [TimeSpan]::FromMinutes(4)
    $data = [Net.Http.MultipartFormDataContent]::new()
    $response = $null
    try {
        $part = [Net.Http.ByteArrayContent]::new($Bytes)
        $part.Headers.ContentType = [Net.Http.Headers.MediaTypeHeaderValue]::new('application/pdf')
        $data.Add($part,'file','Outlook.pdf')
        $response = $client.PostAsync('http://127.0.0.1:8765/api/v1/documents/upload',$data).GetAwaiter().GetResult()
        if ([int]$response.StatusCode -ne 201) {throw 'Import non confirmé.'}
        $receipt = $response.Content.ReadAsStringAsync().GetAwaiter().GetResult() | ConvertFrom-Json
        if ($watch) {$watch.receipt=$receipt}
        if ([int]$receipt.id -lt 1 -or $receipt.status -eq 'ERROR') {throw 'Import à vérifier dans DocPilot.'}
        return [int]$receipt.id
    } finally {
        if ($null -ne $response) {$response.Dispose()}
        $data.Dispose()
        $client.Dispose()
    }
}

function Invoke-DocPilotOutlookBatch {
    param($Config,[string]$State,[datetime]$UntilUtc=[datetime]::UtcNow)
    $ErrorActionPreference='Stop'
    if ($Config.Enabled -isnot [bool] -or !$Config.Enabled) {return 'Import Outlook désactivé.'}
    if ($Config.StoreId -notmatch '^[0-9a-f]{16,2048}$' -or $Config.FolderId -notmatch '^[0-9a-f]{16,2048}$' -or
        $Config.SinceUtc -notmatch '^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$') {throw 'Choisissez un dossier et une date de début UTC.'}
    $since=[datetime]::Parse($Config.SinceUtc,[Globalization.CultureInfo]::InvariantCulture,[Globalization.DateTimeStyles]::RoundtripKind)
    if ($since -ge $UntilUtc) {return 'Pas de nouvelle période à vérifier.'}
    $area=[IO.Directory]::CreateDirectory($State)
    if ($area.Attributes -band [IO.FileAttributes]::ReparsePoint) {throw 'Dossier local requis.'}
    $lock=[IO.File]::Open((Join-Path $State 'lecture.lock'),'OpenOrCreate','ReadWrite','None')
    $temp=$null
    $watch=Get-Variable dpWatch -Scope Script -ValueOnly -ErrorAction SilentlyContinue
    if ($watch) {$watch.retry=$false;$watch.files=@{}}
    $accepted=0
    $known=0
    try {
        $sha=[Security.Cryptography.SHA256]::Create()
        $context=[Text.Encoding]::UTF8.GetBytes("$($Config.StoreId)/$($Config.FolderId)/$($Config.SinceUtc)")
        $tag=[BitConverter]::ToString($sha.ComputeHash($context)).Replace('-','')
        $cursor=Join-Path $State "$tag.cursor"
        if ($watch) {
            # The activation boundary is authoritative even for mail synchronised late.
            $watch.seen=@{}
            $watch.ledger=Join-Path $State "$tag.seen"
            if ([IO.File]::Exists($watch.ledger)) {
                foreach ($line in [IO.File]::ReadLines($watch.ledger)) {
                    if ($line -match '^([0-9A-F]{64}) ([0-9A-F]{64})$') {$watch.seen[$Matches[1]]=$Matches[2]}
                }
            }
            $watch.state=$State
        } elseif ([IO.File]::Exists($cursor)) {
            $checkpoint=[datetime]::Parse([IO.File]::ReadAllText($cursor),[Globalization.CultureInfo]::InvariantCulture,[Globalization.DateTimeStyles]::RoundtripKind)
            # Overlap for synchronisation delays. Repeated files never trigger a second analysis.
            if ($checkpoint.AddHours(-24) -gt $since) {$since=$checkpoint.AddHours(-24)}
        }
        if ($since -ge $UntilUtc) {throw 'Horloge ou période incohérente.'}
        $temp=Join-Path $area.FullName ([guid]::NewGuid().ToString('N'))
        $null=[IO.Directory]::CreateDirectory($temp)
        $items=@(Read-DocPilotOutlook -StoreId $Config.StoreId -FolderId $Config.FolderId -SinceUtc $since -UntilUtc $UntilUtc -Directory $temp)
        foreach ($entry in $items) {
            if ($watch) {
                Assert-PilotRevision
                $name=$watch.files[$entry.File]
                $watch.receipt=$null
            }
            try {
            if ($entry.File -notmatch '^[a-f0-9]{32}\.pdf$' -or $entry.Key -notmatch '^[a-f0-9]{64}$') {throw 'Pièce jointe non identifiée.'}
            $stamp=[datetime]::Parse($entry.ReceivedUtc,[Globalization.CultureInfo]::InvariantCulture,[Globalization.DateTimeStyles]::RoundtripKind)
            if ($stamp.Kind -ne 'Utc' -or $stamp -lt $since -or $stamp -ge $UntilUtc) {throw 'Date de réception hors période.'}
            $file=Get-Item -LiteralPath (Join-Path $temp $entry.File)
            if (($file.Attributes -band [IO.FileAttributes]::ReparsePoint) -or $file.Length -gt 25MB -or $file.Length -lt 8) {throw 'Pièce jointe non prise en charge.'}
            $bytes=[IO.File]::ReadAllBytes($file.FullName)
            if ([Text.Encoding]::ASCII.GetString($bytes,0,5) -cne '%PDF-') {throw 'Le fichier ne semble pas être un PDF.'}
            $hash=[BitConverter]::ToString($sha.ComputeHash($bytes)).Replace('-','')
            $pending=Join-Path $State "$hash.pending"
            $done=Join-Path $State "$hash.done"
            if ([IO.File]::Exists($done)) {
                if ($watch) {[IO.File]::AppendAllText($watch.ledger,"$($entry.Key) $hash`n")}
                $known++;continue
            }
            if ($watch) {
                Assert-PilotRevision
                Assert-DocPilotLocalService
                if (Test-PilotArchived $hash) {
                    if ([IO.File]::Exists($pending)) {[IO.File]::Move($pending,$done)}
                    else {[IO.File]::WriteAllText($done,"$($entry.Key) archive")}
                    [IO.File]::AppendAllText($watch.ledger,"$($entry.Key) $hash`n")
                    Write-PilotEvent known @{file=$name}
                    $known++;continue
                }
            }
            if ($watch -and [IO.File]::Exists($pending)) {
                Write-PilotEvent pending @{file=$name}
                $watch.errors++
                continue
            }
            if ([IO.File]::Exists($pending)) {throw 'Import précédent incertain. Vérifiez DocPilot avant toute nouvelle tentative.'}
            # A timeout may occur after the server has accepted a document.
            if (!$watch) {Assert-DocPilotLocalService}
            if ($watch) {Assert-PilotRevision;Write-PilotEvent received @{file=$name}}
            [IO.File]::WriteAllText($pending,$entry.Key)
            $id=Send-DocPilotLocalPdf -Bytes $bytes
            if ($id -isnot [int] -or $id -lt 1) {throw 'Import à vérifier.'}
            [IO.File]::AppendAllText($pending," $id")
            [IO.File]::Move($pending,$done)
            $accepted++
            if ($watch) {
                [IO.File]::AppendAllText($watch.ledger,"$($entry.Key) $hash`n")
                $issues=@(Get-PilotIssues $watch.receipt | Select-Object -Unique)
                if (!$issues.Count -and $watch.receipt.status -match 'TO_VALIDATE|REVIEW') {$issues=@('check')}
                Write-PilotEvent file @{file=$name;doc=$id;status=[string]$watch.receipt.status;issues=$issues}
            }
            } catch {
                if (!$watch -or $watch.stopped) {throw}
                Write-PilotEvent uploadError @{file=$name;doc=[int]$watch.receipt.id}
                $watch.errors++
                $watch.retry=$true
            }
        }
        if (!$watch -or !$watch.retry) {[IO.File]::WriteAllText($cursor,$UntilUtc.ToString('o'))}
        return [pscustomobject]@{Imported=$accepted;AlreadySeen=$known}
    } finally {
        try {
            if ($temp -and [IO.Directory]::Exists($temp)) {
                $stage=Get-Item -LiteralPath $temp
                if ($stage.Parent.FullName -ne $area.FullName -or $stage.Name -notmatch '^[0-9a-f]{32}$' -or ($stage.Attributes -band [IO.FileAttributes]::ReparsePoint)) {throw 'Répertoire temporaire modifié.'}
                foreach ($p in $stage.GetFiles()) {
                    if ($p.Name -match '^[a-f0-9]{32}\.pdf$') {Remove-Item -LiteralPath $p.FullName -Force}
                }
                [IO.Directory]::Delete($temp,$false)
            }
        } finally {
            $lock.Dispose()
            if ($sha) {$sha.Dispose()}
        }
    }
}
