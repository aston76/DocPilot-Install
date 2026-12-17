function dpOutlookPicker(docs,onOutlookDoc,tab='folders'){
 if(document.querySelector("#dp-outlook"))return;
 const dialog=document.createElement("dialog");
 dialog.id="dp-outlook";
 dialog.setAttribute("aria-labelledby","dp-ol-title");
 dialog.innerHTML=`
  <header><div><h2 id="dp-ol-title">Outlook</h2>
   <p>Ouvrez une boîte et cochez les dossiers où arrivent vos factures.</p></div>
   <button class="ol-icon" data-close aria-label="Fermer">×</button>
  </header>
  <div class="ol-tabs" role="group" aria-label="Réglages Outlook">
   <button data-tab="folders" aria-pressed="true">Dossiers</button>
   <button data-tab="schedule" aria-pressed="false">Horaires</button>
   <button data-tab="history" aria-pressed="false">Journal</button>
  </div>
  <div class="ol-pane" data-pane="folders">
  <section class="ol-tools">
   <label class="ol-find"><svg width="19" height="19" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" aria-hidden="true"><circle cx="10" cy="10" r="6.6"/><path d="m15 15 6 6"/></svg>
   <input type="search" autocomplete="off" aria-label="Rechercher une boîte ou un dossier" placeholder="Rechercher une boîte ou un dossier"></label>
   <button data-refresh><svg width="17" height="17" viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" aria-hidden="true"><path d="M3 12a9 9 0 1 0 3-6L3 9m0-6v6h6"/></svg>Actualiser</button>
  </section>
  <div class="ol-info"><span data-count></span><button class="ol-text" data-only aria-pressed="false">Voir ma sélection</button></div>
  <div class="ol-tree" role="group" aria-label="Boîtes et dossiers Outlook"></div>
  <div data-msg role="status"></div>
  <div class="ol-help">Chaque case correspond à un seul dossier. Cochez aussi les sous-dossiers voulus.</div>
  <footer><div><strong data-total></strong><small data-state>Import désactivé</small></div>
   <button data-close>Annuler</button><button data-save>Enregistrer</button></footer></div><div class="ol-pane" data-pane="schedule" hidden></div><div class="ol-pane" data-pane="history" hidden></div>`;
 document.body.appendChild(dialog);
 const $=q=>dialog.querySelector(q), tree=$(".ol-tree"),input=$("input"),msg=$("[data-msg]"),
   save=$("[data-save]"),refresh=$("[data-refresh]"),only=$("[data-only]"),cancel=$("footer [data-close]");
 const paths={
  folder:"M2 6a2 2 0 0 1 2-2h5l3 3h8a2 2 0 0 1 2 2v9a2 2 0 0 1-2 2H4a2 2 0 0 1-2-2z",
  mail:"M3 4h18a1 1 0 0 1 1 1v14H2V5a1 1 0 0 1 1-1z M2 5l10 8L22 5",
  more:"M9 5l7 7-7 7"
 };
 function el(tag,cls,text){
   const n=document.createElement(tag);n.className=cls||"";
   if(text!=null)n.textContent=text;
   return n;
 }
 function icon(type){
   const svg=document.createElementNS("http://www.w3.org/2000/svg","svg");
   svg.setAttribute("viewBox","0 0 24 24");svg.setAttribute("aria-hidden","true");
   const path=document.createElementNS(svg.namespaceURI,"path");path.setAttribute("d",paths[type]);
   svg.appendChild(path);svg.setAttribute("class","ol-"+type);return svg;
 }
 let model=null,index=new Map(),roots=[],picked=new Set(),saved=new Set(),expanded=new Set(),
    pending=false,writing=false,selectedOnly=false,blocked=false,folded=new Set();
 const fold=t=>t.normalize("NFKD").replace(/[\u0300-\u036f]/g,"").toLocaleLowerCase("fr");
 const plural=(n,one,many)=>n+" "+(n>1?many:one);
 const dirty=()=>picked.size!==saved.size||[...picked].some(k=>!saved.has(k));
 function say(t,error=false){msg.textContent=t;msg.className=error?"ol-error":"ol-success";msg.hidden=!t;}
 function sync(){
   const n=picked.size;
   $("[data-total]").textContent=n?plural(n,"dossier choisi","dossiers choisis"):"Aucun dossier choisi";
   $("[data-state]").textContent=model?.enabled?"Import actif · Sélection verrouillée":"Import désactivé";
   save.disabled=pending||blocked||!model||model.enabled||!dirty();
   refresh.disabled=pending;
   input.disabled=!model||pending;
   only.disabled=(!picked.size&&!selectedOnly)||pending;
   only.textContent=selectedOnly?"Voir tous les dossiers":"Voir ma sélection";
   only.setAttribute("aria-pressed",String(selectedOnly));
   dialog.querySelectorAll("[data-close]").forEach(b=>b.disabled=writing);
   cancel.textContent=dirty()?"Annuler":"Fermer";
   tree.inert=pending;
 }
 function render(focusId){
   sync();
   if(!model)return;
   const words=fold(input.value.trim()).split(/\s+/).filter(Boolean);
   const filtered=selectedOnly||words.length>0, active=filtered?folded:expanded;
   const visible=new Set(),counts=new Map();
   for(const node of index.values()){
     let chosen=picked.has(node.id);
     if(chosen)for(let p=node.parent;p;p=index.get(p)?.parent)counts.set(p,1+(counts.get(p)||0));
     if((!selectedOnly||chosen)&&words.every(w=>node.search.includes(w))){
       for(let k=node.id;k&&!visible.has(k);k=index.get(k)?.parent)visible.add(k);
     }
   }
   const fragment=document.createDocumentFragment();
   let focus=null;
   function draw(node,depth){
     if(!visible.has(node.id))return;
     const root=!node.parent, id=node.id;
     const row=el("div","ol-row"+(root?" ol-root":""));
     row.dataset.key=id;
     row.style.setProperty("--indent",String(Math.min(depth,8)));
     const has=node.children.some(child=>visible.has(child.id));
     const open=filtered?!active.has(id):active.has(id);
     const toggle=()=>{
       if(!has)return;
       active.has(id)?active.delete(id):active.add(id);
       render("expand-"+id);
     };
     if(has){
       const arrow=el("button","ol-toggle");
       arrow.setAttribute("aria-label",(open?"Replier ":"Déplier ")+node.label);
       arrow.setAttribute("aria-expanded",String(open));arrow.append(icon("more"));arrow.onclick=toggle;
       if(root)arrow.tabIndex=-1;
       row.append(arrow);if(focusId==="expand-"+id)focus=arrow;
     }else row.append(el("span","ol-toggle"));
     if(root){
       const main=el("button","ol-box");
       main.append(icon("mail"),el("span","ol-name",node.label));
       main.title=node.label;
       if(has){main.setAttribute("aria-expanded",String(open));main.onclick=toggle;}
       else main.disabled=true;
       if(counts.get(id))main.append(el("span","ol-badge",counts.get(id)));
       else if(!node.children.length)main.append(el("small","","Vide"));
       if(focusId==="expand-"+id)focus=main;
       row.append(main);
     }else{
       const label=el("label","ol-choice");
       label.title=node.full;
       const box=el("input");box.type="checkbox";box.checked=picked.has(id);
       box.disabled=!node.selectable||model.enabled;
       box.setAttribute("aria-label",node.full);
       box.onchange=()=>{
         box.checked?picked.add(id):picked.delete(id);
         if(!blocked)say("");
         if(selectedOnly){
           if(!picked.size){selectedOnly=false;folded.clear();}
           render("check-"+id);
         }else{
           sync();
           let owner=node;
           while(owner.parent)owner=index.get(owner.parent);
           const main=[...tree.querySelectorAll(".ol-root")].find(r=>r.dataset.key===owner.id)?.querySelector(".ol-box");
           const total=[...picked].filter(k=>{
             let item=index.get(k);
             while(item?.parent)item=index.get(item.parent);
             return item===owner;
           }).length;
           main?.querySelector(".ol-badge")?.remove();
           if(total)main?.append(el("span","ol-badge",total));
         }
       };
       if(focusId==="check-"+id)focus=box;
       label.append(box,icon("folder"),el("span","ol-name",node.label));
       if(!open&&counts.get(id))label.append(el("span","ol-badge",counts.get(id)));
       row.append(label);
     }
     fragment.append(row);
     if(open&&has)node.children.forEach(child=>draw(child,depth+1));
   }
   roots.forEach(n=>draw(n,0));
   const missing=[...picked].filter(k=>!index.get(k)?.selectable);
   if(missing.length){
     const line=el("div","ol-missing",plural(missing.length,"dossier enregistré indisponible","dossiers enregistrés indisponibles")+". ");
     if(!model.enabled){
       const remove=el("button","ol-text","Retirer de la sélection");
       remove.onclick=()=>{missing.forEach(id=>picked.delete(id));selectedOnly=false;render();};line.append(remove);
     }
     fragment.append(line);
   }
   if(!fragment.childNodes.length)fragment.append(el("p","ol-empty",words.length?"Aucun résultat. Essayez un autre nom.":"Aucun dossier trouvé. Vérifiez Outlook classique puis actualisez."));
   const top=tree.scrollTop;tree.replaceChildren(fragment);tree.scrollTop=top;focus?.focus({preventScroll:true});
 }
 const request=dpOlRequest;
 async function load(force){
   if(pending)return;
   pending=true;sync();say("");
   const pendingNode=el("p","ol-empty ol-loading","Recherche des boîtes et dossiers dans Outlook…");
   tree.replaceChildren(pendingNode);tree.setAttribute("aria-busy","true");
   $("[data-count]").textContent="Détection en cours";
   try{
     const data=await request({action:force?"refresh":"list"});
     if(!dialog.open)return;
     const changed=dirty();
     const previous=new Set(saved);
     const unsaved=new Set(picked);
     saved=new Set(data.selected);picked=new Set(saved);
     if(changed&&!data.enabled){
       for(const k of previous)if(!unsaved.has(k))picked.delete(k);
       for(const k of unsaved)if(!previous.has(k)&&data.nodes.some(n=>n.id===k&&n.selectable))picked.add(k);
       say("Liste actualisée. Vérifiez vos choix avant d’enregistrer.");
     }
     model=data;blocked=false;
     index=new Map(data.nodes.map(node=>[node.id,{...node,children:[]}]));
     roots=[];
     for(const node of index.values()){
       if(node.parent)index.get(node.parent).children.push(node);else roots.push(node);
       const chain=[node.label];
       for(let k=node.parent;k;k=index.get(k).parent){
         chain.unshift(index.get(k).label);if(picked.has(node.id))expanded.add(k);
       }
       node.full=chain.join(" / ");node.search=fold(node.full);
     }
     if(roots.length===1)expanded.add(roots[0].id);
     if(!picked.size)selectedOnly=false;
     if(data.enabled)say("L’import est actif. Arrêtez-le avant de changer de dossiers.");
   }catch(e){
     blocked=true;
     say(e.code?e.message:"Connexion à DocPilot interrompue. Cliquez sur Actualiser.",true);
     if(!model)tree.replaceChildren(el("p","ol-empty","Les dossiers ne sont pas disponibles pour le moment."));
   }finally{
     pending=false;tree.removeAttribute("aria-busy");
     $("[data-count]").textContent=model?plural(roots.length,"boîte","boîtes")+" · "+plural(model.nodes.filter(n=>n.selectable).length,"dossier","dossiers"):"Outlook";
     render();if(reloadAfter){reloadAfter=false;load(false);}
   }
 }
 save.onclick=async()=>{
   if(save.disabled)return;
   writing=pending=true;say("Enregistrement…");sync();
   try{
     const result=await request({action:"save",version:model.version,selected:[...picked]});
     saved=new Set(picked);model.version=result.version;
     say("Sélection enregistrée sur ce PC. L’import reste désactivé.");dpOlChanged();
   }catch(e){blocked=true;say(e.code?e.message:"Enregistrement non confirmé. Actualisez pour vérifier.",true);}
   finally{writing=pending=false;sync();}
 };
 input.oninput=()=>{tree.scrollTop=0;folded.clear();render();};
 refresh.onclick=()=>load(true);
 only.onclick=()=>{selectedOnly=!selectedOnly;input.value="";folded.clear();tree.scrollTop=0;render();};
 dialog.querySelectorAll("[data-close]").forEach(b=>b.onclick=()=>dialog.close());
 dialog.oncancel=e=>{if(writing)e.preventDefault();};
 dialog.onkeydown=e=>{
   if(e.key!=="Escape")return;
   e.preventDefault();e.stopPropagation();
   if(writing)return;
   if(input.value&&$(".ol-pane").hidden===false){input.value="";input.oninput();}
   else dialog.close();
 };
 dialog.onclose=()=>dialog.remove();
 const selectPane=dpOutlookPlanning({dialog,$,el,request,docs,onOutlookDoc,dirty,locked:()=>writing,
   reload:()=>{if(pending)reloadAfter=true;else load(false);},loaded:()=>!!model||pending,
   lock:value=>{writing=value;sync();}});
 let reloadAfter=false;
 dialog.showModal();selectPane(tab);
}
