"""Build a local beta 46 variant from the verified program, using DocPilot's packager."""
import hashlib
import marshal
from pathlib import Path
import struct
import sys
import zlib
from build_beta37 import windows
from build_beta40 import filing_source

BASE = "af1f0fe0092b5cd82b01d567564947f0b0d1b38b4137eb3f105bba4f2f869b59"

def with_history(name,blob):
    code=marshal.loads(zlib.decompress(blob))
    tools=Path(__file__).parent
    if name=="docpilot_inline_filing":
        base=(tools/"beta27/docpilot_inline_filing.py").read_text(encoding="utf8")
        original=filing_source(name,compile(base,code.co_filename,"exec"))
        source=original.replace("    if doc.proposed_path:\n", """    if category == 'Commandes':
        from order_history import previous
        learned = previous(doc,archive,supplier)
        if learned and (not doc.proposed_path or doc.proposed_path==learned):
            return learned, learned.split('/')[0]
    if doc.proposed_path:
""").replace("        path = safe_path(payload.get('path'), category)", """        from order_history import category_for
        category = category_for(doc,d._archive,payload.get('path'),category,session)
        path = safe_path(payload.get('path'), category)""")
    else:
        original=(tools/"naming42.py").read_text(encoding="utf8")
        source=original.replace("        category = d._archive.category(kind_for(doc))",
            """        category = d._archive.category(kind_for(doc))
        from order_history import category_for
        category = category_for(doc,d._archive,path,category,session)""")
    if compile(original,code.co_filename,"exec")!=code or source==original:
        raise ValueError(name)
    return zlib.compress(marshal.dumps(compile(source,code.co_filename,"exec")))


def patch(pyz):
    from build_beta37 import replace_one
    entries = marshal.loads(pyz[struct.unpack_from("!i",pyz,8)[0]:])
    output, table = bytearray(pyz[:12]), []
    def append(name,kind,blob):
        table.append((name,(kind,len(output),len(blob))))
        output.extend(blob)
    for name,(kind,start,size) in entries:
        blob = pyz[start:start+size]
        if name=="app.pipeline.observe.extractor":
            code=marshal.loads(zlib.decompress(blob))
            old=next(x for x in code.co_consts if isinstance(x,str) and "def extract_pdf" in x)
            src=replace_one(old,"    pages = []","    pages = []\n    panel = None")
            src=replace_one(src,"\n                ocr_count += 1\n            else:",
                "\n                if index==0:\n                    import amount_panel\n                    panel=amount_panel.read(page,text)\n                ocr_count += 1\n            else:")
            src=replace_one(src,"    import document_checks\n    result.metadata['payment_order_fields']",
                "    import document_checks\n    result.metadata['amount_panel']=panel\n    result.metadata['payment_order_fields']")
            compile(src,code.co_filename,"exec")
            blob=zlib.compress(marshal.dumps(code.replace(co_consts=tuple(src if x==old else x for x in code.co_consts))))
        if name=="document_checks":
            code=marshal.loads(zlib.decompress(blob))
            src=Path(__file__).with_name("document_checks.py").read_text(encoding="utf8")
            if compile(src,code.co_filename,"exec")!=code:
                raise ValueError(name)
            src=replace_one(src,'        quotes = (layout or {}).get("checked_requests")',
                '        if not slip and (layout or {}).get("amount_panel"):\n            import amount_panel\n            amount_panel.apply(result,layout["amount_panel"],fields,h.FieldConfidence)\n        quotes = (layout or {}).get("checked_requests")')
            blob=zlib.compress(marshal.dumps(compile(src,code.co_filename,"exec")))
        if name in ("docpilot_inline_filing","docpilot_naming40"):
            blob=with_history(name,blob)
        if name=="app.main":
            source = ("import marshal\nexec(marshal.loads("+repr(zlib.decompress(blob))+"),globals())\n"
                      "import supplier_index, docpilot_folders41, docpilot_archive\n"
                      "supplier_index.install(docpilot_folders41,docpilot_archive)\n")
            blob=zlib.compress(marshal.dumps(compile(source,"app.main.py","exec")))
        append(name,kind,blob)
    for name in ("supplier_index","order_history","amount_panel"):
        source=Path(__file__).with_name(name+".py").read_text(encoding="utf8")
        append(name,0,zlib.compress(marshal.dumps(compile(source,name+".py","exec"))))
    struct.pack_into("!i",output,8,len(output))
    output.extend(marshal.dumps(table))
    return bytes(output)


if __name__=="__main__":
    exe=Path(sys.argv[1]).read_bytes()
    if hashlib.sha256(exe).hexdigest()!=BASE:
        raise ValueError("Version de base inattendue")
    windows.patch_modules=patch
    Path(sys.argv[2]).write_bytes(windows.patch_exe(exe))
