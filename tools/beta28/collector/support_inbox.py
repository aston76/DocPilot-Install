"""Read the operator-only event feed; keep the cursor and work queue on the operator's SSD."""

import argparse
import json
from contextlib import closing
from pathlib import Path
import os
import sqlite3
import sys
from urllib.request import HTTPRedirectHandler, Request, build_opener

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from support_schema import validate_report

URL = "https://seo-web.ch/docpilot-support/events.php"
VALID_STATES = ("new", "investigating", "awaiting_retest", "needs_details", "resolved")


class DirectOnly(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def refresh(db, token):
    opener = build_opener(DirectOnly)
    while True:
        saved = db.execute("SELECT position FROM cursor").fetchone()[0]
        req = Request(
            f"{URL}?after={saved}&limit=100", headers={"X-DocPilot-Read-Token": token}
        )
        with opener.open(req, timeout=15) as reply:
            page = json.load(reply)
        with db:
            for item in page["events"]:
                report = item["report"]
                position = item["cursor"]
                if (
                    type(position) is not int
                    or position <= saved
                    or not validate_report(report)
                ):
                    raise ValueError("Unexpected event in operator feed")
                if report["reference"] == "DP-000000000000":
                    raise ValueError("Synthetic event in operator feed")
                saved = position
                state = "resolved" if report["event"] == "support.retest" else "new"
                changed = db.execute(
                    "INSERT OR IGNORE INTO events VALUES (?,?,?,?)",
                    (
                        position,
                        report["event_id"],
                        report["reference"],
                        json.dumps(report),
                    ),
                ).rowcount
                if changed:
                    db.execute(
                        """INSERT INTO incidents(reference,state) VALUES (?,?)
                           ON CONFLICT(reference) DO UPDATE SET state=CASE
                             WHEN incidents.state='resolved' OR excluded.state='resolved' THEN 'resolved'
                             WHEN incidents.state='investigating' THEN 'investigating'
                             ELSE 'new' END""",
                        (report["reference"], state),
                    )
            if page["next_cursor"] != saved:
                raise ValueError("Invalid cursor")
            db.execute("UPDATE cursor SET position=max(position,?)", (saved,))
        if not page["has_more"]:
            break
        if not page["events"]:
            raise ValueError("No progress while paging")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--token-file", type=Path, required=True)
    parser.add_argument("--state", type=Path, required=True)
    sub = parser.add_subparsers(dest="action", required=True)
    sub.add_parser("sync")
    sub.add_parser("pending")
    show = sub.add_parser("show")
    show.add_argument("reference")
    mark = sub.add_parser("mark")
    mark.add_argument("reference")
    mark.add_argument("new_state", choices=VALID_STATES)
    mark.add_argument(
        "--through", type=int, required=True, help="Newest cursor you actually examined"
    )
    args = parser.parse_args()
    os.umask(0o077)
    args.state.parent.mkdir(parents=True, exist_ok=True)
    with closing(sqlite3.connect(args.state, timeout=30)) as db:
        db.executescript("""
        CREATE TABLE IF NOT EXISTS cursor(position INTEGER NOT NULL);
        INSERT INTO cursor SELECT 0 WHERE NOT EXISTS (SELECT 1 FROM cursor);
        CREATE TABLE IF NOT EXISTS events(position INTEGER PRIMARY KEY,id TEXT UNIQUE NOT NULL,reference TEXT NOT NULL,report TEXT NOT NULL);
        CREATE INDEX IF NOT EXISTS by_reference ON events(reference,position);
        CREATE TABLE IF NOT EXISTS incidents(reference TEXT PRIMARY KEY,state TEXT NOT NULL);
        """)
        if args.action == "sync":
            refresh(db, args.token_file.read_text().strip())
        if args.action in ("sync", "pending"):
            for ref, state, last in db.execute(
                "SELECT i.reference,i.state,max(e.position) FROM incidents i JOIN events e USING(reference) WHERE state IN ('new','investigating') GROUP BY i.reference ORDER BY max(e.position)"
            ):
                print(json.dumps({"reference": ref, "state": state, "through": last}))
        elif args.action == "show":
            for position, raw in db.execute(
                "SELECT position,report FROM events WHERE reference=? ORDER BY position DESC LIMIT 30",
                (args.reference,),
            ):
                print(json.dumps({"cursor": position, "report": json.loads(raw)}))
        elif args.action == "mark":
            with db:
                result = db.execute(
                    """UPDATE incidents SET state=?
                       WHERE reference=? AND (state <> 'resolved' OR ?='resolved')
                       AND (SELECT max(position) FROM events WHERE reference=?)=?""",
                    (args.new_state, args.reference, args.new_state, args.reference, args.through),
                )
                if not result.rowcount:
                    raise SystemExit(
                        "Closed, unknown or updated incident; synchronize and re-read."
                    )


if __name__ == "__main__":
    main()
