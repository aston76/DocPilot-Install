"""Exercise the mandatory update gate from a local beta 50 ZIP (Python 3.12).

Usage: python tools/test_gate50.py path/to/DocPilot-Windows-portable.zip
No network, user profile, server or Windows installation is required.
"""
import asyncio
import io
import json
import marshal
from pathlib import Path
import re
import struct
import sys
import types
import zipfile
import zlib

CURRENT, NEXT, LATER = "v0.1.0-beta.50", "v0.1.0-beta.51", "v0.1.0-beta.52"


def load_modules():
    if sys.version_info[:2] != (3, 12) or not __debug__:
        raise SystemExit("Use Python 3.12 without -O.")
    with zipfile.ZipFile(Path(sys.argv[1])) as package:
        assert json.loads(package.read("version.json"))["version"] == CURRENT
        exe = package.read("DocPilot.exe")
    cookie = struct.Struct("!8sIIII64s")
    entry = struct.Struct("!iIIIBc")
    pos = exe.rindex(b"MEI\x0c\x0b\x0a\x0b\x0e")
    _, size, offset, length, version, _ = cookie.unpack_from(exe, pos)
    assert version == 312
    start = pos + cookie.size - size
    position = start + offset
    while position < start + offset + length:
        row, at, packed, _, compressed, kind = entry.unpack_from(exe, position)
        if kind == b"z":
            blob = exe[start + at:start + at + packed]
            pyz = zlib.decompress(blob) if compressed else blob
            break
        position += row
    else:
        raise ValueError("Archive PYZ absente")
    entries = dict(marshal.loads(pyz[struct.unpack_from("!i", pyz, 8)[0]:]))

    def module(name):
        _, at, length = entries[name]
        return marshal.loads(zlib.decompress(pyz[at:at + length]))

    action = module("docpilot_action_update")
    updater = module("docpilot_update")
    assert CURRENT in updater.co_consts
    while "exec" in updater.co_names:
        updater = marshal.loads(next(v for v in updater.co_consts if isinstance(v, bytes)))
    schema = module("support_schema")
    pattern, = (v for v in schema.co_consts if isinstance(v, str) and "beta" in v)
    return action, updater, re.compile(pattern)


def member(code, name):
    return next(c for c in code.co_consts if isinstance(c, types.CodeType) and c.co_name == name)


class MemoryMarker:
    data = None
    locked = False

    def read_text(self, encoding):
        if self.data is None:
            raise FileNotFoundError
        return json.dumps(self.data)

    def unlink(self, missing_ok):
        if self.locked:
            raise PermissionError("locked")
        self.data = None

    def save(self, value):
        self.data = dict(value)


class Channel:
    def __init__(self, stale):
        self.payload = {"version": NEXT, "stale": stale}
        self.calls = 0

    def open(self, request, timeout):
        self.calls += 1
        if self.payload is None:
            raise OSError("offline")
        return io.BytesIO(json.dumps(self.payload).encode())


class Official:
    VERSION = CURRENT
    attempts = 0
    fallbacks = 0
    latest = CURRENT
    verified = True
    status = "current"

    def latest_release(self):
        self.fallbacks += 1
        if self.latest is None:
            raise OSError("offline")
        return {"tag_name": self.latest}

    def update_status(self):
        return {"status": self.status, "latest": self.VERSION, "available": False,
                "verification_status": "ok" if self.verified else "error"}

    def begin(self, install):
        assert install
        self.attempts += 1
        return self.update_status()


def response(payload, status_code):
    async def app(scope, receive, send):
        await send(status_code)
    return app


