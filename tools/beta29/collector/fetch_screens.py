"""Retrieve the private masked DocPilot views for one occurrence, on the operator's machine."""
import argparse
import base64
import json
import os
from pathlib import Path
import re
from urllib.error import HTTPError
from urllib.parse import urlencode
from urllib.request import Request, build_opener, HTTPRedirectHandler
import uuid


class DirectOnly(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("reference")
    parser.add_argument("event_id")
    parser.add_argument("--token-file", required=True, type=Path)
    parser.add_argument("--output", required=True, type=Path)
    args = parser.parse_args()
    if not re.fullmatch(r"DP-[A-F0-9]{12}", args.reference):
        parser.error("référence invalide")
    uid = uuid.UUID(args.event_id)
    if uid.version != 4 or str(uid) != args.event_id:
        parser.error("UUID invalide")
    query = urlencode({"reference":args.reference, "event_id":args.event_id})
    request = Request("https://seo-web.ch/docpilot-support/screens.php?" + query,
                      headers={"X-DocPilot-Read-Token":args.token_file.read_text().strip()})
    try:
        with build_opener(DirectOnly()).open(request,timeout=12) as response:
            encoded = response.read(300001)
    except HTTPError as err:
        if err.code == 404:
            print("Vues indisponibles pour cette occurrence.")
            return
        raise
    if len(encoded) > 300000:
        raise ValueError("Réponse volumineuse")
    payload=json.loads(encoded)
    if (payload.get("reference")!=args.reference or payload.get("event_id")!=args.event_id
            or not isinstance(payload.get("frames"),list) or not 1 <= len(payload["frames"]) <= 3):
        raise ValueError("Réponse non conforme")
    os.umask(0o077)
    folder=args.output / args.reference / args.event_id
    folder.mkdir(parents=True,exist_ok=True,mode=0o700)
    for i, frame in enumerate(payload["frames"],1):
        raw=base64.b64decode(frame["image"],validate=True)
        age=frame["age_ms"]
        if (type(age) is not int or not 0 <= age <=120000 or len(raw)>131072 or
                not raw.startswith(b"\x89PNG\r\n\x1a\n")):
            raise ValueError("Image non conforme")
        path=folder / f"{i}-moins-{age}ms.png"
        path.write_bytes(raw)
        print(path)


if __name__=="__main__":
    main()
