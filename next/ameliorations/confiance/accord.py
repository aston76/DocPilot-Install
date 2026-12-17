"""Use concordant evidence without discarding an explicit warning from the reader."""
_conf_install = install_manual

def install_manual(app):
    _conf_install(app)
    from app.api import documents as d
    from app.pipeline.decide import heuristics as h
    previous = h.classify

    @wraps(previous)
    def classify(session, text, layout=None):
        result = previous(session, text, layout)
        fields = (layout or {}).get("chatgpt_fields")
        if not isinstance(fields, dict) or fields.get("document_type") != "invoice":
            return result
        conf = result.confidence
        if getattr(conf.get("ai"),"method","") == "document_ambiguous":
            return result
        unclear = fields.get("uncertain_fields") or ()
        if "invoice_date" in unclear and getattr(conf.get("invoice_date"), "score", 0) >= .9:
            # Preserve the proposed value in the form but require a check
            # when the AI explicitly reported ambiguity in the date.
            conf["invoice_date"] = h.FieldConfidence(.80, "date_to_review",
                "L’IA hésite sur la date. Comparez la date de facture avec l’échéance.")
        return result
    h.classify = d.classify = classify
