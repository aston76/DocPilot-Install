"""Apply the multilingual reader to the verified local beta 48 build."""
import sys, hashlib, marshal, zlib, struct, types
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parents[1]
sys.path.insert(0, str(ROOT / "../tools"))
from build_beta37 import windows
BASE = HERE.parent / 'ia/DocPilot.exe'
PINNED = 'f8fb57187dcfa86ac470789f35a6a9f395dc4f064c737584a5a3689b5069af8a'

def source(path):
    return (HERE/path).read_text(encoding='utf-8-sig').rstrip() + '\n'

def analyzer(original):
    # Match the pinned model selector exactly and only reorient its view.
    raw = source(ROOT/'../tools/beta11/docpilot_chatgpt.py')
    line = next(l for l in raw.splitlines() if l.startswith('    if MODEL not in '))
    raw = raw.replace(line,"    if '_docpilot_select' not in globals():\n    "+line)
    raw = raw.replace("    raw = _stream_response({'model': MODEL,",
        "    selected = _docpilot_select() if '_docpilot_select' in globals() else MODEL\n"
        "    raw = _stream_response({'model': selected,")
    def fn(src):
        code = compile(src,'docpilot_chatgpt.py','exec')
        return next(c for c in code.co_consts if getattr(c,'co_name',None)=='analyze_invoice')
    old = fn(raw)
    assert raw.count('            page=pdf[index]') == 1
    new = fn(raw.replace('            page=pdf[index]', 
        '            from app.pipeline.observe.extractor import scan_view\n'
        '            page=scan_view(pdf[index], index)'))
    seen = []
    def visit(obj):
        if isinstance(obj,bytes) and len(obj)>512:
            try:
                code=marshal.loads(obj)
            except (ValueError,EOFError,TypeError):
                return obj
            if isinstance(code,types.CodeType) and code.co_filename=='docpilot_chatgpt.py':
                return marshal.dumps(visit(code))
        if isinstance(obj,types.CodeType):
            if obj.co_name=='analyze_invoice':
                assert obj==old
                seen.append(obj)
                return new
            if obj.co_name=='<module>':
                return obj.replace(co_consts=tuple(visit(c) for c in obj.co_consts))
        return obj
    result=visit(original)
    assert seen==[old]
    return result

def entries(pyz):
    return marshal.loads(pyz[struct.unpack_from('!i',pyz,8)[0]:])

def build():
    import patch_scan
    exe=BASE.read_bytes()
    if sys.version_info[:2]!=(3,12) or hashlib.sha256(exe).hexdigest()!=PINNED or not __debug__:
        raise RuntimeError('Version incompatible')
    edits={'docpilot_vision40': "_RULES += " + repr('\n\n'+source("consignes.txt").strip()) + '\n',
           'docpilot_dates':source('dates.py'),
           'docpilot_auto_engine':source('garde_date.py'),
           'document_checks':source('parties.py') + source('montants.py')}
    transforms={'app.pipeline.observe.extractor':patch_scan.patch_code,
                'docpilot_chatgpt':analyzer}
    checks={}
    def patch(pyz):
        out,toc=bytearray(pyz[:12]),[]
        for name,(kind,start,n) in entries(pyz):
            payload=pyz[start:start+n]
            if name in edits:
                src='import marshal\nexec(marshal.loads('+repr(zlib.decompress(payload))+'),globals())\n'+edits[name]
                payload=zlib.compress(marshal.dumps(compile(src,name+'.py','exec')))
            elif name in transforms:
                code=transforms[name](marshal.loads(zlib.decompress(payload)))
                payload=zlib.compress(marshal.dumps(code))
            toc.append((name,(kind,len(out),len(payload))))
            checks[name]=(kind,hashlib.sha256(payload).digest())
            out.extend(payload)
        assert edits.keys() | transforms.keys() <= checks.keys()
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
