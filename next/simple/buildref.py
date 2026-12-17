from pathlib import Path
import sys,marshal,struct,zlib,hashlib
sys.path.insert(0,'../tools')
from build_beta37 import windows
p=Path('simple')
d=Path('roles49')
def patch(b):
 entries=marshal.loads(b[struct.unpack_from('!i',b,8)[0]:])
 out=bytearray(b[:12])
 table=[]
 for name,(kind,pos,n) in entries:
    payload=b[pos:pos+n]
    if name=='document_checks':
        src='import marshal\nexec(marshal.loads('+repr(zlib.decompress(payload))+'))\n'
        src+=(p/'ref.py').read_text(encoding='utf-8-sig')
        payload=zlib.compress(marshal.dumps(compile(src,'document_checks.py','exec')))
    table.append((name,(kind,len(out),len(payload))))
    out.extend(payload)
 struct.pack_into('!i',out,8,len(out))
 return bytes(out)+marshal.dumps(table)
windows.patch_modules=patch
(p/'DocPilot.exe').write_bytes(windows.patch_exe((d/'DocPilot.exe').read_bytes()))