async def scenario(modules, case, stale=False):
    action, updater, pattern = modules
    now = 1000
    marker = MemoryMarker()

    official = Official()
    official.version_key = types.FunctionType(member(updater, "version_key"), {"re": re})
    channel = Channel(stale)
    names = action.co_consts
    context = dict(
        asyncio=asyncio, json=json, time=types.SimpleNamespace(monotonic=lambda: now),
        CHANNEL=names[10], SAFE_PATHS=set(names[11:15]), TIMEOUT=names[15],
        RETRY=names[16], CHECK_LIMIT=names[15]+names[17], VERSION=pattern,
        VersionRequest=lambda url, headers: url, NoRedirect=lambda: None,
        build_opener=lambda *args: channel, marker=lambda: marker,
        hardware_busy=lambda: False, scan_checkpoint=lambda: True,
        write_atomic=lambda p, data: p.save(data), _local=lambda request: True,
        Request=lambda scope: scope, JSONResponse=response)
    for name in ("published", "guarded"):
        context[name] = types.FunctionType(member(action, name), context)
    Gate = __build_class__(types.FunctionType(member(action, "Gate"), context), "Gate")
    RequireCurrent = __build_class__(types.FunctionType(member(action, "RequireCurrent"), context), "RequireCurrent")
    gate = Gate(official)
    if case == "current":
        channel.payload = {"version": CURRENT, "stale": False}
        for _ in range(12):
            assert not (await gate.check())["required"]
        assert channel.calls == 1 and not official.attempts and not official.fallbacks
        return
    if case == "restart":
        marker.data = {"version": NEXT}
        channel.payload = {"version": CURRENT, "stale": False}
    assert (await gate.check())["required"]
    assert marker.data == {"version": NEXT} and official.attempts == 1
    channel.payload = {"version": CURRENT, "stale": False}
    if case == "offline":
        channel.payload = None
    if case == "stale":
        channel.payload["stale"] = True
    if case == "unknown-freshness":
        del channel.payload["stale"]
    if case == "announced":
        channel.payload["version"] = NEXT
    if case == "github-newer":
        official.latest = NEXT
    if case == "github-offline":
        official.latest = None
    if case == "github-older":
        official.latest = "v0.1.0-beta.49"
    if case == "unverified":
        official.verified = False
    if case == "installing":
        official.status = "installing"
    if case == "locked":
        marker.locked = True
    # This fast path schedules the two fresh reads without waiting for either.
    assert (await gate.check())["required"]
    if case in ("unverified", "installing"):
        assert gate.reconciliation is None and gate.required()
        return
    assert gate.reconciliation is not None
    if case == "new-requirement":
        gate.remember(LATER)
    if case == "marker-changed":
        marker.data = {"version": LATER}
    if case == "race":
        official.status = "installing"
    await gate.reconciliation
    expected = case not in ("withdrawn", "restart")
    assert gate.required() == expected, case
    assert bool(marker.data) == expected
    if expected:
        assert (await gate.check())["required"]
        assert marker.data["version"] == (LATER if case in ("new-requirement", "marker-changed") else NEXT)
        if case == "offline":
            # A later recovery must still work, with bounded retry frequency.
            channel.payload = {"version": CURRENT, "stale": False}
            now += 61
            gate.update_if_safe()
            gate.update_if_safe()
            await gate.reconciliation
            assert not gate.required() and marker.data is None
        return
    assert gate.view()["status"] == "current" and gate.latest == CURRENT
    assert official.fallbacks == 1 and official.attempts == 1
    # The exact ASGI middleware now accepts explicit user actions. Nothing was replayed.
    statuses = []

    async def send(status):
        statuses.append(status)

    app = RequireCurrent(response({}, 200), gate)
    for route in ("documents/upload", "documents/17/validate"):
        await app({"type": "http", "method": "POST", "path": "/api/v1/" + route}, None, send)
    assert statuses == [200, 200] and official.attempts == 1
    assert not Gate(official).view()["required"]
    # A truly new publication must immediately reactivate the gate after the cache expires.
    now += 6
    channel.payload = {"version": LATER, "stale": False}
    await app({"type": "http", "method": "POST", "path": "/api/v1/documents/upload"}, None, send)
    assert statuses[-1] == 423 and official.attempts == 2
    official.VERSION = LATER
    assert not Gate(official).view()["required"] and marker.data is None


async def main():
    modules = load_modules()
    cases = ("current", "withdrawn", "restart", "offline", "stale", "unknown-freshness", "announced",
             "github-newer", "github-older", "github-offline", "unverified",
             "installing", "locked", "new-requirement", "marker-changed", "race")
    for case in cases:
        await scenario(modules, case)
    await scenario(modules, "withdrawn", stale=True)
    print("PASS: 17 beta 50 update scenarios, including recovery, restarts, offline and races.")


if __name__ == "__main__":
    asyncio.run(main())
