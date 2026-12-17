"""Build-time hook for the packaged OCR reader. Never modifies PDF files."""
import marshal
from pathlib import Path
import types


def patch_code(original):
    start = "                pix = page.get_pixmap(matrix=fitz.Matrix(300 / 72, 300 / 72), alpha=False)\n"
    end = "                with fitz.open('pdf', pix.pdfocr_tobytes(language='fra+eng+ita+deu')) as ocr:\n"
    found = []

    def update(item):
        if isinstance(item, str) and start in item and end in item:
            if item.count(start) != 1 or item.count(end) != 1:
                raise ValueError("Unexpected scan branches")
            first, last = item.index(start), item.index(end) + len(end)
            if item[first:last].strip().count("\n") != 2:
                raise ValueError("Unexpected OCR source")
            found.append(True)
            item = item[:first] + "                with scan_ocr(page, index) as ocr:\n" + item[last:]
        elif isinstance(item, types.CodeType) and item.co_name == "<module>":
            item = item.replace(co_consts=tuple(update(v) for v in item.co_consts))
        return item

    modified = update(original)
    if found != [True]:
        raise ValueError("Original OCR source not found, refusing an incomplete patch")
    scan = Path(__file__).with_name("scan.py").read_text("utf-8-sig")
    scan += "\n" + Path(__file__).with_name("entete.py").read_text("utf-8-sig")
    prefix = "import marshal\nexec(marshal.loads(" + repr(marshal.dumps(modified)) + "),globals())\n"
    return compile(prefix + scan, original.co_filename, "exec")
