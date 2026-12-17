# Appended to app.main after DocPilot registers its routes.
def _install_outlook_picker(application, location=None, discover=None):
    import json, sys, os, re, hashlib, subprocess, time, threading, secrets
    from pathlib import Path
    from fastapi import APIRouter, HTTPException, Request
    from fastapi.responses import JSONResponse

    directory = Path(location) if location else Path(sys.executable).parent / "Outlook"
    config = directory / 'configuration.json'
    clock = _OutlookClock(directory)
    clock.install(application)
    application.state.outlook_clock=clock
    mutex = threading.Lock()
    snapshots = {}
    cached = {}
    route = APIRouter()
    refresh = "La liste a changé. Actualisez les dossiers puis vérifiez votre sélection."

    def load_tree():
        shell = Path(os.environ['SystemRoot'])/'System32/WindowsPowerShell/v1.0/powershell.exe'
        try:
            result = subprocess.run(
                [str(shell), '-NoLogo','-NoProfile','-NonInteractive','-ExecutionPolicy','RemoteSigned',
                 '-File',str(directory/'Arbre.ps1')], cwd=str(directory), stdout=subprocess.PIPE,
                stdin=subprocess.DEVNULL,stderr=subprocess.DEVNULL,timeout=50,
                creationflags=subprocess.CREATE_NO_WINDOW,check=True)
            return json.loads(result.stdout.decode('utf-8-sig'))
        except subprocess.TimeoutExpired:
            raise HTTPException(504,"Outlook met trop de temps à répondre. Vérifiez les fenêtres ouvertes dans Outlook puis réessayez.") from None
        except (OSError, ValueError, subprocess.CalledProcessError):
            raise HTTPException(503,"Ouvrez Outlook classique sur ce PC, puis cliquez sur Actualiser.") from None

    def valid(value):
        return isinstance(value,str) and bool(re.fullmatch('[0-9a-fA-F]{16,2048}',value))

    def key(store, folder):
        if not valid(store) or not valid(folder):
            raise ValueError("identifiant")
        return hashlib.sha256((store.upper()+"/"+folder.upper()).encode('ascii')).hexdigest()

    def prepare(records):
        nodes,by_id,allowed = [],{},{}
        if not isinstance(records,list) or len(records)>30000:
            raise ValueError("arbre")
        for row in records:
            store,folder,parent = row["StoreId"],row["FolderId"],row["ParentId"]
            label = row["Label"]
            code = key(store, folder)
            parent_code = key(store,parent) if parent else None
            if (code in by_id or not isinstance(label,str) or not label.strip() or len(label)>1024
                    or not isinstance(row["Selectable"],bool) or (not parent and row["Selectable"])):
                raise ValueError("dossier")
            by_id[code] = parent_code
            nodes.append(dict(id=code,parent=parent_code,label=label,selectable=row["Selectable"]))
            if row["Selectable"]:
                allowed[code]=dict(StoreId=store,FolderId=folder)
        for code in by_id:
            seen=set()
            while code is not None:
                if code in seen or len(seen)>128:raise ValueError('cycle')
                seen.add(code)
                code=by_id[code]
        return nodes,allowed

    def read_config():
        raw=config.read_bytes()
        data=json.loads(raw.decode('utf-8-sig'))
        if not isinstance(data,dict) or type(data.get('Enabled')) is not bool:
            raise ValueError("configuration")
        entries=data.get('Folders',[])
        if not isinstance(entries,list):
            raise ValueError("sélection")
        if "Folders" not in data and data.get("FolderId"):
            entries=[data]
        chosen={key(p["StoreId"],p["FolderId"]):dict(StoreId=p['StoreId'],FolderId=p['FolderId']) for p in entries}
        return raw,data,chosen

    def persist(initial,new):
        staged=config.with_name('selection-'+secrets.token_hex(12)+'.tmp')
        try:
            with staged.open("x",encoding='utf-8') as f:
                json.dump(new,f,ensure_ascii=False)
                f.flush()
                os.fsync(f.fileno())
            if config.read_bytes()!=initial:raise HTTPException(409,refresh)
            os.replace(staged,config)
        finally:
            staged.unlink(missing_ok=True)

    def known_pdf(payload):
        # Only the local, enabled connector can ask about a digest.
        if set(payload)!={"action","version","digest"} or not re.fullmatch(r"[0-9a-fA-F]{64}",str(payload["digest"])):
            raise HTTPException(422,"Empreinte PDF invalide.")
        raw,data,chosen=read_config()
        if not chosen or data.get('Enabled') is not True or payload['version']!=clock.revision(raw):
            raise HTTPException(409,"Les réglages de relève ont changé.")
        digest=payload['digest'].lower()
        from app.api import documents as docs
        return dict(archived=_pilot_verified_pdf(docs._duplicates.lookup,digest))

    def preferences(payload):
        if payload.get("action")=="knownPdf":
            return known_pdf(payload)
        if payload.get("action")=="history":
            return clock.history(payload.get("before",0))
        with clock.lock:
            raw,data,chosen=read_config()
            if payload=={"action":"schedule"}:
                return clock.status(raw,data,len(chosen))
            if (set(payload)!={'action','version','enabled','confirm','plan'} or
                    type(payload['enabled']) is not bool or type(payload['confirm']) is not bool or
                    not clock.valid(payload['plan'])):
                raise HTTPException(422,"Choisissez au moins un jour et de 1 à 12 heures différentes dans l’ordre.")
            if payload['version']!=clock.revision(raw):
                raise HTTPException(409,"Les réglages ont changé. Rouvrez Horaires avant de réessayer.")
            active=payload['enabled']
            if active and not chosen:
                raise HTTPException(422,"Enregistrez d’abord au moins un dossier Outlook.")
            if active and not data["Enabled"] and payload['confirm'] is not True:
                raise HTTPException(422,"Confirmez l’activation de la relève automatique.")
            since=data.get("SinceUtc","") if data["Enabled"] else _odt.datetime.now(_odt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
            new=dict(Enabled=active,SinceUtc=since if active else "",Folders=list(chosen.values()),Schedule=payload['plan'])
            clock.record('changeRequested',enabled=active)
            persist(raw,new)
            clock.record('schedule',enabled=active,plan=payload['plan'],count=len(chosen))
            clock.wake.set()
            return clock.status(config.read_bytes(),new,len(chosen))

    def update(payload):
        initial,data,chosen=read_config()
        now=time.monotonic()
        for code,entry in list(snapshots.items()):
            if now-entry[0]>1200:
                snapshots.pop(code)
        if payload=={"action":"list"} or payload=={"action":"refresh"}:
            if discover or payload["action"]=="refresh" or not cached or now-cached["at"]>300:
                cached.clear()
                snapshots.clear()
                nodes,allowed=prepare((discover or load_tree)())
                if nodes and not discover:
                    cached.update(at=time.monotonic(),nodes=nodes,allowed=allowed)
            else:
                nodes,allowed=cached["nodes"],cached["allowed"]
            if len(snapshots)>=6:
                del snapshots[next(iter(snapshots))]
            version=secrets.token_hex(16)
            locked={n["id"] for n in nodes if not n["selectable"]}
            snapshots[version]=(time.monotonic(),initial,allowed,locked)
            return dict(nodes=nodes,selected=list(chosen),version=version,enabled=data['Enabled'])
        if set(payload)!={'action','version','selected'} or payload['action']!='save':
            raise HTTPException(422,"Choix de dossiers invalide.")
        if data['Enabled']:
            raise HTTPException(409,"Arrêtez l’import Outlook avant de changer les dossiers.")
        version=payload['version']
        old=snapshots.get(version) if isinstance(version,str) else None
        if not old or initial!=old[1]:
            raise HTTPException(409,refresh)
        allowed=old[2]
        ids=payload['selected']
        if (not isinstance(ids,list) or len(ids)>1000 or not all(
                isinstance(x,str) and x not in old[3] and (x in allowed or x in chosen) for x in ids)
                or len(set(ids))!=len(ids)):
            raise HTTPException(422,"La sélection contient un dossier inaccessible ou non autorisé.")
        # Unknown, previously saved folders are preserved unless explicitly removed.
        new=dict(Enabled=False,SinceUtc="",Folders=[allowed.get(x) or chosen[x] for x in ids])
        if "Schedule" in data:new["Schedule"]=data["Schedule"]
        with clock.lock:
            persist(initial,new)
            clock.record('selection',count=len(ids))
        snapshots.clear()
        updated=secrets.token_hex(16)
        snapshots[updated]=(time.monotonic(),config.read_bytes(),allowed,old[3])
        return dict(saved=len(ids),enabled=False,version=updated)

    @route.post('/api/v1/outlook/sources',include_in_schema=False)
    def outlook_picker(request: Request, payload: dict):
        host=request.headers.get('host','')
        if (not request.client or request.client.host not in ('127.0.0.1','::1','testclient')
                or host not in ('127.0.0.1:8765','localhost:8765')
                or request.headers.get('origin')!='http://'+host
                or request.headers.get('sec-fetch-site') not in (None,'same-origin')
                or request.headers.get('x-docpilot-outlook')!='picker'
                or request.headers.get('content-type','').split(';')[0].lower()!='application/json'):
            raise HTTPException(403,"Ouvrez DocPilot sur ce PC.")
        separate=payload.get("action") in ("schedule","setSchedule","history","knownPdf")
        if not separate and not mutex.acquire(timeout=.1):
            raise HTTPException(409,"Une recherche est déjà en cours. Patientez puis réessayez.")
        try:
            result=preferences(payload) if separate else update(payload)
            return JSONResponse(result,headers={'Cache-Control':'no-store'})
        except HTTPException as exc:
            if exc.status_code>=500:clock.record('outlookClosed' if exc.status_code==503 else 'unavailable')
            raise
        except (ValueError,TypeError,KeyError,AttributeError):
            raise HTTPException(503,"Impossible de vérifier tous les dossiers. Actualisez la liste.") from None
        except (OSError,_osql.Error):
            raise HTTPException(503,"La configuration Outlook n’est pas accessible sur ce PC.") from None
        finally:
            if not separate:mutex.release()
    application.router.routes[0:0]=route.routes

_install_outlook_picker(app)
