"""Exercise the actual generated ASGI middleware with a disposable support journal."""
import asyncio
import json
import sys
import tempfile
import uuid
from pathlib import Path
from types import ModuleType

from support44 import support_source

sys.path.insert(0, str(Path(__file__).parent / "beta28"))
support = ModuleType("support")
exec(compile(support_source(), "docpilot_support.py", "exec"), vars(support))  # noqa: S102 - test the generated package module


async def exercise(directory):
    journal = support.Journal(lambda: directory, lambda: "v0.1.0-beta.44")
    status, detail = 423, "Dossier indisponible"

    async def app(scope, receive, send):
        body = json.dumps({"detail": detail}).encode()
        await send({"type": "http.response.start", "status": status, "headers": [
            (b"content-type", b"application/json"), (b"content-length", str(len(body)).encode())]})
        await send({"type": "http.response.body", "body": body})

    middleware = support.TrackOperations(app, journal)

    async def request(number=1):
        responses = []

        async def collect(message):
            responses.append(message)

        path = f"/api/v1/documents/{number}"
        await middleware({"type": "http", "method": "PUT", "path": path, "scheme": "http",
                              "client": ("127.0.0.1", 12345), "query_string": b"",
                              "headers": [(b"host", b"localhost"), (b"x-docpilot-operation", str(uuid.uuid4()).encode())]},
                         None, collect)
        assert responses[0]["status"] == status and json.loads(responses[1]["body"])["detail"] == detail
        return dict(responses[0]["headers"]).get(b"x-docpilot-support-event")

    first = await request()
    assert first and all(item == first for item in await asyncio.gather(*(request() for _ in range(6))))
    assert await request(2) != first
    detail = "Mise à jour requise"
    second = await request()
    assert second and second != first
    status = 200
    assert not await request()
    status = 423
    third = await request()
    assert third and third != second
    key = ("PUT", "/api/v1/documents/1")
    reason, then, result = middleware.filing_locks[key]
    middleware.filing_locks[key] = reason, then - 121, result
    assert await request() != third
    with journal.db() as db:
        assert db.execute("select count(*) from events").fetchone()[0] == 5
        assert db.execute("select count(*) from activity").fetchone()[0] == 12


with tempfile.TemporaryDirectory() as tmp:
    asyncio.run(exercise(Path(tmp)))
assert not Path(tmp).exists()
print("PASS repeated locks, concurrent requests, different reasons, recovery, expiry and cleanup")
