import sys,struct,zlib,marshal,hashlib,zipfile
from pathlib import Path

from build_beta37 import windows
p=Path(__file__).parent/'invoice48'
lib=p
parser=(lib/'regex.py').read_text(encoding='utf8').replace('from .. import _regex','import re as _regex').replace('from ..utils import _apply_grouping','')
support=(lib/'utils.py').read_text(encoding='utf8')+'\n'+parser
license=(p/'LICENSE.md').read_text(encoding='utf8')
def patch(b):
 entries=marshal.loads(b[struct.unpack_from('!i',b,8)[0]:])
 assert sum(name=='document_checks' for name,_ in entries)==1
 out=bytearray(b[:12])
 table=[]
 for name,(kind,pos,n) in entries:
    payload=b[pos:pos+n]
    if name=='document_checks':
        src='import marshal\nexec(marshal.loads('+repr(zlib.decompress(payload))+'))\n'
        src+='_license_i2d='+repr(license)+'\n_i2d={}\nexec('+repr(support)+',_i2d)\n_i2d_parse=_i2d["parse"]\n'
        src+=(p/'detect.py').read_text(encoding='utf-8-sig')
        payload=zlib.compress(marshal.dumps(compile(src,'document_checks.py','exec')))
    table.append((name,(kind,len(out),len(payload))))
    out.extend(payload)
 struct.pack_into('!i',out,8,len(out))
 return bytes(out)+marshal.dumps(table)

update=windows.patch_modules
windows.BASE_TAG='v0.1.0-beta.47'
windows.TAG='v0.1.0-beta.48'
windows.BASE_SHA='88a2b5d259282402741411c113e263d3f124be55d286594cdf3ef2319b993762'
windows.OLD_ASSET='index-CEFd-v_U.support-beta47.js'
windows.NEW_ASSET=windows.OLD_ASSET.replace('47','48')
windows.patch_modules=lambda b:update(patch(b))
windows.patch_filing_ui=lambda s:s
if __name__=='__main__':
    windows.build(Path(sys.argv[1]),Path(sys.argv[2]))
