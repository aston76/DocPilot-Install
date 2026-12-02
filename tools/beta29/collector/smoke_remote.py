"""Exercise the published DocPilot receiver using only the reserved synthetic case."""

import argparse
import base64
import json
import platform
import re
import struct
import sys
import uuid
import zlib
from datetime import datetime, timezone
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlencode, urlsplit
from urllib.request import HTTPRedirectHandler, Request, build_opener

REFERENCE = "DP-000000000000"
DEFAULT_URL = "https://seo-web.ch/docpilot-support"
WIDTH, HEIGHT = 800, 500
PNG = b"\x89PNG\r\n\x1a\n"
PINS = {
    (0, 0): "29444F", (799, 25): "29444F", (0, 26): "F4F6F7",
    (0, 480): "B8C4CA", (799, 499): "E2ECEE",
}


class VerificationError(Exception):
    """Fail without echoing server bodies, request headers or client data."""


def require(condition, message):
    if not condition:
        raise VerificationError(message)


def png_chunk(kind, data):
    return struct.pack(">I", len(data)) + kind + data + struct.pack(">I", zlib.crc32(kind + data))


def image(index):
    """Draw anonymous interface shapes. Input is only the fixed frame index."""
    pixels = bytearray(bytes.fromhex("F4F6F7") * (WIDTH * HEIGHT))

    def rectangle(x, y, width, height, color):
        row = bytes.fromhex(color) * width
        for yy in range(y, y + height):
            start = 3 * (yy * WIDTH + x)
            pixels[start:start + len(row)] = row

    rectangle(0, 0, WIDTH, 26, "29444F")
    rectangle(0, 480, WIDTH, 1, "B8C4CA")
    rectangle(0, 481, WIDTH, 19, "E2ECEE")
    rectangle(18, 50, 102, 400, "D5DCE0")
    rectangle(150, 52, 600, 320, "FFFFFF")
    rectangle(178, 80, 420, 14, "B8C4CA")
    rectangle(178, 136, 220 + index * 50, 45, "E2ECEE")
    rectangle(178, 199, 85 + index * 70, 24, "457987")
    for (x, y), color in PINS.items():
        offset = 3 * (WIDTH*y + x)
        require(pixels[offset:offset+3] == bytes.fromhex(color), "Invalid generated fixture pin")
    rows = b"".join(b"\0"+pixels[y*WIDTH*3:(y+1)*WIDTH*3] for y in range(HEIGHT))
    raw = PNG + png_chunk(b"IHDR", struct.pack(">IIBBBBB", WIDTH, HEIGHT, 8, 2, 0, 0, 0))
    raw += png_chunk(b"IDAT", zlib.compress(rows, 6)) + png_chunk(b"IEND", b"")
    require(len(raw) <= 65536, "Generated PNG is too large")
    return raw, bytes(pixels)


def frames(count):
    pictures = [image(index) for index in range(count)]
    return [
        {"age_ms": 1250*(count-1-index), "image": base64.b64encode(raw).decode("ascii")}
        for index, (raw, _) in enumerate(pictures)
    ], [pixels for _, pixels in pictures]


def unfilter_png(raw):
    """Compare RGB pixels, independently of zlib level, PNG filters and opaque alpha."""
    require(raw.startswith(PNG) and len(raw) <= 131072, "Invalid image returned")
    offset = len(PNG)
    channels = 0
    compressed = bytearray()
    ended = False
    while offset + 12 <= len(raw):
        length = struct.unpack_from(">I", raw, offset)[0]
        kind = raw[offset+4:offset+8]
        end = offset+8+length
        require(end+4 <= len(raw), "Truncated returned image")
        data = raw[offset+8:end]
        require(zlib.crc32(kind+data) == struct.unpack_from(">I", raw, end)[0], "Invalid returned PNG checksum")
        if kind == b"IHDR":
            require(not channels and offset == len(PNG) and length == 13, "Invalid PNG header")
            w,h,bits,color,method,filt,order = struct.unpack(">IIBBBBB", data)
            require((w,h,bits,method,filt,order) == (WIDTH,HEIGHT,8,0,0,0) and color in (2,6), "Unexpected PNG format")
            channels = 3 if color == 2 else 4
        elif kind == b"IDAT":
            require(channels, "Image data before header")
            compressed.extend(data)
        elif kind == b"IEND":
            require(length == 0 and end+4 == len(raw), "Unexpected PNG trailer")
            ended = True
        offset = end+4
    require(ended and compressed, "Missing image data")
    stride = WIDTH*channels
    expected = HEIGHT*(stride+1)
    decoder = zlib.decompressobj()
    rows = decoder.decompress(compressed, expected+1)
    require(len(rows)==expected and decoder.eof and not decoder.unused_data, "Invalid PNG expansion")
    previous = bytearray(stride)
    rgb = bytearray()
    for y in range(HEIGHT):
        pos = y*(stride+1)
        mode = rows[pos]
        row = bytearray(rows[pos+1:pos+1+stride])
        require(mode <= 4, "Unknown PNG filter")
        if mode:
            for i in range(stride):
                left = row[i-channels] if i>=channels else 0
                up = previous[i]
                corner = previous[i-channels] if i>=channels else 0
                if mode == 1:
                    delta = left
                elif mode == 2:
                    delta = up
                elif mode == 3:
                    delta = (left+up)//2
                else:
                    p=left+up-corner
                    a,b,c=abs(p-left),abs(p-up),abs(p-corner)
                    delta=left if a<=b and a<=c else up if b<=c else corner
                row[i]=(row[i]+delta)&255
        if channels == 3:
            rgb.extend(row)
        else:
            require(row[3::4] == b"\xff"*WIDTH, "Nonopaque returned pixels")
            del_alpha=bytearray(WIDTH*3)
            for component in range(3):
                del_alpha[component::3]=row[component::4]
            rgb.extend(del_alpha)
        previous=row
    return bytes(rgb)


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


