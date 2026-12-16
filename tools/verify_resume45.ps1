# Reuse beta 40's disposable Windows profile, native importer, upgrade and cleanup.
param(
    [ValidateSet('0','26','43','44','45')][int]$From = 0,
    [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{64}$')][string]$ExpectedSha,
    [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{64}$')][string]$ExpectedBundleSha,
    [switch]$Target46,
    [switch]$Published
)

$ErrorActionPreference = 'Stop'
$verifyDiagnostic = @'
# The running beta 45 has selected the disposable archive. No live NAS is required.
from datetime import datetime, timedelta
import time
log = Path(os.environ["LOCALAPPDATA"]) / "SynologyDrive/log/daemon.log"
assert log.is_relative_to(Path(os.environ["RUNNER_TEMP"])) and not log.exists()
log.parent.mkdir(parents=True, exist_ok=True)
log.write_text("".join((datetime.now()-timedelta(seconds=i)).isoformat(timespec="seconds") +
                       " Failed to establish a new channel\n" for i in (2, 4)))
api("/workspace/check", method="POST")
diagnostic = api("/workspace/diagnostic")
for _ in range(15):
    route = api("/local-filing/status")
    if route.get("interrupted") and route.get("local_fallback"):
        break
    time.sleep(0.5)
else:
    raise AssertionError(("Simulated Drive outage missing", route))
assert diagnostic["title"] == "Classement local disponible", diagnostic["title"]
assert isinstance(diagnostic, dict) and diagnostic.get("ready") is True, "Synthetic archive is not ready"
for key in ("title", "message", "report"):
    assert isinstance(diagnostic.get(key), str) and diagnostic[key].strip(), "Missing diagnostic " + key
assert "DocPilot" in diagnostic["report"] and "beta.45" in diagnostic["report"], "Missing report version"
print("PASS: native Windows archive diagnostic and beta 45 support report")
'@
$verifyRelocation = @'
# Run in the same Python session after the naming and conflict checks. These
# folders were absent when the application selected the isolated archive.
target = "Tarifs-Liste de prix fournisseurs/Atelier Démo/2027"
new_folder = root / target
assert api("/local-filing/status")["interrupted"]
assert not list(root.glob(".docpilot-*.tmp"))
log.unlink()
for _ in range(15):
    if not api("/local-filing/status")["interrupted"]:
        break
    time.sleep(0.5)
else:
    raise AssertionError("Drive recovery not observed")
print("PASS: verified real PDF and XLSX filing during simulated interruption and recovery")
new_folder.mkdir(parents=True)
assert len(filed) == 2


def reject_move(endpoint, payload, code=422, phrase=""):
    request = urllib.request.Request(base + endpoint, data=json.dumps(payload).encode(),
                                     headers={"Content-Type": "application/json"}, method="POST")
    try:
        with urllib.request.urlopen(request, timeout=120):
            raise AssertionError("Unsafe relocation accepted")
    except urllib.error.HTTPError as error:
        detail = json.loads(error.read()).get("detail")
        assert error.code == code and phrase in str(detail), (error.code, detail)


for url, original, content in filed:
    endpoint = url + "/relocation"
    origin = original.relative_to(root).as_posix()
    name = "Liste de prix QA révisée" + original.suffix
    path = target + "/" + name
    moved = root / path
    proposal = api(endpoint)
    assert proposal["allowed"], proposal.get("reason")
    assert proposal["token"] and origin in proposal["current_paths"]
    assert proposal["folder"] == destination and proposal["filename"] == original.name
    assert target in proposal["folders"], proposal["folders"][:10]
    assert all(not p.startswith("/") and "\\" not in p and ".." not in p.split("/")
               and "docpilot-partage" not in p.casefold() and (root / p).is_dir()
               for p in proposal["folders"])
    payload = dict(confirmed=True, token=proposal["token"], folder=target, filename=name)
    reject_move(endpoint, dict(payload, confirmed=False))
    reject_move(endpoint, dict(payload, token=api(endpoint)["token"], folder="../Autre"))
    reject_move(endpoint, dict(payload, token=api(endpoint)["token"], filename="../Erreur" + original.suffix))
    assert original.read_bytes() == content and not moved.exists()
    # Collision must leave both the newly filed source and the occupant intact.
    moved.write_bytes(b"QA occupant")
    reject_move(endpoint, dict(payload, token=api(endpoint)["token"]), 409, "déjà ce nom")
    assert moved.read_bytes() == b"QA occupant" and original.read_bytes() == content
    moved.unlink()

    payload["token"] = api(endpoint)["token"]
    result = api(endpoint, payload, "POST")
    assert result["verified"] and result["from_path"] == origin and result["to_path"] == path
    assert result.get("original_id") == proposal.get("original_id")
    assert not original.exists() and moved.read_bytes() == content
    assert api(url)["final_path"].replace("\\", "/") == path
    updated = api(endpoint)
    assert path in updated["current_paths"] and origin not in updated["current_paths"]
    assert updated["allowed"] and target in updated["folders"]
    reject_move(endpoint, dict(payload, filename="Rejeu" + original.suffix), 409, "expiré")
    assert moved.read_bytes() == content and not (new_folder / ("Rejeu" + original.suffix)).exists()
    print("PASS: native relocation, selection refresh, conflict and stale request blocked",
          original.suffix, hashlib.sha256(content).hexdigest())

    if original.suffix == ".pdf":
        original_id = int(url.rsplit("/", 1)[1])
        duplicate = upload("Reimportation-QA.pdf", content)
        assert duplicate != url and api(duplicate)["status"] == "DUPLICATE"
        other = "Tarifs-Liste de prix fournisseurs/Atelier Démo/2028"
        (root / other).mkdir()
        view = api(duplicate + "/relocation")
        assert view["allowed"] and view["original_id"] == original_id, view.get("reason")
        assert view["current_paths"] == [path] and other in view["folders"]
        new_name = "Liste de prix corrigée.pdf"
        final = other + "/" + new_name
        result = api(duplicate + "/relocation",
                     dict(confirmed=True, token=view["token"], folder=other, filename=new_name), "POST")
        assert result["verified"] and result["from_path"] == path and result["to_path"] == final
        assert result["original_id"] == original_id and not moved.exists()
        assert (root / final).read_bytes() == content
        stored = api(url)
        assert stored["status"] == "FILED" and stored["final_path"].replace("\\", "/") == final
        assert api(endpoint)["current_paths"] == [final]
        assert api(duplicate)["status"] == "DUPLICATE" and not api(duplicate).get("final_path")
        assert api(duplicate + "/relocation")["current_paths"] == [final]
        print("PASS: reimport detected as DUPLICATE, single original moved and both records verified")

assert previous.read_bytes() == previous_bytes
assert list(folder.iterdir()) == [previous] and len(list(new_folder.iterdir())) == 1
'@

# Inject into the previous harness in memory only. Stop if its integration
# points change rather than silently skipping any of the original checks.
$harness = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'verify_naming40.ps1'))
function Update-Harness([string]$needle, [string]$replacement, [int]$count = 1) {
    if ([regex]::Matches($script:harness, [regex]::Escape($needle)).Count -ne $count) {
        throw "Unexpected beta 40 harness marker: $needle"
    }
    $script:harness = $script:harness.Replace($needle, $replacement)
}

