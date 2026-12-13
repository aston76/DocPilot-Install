# Only run on disposable Windows hosts. No test uses a customer profile or a live NAS.
param(
    [ValidateSet('0','26','39')][int]$From = 0,
    [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{64}$')][string]$ExpectedSha,
    [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{64}$')][string]$ExpectedBundleSha,
    [switch]$Published
)
$ErrorActionPreference = 'Stop'
$ProgressPreference = 'SilentlyContinue'
if ($env:GITHUB_ACTIONS -ne 'true' -or $env:RUNNER_ENVIRONMENT -ne 'github-hosted' -or
    !$env:RUNNER_TEMP -or !$IsWindows) { throw 'Use an isolated GitHub-hosted Windows runner with pwsh' }
if ((Get-Process DocPilot -ErrorAction SilentlyContinue) -or
    (Get-NetTCPConnection -LocalPort 8765 -State Listen -ErrorAction SilentlyContinue)) { throw 'Existing application detected' }
$root = Join-Path $env:RUNNER_TEMP ('DocPilot-naming-' + [guid]::NewGuid().ToString('N'))
$env:LOCALAPPDATA = Join-Path $root 'Local'
$env:APPDATA = Join-Path $root 'Roaming'
$env:USERPROFILE = Join-Path $root 'Profile'
$env:DOCPILOT_SUPPORT_URL = 'disabled'
$env:TEMP = $env:TMP = Join-Path $root 'Temp'
$api = 'http://127.0.0.1:8765/api/v1'
$program = Join-Path $env:LOCALAPPDATA 'Programs/DocPilot'
$data = Join-Path $env:LOCALAPPDATA 'DocPilot'
# Isolate every synthetic document. Only the public launch test contacts the release service.
if (!$Published) {
    $env:HTTPS_PROXY = $env:HTTP_PROXY = 'http://127.0.0.1:1'
    $env:NO_PROXY = 'localhost,127.0.0.1'
    $full = (Resolve-Path "package/DocPilot-Windows-portable.zip").Path
    if ((Get-FileHash $full).Hash -ne $ExpectedSha) { throw 'Unexpected candidate' }
} elseif (!$From) { throw 'A public check requires a baseline' }
$exe = Join-Path $program 'DocPilot.exe'
$marker = Join-Path $program 'version.json'
$version = 'v0.1.0-beta.40'
$bundle = 'index-CEFd-v_U.support-beta40.js'
$archive = 'DocPilot-Windows-portable.zip'
$baseline = "v0.1.0-beta.$From"
$delta = "DocPilot-from-$baseline.zip"

$observed = @{delta=$false; full=$false}

function Wait-Version([string]$expected, [int]$seconds) {
    $deadline = (Get-Date).AddSeconds($seconds)
    do {
        if ($Published) {
            foreach ($dir in (Get-ChildItem $env:TEMP -Directory -Filter 'DocPilot-Update-*')) {
                if ([IO.File]::Exists((Join-Path $dir.FullName 'incremental.zip'))) { $observed.delta = $true }
                if ([IO.File]::Exists((Join-Path $dir.FullName $archive))) { $observed.full = $true }
            }
        }
        try {
            $state = Invoke-RestMethod "$api/system/update" -TimeoutSec 2
            if ($state.current -eq $expected) { return }
        } catch {}
        Start-Sleep -Milliseconds 350
    } while ((Get-Date) -lt $deadline)
    throw "Expected $expected. Last version $($state.current), status $($state.status)"
}

function Test-ServedInterface {
    $page = Invoke-WebRequest 'http://127.0.0.1:8765/' -TimeoutSec 15
    if (!$page.Content.Contains('/assets/'+$bundle)) { throw 'Wrong active frontend' }
    $served = Join-Path $root 'served.js'
    Invoke-WebRequest "http://127.0.0.1:8765/assets/$bundle" -TimeoutSec 15 -OutFile $served
    if ((Get-FileHash $served).Hash -ne $ExpectedBundleSha) { throw 'Served frontend differs from the tested bundle' }
    $contents = [IO.File]::ReadAllText($served)
    foreach ($feature in 'FilingProgressDialog','dpFilingFlow','dpName40Plan','dpName40Review') {
        if (!$contents.Contains($feature)) { throw "Missing frontend feature: $feature" }
    }
}

function Initialize-TestArchive {
    $supplierName = 'Atelier Fictif SA'
    $companyName = 'ViniWine Sàrl'
    $work = Join-Path $root "$companyName/Fournisseurs-Créanciers"
    $prices = Join-Path $work "Tarifs-Liste de prix fournisseurs/$supplierName"
    $invoices = Join-Path $work "Factures/$supplierName/2026"
    New-Item -ItemType Directory -Force -Path $prices,$invoices,(Join-Path $work 'Contrats') | Out-Null
    $state = Invoke-RestMethod "$api/workspace/select" -Method Post -ContentType 'application/json; charset=utf-8' -Body (@{root=$work} | ConvertTo-Json)
    if (!$state.ready -or $state.root -ne $work) { throw 'The application did not select the isolated archive' }
    $settings = Invoke-RestMethod "$api/settings" -Method Put -ContentType 'application/json' -Body '{"auto_classify_enabled":false,"storage_dry_run":false}'
    if ($settings.auto_classify_enabled -or $settings.storage_dry_run) { throw 'The test requires explicit filing into the isolated archive' }
    return $work
}

function Test-Naming {
    [IO.Compression.ZipFile]::ExtractToDirectory($full,$program)
    $office = Join-Path $program 'tools/LibreOffice/program'
    if (!(Test-Path (Join-Path $office 'soffice.exe'))) { throw 'The packaged XLSX converter is missing' }
    # LibreOffice ships its own python.exe. The fixture generator needs the runner's modules.
    $fixturePython = (Get-Command python.exe -CommandType Application | Select-Object -First 1).Source
    & $fixturePython -X utf8 -B -c "import openpyxl, pymupdf"
    if ($LASTEXITCODE) { throw 'Synthetic document libraries unavailable on the runner' }
    $env:PATH = "$office;$env:PATH"
    $server = Start-Process -FilePath $exe -WorkingDirectory $program -PassThru -WindowStyle Hidden
    Wait-Version $version 120
    Test-ServedInterface
    $work = Initialize-TestArchive
    # Use the running, frozen Windows API, including its real native PDF and spreadsheet importers.
    $test = @'
import hashlib
import io
import json
import os
import sys
import urllib.error
import urllib.request
import uuid
from pathlib import Path

import openpyxl
import pymupdf

root = Path(sys.argv[1]).resolve(strict=True)
assert root.is_relative_to(Path(os.environ["RUNNER_TEMP"]).resolve(strict=True))
base = "http://127.0.0.1:8765/api/v1"
supplier = "Atelier Fictif SA"
company = "ViniWine Sàrl"
destination = "Tarifs-Liste de prix fournisseurs/" + supplier
folder = root / destination
assert folder.is_dir() and not any(folder.iterdir())


def api(path, body=None, method="GET", *, reject=False, upload=None):
    headers = {"Content-Type": "application/json"}
    data = None if body is None else json.dumps(body).encode()
    if upload is not None:
        filename, content = upload
        boundary = "DocPilotQA" + uuid.uuid4().hex
        headers["Content-Type"] = "multipart/form-data; boundary=" + boundary
        data = (f'--{boundary}\r\nContent-Disposition: form-data; name="file"; filename="{filename}"\r\n'
                'Content-Type: application/octet-stream\r\n\r\n').encode() + content + f"\r\n--{boundary}--\r\n".encode()
    request = urllib.request.Request(base + path, data=data, method=method, headers=headers)
    try:
        with urllib.request.urlopen(request, timeout=120) as response:
            raw = response.read()
    except urllib.error.HTTPError as error:
        detail = error.read().decode(errors="replace")
        if reject and error.code in (409, 422):
            return detail
        raise AssertionError(f"{method} {path}: HTTP {error.code}, {detail[:450]}") from error
    if reject:
        raise AssertionError(f"{method} {path} was accepted despite the invoice / tariff conflict")
    return json.loads(raw) if raw else None


def directory(kind, name):
    path = "/" + kind
    match = next((item for item in api(path) if item["name"].strip().casefold() == name.casefold()), None)
    if match is None:
        match = api(path, {"name": name, "identifiers": []}, "POST")
    return match["id"]


def pdf(text):
    with pymupdf.open() as doc:
        doc.new_page().insert_text((60, 55), text, fontsize=12)
        return doc.tobytes()


def workbook():
    excel = openpyxl.Workbook()
    sheet = excel.active
    sheet.column_dimensions["A"].width = 64
    for text in (supplier, "Liste de prix", "Date : 09.11.2026", "Article fictif A   CHF 19.00", "Article fictif B   CHF 24.00"):
        sheet.append([text])
    stream = io.BytesIO()
    excel.save(stream)
    excel.close()
    return stream.getvalue()


parties = {"legal_entity_id": directory("legal-entities", supplier), "creditor_id": directory("creditors", company)}
kind = {"document_type": "price_list", "document_subtype": None}
assert not api("/documents")


def upload(name, payload):
    doc = api("/documents/upload", method="POST", upload=(name, payload))
    assert doc.get("id") and doc.get("original_filename") == name and not doc.get("final_path")
    return "/documents/" + str(doc["id"])


def check_proposal(url, expected, manual=None):
    doc = api(url)
    fields = {k:doc.get(k) for k in ("proposed_filename", "automatic_filename", "filename_is_custom", "proposed_path")}
    assert fields["automatic_filename"] == expected, fields
    assert fields["proposed_filename"] == (manual or expected), fields
    assert fields["filename_is_custom"] is bool(manual), fields
    assert (fields["proposed_path"] or "").replace("\\", "/") == destination, fields


def check_tariff(filename, content, suffix, day, expected):
    url = upload(filename, content)
    api(url + "/archive", kind, "PATCH")
    api(url, {**parties, "invoice_date": day, "proposed_filename": None}, "PUT")
    check_proposal(url, expected)
    custom = "Catalogue QA par lot" + suffix
    api(url, {"proposed_filename": custom}, "PUT")
    check_proposal(url, expected, custom)
    api(url, {"proposed_filename": None}, "PUT")
    check_proposal(url, expected)
    out = folder / expected
    assert not out.exists() and not (folder / custom).exists() and not (folder / filename).exists()
    result = api(url + "/validate", method="POST")
    assert result["status"] == "FILED" and result["integrity_verified"] and not result.get("dry_run")
    assert result["final_path"].replace("\\", "/") == destination + "/" + expected
    assert out.resolve(strict=True).is_relative_to(root) and out.read_bytes() == content
    assert not (folder / filename).exists() and not (folder / custom).exists()
    print("PASS: native Windows API, manual naming and restore, stored original", expected, hashlib.sha256(content).hexdigest())


# An earlier document may already use a misleading name. Never rename it retroactively.
previous = folder / "AB Nr. QA-801 vom 07.08.2025 für Maison Exemple QA.pdf"
previous_bytes = pdf(supplier + "\nListe de prix historique\nArticle fictif H   CHF 18.00")
previous.write_bytes(previous_bytes)
check_tariff("Liste_QA_XX-924.pdf", pdf(supplier+"\nListe de prix\nArticle fictif A   CHF 14.50\nArticle fictif B   CHF 19.90"),
             ".pdf", None, supplier + " - Liste de prix.pdf")
check_tariff("Prix-fictifs-209.xlsx", workbook(), ".xlsx", "2026-11-09", supplier + " - Liste de prix - 09.11.2026.xlsx")
assert previous.read_bytes() == previous_bytes
assert len(list(folder.iterdir())) == 3
before = {p.name:p.read_bytes() for p in folder.iterdir()}
conflict = pdf(supplier+"\nRechnung Nr. QA-75126\nRechnungsdatum: 11.11.2026\nRechnungsbetrag: CHF 321.45\nZahlbar innert 30 Tagen")
url = upload("Vorgang-QA-75126.pdf", conflict)
api(url, {**parties, "invoice_number": "QA-75126", "invoice_date": "2026-11-11", "amount":"321.45", "currency":"CHF"}, "PUT")
api(url + "/archive", kind, "PATCH")
doc = api(url)
assert "facture" in doc["confidence"].get("naming_review", {}).get("detail", "").casefold(), "No warning about the conflicting document type"
assert (doc.get("proposed_path") or "").replace("\\", "/") == destination
api(url + "/validate", method="POST", reject=True)
assert not api(url).get("final_path")
assert before == {p.name:p.read_bytes() for p in folder.iterdir()}
api(url + "/archive", {**kind, "confirm_type": True}, "PATCH")
confirmed = api(url)
assert not confirmed.get("final_path") and not confirmed["confidence"].get("naming_review", {}).get("detail")
print("PASS: a conflicting invoice cannot be filed as a tariff silently. Explicit confirmation does not file it.")
'@
    $test | & $fixturePython -X utf8 -B - $work
    if ($LASTEXITCODE) { throw 'Native Windows document naming or source preservation failed' }
}

function Invoke-CandidateDelta {
    # Keep the installed updater and its checks intact. Supply only the GitHub responses locally.
    $scriptText = [IO.File]::ReadAllText((Join-Path $program 'DocPilot-Update.ps1'))
    $prefix = "https://github.com/aston76/DocPilot-Install/releases/download/$version/"
    $assets = @(foreach ($name in $delta,$archive,"$archive.sha256") {
        @{ name=$name; browser_download_url=$prefix+$name; digest='sha256:'+(Get-FileHash "package/$name").Hash.ToLowerInvariant() }
    })
    $env:DOCPILOT_TEST_RELEASE = @{tag_name=$version; draft=$false; assets=$assets} | ConvertTo-Json -Depth 4 -Compress
    $env:DOCPILOT_TEST_DELTA = (Resolve-Path "package/$delta").Path
    $env:DOCPILOT_TEST_USED = Join-Path $root 'delta-used'
    $request = "Invoke-RestMethod 'https://api.github.com/repos/aston76/DocPilot-Install/releases?per_page=20' -TimeoutSec 20"
    $anchor = 'function Version-Key('
    if (!$scriptText.Contains($request) -or !$scriptText.Contains($anchor)) { throw 'Unknown updater transport' }
    $scriptText = $scriptText.Replace($request,'@(($env:DOCPILOT_TEST_RELEASE | ConvertFrom-Json))')
    $download = @'
function Download-Archive([string]$url,[string]$destination) {
    if (!$url.EndsWith('/'+[IO.Path]::GetFileName($env:DOCPILOT_TEST_DELTA))) { throw 'Unexpected candidate download' }
    [IO.File]::Copy($env:DOCPILOT_TEST_DELTA,$destination)
    [IO.File]::WriteAllText($env:DOCPILOT_TEST_USED,'delta')
}
'@
    $fixture = Join-Path $root 'offline-updater.ps1'
    [IO.File]::WriteAllText($fixture,$scriptText.Replace($anchor,$download+[Environment]::NewLine+$anchor),[Text.UTF8Encoding]::new($true))
    & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File $fixture -Mode Update -Restart
    if ($LASTEXITCODE -or !(Test-Path $env:DOCPILOT_TEST_USED)) { throw 'Candidate delta update failed' }
}

function Test-Upgrade {
    $baseZip = (Resolve-Path 'baseline.zip').Path
    $source = Join-Path $root 'baseline'
    $hashes = @{
        26 = '206ab0b114b2e625b02a801ba7efaff945a48af4f24d6d1707af3b16873075ad'
        39 = 'a36afe9829a9ab869ba28fb551c638f380bee045e180b9928919725d23bd1016'
    }
    if ((Get-FileHash $baseZip).Hash -ne $hashes[$From]) { throw 'Baseline hash mismatch' }
    [IO.Compression.ZipFile]::ExtractToDirectory($baseZip,$source)
    & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $source 'Install-DocPilot.ps1')
    if ($LASTEXITCODE -or (Get-Content $marker -Raw | ConvertFrom-Json).version -ne $baseline) { throw 'Baseline installation failed' }
    $sentinel = Join-Path $data 'test-data.txt'
    $profileTest = Join-Path $program 'test-profile.txt'
    'preserved' | Set-Content $sentinel
    'profile' | Set-Content $profileTest
    $old = Start-Process $exe -WorkingDirectory $program -WindowStyle Hidden -PassThru
    $null = $old.Handle
    if (!$Published) {
        Wait-Version $baseline 100
        Initialize-TestArchive | Out-Null
        $pdf = Join-Path $root 'invoice-fixture.pdf'
        python -c "import sys,pymupdf; d=pymupdf.open(); d.new_page().insert_text((40,60),'Atelier Fictif SA\nFacture No QA-70040\nDate facture: 01.12.2026\nTotal CHF 321.45'); d.save(sys.argv[1]); d.close()" $pdf
        if ($LASTEXITCODE) { throw 'Synthetic invoice generation failed' }
        $pdfHash = (Get-FileHash $pdf).Hash
        $created = Invoke-RestMethod "$api/documents/upload" -Method Post -Form @{file=(Get-Item $pdf)} -TimeoutSec 100
        if (!$created.id -or $created.final_path) { throw 'Initial invoice upload failed' }
        if ($From -eq 26) {
            & powershell.exe -NoProfile -NonInteractive -ExecutionPolicy Bypass -File (Join-Path $program 'DocPilot-Update.ps1') -Mode Install -PortableArchive $full -Restart
            if ($LASTEXITCODE) { throw 'Legacy full update failed' }
        } else {
            Invoke-CandidateDelta
        }
    }
    Wait-Version $version 720
    $installed = Get-Content $marker -Raw | ConvertFrom-Json
    if (!$old.HasExited -or $installed.version -ne $version -or $installed.package_sha256 -ne $ExpectedSha) {
        throw 'Unexpected installed version, package digest or old process still running'
    }
    if ((Get-Content $sentinel) -ne 'preserved' -or (Get-Content $profileTest) -ne 'profile') { throw 'Data or profile lost' }
    if ((Invoke-RestMethod "$api/health").status -ne 'ok') { throw 'Unhealthy API' }
    Test-ServedInterface
    if ($From -eq 39) {
        $log = Join-Path $data 'updater.log'
        if (!(Select-String -Path $log -SimpleMatch 'Mise à jour rapide vérifiée.' -Quiet) -or
            (Select-String -Path $log -SimpleMatch 'Utilisation du paquet complet.' -Quiet)) {
            throw 'Beta 39 did not take the verified differential path'
        }
        $completed = Get-Content (Join-Path $data 'update-state.json') -Raw | ConvertFrom-Json
        if ($completed.status -ne 'complete' -or $completed.percent -ne 100 -or $completed.version -ne $version) {
            throw 'Beta 39 did not record the completed update'
        }
    }
    if ($Published) {
        if ($From -eq 26 -and (!$observed.full -or $observed.delta)) { throw 'Full public update not observed' }
        if ($From -eq 39 -and $observed.full) { throw 'Unexpected full fallback from beta 39' }
        $detail = 'Public update verified through the original application.'
    } else {
        $url = "$api/documents/$($created.id)"
        $found = Invoke-RestMethod $url
        if ($found.id -ne $created.id -or $found.original_filename -ne 'invoice-fixture.pdf' -or $found.final_path) { throw 'Invoice metadata changed' }
        $restored = Join-Path $root 'restored.pdf'
        Invoke-WebRequest "$url/pdf" -OutFile $restored
        if ((Get-FileHash $restored).Hash -ne $pdfHash) { throw 'Migrated PDF differs' }
        Invoke-RestMethod $url -Method Delete | Out-Null
        if (@((Invoke-RestMethod "$api/documents")).Count) { throw 'Synthetic invoice was not deleted' }
        $detail = 'Local candidate preserved a synthetic invoice byte-for-byte. Invoice deleted.'
    }
    $method = if ($From -eq 26) { 'full' } else { 'differential' }
    $report = "$baseline -> $version ($method). Restart, API, frontend, profile and package SHA-256 verified. $detail"
    Write-Host "PASS: $report"
    $report >> $env:GITHUB_STEP_SUMMARY
}

try {
    New-Item -ItemType Directory -Force -Path $data,$env:TEMP,$env:USERPROFILE,(Join-Path $env:APPDATA 'Microsoft/Windows/Start Menu/Programs') | Out-Null
    if ($From) { Test-Upgrade } else { Test-Naming }
} catch {
    foreach ($name in 'updater.log','update-state.json','installer-error.log','archive.log','runtime.log') {
        $file = Join-Path $data $name
        if (Test-Path $file) { Get-Content $file -Tail 10 }
    }
    throw
} finally {
    try {
        Invoke-RestMethod "$api/system/quit" -Method Post -ContentType 'application/json' -Body '{"quit":true}' -TimeoutSec 5 | Out-Null
    } catch {}
    Start-Sleep -Seconds 2
    Get-Process DocPilot -ErrorAction SilentlyContinue | Where-Object Path -eq $exe | Stop-Process -Force -ErrorAction SilentlyContinue
    # The disposable hosted runner opens Edge using the test profile.
    Get-Process msedge,msedgewebview2 -ErrorAction SilentlyContinue | Stop-Process -Force -ErrorAction SilentlyContinue
    for ($attempt=0; $attempt -lt 10 -and (Test-Path $root); $attempt++) {
        Start-Sleep -Seconds 2
        Remove-Item -LiteralPath $root -Recurse -Force -ErrorAction SilentlyContinue
    }
    if (Test-Path $root) { throw 'Temporary application profile still exists' }
    Write-Host 'PASS: temporary profile removed.'
}
