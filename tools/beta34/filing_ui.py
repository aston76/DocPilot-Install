"""Patch the filing feedback in the official beta 33 web bundle."""


def replace_once(bundle, old, new):
    if bundle.count(old) != 1:
        raise ValueError(f'Motif de l’interface inattendu : {old[:80]}')
    return bundle.replace(old, new, 1)


def patch_filing_ui(bundle):
    bundle = replace_once(
        bundle,
        'function archiveDuplicateFound(doc){const info=',
        'function filingSucceeded(doc) {\n'
        ' return (doc.status === "FILED" || doc.status === "STORED") &&\n'
        '   doc.integrity_verified === true && !doc.dry_run;\n'
        '}\n'
        'function archiveDuplicateFound(doc){if(filingSucceeded(doc))return false;const info=',
    )
    bundle = replace_once(
        bundle,
        'function archiveDuplicateConfirmed(doc){\n',
        'function archiveDuplicateConfirmed(doc){\n if(filingSucceeded(doc))return false;\n',
    )
    bundle = replace_once(
        bundle,
        'function ArchiveDuplicateNotice({doc,onArchiveChecked}){\n',
        'function ArchiveDuplicateNotice({doc,onArchiveChecked}){\n if(filingSucceeded(doc))return null;\n',
    )
    bundle = replace_once(
        bundle,
        '      let matches = false;\n'
        '      try {\n'
        '        matches = !!JSON.parse(document.confidence?.archive_duplicate?.detail || "{}").matches?.length;\n'
        '      } catch {\n'
        '      }\n'
        '      setDuplicate(document.status === "DUPLICATE" || matches);',
        '      setDuplicate(archiveDuplicateConfirmed(document));',
    )
    bundle = replace_once(
        bundle,
        'const duplicates = docs.filter((d) => d.status === "DUPLICATE" || d.archive_duplicate?.found).length;',
        'const duplicates = docs.filter(archiveDuplicateConfirmed).length;',
    )
    bundle = replace_once(
        bundle,
        'P(Rt+" classée(s) automatiquement · "+Te+" à vérifier"+(K.length?" · "+K.length+" échec(s)":""))',
        'P(Te ? Rt+" classée(s) automatiquement · "+Te+" à vérifier" : null)',
    )
    bundle = replace_once(
        bundle,
        'setDone(result.dry_run?"Classement simulé : "+(result.final_path||current.proposed_path):"Document classé : "+(result.final_path||current.proposed_path));',
        'if(result.dry_run)setDone("Classement simulé : "+(result.final_path||current.proposed_path));',
    )
    return bundle
