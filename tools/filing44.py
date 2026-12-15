"""Use only the server-approved local route for a manual filing during an outage."""


def patch_ui(source: str) -> str:
    def change(before, after):
        nonlocal source
        if source.count(before) != 1:
            raise ValueError(f"Unexpected local filing hook: {before!r}")
        source = source.replace(before, after, 1)

    # dpConnection feeds the list, inline destination, detail editor and rechecks.
    # Keep the raw Drive interruption distinct from the effective filing block.
    change(' return data;\n}\nasync function dpCheck(',
           ''' const local=data.configured && data.local_fallback===true;
 return {...data,local_fallback:local,driveInterrupted:data.interrupted,interrupted:data.interrupted&&!local};
}
async function dpCheck(''')
    change('const heading=offline?', '''const heading=status?.remote?.local_fallback?
   "Classement local disponible — synchronisation à vérifier":offline?''')
    change('(confirmed?confirmed+" synchronisation(s) confirmée(s) par le client."',
           '''(status?.remote?.local_fallback?"Vérifiez la synchronisation dans Synology Drive Client après le classement.":
     confirmed?confirmed+" synchronisation(s) confirmée(s) par le client."''')

    # The route can change after the preview. Carry the actual write route
    # with its own response, for both validation and inline quick filing.
    change('return r.status===204?void 0:r.json()}function bt(',
           'return r.status===204?void 0:dpRouteJson44(r)}function bt(')
    change(' return response.json();\n}\nfunction InlineDestination(',
           """ return dpRouteJson44(response);
}
async function dpRouteJson44(response){
 const value=await response.json();
 const route=response.headers?.get("X-DocPilot-Route");
 if((route==="local"||route==="direct") && value && typeof value==="object" && !Array.isArray(value))
   value.dpLocalWrite44=route==="local";
 return value;
}
function InlineDestination(""")

    # Keep this flag scoped to the current operation. An unsuccessful, simulated
    # or duplicate response never reaches the verified success branch.
    change('if(remote.configured&&!remote.interrupted)flow?.at(3);',
           '''if(remote.configured&&!remote.interrupted){
       flow?.route?.(remote.local_fallback===true);
       flow?.at(3);
     }''')
    change('    function finish(result) {', '''    let localRoute=false;
    function route(local) { if(active())localRoute=local; }
    function finish(result) {''')
    change('return {at,stop,fail,finish,check,preview,duplicate};',
           'return {at,stop,fail,finish,check,preview,duplicate,route};')
    change('return stop(4,"Le fichier a été classé et vérifié.","",null,"done");',
           r'''return stop(4,(result.dpLocalWrite44 ?? (/^[A-Za-z]:[\\/]/.test(result.final_path)?
          /[\\/]SynologyDrive[\\/]/i.test(result.final_path):localRoute&&!/^[\\/]{2}/.test(result.final_path)))?
          "Classé localement — synchronisation à vérifier":"Document classé","",null,"done");''')
    change('done ? "Document classé" : simulated ?',
           'done ? (flow.reason||"Document classé") : simulated ?')
    return source
