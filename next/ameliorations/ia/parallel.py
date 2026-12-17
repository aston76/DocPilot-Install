    # A lookup only, never a second analysis. The future and its result are
    # confined to one extraction. No document, token or model list is cached.
    from concurrent.futures import ThreadPoolExecutor
    from contextvars import ContextVar
    from time import monotonic
    import logging
    current_lookup = ContextVar("docpilot_model_lookup", default=None)
    executor = ThreadPoolExecutor(max_workers=2, thread_name_prefix="docpilot-model-list")
    timings = logging.getLogger("docpilot.analysis.timing")

    def list_for(identity):
        def guarded_access():
            with namespace["_lock"]:
                if account() != identity:
                    raise error("Le compte a changé. Relancez l’analyse.")
                return namespace["access_token"]()
        context = dict(namespace, access_token=guarded_access)
        return _scoped(namespace["models"], namespace, context)()

    def prepare(read, path):
        # Called after the fast duplicate test. It remains possible to use
        # the complete local reader even when the account is disabled.
        try:
            identity = account()
            started = monotonic()
            task = executor.submit(list_for, identity)
        except (error, OSError, RuntimeError):
            return read(path)
        scope = current_lookup.set((identity, task, started))
        try:
            return read(path)
        finally:
            current_lookup.reset(scope)
            task.cancel()

    namespace["_prepare_models"] = prepare
