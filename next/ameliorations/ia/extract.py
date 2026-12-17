_install_after_lookup = install

def install(app):
    from app.api import documents as d
    import docpilot_chatgpt as cg
    read = d.extract_pdf

    @wraps(read)
    def read_with_lookup(path):
        return cg._prepare_models(read, path)

    # The original installer captures this reader and invokes it only when
    # it did not recognize an existing file. The duplicate shortcut is intact.
    d.extract_pdf = read_with_lookup
    _install_after_lookup(app)
