"""Install once after all beta48 filing and archive wrappers have loaded."""
def _pilot_verified_pdf(lookup,digest):
    import hashlib,os,stat
    from pathlib import Path
    try:
        proof=lookup(digest)
        if (not proof.get('matches') or proof.get('algorithm')!='SHA-256'
                or not proof.get('root') or proof.get('peer_pending')):return False
        root=Path(proof['root']).resolve(strict=True)
        for rel in proof['matches']:
            raw=Path(rel)
            if raw.is_absolute() or raw.drive or raw.root or '..' in raw.parts:continue
            path=root/raw
            if not path.is_relative_to(root) or path.suffix.lower()!='.pdf':continue
            before=path.stat()
            if (not stat.S_ISREG(before.st_mode) or before.st_size>25*1024**2
                or getattr(before,'st_file_attributes',0)&(0x400|0x1000|0x40000|0x400000)
                or path.resolve(strict=True)!=path):continue
            with path.open('rb') as stream:
                found=hashlib.file_digest(stream,'sha256').hexdigest()
            after=path.stat()
            if found==digest and (before.st_ino,before.st_size,before.st_mtime_ns)==(after.st_ino,after.st_size,after.st_mtime_ns):
                return True
    except Exception:
        # A stale index never constitutes proof. Fall through to the normal upload checks.
        return False
    return False

