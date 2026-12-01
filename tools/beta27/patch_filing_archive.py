"""Separate the duplicate check for one document from the background archive scan."""

from pathlib import Path


def replace_one(source, old, new):
    if source.count(old) != 1:
        raise ValueError(f"Point de modification de l’interface introuvable ou ambigu : {old[:90]}")
    return source.replace(old, new, 1)


TARGETED_HELPERS = """
function filingArchiveCheckPending(doc) {
  const evidence = archiveDuplicateInfo(doc);
  return !Array.isArray(evidence.matches) || evidence.verification_complete !== true;
}

function filingArchiveCheckMessage(doc) {
  const message = archiveDuplicateInfo(doc).targeted_message;
  return typeof message === "string" && message.trim()
    ? message : "Le contrôle des doublons de ce document est incomplet. Vérifiez de nouveau.";
}

function showFilingArchiveScanNotice(doc, info) {
  return !archiveDuplicateConfirmed(doc) &&
    (info.scan_complete === false ||
      (!Object.hasOwn(info, "scan_complete") && info.verification_complete === false));
}
"""


def patch_filing_archive(bundle):
    anchor = 'function detailFilingBlockers('
    bundle = replace_one(bundle, anchor, TARGETED_HELPERS + '\n' + anchor)
    bundle = replace_one(
        bundle,
        """  if (evidence.matches?.length || archiveSemanticDuplicateReason(doc)) {
    reasons.push("Un doublon a été détecté.");
  } else if (evidence.verification_complete === false) {
    reasons.push("La vérification de l’archive est incomplète.");
  }""",
        """  if (archiveDuplicateConfirmed(doc)) {
    reasons.push("Un doublon a été détecté.");
  } else if (filingArchiveCheckPending(doc)) {
    reasons.push(filingArchiveCheckMessage(doc));
  }""",
    )
    bundle = replace_one(bundle, '  const reasons = [];\n  const evidence = archiveDuplicateInfo(doc);',
                         '  const reasons = [];')
    bundle = replace_one(
        bundle,
        'const archiveCheckIncomplete=archiveDuplicateInfo(l).verification_complete===false;',
        'const archiveCheckIncomplete=filingArchiveCheckPending(l)&&!archiveDuplicateConfirmed(l);',
    )
    bundle = replace_one(
        bundle,
        'if(archiveDuplicateFound(corrected)){',
        'if(archiveDuplicateFound(corrected)||filingArchiveCheckPending(corrected)){',
    )
    bundle = replace_one(
        bundle,
        'verificationComplete:archiveDuplicateInfo(corrected).verification_complete!==false',
        'verificationComplete:!filingArchiveCheckPending(corrected)',
    )
    bundle = replace_one(
        bundle,
        'filingRechecking?"Vérification de l’archive…":"Vérifier de nouveau l’archive"',
        'filingRechecking?"Recherche de doublons…":"Vérifier de nouveau ce document"',
    )
    bundle = replace_one(
        bundle,
        ' if(info.verification_complete===false&&!info.matches?.length)return o.jsxs("div",'
        '{className:"pilot-archive-duplicate",role:"alert",children:[o.jsx("strong",'
        '{children:"Vérification de l’archive incomplète"}),o.jsx("span",'
        '{children:info.scan_message||"Certains fichiers de l’archive restent à vérifier."}),'
        'onArchiveChecked&&o.jsx(DocumentArchiveScan,{docId:doc.id,onChecked:onArchiveChecked})]});',
        ' if(!onArchiveChecked&&Object.hasOwn(info,"scan_complete")&&!archiveDuplicateConfirmed(doc)'
        '&&filingArchiveCheckPending(doc))return o.jsxs("div",'
        '{className:"pilot-archive-duplicate",role:"alert",children:[o.jsx("strong",'
        '{children:"Contrôle des doublons à reprendre"}),o.jsx("span",'
        '{children:filingArchiveCheckMessage(doc)})]});'
        ' if(showFilingArchiveScanNotice(doc,info))return o.jsxs("div",'
        '{className:"pilot-archive-duplicate",role:"status",children:[o.jsx("strong",'
        '{children:"Scan général de l’archive incomplet"}),o.jsx("span",'
        '{children:info.scan_message||"Certains fichiers de l’archive restent à vérifier."}),'
        'onArchiveChecked&&o.jsx(DocumentArchiveScan,{docId:doc.id,onChecked:onArchiveChecked})]});',
    )
    bundle = replace_one(
        bundle,
        'function quickFilingReady(doc){\n const kind=archiveDocumentInfo(doc).document_type;\n'
        ' return doc.status==="TO_VALIDATE"&&!archiveDuplicateFound(doc)',
        'function quickFilingReady(doc, requireVerified=false){\n const kind=archiveDocumentInfo(doc).document_type;\n'
        ' const evidence=archiveDuplicateInfo(doc);\n'
        ' const needsCheck=requireVerified||Object.hasOwn(evidence,"scan_complete");\n'
        ' return doc.status==="TO_VALIDATE"&&!archiveDuplicateConfirmed(doc)'
        '&&(!needsCheck||!filingArchiveCheckPending(doc))',
    )
    return replace_one(
        bundle,
        'if(!quickFilingReady(current))throw Error("La proposition a changé. Ouvrez la correction pour vérifier le document.");',
        'if(archiveDuplicateConfirmed(current))throw Error("Un doublon a été détecté. Ouvrez le document pour le vérifier.");\n'
        '   if(filingArchiveCheckPending(current))throw Error(filingArchiveCheckMessage(current));\n'
        '   if(!quickFilingReady(current,true))throw Error("La proposition a changé. Ouvrez la correction pour vérifier le document.");',
    )


if __name__ == "__main__":
    import argparse

    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("bundle", type=Path)
    parser.add_argument("output", type=Path)
    arguments = parser.parse_args()
    arguments.output.write_text(patch_filing_archive(arguments.bundle.read_text(encoding="utf-8")), encoding="utf-8")
