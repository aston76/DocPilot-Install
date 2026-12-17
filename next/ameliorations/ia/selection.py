        waiting = current_lookup.get()
        started = waiting[2] if waiting else monotonic()
        model = None
        waited = 0.0

        def select_available():
            nonlocal model, waited
            if model:
                return model
            lookup_start = monotonic()
            if waiting is not None:
                expected, task, _ = waiting
                if expected != identity:
                    raise error("Le compte a changé. Relancez l’analyse.")
                offered = task.result()
                check_account()
            else:
                offered = _scoped(namespace["models"], namespace, context)()
            waited = monotonic() - lookup_start
            available = _available(offered)
            priority = (TERRA, *MODELS) if identity[1] == TERRA else MODELS
            model = next((m for m in priority if m in available), None)
            if not model:
                raise error("Aucun modèle compatible sur ce compte. La lecture locale reste disponible.")
            return model

        if (waiting is not None and not waiting[1].done()
                and getattr(analyze, "__globals__", None) is namespace
                and "_docpilot_select" in analyze.__code__.co_names):
            # Prepare pages on the OCR thread while the availability check
            # finishes. No call to /responses until selection has succeeded.
            context["_docpilot_select"] = select_available
        else:
            # Plain callers and model adapters retain the normal order.
            context.update(MODEL=select_available(), models=lambda: [{"id": model}])
