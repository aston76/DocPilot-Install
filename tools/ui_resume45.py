"""Show a network pause without restarting the progress counter."""


def patch_ui(src: str) -> str:
    def change(before: str, after: str) -> None:
        nonlocal src
        if src.count(before) != 1:
            raise ValueError(f"Unexpected update UI hook: {before!r}")
        src = src.replace(before, after, 1)

    # The local API normally wraps the downloader status in phase, keeping
    # status=installing. Also accept the raw download state on either dialog.
    hook = "function updateProgressText(state, automatic=false, brief=false) {"
    change(hook, hook + '''
    if ((state?.phase || state?.status)==="downloading" &&
        state.message==="En attente du réseau") return "En attente du réseau";''')
    change("const active=state?.status==='installing';",
           "const active=state?.status==='installing'||state?.status==='downloading';")
    change("const busy=['checking','installing'].includes(state?.status);",
           "const busy=active||state?.status==='checking';")
    change("const next=await pilotApiJson(r);\n   setState(previous=>",
           """const raw=await pilotApiJson(r);
   const next=raw.status==='downloading'?{...raw,status:'installing',phase:'downloading'}:raw;
   setState(previous=>""")
    return src
