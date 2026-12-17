# Runs in DocPilot's lifespan, once per local process. All times use the PC clock.
import datetime as _odt
import threading as _oth
import hashlib as _ohash
import json as _ojson
import os as _oos
import re as _ore
import sqlite3 as _osql
import subprocess as _osub
import contextlib as _octx

class _OutlookClock:
    default = dict(days=[1,2,3,4,5], times=['08:00','12:00','16:00'])

    def __init__(self,directory):
        self.directory=directory
        self.config=directory/'configuration.json'
        self.db=directory/'journal.sqlite3'
        self.lock=_oth.RLock()
        self.stop=_oth.Event()
        self.wake=_oth.Event()
        self.running=False
        self.ready=False

    @staticmethod
    def revision(raw):
        return _ohash.sha256(raw).hexdigest()

    @staticmethod
    def valid(plan):
        def hm(v):
            return isinstance(v,str) and _ore.fullmatch(r'(?:[01][0-9]|2[0-3]):[0-5][0-9]',v)
        return (type(plan) is dict and set(plan)=={'times','days'}
            and type(plan['times']) is list and 1<=len(plan['times'])<=12
            and all(hm(t) for t in plan['times']) and sorted(set(plan['times']))==plan['times']
            and type(plan['days']) is list and 1<=len(plan['days'])<=7
            and all(type(d) is int and 1<=d<=7 for d in plan['days'])
            and len(set(plan['days']))==len(plan['days']))

    @staticmethod
    def window(plan,now,last):
        """Run at most once in each selected local minute. No off-hours catch-up."""
        minute=now.replace(second=0,microsecond=0)
        for offset in range(8):
            day=now.date()+_odt.timedelta(days=offset)
            if day.isoweekday() not in plan['days']:continue
            for time in plan['times']:
                slot=_odt.datetime.combine(day,_odt.time.fromisoformat(time))
                if slot<minute or last and last>=slot:continue
                return slot==minute,slot
        return False,None

    @_octx.contextmanager
    def connection(self):
        with _octx.closing(_osql.connect(self.db,timeout=4)) as db:
            with db:
                db.execute("CREATE TABLE IF NOT EXISTS events(id INTEGER PRIMARY KEY,at TEXT,kind TEXT,data TEXT)")
                db.execute("CREATE TABLE IF NOT EXISTS slots(revision TEXT PRIMARY KEY,started TEXT)")
                yield db

    def record(self,kind,**data):
        with self.connection() as db:
            db.execute("INSERT INTO events(at,kind,data) VALUES(?,?,?)",
                (_odt.datetime.now().astimezone().isoformat(timespec='seconds'),kind,_ojson.dumps(data,ensure_ascii=False)))

    def history(self,before):
        if type(before) is not int or not 0<=before<2**63:raise ValueError()
        with self.connection() as db:
            rows=db.execute("SELECT id,at,kind,data FROM events WHERE (?=0 OR id<?) ORDER BY id DESC LIMIT 51",(before,before)).fetchall()
        return dict(events=[dict(id=i,at=t,kind=k,info=_ojson.loads(d)) for i,t,k,d in rows[:50]],more=len(rows)>50)

    def last(self,revision):
        with self.connection() as db:
            row=db.execute("SELECT started FROM slots WHERE revision=?",(revision,)).fetchone()
        return _odt.datetime.fromisoformat(row[0]) if row else None

    def status(self,raw,data,n):
        plan=data.get('Schedule',self.default)
        enabled=data['Enabled']
        if not self.valid(plan):raise ValueError('horaires')
        rev=self.revision(raw)
        with self.connection() as db:
            recent=db.execute("SELECT kind FROM events WHERE kind IN ('failed','finish','clockError','schedule','start') ORDER BY id DESC LIMIT 1").fetchone()
        last=self.last('local')
        due,following=self.window(plan,_odt.datetime.now(),last)
        return dict(version=rev,plan=plan,enabled=enabled,folders=n,ready=self.ready,running=self.running,
            warning=bool(enabled and recent and recent[0] in ("failed","clockError")),due=due and enabled,next=following.strftime('%d.%m à %H:%M') if following and enabled else None)

    def event(self,raw):
        # Only structured, expected fields. No sender, body, paths or exception dumps.
        try:
            data=_ojson.loads(raw)
            code=data['kind']
            if code not in ('folder','folderError','file','invalid','large','pending','readError',
                'uploadError','outlookClosed','stopped','summary','unavailable','received','known'):return
            info={}
            for k in ('doc','folder','count','known','failed'):
                if type(data.get(k)) is int and 0<=data[k]<2**31:info[k]=data[k]
            if isinstance(data.get('file'),str):
                info['file']=_ore.sub(r'[\x00-\x1f\u202a-\u202e\u2066-\u2069]','',data['file'].replace('\\','/').split('/')[-1])[:160]
            if isinstance(data.get('status'),str) and _ore.fullmatch('[A-Z_]{2,24}',data['status']):
                info['status']=data['status']
            if isinstance(data.get('issues'),list):
                info['issues']=[s for s in data['issues'] if s in ('number','date','company','supplier','amount','currency','type','folder','duplicate','check','storage','auto','outgoing')][:10]
        except (KeyError,ValueError,TypeError,AttributeError):
            return
        self.record(code,**info)

    def run_batch(self,revision):
        shell=_oos.path.join(_oos.environ['SystemRoot'],'System32','WindowsPowerShell','v1.0','powershell.exe')
        run=[shell,'-NoProfile','-NonInteractive','-ExecutionPolicy','RemoteSigned','-File',
             str(self.directory/'Outlook.ps1'),'-Revision',revision,'-Slot',self.last('local').strftime('%Y-%m-%dT%H:%M')]
        # Stream events immediately, including a receipt before the next PDF.
        with _osub.Popen(run,cwd=str(self.directory),stdin=_osub.DEVNULL,stdout=_osub.PIPE,
                stderr=_osub.DEVNULL,creationflags=_osub.CREATE_NO_WINDOW) as proc:
            timer=_oth.Timer(1800,proc.kill)
            timer.daemon=True
            timer.start()
            try:
                for line in proc.stdout:
                    self.event(line.decode('utf-8-sig',errors='replace'))
                return proc.wait()==0
            finally:
                timer.cancel()

    def tick(self,now):
        with self.lock:
            if self.running or self.stop.is_set():return
            raw=self.config.read_bytes()
            data=_ojson.loads(raw.decode('utf-8-sig'))
            if data.get('Enabled') is not True:return
            plan=data.get('Schedule')
            if not self.valid(plan) or not data.get('Folders') or not data.get('SinceUtc'):raise ValueError('config')
            rev=self.revision(raw)
            due,_=self.window(plan,now,self.last('local'))
            if not due:return
            self.record('start',count=len(data['Folders']))
            with self.connection() as db:
                db.execute("INSERT OR REPLACE INTO slots VALUES(?,?)",('local',now.isoformat()))
            self.running=True
        try:
            ok=self.run_batch(rev)
            self.record('finish' if ok else 'failed')
        except Exception:
            self.record('failed')
        finally:
            self.running=False

    def loop(self):
        problem=False
        while not self.stop.is_set():
            self.wake.wait(10)
            self.wake.clear()
            try:
                self.tick(_odt.datetime.now())
                problem=False
            except Exception:
                if not problem:
                    try:self.record('clockError')
                    except Exception:pass
                problem=True

    def install(self,app):
        previous=app.router.lifespan_context
        @_octx.asynccontextmanager
        async def lifespan(instance):
            with _octx.ExitStack():
                async with previous(instance) as state:
                    self.stop.clear()
                    thread=_oth.Thread(target=self.loop,name='DocPilot-Outlook',daemon=True)
                    thread.start()
                    self.ready=True
                    try:yield state
                    finally:
                        self.ready=False
                        self.stop.set()
                        self.wake.set()
                        thread.join(timeout=1)
        app.router.lifespan_context=lifespan
