// Render only geometry and public UI labels. No source pixels, images, values, URLs or styles are copied.
const docPilotScreens = (() => {
  "use strict";
  const WIDTH = 800, HEIGHT = 500, MAX_AGE = 120000, RETAIN = 86400000;
  const PREFIX = "docpilot.support.masked.1.";
  const UUID = /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/;
  const colors = ["#F4F6F7","#FFFFFF","#D5DCE0","#B8C4CA","#687980","#263540",
    "#29444F","#457987","#E2ECEE","#75424B","#F4E2E3","#354F5C"];
  const rgb = colors.map(color => [1,3,5].map(i => Number.parseInt(color.slice(i,i+2),16)));
  const labels = new Map([
    "Tableau de bord","Documents","Importer un fichier","Scanner une facture","Rechercher sur ce PC",
    "Sociétés","Fournisseurs","Stockage et dossiers","Intelligence artificielle","Classement et application",
    "Historique","Aperçu du PDF","Confirmer le dossier","Corriger les informations",
    "Personnaliser le nom du fichier","Valider et classer","Préparer le classement","Choisir un document",
    "Tester la connexion","Actualiser","Ajouter des pages","Réessayer","Annuler","Enregistrer",
    "Mise à jour","Quitter","Aide sur cette erreur","Signaler un problème","Relancer le scan de l’archive",
    "Choisir un fichier","Scanner","Importer","Classement","Dossier","Facture","Nom du PDF",
    "Ajouter un document","Paramètres","Nom du fichier","Fournisseur","Société","Montant","Date",
  ].map(text => [text,text]));
  const structures = 'nav,main,aside,header,section,article,form,table,.panel,.sidebar,.wine-sidebar,.card,.pilot-quick-card,.pilot-review-card,.wizard-card,.fields-pane,.pilot-toolbar,.form-row';
  const protectedZone = '.pdf-pane,.wine-pdf,.pilot-quick-preview,.pilot-scanner-preview,iframe,object,embed,img,canvas,video,svg,textarea,input,select,[contenteditable=true],td,[role=textbox]';
  const alerts = '[role=alert],.error,.banner-error,.banner-warn,.pilot-alert,.status-ERROR';
  const textNodes = 'button,[role=button],nav a,.sidebar a,.wine-sidebar a,h1,h2,h3,legend,label,summary,p,strong';
  const excluded = 'dialog,[role=dialog],#docpilot-support-dialog,[role=log],.dp-conversation,[aria-modal=true]';
  const history = [];
  const volatile = new Map();
  const inFlight = new Set();
  const gathering = new Set();
  let installed=false, sampling=0, flushing=false, wake=0, lastSample=0, lastGesture=0;

  function local() {
    return ["127.0.0.1","localhost","[::1]"].includes(window.location.hostname) &&
      ["http:","https:"].includes(window.location.protocol);
  }
  function modalOpen() {
    return Boolean(document.querySelector('dialog[open],#docpilot-support-dialog[open],[role=dialog]:not([hidden]):not([aria-hidden=true])'));
  }
  function snapPalette(context) {
    const frame = context.getImageData(0,0,WIDTH,HEIGHT), bytes = frame.data, table = new Map();
    for (let i=0;i<bytes.length;i+=4) {
      const r=bytes[i],g=bytes[i+1],b=bytes[i+2], key=(r<<16)|(g<<8)|b;
      let index=table.get(key);
      if(index===undefined){
        let distance=Infinity; index=0;
        for(let j=0;j<rgb.length;j++){
          const entry=rgb[j], d=(r-entry[0])**2+(g-entry[1])**2+(b-entry[2])**2;
          if(d<distance){index=j;distance=d;if(!d)break;}
        }
        table.set(key,index);
      }
      const entry=rgb[index]; bytes[i]=entry[0]; bytes[i+1]=entry[1]; bytes[i+2]=entry[2]; bytes[i+3]=255;
    }
    return bytes;
  }
  // Encode the already quantized bytes directly. Some browsers perturb the pixels a
  // second time during canvas.toDataURL(), after the privacy palette was enforced.
  const crcTable=Uint32Array.from({length:256},(_,n)=>{
    for(let i=0;i<8;i++)n=(n>>>1)^((n&1)?0xedb88320:0);
    return n>>>0;
  });
  async function pngRGB(context) {
    // Encode our controlled pixels. Native canvas export can apply fingerprinting
    // noise after quantization. CompressionStream uses the browser's zlib codec.
    if(typeof CompressionStream!=="function")return null;
    const pixels=snapPalette(context), stride=WIDTH*3+1, raw=new Uint8Array(stride*HEIGHT);
    for(let y=0;y<HEIGHT;y++){
      let dest=y*stride+1, src=y*WIDTH*4;
      for(let x=0;x<WIDTH;x++,src+=4){
        raw[dest++]=pixels[src];raw[dest++]=pixels[src+1];raw[dest++]=pixels[src+2];
      }
    }
    const stream=new Blob([raw]).stream().pipeThrough(new CompressionStream("deflate"));
    const data=new Uint8Array(await new Response(stream).arrayBuffer());
    if(data.length+57>65536)return null;
    function word(n){return [n>>>24,(n>>>16)&255,(n>>>8)&255,n&255];}
    const file=[137,80,78,71,13,10,26,10];
    function chunk(type,data){
      file.push(...word(data.length));let crc=0xffffffff;
      for(const c of type){const value=c.charCodeAt(0);file.push(value);crc=crcTable[(crc^value)&255]^(crc>>>8);}
      for(const v of data){file.push(v);crc=crcTable[(crc^v)&255]^(crc>>>8);}
      file.push(...word((crc^0xffffffff)>>>0));
    }
    chunk("IHDR",[...word(WIDTH),...word(HEIGHT),8,2,0,0,0]);chunk("IDAT",data);chunk("IEND",[]);
    let binary="";
    for(let i=0;i<file.length;i+=8192)binary+=String.fromCharCode(...file.slice(i,i+8192));
    return btoa(binary);
  }
  function capture() {
    const root=document.getElementById("root");
    if(!root || modalOpen() || document.visibilityState==="hidden" || !local())return null;
    const vw=document.documentElement.clientWidth, vh=document.documentElement.clientHeight;
    if(vw<80 || vh<80 || !root.firstElementChild)return null;
    const canvas=document.createElement("canvas");
    canvas.width=WIDTH; canvas.height=HEIGHT;
    const ctx=canvas.getContext("2d",{alpha:false,willReadFrequently:true});
    if(!ctx)return null;
    function fill(x,y,w,h,c){ctx.fillStyle=colors[c];ctx.fillRect(Math.round(x),Math.round(y),Math.max(1,Math.round(w)),Math.max(1,Math.round(h)));}
    function text(value,x,y,c=5,size=10,bold=false){ctx.fillStyle=colors[c];ctx.font=(bold?"600 ":"")+size+"px Arial, sans-serif";ctx.fillText(value,x,y);}
    fill(0,0,800,500,0); fill(0,0,800,26,6); text("DocPilot",12,18,1,14,true);
    text("Vue de l’interface masquée",84,18,8,12);
    fill(0,480,800,1,3);fill(0,481,800,19,8);fill(12,488,14,5,3);
    text("Zone masquée",32,495,11,10); fill(142,487,8,7,9); text("Message affiché",155,495,11,10);
    const scale=Math.min(784/vw,440/vh);
    const dx=8+(784-vw*scale)/2, dy=32+(440-vh*scale)/2;
    ctx.save();ctx.beginPath();ctx.rect(dx,dy,vw*scale,vh*scale);ctx.clip();
    const visible=el=>{
      if(el.closest(excluded))return null;
      const r=el.getBoundingClientRect();
      if(r.width<2 || r.height<2 || r.right<=0 || r.bottom<=0 || r.left>=vw || r.top>=vh)return null;
      const style=getComputedStyle(el);
      if(style.display==="none"||style.visibility==="hidden"||style.opacity==="0")return null;
      return {x:dx+r.left*scale,y:dy+r.top*scale,w:r.width*scale,h:r.height*scale};
    };
    function visit(selector, action) {
      const nodes=root.querySelectorAll(selector);
      for(let i=0;i<Math.min(nodes.length,700);i++){
        const el=nodes[i];
        if(el.parentElement?.closest(protectedZone)||el.parentElement?.closest('[role=alert],.banner-error,.pilot-alert'))continue;
        const box=visible(el);
        if(box) action(el,box);
      }
    }
    function box(b,bg,border){fill(b.x,b.y,b.w,b.h,border);if(b.w>2 && b.h>2)fill(b.x+1,b.y+1,b.w-2,b.h-2,bg);}
    function clipped(b, callback){ctx.save();ctx.beginPath();ctx.rect(b.x+1,b.y+1,Math.max(0,b.w-2),Math.max(0,b.h-2));ctx.clip();callback();ctx.restore();}
    visit(structures,(el,b)=>{
      if(el.matches("aside,nav,.sidebar,.wine-sidebar"))box(b,8,3);
      else if(el.matches("header,.pilot-toolbar"))box(b,8,3);
      else box(b,1,2);
    });
    visit(textNodes,(el,b)=>{
      if(el.matches(protectedZone) || el.closest(alerts))return;
      const button=el.matches("button,[role=button],a");
      const heading=el.matches("h1,h2,h3,legend,summary");
      if(button)box(b,8,3);
      // Equality selects a trusted constant, never a DOM string to paint.
      // Reading direct text descendants avoids traversing invoice views or embedded controls.
      const direct=Array.from(el.childNodes).filter(n=>n.nodeType===3).slice(0,4)
        .map(n=>n.nodeValue.length<64?n.nodeValue:"").join("").trim();
      const label=labels.get(direct);
      if(b.w<5 || b.h<3)return;
      clipped(b,()=>{
        if(label){text(label,b.x+3,b.y+Math.min(b.h-2,Math.max(8,(b.h+7)/2)),button?11:5,b.h<13?8:10,heading);}
        else if(heading || button || el.matches("p,label,strong")){
          fill(b.x+3,b.y+Math.max(1,b.h/2-2),Math.min(48,Math.max(1,b.w-6)),Math.max(2,Math.min(5,b.h/3)),3);
        }
      });
    });
    visit(protectedZone,(el,b)=>{
      const preview=el.matches('.pdf-pane,.wine-pdf,.pilot-quick-preview,.pilot-scanner-preview,iframe,object,embed,canvas,video,img');
      box(b,preview?2:0,3);
      if(b.w>12 && b.h>4)clipped(b,()=>{
        if(preview && b.w>=80 && b.h>=32){
          const cx=b.x+b.w/2,cy=b.y+b.h/2;
          fill(cx-28,cy-9,56,2,3);fill(cx-21,cy-4,42,2,3);text("Aperçu masqué",cx-32,cy+12,4,9);
        }else fill(b.x+3,b.y+Math.max(1,b.h/2-2),Math.min(b.w-6,38),Math.max(2,Math.min(4,b.h/3)),3);
      });
    });
    visit(alerts,(_,b)=>{box(b,10,9);if(b.w>36&&b.h>8)clipped(b,()=>text("Message affiché",b.x+5,b.y+Math.min(13,b.h-1),9,b.h<13?8:10,true));});
    ctx.restore();
    // Geometry is frozen before navigation. Palette enforcement and PNG encoding run
    // after the input event, outside the button's synchronous click path.
    const frame={time:Date.now(),image:null};
    frame.ready=new Promise(resolve=>window.setTimeout(resolve,0)).then(()=>pngRGB(ctx))
      .then(image=>{frame.image=image;return frame;}).catch(()=>frame);
    return frame;
  }
  function sample() {
    if(!installed)return;
    try {
      const frame=capture();
      if(!frame)return;
      lastSample=frame.time;
      history.push(frame);
      if(history.length>3)history.shift();
      void frame.ready.then(()=>{
        const at=history.indexOf(frame);
        if(at>0 && frame.image && history[at-1].image===frame.image)history.splice(at-1,1);
      });
    } catch {}
  }
  function scheduleSample() {
    if(sampling || modalOpen())return;
    const now=Date.now();
    const spacing=now-lastGesture<5000?900:10000;
    sampling=window.setTimeout(()=>{sampling=0;sample();},Math.max(180,spacing-(now-lastSample)));
  }
  function gesture(){lastGesture=Date.now();scheduleSample();}
  function entries() {
    const all=new Map(volatile);
    try {
      for(let i=0;i<localStorage.length;i++){
        const key=localStorage.key(i);
        if(!key?.startsWith(PREFIX))continue;
        const id=key.slice(PREFIX.length);
        if(!UUID.test(id))continue;
        const value=JSON.parse(localStorage.getItem(key));
        if(value && Number.isFinite(value.time))all.set(id,value);
      }
    } catch {}
    return all;
  }
  function erase(id){volatile.delete(id);try{localStorage.removeItem(PREFIX+id);}catch{}}
  function trim(all) {
    const now=Date.now();
    const active=[], done=[];
    for(const [id,entry] of all) {
      if(entry.time < now-RETAIN){erase(id);all.delete(id);continue;}
      (entry.sent?done:active).push([id,entry.time]);
    }
    for(const [list,limit] of [[active,8],[done,96]]){
      list.sort((a,b)=>b[1]-a[1]);
      for(const [id] of list.slice(limit)){erase(id);all.delete(id);}
    }
  }
  function put(id,entry) {
    volatile.set(id,entry);
    try{localStorage.setItem(PREFIX+id,JSON.stringify(entry));volatile.delete(id);}catch{}
  }
  function wakeSoon(delay=0) {
    if(wake)return;
    wake=window.setTimeout(()=>{wake=0;void flush();},delay);
  }
  async function flush(){
    if(flushing || !local())return;
    flushing=true;
    try {
      const all=entries();trim(all);
      for(const [id,entry] of all){
        if(entry.sent || inFlight.has(id) || gathering.has(id))continue;
        if(!Array.isArray(entry.frames)||!entry.frames.length||entry.frames.length>3||
          !entry.frames.every(f=>f && Object.keys(f).length===2 && Number.isInteger(f.age_ms) &&
            f.age_ms>=0 && f.age_ms<=MAX_AGE && typeof f.image==="string" && f.image.startsWith("iVBORw0KGgo") &&
            f.image.length<=Math.ceil(65536/3)*4 && /^[A-Za-z0-9+/]+={0,2}$/.test(f.image))){erase(id);continue;}
        inFlight.add(id);
        const abort=new AbortController();
        const timer=window.setTimeout(()=>abort.abort(),5000);
        try {
          const result=await window.fetch("/api/v1/support/screens",{method:"POST",headers:{"Content-Type":"application/json"},
            body:JSON.stringify({event_id:id,frames:entry.frames}),credentials:"same-origin",redirect:"error",signal:abort.signal});
          if(result.ok){
            const receipt=await result.json();
            if(receipt.event_id===id && receipt.stored===true)put(id,{time:Date.now(),sent:true});
          } else if(result.status===413 || result.status===422){erase(id);}
        } catch {} finally {window.clearTimeout(timer);inFlight.delete(id);}
      }
    } finally {flushing=false;}
  }
  function payload(frames,now){
    const unique=[];
    for(const frame of frames){
      if(!frame?.image)continue;
      const same=unique.findIndex(previous=>previous.image===frame.image);
      if(same>=0)unique.splice(same,1);
      unique.push(frame);
    }
    return unique.slice(-3).map(frame=>({age_ms:Math.max(0,Math.min(MAX_AGE,now-frame.time)),image:frame.image}));
  }
  function onIncident(id){
    if(!installed||!local()||!UUID.test(id))return false;
    const all=entries();trim(all);
    if(all.has(id)||gathering.has(id))return true;
    if(gathering.size>=8)return false;
    const now=Date.now();
    let current=null;
    try{current=capture();}catch{}
    const frames=history.filter(f=>now-f.time>=0 && now-f.time<=MAX_AGE).slice(-2);
    if(current)frames.push(current);
    if(!frames.length)return false;
    gathering.add(id);
    const prior=payload(frames,now);
    if(prior.length)put(id,{time:now,frames:prior});
    // An HTTP failure can arrive one React paint before the red alert. Capture
    // the actual alert if one appears, with the original views as a durable fallback.
    const previousAlerts=new Set(document.querySelectorAll(alerts));
    const settled=new Promise(resolve=>window.setTimeout(resolve,120)).then(()=>{
      if(current && !modalOpen() && Array.from(document.querySelectorAll(alerts)).some(el=>!previousAlerts.has(el))){
        const after=capture();
        if(after)frames.push(after);
      }
      return Promise.all(frames.map(frame=>frame.ready));
    });
    void settled.then(()=>{
      const screenshots=payload(frames,now);
      if(screenshots.length)put(id,{time:now,frames:screenshots});
      trim(entries());
    }).catch(()=>{}).finally(()=>{gathering.delete(id);wakeSoon();});
    return true;
  }
  function install(){
    if(installed||!local())return;
    installed=true;
    const run=()=>{
      sample();
      document.addEventListener("pointerdown",e=>{
        if(e.target instanceof Element && !e.target.closest(excluded) && e.target.closest('button,a,[role=button],summary')){
          lastGesture=Date.now();
          if(lastGesture-lastSample>=900)sample();
          if(sampling){window.clearTimeout(sampling);sampling=0;}
          scheduleSample();
        }
      },true);
      document.addEventListener("change",gesture,true);
      document.addEventListener("keydown",e=>{if(e.key==="Enter" || e.key==="Tab")gesture();},true);
      window.addEventListener("popstate",scheduleSample);window.addEventListener("hashchange",scheduleSample);
      const root=document.getElementById("root");
      if(root && typeof MutationObserver!=="undefined"){
        new MutationObserver(scheduleSample).observe(root,{childList:true,subtree:true});
      }
      window.addEventListener("online",()=>wakeSoon());window.setInterval(()=>wakeSoon(),15000);wakeSoon();
    };
    if(document.readyState==="loading")document.addEventListener("DOMContentLoaded",run,{once:true});else run();
  }
  return {install,onIncident};
})();
