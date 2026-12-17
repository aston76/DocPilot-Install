const fs=require('node:fs'),path=require('node:path'),assert=require('node:assert/strict');
const {chromium}=require(process.env.USERPROFILE+'/.cache/codex-runtimes/codex-primary-runtime/dependencies/node/node_modules/playwright-core');
const web=process.env.LOCALAPPDATA+'/Programs/DocPilot/web/';
const css=fs.readFileSync(web+'assets/index-WlkB-kjt.css','utf8');
const js=fs.readFileSync(__dirname+'/interface.mjs','utf8');
const html=fs.readFileSync(web+'index.html','utf8').replace(/\/assets\/fiche-[^"]+\.js/,'/test.js');
const nodes=[];
function node(id,parent,label){nodes.push({id,parent,label,selectable:!!parent});}
for(let i=1;i<=8;i++){
  node('b'+i,null,['','Administration','Comptabilité','Magasin','Expédition','Boutique','Achat','Logistique','Vente'][i]+'@exemple.ch');
  node('r'+i,'b'+i,'Boîte de réception');node('f'+i,'r'+i,'Factures');
  node('s'+i,'f'+i,'Suisse');node('a'+i,'b'+i,'Archives');
  node('e'+i,'b'+i,'Fournisseurs');node('d'+i,'e'+i,'Étiquettes');
}
node("x","e1","<b>confidentiel</b>");
async function run(browser,width,height){
 const ctx=await browser.newContext({offline:true,serviceWorkers:'block',viewport:{width,height}});
 const page=await ctx.newPage();page.setDefaultTimeout(4500);
 let active=false,plan={days:[1,2,3,4,5],times:["08:00","12:00","16:00"]};
 let selected=[],version=0,mode='',calls=0;const errors=[];
 page.on('pageerror',e=>errors.push(e.message));
 await ctx.route('**/*',async route=>{
  const req=route.request(),u=new URL(req.url());
  if(u.host!=='docpilot.invalid')return route.abort();
  if(u.pathname==='/')return route.fulfill({body:html,contentType:'text/html;charset=utf-8'});
  if(u.pathname==='/test.js')return route.fulfill({body:js,contentType:'text/javascript;charset=utf-8'});
  if(u.pathname.endsWith('.css'))return route.fulfill({body:css,contentType:'text/css'});
  const k=u.pathname.replace('/api/v1/','');
  let r={};
  if(k==='outlook/sources'){
    const b=req.postDataJSON();
    if(b.action==='schedule'||b.action==='setSchedule'){
      if(b.action==='setSchedule'){
        if(!active&&b.enabled)assert.equal(b.confirm,true);
        active=b.enabled;plan=b.plan;version++;
      }
      return route.fulfill({json:{enabled:active,plan,ready:true,folders:selected.length,version:String(version),next:"21.12 à 08:00"}});
    }
    if(b.action==='history')return route.fulfill({json:{events:[{at:new Date().toISOString(),kind:'file',info:{file:'<img src=x>.pdf',issues:['amount']}},{at:new Date().toISOString(),kind:'finish',info:{}}]}});
    calls++;
    assert.equal(req.headers()['x-docpilot-outlook'],'picker');
    if(mode==='error')return route.fulfill({status:503,json:{detail:'Ouvrez Outlook classique.'}});
    if(b.action==='save'){
      if(mode==='conflict')return route.fulfill({status:409,json:{detail:'Actualisez la liste.'}});
      assert.equal(b.version,String(version));
      selected=b.selected;r={saved:selected.length,version:String(++version),enabled:false};
    }else r={selected,nodes,version:String(++version),enabled:false};
  }else if(k==='documents')r=[...Array.from({length:11},(_,i)=>({id:100+i,original_filename:'Outlook.pdf',final_filename:'Cave '+i+'.pdf',legal_entity_name:['Domaine des Éclats','Cave du Rhône','Vins de la Côte','Maison des Vignes','Château Doré'][i%5],creditor_name:i%2?'Société du Lac':'Le Cellier',received_at:new Date(2026,11,15-i).toISOString(),invoice_date:'2026-12-'+String(15-i).padStart(2,'0'),invoice_number:'FV-'+(1828+i),currency:i%2?'EUR':'CHF',amount_minor:118824+100*i,status:'FILED',confidence:{}})),{id:89,original_filename:'Montant-test.pdf',status:'TO_VALIDATE',received_at:new Date().toISOString(),confidence:{naming_review:{method:'verify_amount',detail:'Deux montants différents. Vérifiez le total.'}}}];
  else if(k==='audit'||k==='creditors'||k==='legal-entities'||k.includes('history'))r=[];
  else if(k==='sync/status')r={client:{message:'Connecté',label:'Synology Drive'},files:[]};
  else if(k==='processing')r={jobs:[]};
  else if(k==='settings')r={storage_dry_run:false,auto_classify_enabled:false};
  else if(k.includes('update'))r={required:false,status:'current',current:'v0.1.0-beta.48',available:false};
  else if(k==='workspace')r={ready:true,configured:true,mode:'Synology Drive',synology:true};
  else if(k==='local-filing/status')r={interrupted:false,configured:true,pending:[],available:true};
  else if(k.includes('upload')||k.includes('filing'))errors.push(k);
  await route.fulfill({json:r});
 });
 const loc=s=>page.locator('#dp-outlook '+s);
 async function open(){
   if(!await page.locator('#dp-open-outlook').isVisible()||width<800){
     const menu=page.locator('button[aria-label*="menu" i]:visible').first();
     if(await menu.count())await menu.click();
   }
   await page.locator('#dp-open-outlook').click();
   await page.locator('#dp-outlook[open]').waitFor();
 }
 try{
  await page.goto('https://docpilot.invalid/');
  await page.waitForSelector('#dp-open-outlook',{state:'attached'});
  const field=page.locator('#wine-search');
  await field.waitFor();
  await page.waitForSelector('#dp-ol-home .ol-off');
  await page.evaluate(()=>Promise.all(document.getAnimations().filter(a=>a.effect.getTiming().iterations!==Infinity).map(a=>a.finished.catch(()=>{}))));
  await page.screenshot({path:__dirname+'/home-'+width+'.png'});
  await page.keyboard.press('Control+k');await page.locator('.dp-hit').first().waitFor();
  assert.equal(await page.locator('.dp-hit').count(),5);
  await field.fill('eclats');await page.locator('.dp-hit').first().waitFor();
  assert.equal(await page.locator('.dp-hit').count(),3);
  await page.screenshot({path:__dirname+'/results-'+width+'.png'});
  assert.ok(await page.locator('.dp-flyout').evaluate(n=>n.getBoundingClientRect().right<=innerWidth&&n.scrollWidth<=n.clientWidth));
  for(const term of ["1'188.24","1188,24","1.188,24","1 188.24","FV1828","15/12/2026","eclats 1828","eclats 15.12.26"]){
    await field.fill(term);assert.equal(await page.locator('.dp-hit').count(),1,term);
  }
  await field.fill('aucun fournisseur');await page.locator('.dp-nohits').waitFor();
  await field.fill('eclats');await page.locator('.dp-narrow select').selectOption({label:'Société du Lac'});
  assert.equal(await page.locator('.dp-hit').count(),1);
  await page.locator('.dp-narrow select').selectOption({value:''});
  await field.press('ArrowDown');assert.equal(await page.locator('.dp-hit[aria-selected=true]').count(),1);
  await field.press('Escape');assert.equal(await field.inputValue(),'');await field.press('Escape');await page.locator('.dp-flyout').waitFor({state:'hidden'});
  assert.equal(calls,0);await open();
  await loc('.ol-root').first().waitFor();
  assert.equal(await loc('.ol-root').count(),8);
  await loc('.ol-box').first().click();
  await loc('.ol-row:not(.ol-root) .ol-toggle').first().click();
  await loc('input[type=checkbox]').nth(1).check();
  assert.equal(await loc('input:checked').count(),1);
  await page.locator('#dp-outlook').screenshot({path:__dirname+'/essai-'+width+'.png'});
  const search=loc('input[type=search]');
  await search.fill('comptabilite factures');
  await loc('input[type=checkbox]').nth(1).check();
  await loc('[data-only]').click();
  assert.equal(await loc('input:checked').count(),2);
  await loc('[data-save]').click();
  await loc('.ol-success').filter({hasText:'enregistrée'}).waitFor();
  assert.deepEqual(selected.sort(),['f1','f2']);
  await loc('input:checked').first().click();
  await loc('[data-save]').click();
  await loc('.ol-success').filter({hasText:'enregistrée'}).waitFor();
  assert.deepEqual(selected,['f2']);
  assert.ok(await page.locator('#dp-outlook').evaluate(d=>d.scrollWidth<=d.clientWidth&&d.scrollHeight<=d.clientHeight+2));
  await loc('footer [data-close]').click();await page.waitForSelector('#dp-outlook',{state:'detached'});
  await open();await loc('input:checked').waitFor();assert.equal(await loc('input:checked').count(),1);
  await loc('input:checked').uncheck();mode='conflict';await loc('[data-save]').click();await loc('.ol-error').waitFor();
  assert.deepEqual(selected,['f2']);
  mode='';await loc('[data-refresh]').click();await loc('.ol-success').filter({hasText:'actualisée'}).waitFor();
  await search.fill('confidentiel');assert.equal(await loc('.ol-tree b').count(),0);
  await page.keyboard.press('Escape');if(await page.locator('#dp-outlook').count())await page.keyboard.press('Escape');
  await page.waitForSelector('#dp-outlook',{state:'detached'});
  mode='error';await open();await loc('.ol-error').waitFor();mode='';await loc('[data-refresh]').click();await loc('input:checked').waitFor();
  await loc('[data-tab=schedule]').click();await loc('[data-preset="4"]').click();
  await loc('[data-day="6"]').click();
  await loc('.ol-times input').last().fill('08:00');
  await loc('[data-plan]').click();await loc('[data-feedback].ol-error').waitFor();
  await loc('.ol-times input').last().fill('17:45');
  await loc('[data-plan]').click();await loc('[data-feedback]').filter({hasText:'enregistrés'}).waitFor();
  assert.deepEqual(plan.times,["08:00","11:00","14:00","17:45"]);assert.equal(active,false);
  assert.equal(plan.days.length,6);
  await page.locator('#dp-outlook').screenshot({path:__dirname+'/horaires-'+width+'.png'});
  await loc('[data-tab=history]').click();await loc('.ol-issue').first().waitFor();assert.match(await loc('.ol-log').innerText(),/Deux montants/);await loc('[data-problems]').click();
  assert.match(await loc('.ol-log').innerText(),/total à payer/);assert.equal(await loc('.ol-log img').count(),0);
  await loc('header [data-close]').click();
  await page.locator('#dp-ol-home .ol-off').waitFor();
  const button=page.locator('#dp-ol-home .ol-main');
  const cancel=page.waitForEvent('dialog').then(d=>d.dismiss());await button.click();await cancel;assert.equal(active,false);
  page.once('dialog',d=>d.accept());await button.click();await page.locator('#dp-ol-home .ol-on').waitFor();
  await page.screenshot({path:__dirname+'/accueil-'+width+'.png'});
  assert.equal(active,true);await button.click();await page.locator('#dp-ol-home .ol-off').waitFor();assert.equal(active,false);
  await page.locator('#dp-ol-home button').first().click();
  await loc('header [data-close]').click();
  await field.fill("eclats");
  await field.press('Enter');
  await page.locator('.dp-query-summary').waitFor();assert.match(await page.locator('.dp-query-summary').innerText(),/^3 résultats/);
  await field.fill('Montant-test');
  await page.locator('.dp-hit').first().click();
  await page.locator('.dp-flyout').waitFor({state:'hidden'});
  await page.waitForSelector('#dp-outlook',{state:'detached'});
  await page.locator('#dp-ol-home').waitFor({state:'detached'});
  assert.deepEqual(errors,[]);console.log('OK',width,calls,'recherche instantanée, clavier, accents, société, dates, montants, liste et Outlook');
 }catch(e){console.log('errors',errors,(await page.locator('body').innerText()).slice(0,300));
   await page.screenshot({path:__dirname+'/error.png'});throw e;}
 finally{await ctx.close()}
}
(async()=>{let browser=await chromium.launch({executablePath:'C:/Program Files/Google/Chrome/Application/chrome.exe',headless:true});try{await run(browser,1360,880);await run(browser,390,750)}finally{await browser.close()}})().catch(err=>{console.error(err);process.exitCode=1})
