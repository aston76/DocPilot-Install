"""Host-side dispatcher. Polling has no model dependency. Only pending work can start Codex."""

import argparse
from contextlib import closing
import fcntl
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys
import time
from datetime import datetime
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[3]
OPS = ROOT.parent / "operator"
DB = OPS / "inbox.sqlite3"
INBOX = Path(__file__).with_name("support_inbox.py")
NOTE = OPS / "correction-instructions.txt"
TOKEN = Path(
    os.environ.get(
        "DOCPILOT_OPERATOR_TOKEN_FILE",
        str(Path.home() / ".config/docpilot-support/read-token"),
    )
)
CODEX = "/Applications/ChatGPT.app/Contents/Resources/codex-cli/CodexCLI.app/Contents/MacOS/codex"
LABEL = "ch.seoweb.docpilot-incident-worker"


def in_window(now):
    minute = now.hour * 60 + now.minute
    return 480 <= minute <= 1380


def db_open():
    db = sqlite3.connect(DB, timeout=20)
    db.execute(
        "CREATE TABLE IF NOT EXISTS activations(ref TEXT NOT NULL, through INTEGER NOT NULL, tries INTEGER NOT NULL, started INTEGER NOT NULL, done INTEGER NOT NULL, PRIMARY KEY(ref,through))"
    )
    return db


def eligible(db, now):
    # Group all new work in one run. An outage cannot repeatedly launch an agent on the same evidence.
    query = """
      WITH pending AS (
        SELECT i.reference AS ref, MAX(e.position) AS through
        FROM incidents i JOIN events e USING(reference)
        WHERE i.state IN ('new','investigating') GROUP BY i.reference
      )
      SELECT p.ref,p.through FROM pending p LEFT JOIN activations a USING(ref,through)
      WHERE a.ref IS NULL OR (a.done=0 AND a.tries<3 AND a.started <= ?)
      ORDER BY p.through LIMIT 20
    """
    return db.execute(query, (now - 1800,)).fetchall()


def poll(now, start_worker):
    command = [
        sys.executable,
        str(INBOX),
        "--state",
        str(DB),
        "--token-file",
        str(TOKEN),
        "sync",
    ]
    failure = None
    try:
        subprocess.run(command, check=True, timeout=50, stdout=subprocess.DEVNULL)
    except (OSError, subprocess.SubprocessError) as exc:
        failure = exc
    with closing(db_open()) as db, db:
        pending = eligible(db, now)
    if pending:
        start_worker()
    if failure is not None:
        raise RuntimeError(
            "Support feed unavailable; locally queued incidents are retained"
        ) from failure
    return len(pending)


def wake_worker():
    subprocess.run(
        ["/bin/launchctl", "kickstart", f"gui/{os.getuid()}/{LABEL}"], check=True
    )


def work(now, invoke):
    # launchd already coalesces workers. The lock also covers a manual operator invocation.
    with (OPS / "worker.lock").open("a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return
        with closing(db_open()) as db, db:
            db.execute("BEGIN IMMEDIATE")
            pending = eligible(db, now)
            if not pending:
                return
            for ref, through in pending:
                db.execute(
                    "INSERT INTO activations VALUES(?,?,1,?,0) ON CONFLICT(ref,through) DO UPDATE SET tries=tries+1,started=excluded.started",
                    (ref, through, now),
                )
        output = OPS / f"correction-{now}.txt"
        ok = invoke(pending, output)
        with closing(db_open()) as db, db:
            for ref, through in pending:
                row = db.execute(
                    "SELECT i.state,MAX(e.position) FROM incidents i JOIN events e USING(reference) WHERE i.reference=? GROUP BY i.reference",
                    (ref,),
                ).fetchone()
                if row and (
                    row[1] > through
                    or row[0] in ("resolved", "awaiting_retest", "needs_details")
                ):
                    db.execute(
                        "UPDATE activations SET done=1 WHERE ref=? AND through=?",
                        (ref, through),
                    )
                else:
                    ok = False
        if not ok:
            print("Incident still open; bounded retry scheduled.", file=sys.stderr)
        return ok


def call_codex(pending, output):
    prompt = (
        NOTE.read_text(encoding="utf-8")
        + "\nRéférences privées à traiter pour ce passage : "
        + json.dumps(pending)
    )
    args = [
        CODEX,
        "exec",
        "--cd",
        str(ROOT),
        "--add-dir",
        str(OPS),
        "--sandbox",
        "workspace-write",
        "-c",
        "sandbox_workspace_write.network_access=true",
        "-c",
        'approval_policy="never"',
        "--ephemeral",
        "--output-last-message",
        str(output),
        "-",
    ]
    try:
        result = subprocess.run(
            args,
            input=prompt,
            text=True,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            timeout=7200,
        )
    except (OSError, subprocess.TimeoutExpired):
        return False
    if result.returncode == 0:
        subprocess.run(
            [
                "/usr/bin/osascript",
                "-e",
                'display notification "Le compte rendu est disponible dans le dossier support DocPilot." with title "Support DocPilot"',
            ],
            check=False,
        )
    return result.returncode == 0


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("mode", choices=("poll", "work", "sync-only"))
    args = parser.parse_args()
    os.umask(0o077)
    now = datetime.now(ZoneInfo("Europe/Zurich"))
    if args.mode != "sync-only" and not in_window(now):
        return
    if args.mode == "work":
        work(int(time.time()), call_codex)
    else:
        n = poll(int(time.time()), wake_worker if args.mode == "poll" else lambda: None)
        if args.mode == "sync-only":
            print(f"{n} pending; model disabled")


if __name__ == "__main__":
    main()
