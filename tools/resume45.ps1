# BEGIN RESUME45
$script:resumeAttempts = [int]::MaxValue
$script:resumeDelay = 2

function Wait-ForNetwork([int]$failure,[int]$percent) {
    if ($failure -ge $script:resumeAttempts) { throw 'Connexion interrompue.' }
    Update-Progress 'downloading' 'En attente du réseau' $percent
    $seconds = [int][Math]::Min(30.0, $script:resumeDelay * [Math]::Pow(2,[Math]::Min(5,$failure-1)))
    Write-UpdateLog ("Connexion interrompue. Reprise automatique dans "+$seconds+" s.")
    for ($tick=0; $tick -lt $seconds*5; $tick++) {
        if ($form) { [Windows.Forms.Application]::DoEvents() }
        Start-Sleep -Milliseconds 200
    }
}

function Test-RetryNetwork($exception) {
    while ($exception) {
        if ($exception -is [Net.WebException]) {
            if ($exception.Response) {
                $status = [int]$exception.Response.StatusCode
                $exception.Response.Dispose()
                return $status -in @(408,429,500,502,503,504)
            }
            return $exception.Status -in @('ConnectFailure','ConnectionClosed','KeepAliveFailure',
                'NameResolutionFailure','ProxyNameResolutionFailure','ReceiveFailure','SendFailure',
                'Timeout','PipelineFailure','RequestCanceled')
        }
        if ($exception -is [Net.Sockets.SocketException]) { return $true }
        $exception=$exception.InnerException
    }
    return $false
}

function Get-DownloadResponse([string]$url,[long]$offset) {
    # Reapply Range on each redirect. Signed CDN URLs are never persisted.
    for ($hop=0; $hop -lt 6; $hop++) {
        $req=[Net.HttpWebRequest]::Create($url)
        $req.AllowAutoRedirect=$false
        $req.Timeout=20000
        $req.ReadWriteTimeout=30000
        if ($offset -gt 0) { $req.AddRange($offset) }
        $res=$req.GetResponse()
        if ([int]$res.StatusCode -notin @(301,302,303,307,308)) { return $res }
        try {
            $next=[Uri]::new($res.ResponseUri,[string]$res.Headers['Location'])
            if ($next.Scheme -ne 'https' -or $next.UserInfo -or
                ($next.Host -ne 'github.com' -and !$next.Host.EndsWith('.githubusercontent.com'))) {
                throw 'Redirection de téléchargement refusée.'
            }
            $url=$next.AbsoluteUri
        } finally { $res.Dispose() }
    }
    throw 'Trop de redirections.'
}

function Download-Archive([string]$url,[string]$destination,[string]$digest,[long]$size) {
    if ($digest -cnotmatch '^[a-f0-9]{64}$' -or $size -le 0) { throw 'Métadonnées du téléchargement incorrectes.' }
    $cache=Join-Path $data 'update-cache'
    [void][IO.Directory]::CreateDirectory($cache)
    if ([IO.File]::GetAttributes($cache) -band [IO.FileAttributes]::ReparsePoint) { throw 'Cache incorrect.' }
    $part=Join-Path $cache ($digest+'.part')
    $buffer=New-Object byte[] 65536
    $failure=0
    $badHashes=0
    $attempts=0
    while ($true) {
        $attempts++
        $received=[long]0
        if ([IO.File]::Exists($part)) {
            if ([IO.File]::GetAttributes($part) -band [IO.FileAttributes]::ReparsePoint) { throw 'Fichier de reprise incorrect.' }
            $received=([IO.FileInfo]::new($part)).Length
            if ($received -gt $size) { [IO.File]::Delete($part); $received=0 }
        }
        if ($received -eq $size) {
            if ((File-Sha256 $part) -ceq $digest) {
                [IO.File]::Move($part,$destination)
                Write-UpdateLog ("Téléchargement terminé et vérifié : "+$size+" octets.")
                return
            }
            [IO.File]::Delete($part)
            $badHashes++
            if ($badHashes -ge 2 -or $attempts -gt $script:resumeAttempts) { throw 'Empreinte du téléchargement incorrecte.' }
            Write-UpdateLog 'Empreinte incorrecte. Nouvelle copie depuis le début.'
            continue
        }
        $start=$received
        $res=$null
        $output=$null
        $network=$true
        try {
            $res=Get-DownloadResponse $url $received
            $network=$false
            if ([int]$res.StatusCode -eq 206) {
                $expectedRange="bytes $received-"+($size-1)+"/$size"
                if ($res.Headers['Content-Range'] -cne $expectedRange) { throw 'Position de reprise incorrecte.' }
            } elseif ([int]$res.StatusCode -eq 200) {
                if ($received) { Write-UpdateLog 'Reprise non prise en charge par le serveur. Téléchargement complet du même fichier.' }
                $received=[long]0
            } else { throw 'Réponse de téléchargement incorrecte.' }
            if ($res.ContentLength -ge 0 -and $res.ContentLength -ne ($size-$received)) { throw 'Taille du téléchargement incorrecte.' }
            $stream=$res.GetResponseStream()
            $output=[IO.File]::Open($part,[IO.FileMode]::OpenOrCreate,[IO.FileAccess]::Write,[IO.FileShare]::None)
            if (!$received) { $output.SetLength(0) }
            if ($output.Length -ne $received) { throw 'État du cache modifié.' }
            $output.Position=$received
            if ($received) { Write-UpdateLog ("Reprise à "+$received+" octets.") }
            $last=[datetime]::MinValue
            while ($received -lt $size) {
                $network=$true
                $count=$stream.Read($buffer,0,$buffer.Length)
                if (!$count) { break }
                $network=$false
                if ($received+$count -gt $size) { throw 'Données en trop.' }
                $output.Write($buffer,0,$count)
                $received+=$count
                if (((Get-Date)-$last).TotalMilliseconds -ge 200) {
                    Update-Progress 'downloading' 'Téléchargement' ([int][Math]::Floor(100*$received/$size))
                    $last=Get-Date
                }
            }
        } catch {
            $errorCause=$_.Exception
            if (!$network -or (!(Test-RetryNetwork $errorCause) -and
                    !($res -and $errorCause.GetBaseException() -is [IO.IOException]))) { throw }
        } finally {
            if ($output) { $output.Dispose() }
            if ($res) { $res.Dispose() }
        }
        if ($received -lt $size) {
            if ($received -gt $start) { $failure=0 }
            $failure++
            if ($attempts -ge $script:resumeAttempts) { throw 'Téléchargement partiel conservé.' }
            Wait-ForNetwork $failure ([int][Math]::Floor(100*$received/$size))
        }
    }
}
# END RESUME45