def _install_invoice_folders():
    from app.api import documents as d
    from app.domain import LegalEntity
    import docpilot_archive as archive
    import docpilot_auto_engine as engine
    import docpilot_folders41 as folders
    import docpilot_companies as companies
    import re, os, logging, threading, time, functools, difflib, unicodedata
    from pathlib import Path
    if getattr(engine,'_current_folders',False):return
    engine._current_folders=True
    original_catalogue=archive.catalogue
    original_issue=engine.filing_route_issue
    original_mark=d._mark_filed
    original_fields=d._naming_fields
    mutex=threading.Lock()
    observed={}
    logger=logging.getLogger('docpilot.outlook')

    def reset():
        with folders._LOCK:
            folders._CACHE.clear()
        archive._workspace_clear_catalogue()

    def catalogue():
        record=original_catalogue()
        if not record or not record.get('root'):return record
        base=Path(record['root'])/'Factures'
        now=time.monotonic()
        with mutex:
            previous,deadline=observed.get(base,(None,0))
            if now<deadline:return record
            observed[base]=(previous,now+2)
        try:stamp=base.stat().st_mtime_ns
        except OSError:return record
        with mutex:observed[base]=(stamp,now+2)
        if previous is not None and previous!=stamp:
            reset()
            return original_catalogue()
        return record
    archive.catalogue=catalogue

    @functools.wraps(original_mark)
    def mark(session,doc,*args,**kwargs):
        result=original_mark(session,doc,*args,**kwargs)
        # A refresh failure after a successful write must never trigger a re-file.
        try:
            reset()
            archive.catalogue()
        except Exception as exc:
            logger.warning("Actualisation des dossiers à reprendre (%s)",type(exc).__name__)
        return result
    d._mark_filed=mark

    def normalized(value):
        words=unicodedata.normalize('NFKD',str(value)).casefold()
        words=re.sub(r'[\u0300-\u036f]','',words)
        words=re.sub(r'[^a-z0-9]+',' ',words).strip()
        return re.sub(r'\s+(sa|sarl|ag|sas|gmbh|srl|ltd|inc|s a|s a r l)$','',words).replace(' ','')

    def ambiguous(name,others):
        key=normalized(name)
        if len(key)<4 or key in ('facture','factures','divers','inconnu','fournisseur','nouveaudossier','client','document','outlook'):
            return True
        for other in others:
            k=normalized(other)
            if not k:continue
            if (key==k or (min(len(key),len(k))>=5 and (key in k or k in key))
                    or difflib.SequenceMatcher(None,key,k).ratio()>=.88):
                return True
        return False

    def new_supplier(session,doc,path):
        # Only standard supplier invoices, and never a user supplied free path.
        if not path or archive.info(doc).get('document_type')!='invoice':return False
        if original_issue(session,doc,path,allow_new=True):return False
        supplier=session.get(LegalEntity,doc.legal_entity_id)
        if not supplier or not supplier.active:return False
        label=supplier.name.strip()
        if (not engine._guard_component(label) or len(label)>100 or
                path.split('/')[1]!=label or archive.resolve(label,'invoice')):return False
        confidence=doc.confidence or {}
        if any(float((confidence.get(k) or {}).get('score') or 0)<.95 for k in ('legal_entity','creditor')):return False
        entries=archive.catalogue().get('entries',[])
        existing=[]
        for item in entries:
            if item.get('category')=='Factures':
                existing.extend([item.get('supplier') or '',item['path'].split('/')[-1],*(item.get('aliases') or [])])
        return not ambiguous(label,existing)

    def issue(session,doc,path=None,*,allow_new=False):
        reason=original_issue(session,doc,path,allow_new=allow_new)
        if (reason==engine._GUARD_FOLDER and not allow_new
              and new_supplier(session,doc,doc.proposed_path if path is None else path)):return None
        return reason
    engine.filing_route_issue=issue

    @functools.wraps(original_fields)
    def fields(session,doc):
        values=original_fields(session,doc)
        info=archive.info(doc)
        if info.get('document_type')!='invoice' or info.get('filename_label') or not doc.legal_entity_id:return values
        supplier=session.get(LegalEntity,doc.legal_entity_id)
        if not supplier:return values
        entry=archive.resolve(supplier.name,'invoice')
        if entry and entry.get('layout')!='irregular':
            parts=entry.get('path','').split('/')
            if len(parts)==2 and parts[0]=='Factures' and engine._guard_component(parts[1]):
                values=dict(values,legal_entity=parts[1])
        return values
    d._naming_fields=fields

    old_preflight=engine._guard_preflight
    def preflight(session,doc,api):
        if archive.info(doc).get('document_type')!='invoice':
            return old_preflight(session,doc,api)
        reset()
        record=archive.catalogue()
        path=doc.proposed_path
        if not record or not path or issue(session,doc,path):return engine._GUARD_FOLDER
        root=Path(api._filing_root(session)).resolve(strict=True)
        if root!=Path(record['root']).resolve(strict=True):return engine._GUARD_COMPANY
        parts=path.split('/')
        if len(parts)!=3 or parts[0]!='Factures':return engine._GUARD_FOLDER
        category=root/'Factures'
        if not category.is_dir() or category.is_symlink() or category.is_junction() or category.resolve()!=category:
            return engine._GUARD_FOLDER
        parent=category/parts[1]
        if parent.is_symlink() or parent.is_junction():return engine._GUARD_FOLDER
        expected=api._generated_filename(session,doc)
        if not expected or expected!=doc.proposed_filename or expected.lower()=='outlook.pdf':
            return 'Vérifiez le nom proposé pour cette facture.'
        if parent.is_dir():return old_preflight(session,doc,api)
        if not new_supplier(session,doc,path):return engine._GUARD_FOLDER
        if api._dry_run(session):return engine._GUARD_FOLDER
        # Compare against the actual directory, including names missing from the index.
        with os.scandir(category) as entries:
            if ambiguous(parts[1],(entry.name for entry in entries)):return engine._GUARD_FOLDER
        target=Path(api._safe_destination(root,path))
        if target.resolve()!=root/path or target.exists():return engine._GUARD_FOLDER
        check=api._duplicates.lookup_for_document(session,doc)
        if (check.get('matches')!=[] or check.get('verification_complete') is not True
                or check.get('peer_pending') or check.get('targeted_message') or check.get('scan_errors')
                or (check.get('root') and Path(check['root']).resolve(strict=True)!=root)):
            return engine._GUARD_UNVERIFIED
        # Creation is left to the usual verified writer (on_conflict='ask').
        if parent.exists() or parent.is_symlink() or parent.is_junction():return engine._GUARD_FOLDER
        return None
    engine._guard_preflight=preflight

_install_invoice_folders()
