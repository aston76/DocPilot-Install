"""Build from the exact, installed 17 December baseline without reading any documents."""
from pathlib import Path
import hashlib
import marshal
import struct
import sys
import types
import zlib

HERE = Path(__file__).resolve().parent
TOOLS = HERE.parents[1] / '../tools'
sys.path.insert(0, str(TOOLS))
from build_beta37 import windows

BASE = HERE.parent / 'DocPilot.exe'
HASH = 'c61e79cd0baf6573fd58cb4a7c1238ae39ed1be44e9c47f28b45ba5ba0a1f7e5'


def source(name):
    return (HERE/name).read_text(encoding='utf-8-sig').rstrip() + '\n'


def once(code, start, replacement):
    if code.count(start) != 1:
        raise ValueError('Unexpected baseline source ' + start[:60])
    return code.replace(start, replacement)


def vision():
    code = (TOOLS/'vision42.py').read_text(encoding='utf-8-sig')
    before, after = code.index('# Replace redundant'), code.index('def _panel(')
    rules = source('consignes.txt').strip()
    assert len(rules) < 4600
    code = code[:before] + '_RULES = ' + repr(rules) + '\n\n' + source('prompt.py') + '\n' + code[after:]
    code = once(code, '    @wraps(analyze)', source('parallel.py') + '\n    @wraps(analyze)')
    start, end = code.index('        offered = _scoped'), code.index('        transport = _scoped')
    code = code[:start] + source('selection.py') + code[end:]
    code = once(code, '        context.update(MODEL=model, models=lambda: [{"id": model}], _stream_response=send)',
                '        context["_stream_response"] = send')
    code = once(code, '            return transport(payload)', '''            sent = monotonic()
            try:
                return transport(payload)
            finally:
                timings.info("Préparation %.0f ms, attente modèles %.0f ms, réponse %.0f ms",
                             1000*(sent-started-waited),1000*waited,1000*(monotonic()-sent))''')
    return code


def deferred_analyzer(original):
    """Change only the location of the model choice in the pinned reader."""
    raw=(TOOLS/'beta11/docpilot_chatgpt.py').read_text(encoding='utf-8-sig')
    def function(script):
        compiled=compile(script,'docpilot_chatgpt.py','exec')
        return next(c for c in compiled.co_consts if isinstance(c,types.CodeType) and c.co_name=='analyze_invoice')
    old=function(raw)
    line=next(l for l in raw.splitlines() if l.startswith('    if MODEL not in '))
    updated=once(raw,line,"    if '_docpilot_select' not in globals():\n    "+line)
    updated=once(updated,"    raw = _stream_response({'model': MODEL,",
        "    selected = _docpilot_select() if '_docpilot_select' in globals() else MODEL\n"
        "    raw = _stream_response({'model': selected,")
    new=function(updated)
    seen=[]
    def visit(obj):
        if isinstance(obj,bytes) and len(obj)>512:
            try:
                code=marshal.loads(obj)
            except (ValueError,EOFError,TypeError):
                return obj
            if isinstance(code,types.CodeType) and code.co_filename=='docpilot_chatgpt.py':
                return marshal.dumps(visit(code))
        if not isinstance(obj,types.CodeType):
            return obj
        if obj.co_name=='analyze_invoice':
            assert obj==old
            seen.append(obj)
            return new
        if obj.co_name=='<module>':
            return obj.replace(co_consts=tuple(visit(c) for c in obj.co_consts))
        return obj
    result=visit(marshal.loads(original))
    assert seen==[old]
    return marshal.dumps(result)


def table(pyz):
    return marshal.loads(pyz[struct.unpack_from('!i', pyz, 8)[0]:])


def build():
    exe = BASE.read_bytes()
    if sys.version_info[:2] != (3,12) or hashlib.sha256(exe).hexdigest() != HASH:
        raise RuntimeError('Base incompatible')
    changes = {'docpilot_vision40':vision(), 'docpilot_fast_duplicate':source('extract.py'),
               'supplier_index':source(HERE.parent/'vitesse-dossiers/lecture_dossiers.py'),
               'docpilot_chatgpt':None}
    checks = {}
    def patch(pyz):
        out, toc = bytearray(pyz[:12]), []
        for name,(kind,start,n) in table(pyz):
            payload = pyz[start:start+n]
            if name in changes:
                original = zlib.decompress(payload)
                code = changes[name]
                if name == 'docpilot_chatgpt':
                    payload = zlib.compress(deferred_analyzer(original))
                elif name == 'docpilot_vision40':
                    old = compile((TOOLS/'vision42.py').read_text(encoding='utf-8-sig'), name+'.py','exec')
                    assert old == marshal.loads(original), 'Adapter source differs from baseline'
                else:
                    code = 'import marshal\nexec(marshal.loads('+repr(original)+'),globals())\n' + code
                if code is not None:
                    payload = zlib.compress(marshal.dumps(compile(code,name+'.py','exec')))
            toc.append((name,(kind,len(out),len(payload))))
            checks[name] = (kind,hashlib.sha256(payload).digest())
            out.extend(payload)
        assert changes.keys() <= checks.keys()
        struct.pack_into('!i',out,8,len(out))
        return bytes(out)+marshal.dumps(toc)

    def verify(pyz):
        assert checks == {k:(t,hashlib.sha256(pyz[i:i+n]).digest()) for k,(t,i,n) in table(pyz)}
        return pyz

    windows.patch_modules = patch
    result = windows.patch_exe(exe)
    windows.patch_modules = verify
    windows.patch_exe(result)
    (HERE/'DocPilot.exe').write_bytes(result)
    print(len(checks),'modules vérifiés, modifiés',list(changes),hashlib.sha256(result).hexdigest())


if __name__=='__main__':
    build()
