from pathlib import Path
from auto_build import update_blockers
import marshal,zlib,sys,struct,hashlib

from build_beta37 import windows
folder=Path(__file__).parent
def patch(pyz):
    entries=marshal.loads(pyz[struct.unpack_from("!i",pyz,8)[0]:])
    result=bytearray(pyz[:12])
    updated=[]
    assert sum(k=="document_checks" for k,_ in entries)==1
    for name,(kind,offset,size) in entries:
        blob=pyz[offset:offset+size]
        if name=="app.pipeline.observe.extractor":
            code=marshal.loads(zlib.decompress(blob))
            marker="result.metadata['amount_panel']=panel"
            assert sum(isinstance(v,str) and marker in v for v in code.co_consts)==1
            extra="\n    if pages: result.metadata['verified_page_length']=len(pages[0])"
            # Only the boundary is needed, never duplicate page content in the metadata.
            code=code.replace(co_consts=tuple(v.replace(marker,marker+extra) if isinstance(v,str) else v for v in code.co_consts))
            blob=zlib.compress(marshal.dumps(code),6)
        if name=="docpilot_auto_engine":
            code=update_blockers(marshal.loads(zlib.decompress(blob)))
            blob=zlib.compress(marshal.dumps(code),6)
        if name=="document_checks":
            src="import marshal as _marshal\nexec(_marshal.loads("+repr(zlib.decompress(blob))+"))\n"
            src+=(folder/'match_supplier.py').read_text(encoding='utf-8-sig')+'\n'
            src+=(folder/'verify_invoice.py').read_text(encoding='utf-8-sig')+'\n'
            src+=(folder/'confirmations.py').read_text(encoding='utf-8-sig')
            blob=zlib.compress(marshal.dumps(compile(src,'document_checks.py','exec')),6)
        updated.append((name,(kind,len(result),len(blob))))
        result.extend(blob)
    struct.pack_into("!i",result,8,len(result))
    return bytes(result)+marshal.dumps(updated)
