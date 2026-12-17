from pathlib import Path
import sys,marshal,struct,zlib,hashlib
sys.path.insert(0,'../tools')
from build_beta37 import windows
p=Path('roles49')
d=Path('base48')
def patch(b):
 entries=marshal.loads(b[struct.unpack_from('!i',b,8)[0]:])
 out=bytearray(b[:12])
 table=[]
 for name,(kind,pos,n) in entries:
    payload=b[pos:pos+n]
    if name=='document_checks':
        src='import marshal\nexec(marshal.loads('+repr(zlib.decompress(payload))+'))\n'
        src+=(p/'roles.py').read_text(encoding='utf-8-sig')
        payload=zlib.compress(marshal.dumps(compile(src,'document_checks.py','exec')))
    table.append((name,(kind,len(out),len(payload))))
    out.extend(payload)
 struct.pack_into('!i',out,8,len(out))
 return bytes(out)+marshal.dumps(table)
windows.patch_modules=patch
src=d/'web/assets/index-CEFd-v_U.support-beta48.js'
js=src.read_text(encoding='utf8')
start=js.index('l.legal_entity_name||"Fournisseur inconnu"')
end=js.index(']}),l.converted_from_original',start)
js=js[:start]+'...(l.confidence?.invoice_roles?.detail?[l.confidence.invoice_roles.detail," · ",Mc(l.invoice_date)]:['+js[start:end]+'])'+js[end:]
(p/'roles.mjs').write_text(js,encoding='utf8')
(p/'DocPilot.exe').write_bytes(windows.patch_exe((d/'DocPilot.exe').read_bytes()))
for f in [src,d/'DocPilot.exe',p/'roles.mjs',p/'DocPilot.exe']:print(f.name,hashlib.sha256(f.read_bytes()).hexdigest())
