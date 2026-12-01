param(
    [Parameter(Mandatory = $true)][string]$CandidateArchive
)

$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
if ($env:GITHUB_ACTIONS -ne 'true' -or -not $env:RUNNER_TEMP -or [Environment]::OSVersion.Platform -ne 'Win32NT') {
    throw 'The filing fixture must run on an isolated GitHub Actions Windows runner.'
}
if ((Get-Process -Name DocPilot -ErrorAction SilentlyContinue) -or
    (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)) {
    throw 'The filing fixture requires unused DocPilot processes and port.'
}

$archive = (Resolve-Path -LiteralPath $CandidateArchive).ProviderPath
$checksum = ((Get-Content -LiteralPath ($archive + '.sha256') -Raw).Trim() -split '\s+')[0]
if ($checksum -notmatch '^[a-f0-9]{64}$' -or (Get-FileHash -LiteralPath $archive -Algorithm SHA256).Hash -ne $checksum) {
    throw 'Candidate archive checksum mismatch.'
}

$api = 'http://127.0.0.1:8765/api/v1'
$fixture = Join-Path $env:RUNNER_TEMP ('docpilot-beta27-archive-' + [Guid]::NewGuid().ToString('N'))
$previousLocalData = $env:LOCALAPPDATA
$env:LOCALAPPDATA = Join-Path $fixture 'local-app-data'
$data = Join-Path $env:LOCALAPPDATA 'DocPilot'
$program = Join-Path $fixture 'app'
$exe = Join-Path $program 'DocPilot.exe'
$process = $null
$filingLock = $null

function ApiJson([string]$route, [string]$method = 'GET', $body = $null) {
    $request = @{Uri = "$api$route"; Method = $method; TimeoutSec = 30}
    if ($null -ne $body) {
        $request.ContentType = 'application/json; charset=utf-8'
        $request.Body = ConvertTo-Json -InputObject $body -Compress
    }
    Invoke-RestMethod @request
}

function Assert-Rejected([string]$route, [string]$method, [int[]]$expected) {
    $response = Invoke-WebRequest "$api$route" -Method $method -SkipHttpErrorCheck -TimeoutSec 10
    if ([int]$response.StatusCode -notin $expected) {
        throw "$method $route returned $($response.StatusCode), expected $($expected -join '/')."
    }
}

function Find-OrCreate([string]$route, [string]$name) {
    $items = ApiJson $route
    $match = $items | Where-Object { $_.active -and $_.name -eq $name } | Select-Object -First 1
    if ($match) { return $match }
    ApiJson $route 'POST' @{name = $name; identifiers = @()}
}

