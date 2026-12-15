"""Windows CI: exercise only the packaged downloader against a disposable HTTP fixture."""
import hashlib
import re
import subprocess
import sys
import tempfile
import threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from typing import cast

PAYLOAD = hashlib.shake_256(b"DocPilot beta 45 synthetic archive").digest(1024 * 1024 + 31)
DIGEST = hashlib.sha256(PAYLOAD).hexdigest()
CUT = 384 * 1024

PREAMBLE = r"""
param([string]$url, [string]$digest, [long]$size, [int]$attempts)
$ErrorActionPreference = 'Stop'
if ($PSVersionTable.PSVersion.Major -ne 5 -or $PSVersionTable.PSVersion.Minor -ne 1) {
    throw 'Windows PowerShell 5.1 required'
}
$data = $PSScriptRoot
$destination = Join-Path $data 'archive.zip'
function Update-Progress {}
function Write-UpdateLog { Write-Host ($args -join ' ') }
function File-Sha256([string]$path) {
    $algorithm=[Security.Cryptography.SHA256]::Create()
    $stream=[IO.File]::OpenRead($path)
    try {return [BitConverter]::ToString($algorithm.ComputeHash($stream)).Replace('-','').ToLowerInvariant()}
    finally {$stream.Dispose();$algorithm.Dispose()}
}
"""
RUN = r"""
$script:resumeAttempts = $attempts
$script:resumeDelay = 0
try {
    Download-Archive $url $destination $digest $size
} catch {
    Write-Host $_.Exception.Message
    exit 25
}
exit 0
"""


def downloader(path):
    source = path.read_text(encoding="utf-8-sig")
    start, end = "# BEGIN RESUME45", "# END RESUME45"
    assert source.count(start) == source.count(end) == 1
    block = source.split(start)[1].split(end)[0]
    assert "function Download-Archive" in block
    return PREAMBLE + block + RUN


class FixtureServer(ThreadingHTTPServer):
    requests: list[str | None]
    mode: str


class Fixture(BaseHTTPRequestHandler):
    def log_message(self, format, *args):
        pass

    def do_GET(self):
        raw = self.headers.get("Range")
        server = cast(FixtureServer, self.server)
        server.requests.append(raw)
        mode = server.mode
        if mode == "busy":
            server.mode = "ok"
            self.send_error(503)
            return
        if mode == "retry":
            server.mode = "ok"
            mode = "cut"
        if raw and not re.fullmatch(r"bytes=\d+-", raw):
            self.send_error(400)
            return
        offset = int(raw[6:-1]) if raw and mode != "ignore" else 0
        if offset >= len(PAYLOAD):
            self.send_error(416)
            return
        body = PAYLOAD[offset:]
        self.send_response(206 if offset else 200)
        if offset:
            # Correct body, wrong metadata: a digest-only check would wrongly accept it.
            first = offset - 1 if mode == "bad-range" else offset
            self.send_header("Content-Range", f"bytes {first}-{len(PAYLOAD)-1}/{len(PAYLOAD)}")
        self.send_header("Content-Length", str(len(body)))
        self.send_header("Accept-Ranges", "bytes")
        self.send_header("Connection", "close")
        self.end_headers()
        if mode == "cut":
            body = body[:CUT]
        if mode == "corrupt":
            body = body[:-1] + bytes([body[-1] ^ 1])
        try:
            self.wfile.write(body)
        except (ConnectionResetError, ConnectionAbortedError, BrokenPipeError):
            pass  # Client can close early after rejecting invalid headers.


def scenario(server, script, case):
    with tempfile.TemporaryDirectory(prefix="DocPilot QA45 ") as temp:
        root = Path(temp)
        runner = root / "test.ps1"
        runner.write_text(script, encoding="utf-8-sig")
        destination = root / "archive.zip"
        cache = root / "update-cache"

        def invoke(mode, success, attempts=1):
            server.mode = mode
            server.requests = []
            url = f"http://127.0.0.1:{server.server_port}/archive.zip"
            proc = subprocess.run(
                ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
                 "-File", str(runner), url, DIGEST, str(len(PAYLOAD)), str(attempts)],
                cwd=root, check=False, capture_output=True, timeout=60,
            )
            trace = (case, mode, server.requests, proc.returncode, proc.stdout[-1500:], proc.stderr[-1500:])
            assert proc.returncode == (0 if success else 25), trace
            assert server.requests, trace
            if success:
                assert destination.read_bytes() == PAYLOAD, trace
                assert not list(cache.glob("*.part")), trace
            else:
                assert not destination.exists(), trace
            return server.requests

        if case == "busy":
            assert invoke("busy", True, 4) == [None, None]
        elif case == "retry":
            requests = invoke("retry", True, 4)
            assert len(requests) == 2 and requests[0] is None and requests[1], requests
        elif case == "corrupt":
            assert invoke("corrupt", False) == [None]
            assert not any(p.stat().st_size for p in cache.glob("*.part"))
            assert invoke("ok", True) == [None]
        else:
            assert invoke("cut", False) == [None]
            (part,) = cache.glob("*.part")
            size = part.stat().st_size
            assert 0 < size <= CUT and part.read_bytes() == PAYLOAD[:size]
            expected = f"bytes={size}-"
            if case == "bad-range":
                assert invoke(case, False) == [expected]
                if part.exists():
                    assert part.read_bytes() in (b"", PAYLOAD[:size])
                invoke("ok", True, 4)
            else:
                assert invoke(case, True) == [expected]
    assert not root.exists()
    print(f"PASS {case}: temporary download profile removed", flush=True)


def public_resume(script):
    import zipfile
    with zipfile.ZipFile("base44.zip") as base:
        original = base.read("DocPilot-Update.ps1")
    digest = hashlib.sha256(original).hexdigest()
    with tempfile.TemporaryDirectory(prefix="DocPilot CDN QA45 ") as temp:
        root = Path(temp)
        runner = root / "test.ps1"
        runner.write_text(script, encoding="utf-8-sig")
        cache = root / "update-cache"
        cache.mkdir()
        (cache / (digest + ".part")).write_bytes(original[:4096])
        url = "https://github.com/aston76/DocPilot-Install/releases/download/v0.1.0-beta.44/DocPilot-Update.ps1"
        proc = subprocess.run(
            ["powershell.exe", "-NoProfile", "-NonInteractive", "-ExecutionPolicy", "Bypass",
             "-File", str(runner), url, digest, str(len(original)), "4"],
            cwd=root, capture_output=True, timeout=150, check=False,
        )
        assert proc.returncode == 0 and b"4096 octets" in proc.stdout, (proc.stdout[-500:], proc.stderr[-500:])
        assert (root / "archive.zip").read_bytes() == original
        assert not list(cache.glob("*.part"))
    assert not root.exists()
    print("PASS GitHub redirects and real CDN range from offset 4096, temporary profile removed")


def main():
    script = downloader(Path(sys.argv[1] if len(sys.argv) > 1 else "package/DocPilot-Update.ps1"))
    if Path("base44.zip").exists():
        public_resume(script)
    with FixtureServer(("127.0.0.1", 0), Fixture) as server:
        thread = threading.Thread(target=server.serve_forever, daemon=True)
        thread.start()
        try:
            for case in ("ok", "ignore", "bad-range", "corrupt", "retry", "busy"):
                scenario(server, script, case)
        finally:
            server.shutdown()
            thread.join()


if __name__ == "__main__":
    main()
