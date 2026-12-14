"""Build a local beta 41 candidate, without changing the running installation."""
import hashlib, marshal, struct, zlib
from pathlib import Path
from build_beta37 import windows, replace_one
HERE = Path(__file__).resolve().parent
ASSET = "index-CEFd-v_U.support-beta41.js"

def extractor(code):
    old = next(v for v in code.co_consts if isinstance(v,str) and "def extract_pdf" in v)
    # Do not synthesize a truncated Amount due if the thousands group is a separate word.
    new = replace_one(old, "                        text += '\\nAmount due ' + nearby_currency[0] + ' ' + below[0][4]",
        """                        candidate = nearby_currency[0] + ' ' + below[0][4]
                        if candidate in ' '.join(text.split()):
                            text += '\\nAmount due ' + candidate""")
    new = replace_one(new,"                    ocr_count += 1", """                    if '@' not in text and 'www.' not in text.lower():
                        footer = fitz.Rect(0, page.rect.height * .85, page.rect.width, page.rect.height)
                        try:
                            footer_image = page.get_pixmap(dpi=250, clip=footer, alpha=False)
                            with fitz.open('pdf', footer_image.pdfocr_tobytes(language='fra+eng+ita+deu')) as foot:
                                footer_text = foot[0].get_text(sort=True)
                                if '@' in footer_text or 'www.' in footer_text.lower():
                                    text += '\\n' + footer_text
                        except (RuntimeError, ValueError):
                            pass
                    ocr_count += 1""")
    new = replace_one(new, "        count = pdf.page_count", """        count = pdf.page_count
        native = [p.get_text() for p in pdf] if count==2 else []
        title_words = pdf[0].get_text('words') if count==1 else []""")
    new = replace_one(new, "    import docpilot_chatgpt", """    import document_checks
    result.metadata['payment_order_fields'] = document_checks.invoice_with_order(native,result.text)
    result.metadata['column_invoice'] = document_checks.column_invoice(title_words,result.text)
    import docpilot_chatgpt""")
    call = "            result.metadata['chatgpt_fields'] = docpilot_chatgpt.analyze_invoice(path, result.text)"
    new = replace_one(new,call,call+"\n            import document_checks\n            result.metadata['checked_requests'] = document_checks.checked_requests(result.metadata['chatgpt_fields'], pages)")
    compile(new,"extractor","exec")
    return code.replace(co_consts=tuple(new if v==old else v for v in code.co_consts))

def patch(pyz):
    entries = marshal.loads(pyz[struct.unpack_from("!i", pyz, 8)[0]:])
    output, toc = bytearray(pyz[:12]), []
    sources = {"docpilot_vision40":"vision42.py","docpilot_naming40":"naming42.py","document_checks":"document_checks.py","invoice_evidence42":"invoice_evidence42.py"}
    names = [name for name,_ in entries]
    assert not {"document_checks","invoice_evidence42"}.intersection(names)
    for k in ["docpilot_vision40","docpilot_naming40","app.main","app.pipeline.observe.extractor"]:
        if names.count(k)!=1:
            raise ValueError(k)
    for name,(kind,start,size) in entries+[(x,(0,0,0)) for x in ("document_checks","invoice_evidence42")]:
        blob = pyz[start:start+size]
        if name in sources:
            code = compile((HERE/sources[name]).read_text(encoding="utf8"),name+".py","exec")
            blob = zlib.compress(marshal.dumps(code))
        elif name=="app.main":
            code = marshal.loads(zlib.decompress(blob))
            body = "import marshal\nexec(marshal.loads("+repr(marshal.dumps(code)) +"),globals())\nimport document_checks\ndocument_checks.install()\n"
            blob = zlib.compress(marshal.dumps(compile(body,code.co_filename,"exec")))
        elif name=="app.pipeline.observe.extractor":
            blob = zlib.compress(marshal.dumps(extractor(marshal.loads(zlib.decompress(blob)))))
        toc.append((name,(kind,len(output),len(blob))))
        output.extend(blob)
    struct.pack_into("!i",output,8,len(output))
    output.extend(marshal.dumps(toc))
    return bytes(output)

def patch_ui(js):
    old='["reservation_form","Bon de réservation"]'
    js=replace_one(js,old,old+ ',["order_confirmation","Confirmation de commande"],["purchase_order","Bon de commande"]')
    anchor='o.jsx(DocDiagnostics,{doc:l,'
    js=replace_one(js,anchor,'l.confidence?.requests?.detail&&o.jsxs("div",{className:"pilot-diagnostic",children:[o.jsx("strong",{children:"Demandes relevées · à vérifier sur le PDF"}),o.jsx("p",{style:{whiteSpace:"pre-line"},children:l.confidence.requests.detail})]}),'+anchor)
    return js

def build(base,out):
    exe=(base/"DocPilot.exe").read_bytes()
    if hashlib.sha256(exe).hexdigest()!="04250c46d6248efb2fd5a464590068b4b7318d6e4d815666a96bd7f1bacd6846":
        raise ValueError("Version différente de la bêta 41 testée")
    js=(base/"web/assets"/ASSET).read_text(encoding="utf8")
    js=patch_ui(js)
    windows.patch_modules=patch
    result=windows.patch_exe(exe)
    (out/"web/assets").mkdir(parents=True,exist_ok=True)
    (out/"web/assets"/ASSET).write_text(js,encoding="utf8")
    (out/"DocPilot.exe").write_bytes(result)

if __name__=="__main__":
    build(Path.home()/"AppData/Local/Programs/DocPilot",Path("candidat"))