try {
    New-Item -ItemType Directory -Path $fixture -Force | Out-Null
    Expand-Archive -LiteralPath $archive -DestinationPath $program
    $process = Start-Process -FilePath $exe -WorkingDirectory $program -WindowStyle Hidden -PassThru
    $null = $process.Handle
    $deadline = (Get-Date).AddSeconds(90)
    $healthy = $false
    while ((Get-Date) -lt $deadline) {
        try {
            $health = Invoke-RestMethod "$api/health" -TimeoutSec 2
            if ($health.status -eq 'ok') {
                $healthy = $true
                break
            }
        } catch {}
        Start-Sleep -Milliseconds 750
    }
    if (-not $healthy -or (ApiJson '/system/update').current -ne 'v0.1.0-beta.27') {
        throw 'Frozen beta.27 did not start.'
    }

    # The fixture starts without a NAS. It must not accept documents yet.
    Assert-Rejected '/documents/upload' 'POST' @(423)
    $companyName = 'Viniwine'
    $supplierName = 'DocPilot Regression Supplier'
    $root = [IO.Path]::GetFullPath((Join-Path $fixture "$companyName/Fournisseurs-Creanciers"))
    $supplierDirectory = Join-Path $root "Factures/$supplierName"
    $unrelatedDirectory = Join-Path $root 'Factures/Other Supplier'
    New-Item -ItemType Directory -Force -Path @(
        (Join-Path $root 'Contrats'),
        $unrelatedDirectory
    ) | Out-Null
    $workspace = ApiJson '/workspace/select' 'POST' @{root = $root}
    if (-not $workspace.ready -or [IO.Path]::GetFullPath($workspace.root) -ne $root) {
        throw 'The synthetic Windows archive was not selected.'
    }
    $settings = ApiJson '/settings' 'PUT' @{auto_classify_enabled = $false; storage_dry_run = $false}
    if ($settings.auto_classify_enabled -or $settings.storage_dry_run) {
        throw 'The archive fixture requires explicit validation and real writes to its temporary folder.'
    }
    $supplier = Find-OrCreate '/legal-entities' $supplierName
    $company = Find-OrCreate '/creditors' $companyName
    if (-not $supplier.id -or -not $company.id) {
        throw 'Synthetic supplier or company registration failed.'
    }

    $pdf = Join-Path $fixture 'scan-regression-original.pdf'
    & python -c "import sys, pymupdf; doc = pymupdf.open(); page = doc.new_page(); page.insert_text((72, 72), 'FACTURE - REGRESSION SCAN\nDocument synthetique sans donnees de facturation'); doc.save(sys.argv[1], deflate=True); doc.close()" $pdf
    if ($LASTEXITCODE -ne 0) { throw 'The synthetic PDF could not be generated.' }
    $expectedHash = (Get-FileHash -LiteralPath $pdf -Algorithm SHA256).Hash
    # This is the same upload endpoint used by ScannerPanel after acquiring its PDF.
    $uploaded = Invoke-RestMethod "$api/documents/upload" -Method Post -Form @{file = (Get-Item -LiteralPath $pdf)} -TimeoutSec 60
    if (-not $uploaded.id -or $uploaded.status -notin @('TO_VALIDATE', 'ERROR') -or
        $uploaded.proposed_path -or $uploaded.amount_minor -ne $null) {
        throw "The scanned-PDF regression fixture did not start with missing metadata: $($uploaded | ConvertTo-Json -Depth 5 -Compress)"
    }
    $document = "/documents/$($uploaded.id)"

    # An exclusive handle reproduces an actual Windows archive read failure.
    $verification = "$document/archive-verification"
    $handles = [System.Collections.Generic.List[System.IO.FileStream]]::new()
    try {
        1..9 | ForEach-Object {
            $locked = Join-Path $unrelatedDirectory "archive-test-locked-$_.pdf"
            $handles.Add([IO.File]::Open($locked, 'Create', 'Write', 'None'))
        }
        $null = ApiJson $verification 'POST'
        $deadline = (Get-Date).AddSeconds(60)
        do {
            Start-Sleep -Milliseconds 750
            $partial = ApiJson $verification
            if (-not $partial.running -and $partial.phase -eq 'partial' -and $partial.scan_errors -eq 9) { break }
        } while ((Get-Date) -lt $deadline)
        if ($partial.verification_complete -or $partial.phase -ne 'partial' -or
            $partial.scan_errors -ne 9 -or @($partial.scan_error_examples).Count -ne 9 -or
            @($partial.scan_error_examples | Where-Object { $_ -like '*archive-test-locked-*' }).Count -ne 9 -or
            [IO.Path]::GetFullPath($partial.root) -ne $root) {
            throw "The frozen app did not expose the nine Windows archive read errors: $($partial | ConvertTo-Json -Compress)"
        }
    } finally {
        foreach ($handle in $handles) { $handle.Dispose() }
    }
    $null = ApiJson $verification 'POST'
    $deadline = (Get-Date).AddSeconds(60)
    do {
        Start-Sleep -Milliseconds 750
        $complete = ApiJson $verification
        if ($complete.verification_complete -and -not $complete.running) { break }
    } while ((Get-Date) -lt $deadline)
    if ($complete.running -or -not $complete.verification_complete -or $complete.scan_errors -ne 0) {
        throw "The scoped retry did not recover after the file handles were closed: $($complete | ConvertTo-Json -Compress)"
    }
    Write-Output 'PASS: nine native Windows sharing violations exposed and cleared by a retry from the document.'
    Assert-Rejected "$document/validate" 'POST' @(400, 422)

    $null = ApiJson "$document/archive" 'PATCH' @{document_type = 'invoice'; document_subtype = $null}
    # Leave an unrelated, differently sized file locked during normal validation.
    $unrelatedLocked = Join-Path $unrelatedDirectory 'unreadable-during-filing.pdf'
    $filingLock = [IO.File]::Open($unrelatedLocked, 'Create', 'Write', 'None')
    $null = ApiJson $verification 'POST'
    $deadline = (Get-Date).AddSeconds(60)
    do {
        Start-Sleep -Milliseconds 750
        $duringFiling = ApiJson $verification
        if (-not $duringFiling.running -and $duringFiling.phase -eq 'partial' -and $duringFiling.scan_errors -eq 1) { break }
    } while ((Get-Date) -lt $deadline)
    if ($duringFiling.running -or $duringFiling.verification_complete -or $duringFiling.scan_errors -ne 1) {
        throw 'The frozen archive must remain incomplete while the unrelated file is locked.'
    }
    $registrationYear = ([DateTime]$uploaded.received_at).Year
    $expectedFolder = "Factures/$supplierName/$registrationYear"
    if (Test-Path -LiteralPath $supplierDirectory) { throw 'The test supplier directory already exists.' }
    $corrected = ApiJson $document 'PUT' @{
        legal_entity_id = $supplier.id
        creditor_id = $company.id
        invoice_date = '2024-03-04'
        invoice_number = 'DP-REGRESSION-204'
        amount = '123.45'
        currency = 'CHF'
        proposed_path = $expectedFolder
    }
    $correctedFolder = ([string]$corrected.proposed_path).Replace('\', '/')
    if ($corrected.status -ne 'TO_VALIDATE' -or $correctedFolder -ne $expectedFolder -or
        $corrected.amount_minor -ne 12345 -or $corrected.currency -ne 'CHF' -or
        -not $corrected.proposed_filename -or $corrected.proposed_filename -eq 'scan-regression-original.pdf' -or
        [IO.Path]::GetExtension($corrected.proposed_filename) -ne '.pdf') {
        throw "The correction did not produce the expected automatic filing proposal: $($corrected | ConvertTo-Json -Depth 5 -Compress)"
    }
    $evidence = $corrected.confidence.archive_duplicate.detail | ConvertFrom-Json
    if (-not $evidence.verification_complete -or $evidence.scan_complete) {
        throw "Targeted duplicate check should complete while the overall scan is incomplete: $($evidence | ConvertTo-Json -Compress)"
    }
    $expectedRelative = "$expectedFolder/$($corrected.proposed_filename)"
    $expectedFile = Join-Path $root $expectedRelative
    if (Test-Path -LiteralPath $expectedFile) {
        throw 'Correcting the scanned PDF filed bytes before explicit validation.'
    }

    $filed = ApiJson "$document/validate" 'POST'
    if ($filed.status -ne 'FILED' -or $filed.dry_run -or -not $filed.integrity_verified -or
        ([string]$filed.final_path).Replace('\', '/') -ne $expectedRelative -or
        -not (Test-Path -LiteralPath $expectedFile -PathType Leaf) -or
        (Get-FileHash -LiteralPath $expectedFile -Algorithm SHA256).Hash -ne $expectedHash) {
        throw "The frozen app did not write and verify the automatically named PDF: $($filed | ConvertTo-Json -Depth 5 -Compress)"
    }
    $filingLock.Dispose()
    $filingLock = $null
    Assert-Rejected "$document/validate" 'POST' @(400, 409, 422)
    $filedPdfs = @(Get-ChildItem -LiteralPath $supplierDirectory -Recurse -Filter '*.pdf' -File |
        Where-Object { $_.Name -notlike 'archive-test-locked-*' })
    if ($filedPdfs.Count -ne 1 -or
        (Get-FileHash -LiteralPath $expectedFile -Algorithm SHA256).Hash -ne $expectedHash) {
        throw 'Repeated validation modified or duplicated the filed PDF.'
    }

    $quit = ApiJson '/system/quit' 'POST' @{quit = $true}
    if ($quit.status -ne 'stopping' -or -not $process.WaitForExit(90000)) {
        throw 'The frozen beta.27 did not exit gracefully.'
    }
    Write-Output 'PASS: Windows beta.27 filed a verified PDF in a newly created supplier/year directory while an unrelated archive file was unreadable.'
} catch {
    foreach ($name in @('startup.log', 'runtime.log')) {
        $log = Join-Path $data $name
        if (Test-Path -LiteralPath $log) {
            Write-Output "Diagnostics: $name"
            Get-Content -LiteralPath $log -Tail 50
        }
    }
    throw
} finally {
    if ($filingLock) { $filingLock.Dispose() }
    if ($process -and -not $process.HasExited) {
        Stop-Process -Id $process.Id -Force -ErrorAction SilentlyContinue
    }
    $env:LOCALAPPDATA = $previousLocalData
    if (Test-Path -LiteralPath $fixture) {
        Remove-Item -LiteralPath $fixture -Recurse -Force -ErrorAction SilentlyContinue
    }
}
