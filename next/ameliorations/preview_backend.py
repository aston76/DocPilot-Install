"""Render one page of the authorized inbox document, without disk cache."""
def install_page_preview(app):
    import math
    from threading import Lock
    from fastapi import APIRouter, Depends, HTTPException, Request, Response
    from app.api import documents as d
    from docpilot_inline_filing import local

    render_lock = Lock()
    router = APIRouter(dependency_overrides_provider=app)

    @router.get('/api/v1/documents/{doc_id}/preview/{page}', response_class=Response)
    def page_preview(doc_id: int, page: int, request: Request, session=Depends(d.get_session)):
        local(request)
        if doc_id <= 0 or page < 1:
            raise HTTPException(404, 'Page introuvable.')
        # Reuse the original access/availability check, including deleted files.
        source = d.get_document_pdf(doc_id, session)
        if not render_lock.acquire(timeout=4):
            raise HTTPException(503, 'Un aperçu est en cours. Réessayez dans un instant.')
        try:
            import pymupdf
            # Close the Windows handle before parsing. Even damaged input
            # must never keep the original locked after a failed preview.
            limit = 64 * 1024 * 1024
            with open(source.path, 'rb') as stream:
                content = stream.read(limit + 1)
            if len(content) > limit:
                raise HTTPException(413, 'Document volumineux. Ouvrez le PDF original.')
            with pymupdf.open(stream=content, filetype='pdf') as pdf:
                if pdf.needs_pass:
                    raise HTTPException(422, 'PDF protégé. Ouvrez le PDF pour le déverrouiller.')
                if page > pdf.page_count:
                    raise HTTPException(404, 'Page introuvable.')
                sheet = pdf.load_page(page - 1)
                w, h = sheet.rect.width, sheet.rect.height
                if not all(math.isfinite(x) and x > 0 for x in (w, h)):
                    raise HTTPException(422, 'Page illisible. Ouvrez le PDF original.')
                # Bound decoded pixel storage even for wide scans and unusual media boxes.
                scale = min(3.0, 1850/w, 2650/h)
                pixels = sheet.get_pixmap(matrix=pymupdf.Matrix(scale, scale),
                                          colorspace=pymupdf.csRGB, alpha=False)
                image = pixels.tobytes(output='jpeg', jpg_quality=90)
                return Response(image, media_type='image/jpeg', headers={
                    'Cache-Control':'private, no-store', 'X-Content-Type-Options':'nosniff',
                    'Cross-Origin-Resource-Policy':'same-origin'})
        except HTTPException:
            raise
        except Exception:
            raise HTTPException(422, 'Aperçu indisponible. Ouvrez le PDF original.') from None
        finally:
            render_lock.release()

    app.router.routes[0:0] = router.routes
