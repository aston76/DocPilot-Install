"""Local fixture, in-memory DB and disposable mock storage. No network calls."""
from test_service import *
from datetime import datetime,date
import hashlib
sys.addaudithook(offline)
with tempfile.TemporaryDirectory() as tmp:
    root=Path(tmp).resolve()
    (root/'DocPilot').mkdir()
    main=load_candidate(root)
    from app.api import documents as api
    import sqlalchemy as sa
    from sqlalchemy.orm import Session
    from app.domain import Base,Document,LegalEntity,Creditor
    import docpilot_archive as ar,docpilot_auto_engine as au,docpilot_folders41 as fo
    import pymupdf as pdf
    db=sa.create_engine('sqlite://')
    Base.metadata.create_all(db)
    S=Session(db,autoflush=False)
    S.add_all([Creditor(id=1,name="Test Vins Sàrl",active=True),LegalEntity(id=1,name="Cave Bleue SA",active=True)])
    S.commit()
    archive=root/'fake';category=archive/'Factures'
    category.mkdir(parents=True)
    def catalogue():
        return dict(root=str(archive),company="Test Vins Sàrl",entries=list(fo._entries({'entries':[]},['Factures/'+p.name for p in category.iterdir() if p.is_dir()])))
    ar.catalogue=catalogue
    api._filing_root=lambda *a:archive
    api._get_setting=lambda session,k,default=None:'true' if k=='auto_classify_enabled' else default
    api._dry_run=lambda session:False
    api._duplicates.lookup=api._duplicates.lookup_for_document=lambda *a,**kw:dict(matches=[],verification_complete=True,scan_errors=0,root=str(archive))
    api._inbox_path=lambda *a:root/'fake.pdf'
    text="Fournisseur : Cave Bleue SA\nClient : Test Vins Sàrl\nFacture N° FV-2101 du 12.12.2026\nDate de facture : 12.12.2026\nTotal TTC CHF 110.25"
    def make(i):
        f=pdf.open()
        s=text.replace('2101',str(2100+i)).replace('12.12.2026',str(11+i)+'.12.2026')
        f.new_page().insert_text((30,50),s)
        f.save(root/'fake.pdf');f.close()
        conf=dict(archive=dict(detail=json.dumps(dict(document_type="invoice",category='Factures',supplier="Cave Bleue SA"))))
        for k in ("legal_entity","creditor","invoice_date","amount","invoice_number","currency"):
            conf[k]=dict(score=.98,method="text_and_ai")
        doc=Document(id=i,sha256=hashlib.sha256((root/'fake.pdf').read_bytes()).hexdigest(),original_filename="Outlook.pdf",received_at=datetime(2026,12,15),status='TO_VALIDATE',extracted_text=s,legal_entity_id=1,creditor_id=1,invoice_number=f'FV-{2100+i}',invoice_date=date(2026,12,11+i),amount_minor=11025,currency='CHF',confidence=conf,dry_run=False)
        S.add(doc);S.flush()
        api._refresh_proposal(S,doc)
        S.commit()
        return doc
    try:
        doc=make(1)
        expected=category/'Cave Bleue SA'/'2026'
        assert doc.proposed_path=='Factures/Cave Bleue SA/2026'
        assert doc.proposed_filename=='Cave Bleue SA 12.12.26 CHF 110.25.pdf'
        assert not api._auto_blockers(S,doc)
        similar=category/'Cave Blue SA'
        similar.mkdir()
        assert au._guard_preflight(S,doc,api) and not expected.exists()
        similar.rmdir()
        lookup=api._duplicates.lookup_for_document
        for evidence in [dict(matches=['copy.pdf'],verification_complete=True),dict(matches=[],verification_complete=False),dict(matches=[],verification_complete=True,peer_pending=['inaccessible'])]:
            api._duplicates.lookup_for_document=lambda *a,**kw:evidence
            assert au._guard_preflight(S,doc,api) and not expected.exists()
        api._duplicates.lookup_for_document=lookup
        assert not au._guard_preflight(S,doc,api)
        assert api._attempt_auto_filing(S,doc),doc.error_message
        assert doc.status=='FILED' and (expected/doc.final_filename).is_file()
        first=(expected/doc.final_filename).read_bytes()
        proof=lambda digest:dict(root=str(archive),matches=[doc.final_path],algorithm='SHA-256')
        assert main._pilot_verified_pdf(proof,doc.sha256)
        assert not main._pilot_verified_pdf(proof,'f'*64)
        assert not main._pilot_verified_pdf(lambda d:dict(proof(d),matches=['../fake.pdf']),doc.sha256)
        assert not main._pilot_verified_pdf(lambda d:dict(proof(d),peer_pending=['sync']),doc.sha256)
        assert ar.resolve('Cave Bleue SA','invoice')['path']=='Factures/Cave Bleue SA'
        doc2=make(2)
        assert doc2.proposed_filename=='Cave Bleue SA 13.12.26 CHF 110.25.pdf'
        assert not api._auto_blockers(S,doc2),api._auto_blockers(S,doc2)
        collision=expected/doc2.proposed_filename
        collision.write_bytes(b'existing')
        assert not api._attempt_auto_filing(S,doc2) and collision.read_bytes()==b'existing'
        collision.unlink()
        assert api._attempt_auto_filing(S,doc2),doc2.error_message
        assert len(list(expected.glob('*.pdf')))==2 and (expected/doc.final_filename).read_bytes()==first
        assert len(list(category.iterdir()))==1
        doc3=make(3)
        doc3.invoice_number=doc.invoice_number
        S.commit()
        assert au.semantic_duplicate(S,doc3) and not api._attempt_auto_filing(S,doc3)
        assert len(list(expected.glob('*.pdf')))==2
        print("OK création, réutilisation, renommage, nom proche, contrôle incomplet, collision et doublon")
    finally:
        S.close();db.dispose()
        import supplier_index
        if supplier_index._connection:supplier_index._connection.close()
