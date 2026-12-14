# Reuse beta 40's disposable Windows profile, native importer, upgrade and cleanup.
param(
    [ValidateSet('0','26','42')][int]$From = 0,
    [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{64}$')][string]$ExpectedSha,
    [Parameter(Mandatory)][ValidatePattern('^[a-f0-9]{64}$')][string]$ExpectedBundleSha,
    [switch]$Published
)

$ErrorActionPreference = 'Stop'
$verifyDiagnostic = @'
# The running beta 43 has selected the disposable archive. No live NAS is required.
diagnostic = api("/workspace/diagnostic")
assert isinstance(diagnostic, dict) and diagnostic.get("ready") is True, "Synthetic archive is not ready"
for key in ("title", "message", "report"):
    assert isinstance(diagnostic.get(key), str) and diagnostic[key].strip(), "Missing diagnostic " + key
assert "DocPilot" in diagnostic["report"] and "beta.43" in diagnostic["report"], "Missing report version"
print("PASS: native Windows archive diagnostic and beta 43 support report")
'@
$verifyRelocation = @'
# Run in the same Python session after the naming and conflict checks. These
# folders were absent when the application selected the isolated archive.
target = "Tarifs-Liste de prix fournisseurs/Atelier Démo/2027"
new_folder = root / target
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

Update-Harness "ValidateSet('0','26','39')" "ValidateSet('0','26','42')"
Update-Harness "v0.1.0-beta.40" "v0.1.0-beta.43"
Update-Harness "support-beta40.js" "support-beta43.js"
Update-Harness "'dpName40Review')" "'dpName40Review','data-dp-relocate')"
Update-Harness "39 = 'a36afe9829a9ab869ba28fb551c638f380bee045e180b9928919725d23bd1016'" "42 = '051bc24481af459de3e63f79c66b6356fe37353f0d1a4216b5f477b79edf463f'"
Update-Harness '$From -eq 39' '$From -eq 42' 2
Update-Harness 'Beta 39' 'Beta 42' 2
Update-Harness 'beta 39' 'beta 42'
Update-Harness 'assert not api("/documents")' ($verifyDiagnostic + [Environment]::NewLine + 'assert not api("/documents")')
Update-Harness 'def check_tariff(' ("filed = []" + [Environment]::NewLine + 'def check_tariff(')
Update-Harness '    print("PASS: native Windows API' ('    filed.append((url, out, content))' + [Environment]::NewLine + '    print("PASS: native Windows API')
Update-Harness '$test | & $fixturePython' '($test + [Environment]::NewLine + $verifyRelocation) | & $fixturePython'
& ([scriptblock]::Create($harness)) @PSBoundParameters