Update-Harness '$work = Join-Path $root "$companyName/Fournisseurs-Créanciers"' '$work = Join-Path $env:USERPROFILE "SynologyDrive/$companyName/Fournisseurs-Créanciers"'
Update-Harness "ValidateSet('0','26','39')" "ValidateSet('0','26','43','44')"
Update-Harness "v0.1.0-beta.40" "v0.1.0-beta.45"
Update-Harness "support-beta40.js" "support-beta45.js"
Update-Harness "'dpName40Review')" "'dpName40Review','data-dp-relocate')"
Update-Harness "39 = 'a36afe9829a9ab869ba28fb551c638f380bee045e180b9928919725d23bd1016'" "43 = '4f5f138264919132988a0ca5678854ade4a25740c5ac319e26d8550a016ce683'
        44 = 'cc05699ca35b78b1c8e691df531e7b7b49951896f7a56a42eb587cb08f24c03b'"
Update-Harness '$From -eq 39' '$From -in 43,44' 2
Update-Harness 'Beta 39' 'Baseline' 2
Update-Harness 'beta 39' 'beta 43 or 44'
Update-Harness 'function Test-ServedInterface {' 'function Test-ServedInterface {
    $installedUpdater = Join-Path $program "DocPilot-Update.ps1"
    if (!(Select-String -LiteralPath $installedUpdater -SimpleMatch "# BEGIN RESUME45" -Quiet)) {
        throw "The installed updater does not support resumable downloads"
    }'
Update-Harness '            raw = response.read()' '            if path.endswith("/validate"):
                assert response.headers.get("X-DocPilot-Route") == "local"
            raw = response.read()'
Update-Harness 'assert not api("/documents")' ($verifyDiagnostic + [Environment]::NewLine + 'assert not api("/documents")')
Update-Harness 'def check_tariff(' ("filed = []" + [Environment]::NewLine + 'def check_tariff(')
Update-Harness '    print("PASS: native Windows API' ('    filed.append((url, out, content))' + [Environment]::NewLine + '    print("PASS: native Windows API')
Update-Harness '$test | & $fixturePython' '($test + [Environment]::NewLine + $verifyRelocation) | & $fixturePython'
if ($Target46) {
    Update-Harness "ValidateSet('0','26','43','44')" "ValidateSet('0','26','43','44','45')"
    Update-Harness 'beta.45' 'beta.46' 2
    Update-Harness 'support-beta45.js' 'support-beta46.js'
    Update-Harness 'beta 45' 'beta 46' 2
    Update-Harness "44 = 'cc05699ca35b78b1c8e691df531e7b7b49951896f7a56a42eb587cb08f24c03b'" "44 = 'cc05699ca35b78b1c8e691df531e7b7b49951896f7a56a42eb587cb08f24c03b'
        45 = 'e14dc864406ffbfe7289614728fa0676c1244e14cbd4be894b0dbbebf29ff4b6'"
    Update-Harness '$From -in 43,44' '$From -in 43,44,45' 2
    Update-Harness 'beta 43 or 44' 'beta 43, 44 or 45'
    $offline = [IO.File]::ReadAllText((Join-Path $PSScriptRoot 'check_offline46.py'))
    Update-Harness 'def check_tariff(' ($offline + [Environment]::NewLine + 'def check_tariff(')
    Update-Harness '    out = folder / expected' '    if not filed:
        check_offline(api, base, root, url)
    out = folder / expected'
}
[void]$PSBoundParameters.Remove('Target46')
& ([scriptblock]::Create($harness)) @PSBoundParameters
