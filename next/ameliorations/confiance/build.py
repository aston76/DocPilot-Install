"""Apply the multilingual reader to the verified local beta 48 build."""
import sys, hashlib, marshal, zlib, struct, types
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "../tools"))
from build_beta37 import windows
BASE = HERE.parent / 'langues/DocPilot.exe'
PINNED = '9daff268ce37c7b91e07d1e0e281ce003ece8b1689290d95b1db2919d7ee050b'

def source(path):
    return (HERE/path).read_text(encoding='utf-8-sig').rstrip() + '\n'

def entries(pyz):
    return marshal.loads(pyz[struct.unpack_from('!i',pyz,8)[0]:])

def build():
    exe=BASE.read_bytes()
    if sys.version_info[:2]!=(3,12) or hashlib.sha256(exe).hexdigest()!=PINNED or not __debug__:
        raise RuntimeError('Version incompatible')
    edits={'docpilot_dates':source('mois.py'),
           'docpilot_auto_engine':source('garde_mois.py') + source('dates.py'),
           'document_checks':source('numeros.py') + source('montants.py') + source('accord.py'),
           'app.pipeline.observe.extractor':source('scan_numero.py')}
    checks={}
    def patch(pyz):
        out,toc=bytearray(pyz[:12]),[]
        for name,(kind,start,n) in entries(pyz):
            payload=pyz[start:start+n]
            if name in edits:
                src='import marshal\nexec(marshal.loads('+repr(zlib.decompress(payload))+'),globals())\n'+edits[name]
                payload=zlib.compress(marshal.dumps(compile(src,name+'.py','exec')))
            toc.append((name,(kind,len(out),len(payload))))
            checks[name]=(kind,hashlib.sha256(payload).digest())
            out.extend(payload)
        assert edits.keys() <= checks.keys()
        struct.pack_into('!i',out,8,len(out))
        return bytes(out)+marshal.dumps(toc)
    def verify(pyz):
        assert checks == {k:(t,hashlib.sha256(pyz[i:i+n]).digest()) for k,(t,i,n) in entries(pyz)}
        return pyz
    windows.patch_modules=patch
    result=windows.patch_exe(exe)
    windows.patch_modules=verify
    windows.patch_exe(result)
    (HERE/'DocPilot.exe').write_bytes(result)
    print(len(checks),'modules vérifiés',hashlib.sha256(result).hexdigest())

if __name__=='__main__':
    build()
