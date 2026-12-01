"""Update the active Windows web asset without changing the existing filing guard."""

from pathlib import Path

from beta24.patch_detail import replace_one


def patch_archive(bundle):
    anchor = 'function ArchiveDuplicateNotice({doc}){'
    helpers = Path(__file__).with_name('archive_verification_ui.js').read_text(encoding='utf-8')
    bundle = replace_one(bundle, anchor, helpers + '\nfunction ArchiveDuplicateNotice({doc,onArchiveChecked}){')
    bundle = replace_one(
        bundle,
        'info.scan_message||"Certains fichiers Synology ne sont pas accessibles. Réessayez après la synchronisation."})]});',
        'info.scan_message||"Certains fichiers de l’archive restent à vérifier."}),'
        'onArchiveChecked&&o.jsx(DocumentArchiveScan,{docId:doc.id,onChecked:onArchiveChecked})]});',
    )
    bundle = replace_one(bundle, 'o.jsx(ArchiveDuplicateNotice,{doc:l})',
                         'o.jsx(ArchiveDuplicateNotice,{doc:l,onArchiveChecked:recheckFilingArchive})')
    bundle = replace_one(bundle, 'state.scan_errors+" fichier(s) illisible(s)"',
                         'state.scan_errors+" erreur(s) de vérification"')
    return replace_one(
        bundle, '"aria-label":"Progression du scan SHA-256"})]}),o.jsx("button"',
        '"aria-label":"Progression du scan SHA-256"}),o.jsx(ArchiveVerificationErrors,{state})]}),o.jsx("button"',
    )
