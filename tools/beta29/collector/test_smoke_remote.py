"""Run the receiver's real PHP scripts via CGI with a temporary database, without a web server."""

import hashlib
import json
import os
import re
import secrets
import shutil
import sqlite3
import subprocess
import tempfile
import unittest
from pathlib import Path
from urllib.parse import urlencode
from smoke_remote import frames, image, smoke, unfilter_png


class FixtureRoundtrip(unittest.TestCase):
    def test_canonical_images(self):
        for variant in range(3):
            png, pixels = image(variant)
            self.assertEqual(unfilter_png(png), pixels)
        self.assertEqual([frame["age_ms"] for frame in frames(3)[0]], [2500,1250,0])

    def test_cgi_storage_and_private_readback(self):
        executable = shutil.which("php-cgi")
        if not executable:
            self.skipTest("PHP CGI is required for the local collector test")
        probe = subprocess.run([executable, "-m"], capture_output=True, timeout=10, check=True)
        modules = {name.strip().lower() for name in probe.stdout.splitlines()}
        missing = sorted({b"pdo_sqlite", b"gd", b"zlib"} - modules)
        if missing:
            self.skipTest("PHP CGI lacks required extensions: " + b", ".join(missing).decode("ascii"))
        source=Path(__file__).resolve().parent
        with tempfile.TemporaryDirectory() as tmp:
            root=Path(tmp)
            web=root/"www"/"docpilot-support"
            private=root/"private"/"docpilot-support"
            web.mkdir(parents=True)
            private.mkdir(parents=True)
            token=secrets.token_hex(32)
            (private/"config.json").write_text(json.dumps({"read_hash":hashlib.sha256(token.encode()).hexdigest(),
                                                           "rate_salt":secrets.token_hex(32)}))
            for name in ["events.php","vocabulary.json"]:
                shutil.copyfile(source.parent.parent/"beta28"/"collector"/name,web/name)
            shutil.copyfile(source/"screens.php",web/"screens.php")

            def call(endpoint,*,payload=None,query=None,token=None):
                raw=json.dumps(payload,separators=(",",":")).encode() if payload is not None else b""
                env=dict(os.environ,REQUEST_METHOD="POST" if payload is not None else "GET",REDIRECT_STATUS="1",
                         SCRIPT_FILENAME=str(web/endpoint),SCRIPT_NAME="/docpilot-support/"+endpoint,
                         QUERY_STRING=urlencode(query or {}),CONTENT_LENGTH=str(len(raw)),
                         CONTENT_TYPE="application/json",REMOTE_ADDR="127.0.0.1",SERVER_NAME="localhost",
                         SERVER_PROTOCOL="HTTP/1.1",GATEWAY_INTERFACE="CGI/1.1")
                env.pop("HTTP_X_DOCPILOT_READ_TOKEN",None)
                if token:
                    env["HTTP_X_DOCPILOT_READ_TOKEN"]=token
                process=subprocess.run([executable],input=raw,capture_output=True,env=env,timeout=20,check=True)
                head,body=process.stdout.split(b"\r\n\r\n",1)
                code=re.search(rb"(?im)^Status: (\d+)",head)
                return (int(code.group(1)) if code else 200),json.loads(body)

            result=smoke(call,3,token)
            self.assertTrue(result["pixel_readback"])
            self.assertTrue(smoke(call,3,token,result["event_id"])["pixel_readback"])
            with sqlite3.connect(private/"events.sqlite3") as db:
                self.assertEqual(db.execute("SELECT COUNT(*) FROM reports").fetchone(),(1,))
                self.assertEqual(db.execute("SELECT COUNT(*) FROM screenshots").fetchone(),(1,))


if __name__ == "__main__":
    unittest.main()