def remote_transport(base_url):
    url = urlsplit(base_url)
    require(not url.username and not url.password and not url.query and not url.fragment and
            bool(url.hostname) and (url.scheme == "https" or
            (url.scheme == "http" and url.hostname in ("127.0.0.1","::1","localhost"))), "Use HTTPS or loopback")
    opener = build_opener(NoRedirect())
    def call(endpoint, *, payload=None, query=None, token=None):
        address=base_url.rstrip("/")+"/"+endpoint
        if query:
            address+="?"+urlencode(query)
        headers={"Accept":"application/json"}
        if token:
            headers["X-DocPilot-Read-Token"]=token
        data=None
        if payload is not None:
            data=json.dumps(payload,separators=(",",":")).encode("utf-8")
            headers["Content-Type"]="application/json"
        request=Request(address,data,headers=headers)
        try:
            response=opener.open(request,timeout=20)
        except HTTPError as exc:
            response=exc
        with response:
            body=response.read(300001)
            require(len(body)<=300000, "Unexpected receiver response size")
            try:
                value=json.loads(body)
            except (UnicodeDecodeError,ValueError):
                raise VerificationError(f"{endpoint} returned HTTP {response.status} without a JSON receipt") from None
            require(isinstance(value,dict), "Invalid JSON receipt type")
            return response.status,value
    return call


def assert_response(result, status, fields, label):
    actual, body = result
    require(actual == status, f"{label}: expected HTTP {status}, received HTTP {actual}")
    require(all(body.get(key) == value for key,value in fields.items()), label+": wrong receipt")
    return body


def read_back(call, uid, expected, token):
    pair={"reference":REFERENCE,"event_id":uid}
    data=assert_response(call("screens.php",query=pair,token=token),200,pair,"authenticated read")
    returned=data.get("frames")
    require(isinstance(returned,list) and len(returned)==len(expected), "Incorrect number of stored frames")
    for i,(returned_frame,pixels) in enumerate(zip(returned,expected)):
        require(isinstance(returned_frame,dict) and returned_frame.get("age_ms")==1250*(len(expected)-1-i),
                "Incorrect stored frame order or timing")
        encoded=returned_frame.get("image")
        require(isinstance(encoded,str) and len(encoded)<=174764, "Invalid returned frame size")
        require(unfilter_png(base64.b64decode(encoded,validate=True))==pixels, "Stored frame pixels differ")


def smoke(call, count=3, token=None, verify_event=None):
    payload,expected=frames(count)
    uid=str(uuid.uuid4()) if verify_event is None else verify_event
    require(str(uuid.UUID(uid))==uid and uuid.UUID(uid).version==4, "A canonical v4 fixture ID is required")
    pair={"reference":REFERENCE,"event_id":uid}
    if verify_event:
        require(token is not None,"Readback requires --token-file")
        read_back(call,uid,expected,token)
        return {**pair,"frames":count,"pixel_readback":True}
    report={**pair,"schema":1,"version":"v0.1.0-beta.29","event":"import.pdf_link","stage":"import",
            "source":"drop","code":"pdf_link","occurred_at":datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")}
    assert_response(call("events.php",payload=report),201,pair,"new reserved test event")
    assert_response(call("events.php",payload=report),200,pair,"same event retry")
    assert_response(call("screens.php",query=pair),401,{"error":"unauthorized"},"anonymous read")
    # A fresh, never-registered UUID under the test reference cannot own an attachment.
    unknown={**pair,"event_id":str(uuid.uuid4()),"frames":payload}
    assert_response(call("screens.php",payload=unknown),404,{"error":"occurrence_unknown"},"unknown occurrence")
    request={**pair,"frames":payload}
    ack={**pair,"stored":True}
    assert_response(call("screens.php",payload=request),201,ack,"new attachment")
    assert_response(call("screens.php",payload=request),200,ack,"same attachment retry")
    changed=[{**payload[0],"age_ms":payload[0]["age_ms"]+1},*payload[1:]]
    assert_response(call("screens.php",payload={**pair,"frames":changed}),409,{"error":"occurrence_conflict"},"immutable attachment")
    if token:
        read_back(call,uid,expected,token)
    return {**pair,"frames":count,"idempotent":True,"anonymous_read_denied":True,
            "unknown_occurrence_denied":True,"conflicting_retry_denied":True,"pixel_readback":bool(token)}


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--base-url", default=DEFAULT_URL)
    parser.add_argument("--frames",type=int,choices=[1,2,3],default=3)
    parser.add_argument("--token-file",type=Path)
    parser.add_argument("--verify-event",help="Only verify stored pixels from this reserved fixture UUID")
    parser.add_argument("--receipt-file",type=Path,help="Write the nonsecret, machine-readable test receipt")
    args=parser.parse_args()
    try:
        token=args.token_file.read_text(encoding="ascii").strip() if args.token_file else None
        require(token is None or re.fullmatch(r"[0-9a-fA-F]{64}",token), "Invalid read token file")
        result=smoke(remote_transport(args.base_url),args.frames,token,args.verify_event)
        result["platform"]=platform.system()
        line=json.dumps(result,sort_keys=True)
        if args.receipt_file:
            args.receipt_file.write_text(line+"\n",encoding="utf-8")
        print(line)
    except (OSError,ValueError,zlib.error,VerificationError,URLError) as exc:
        print(str(exc) if isinstance(exc,VerificationError) else f"Smoke check failed ({type(exc).__name__})",file=sys.stderr)
        sys.exit(1)


if __name__ == "__main__":
    main()
