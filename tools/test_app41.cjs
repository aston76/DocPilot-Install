"use strict";
const {chromium}=require("playwright-core");
const {execFileSync}=require("node:child_process");
const fs=require("node:fs"), assert=require("node:assert/strict");

const [, , script, archive] = process.argv;
const bundle=fs.readFileSync(script,"utf8");
const {html,css,version}=JSON.parse(execFileSync(process.platform==="win32"?"python":"python3",["-B","-c",`
import json,sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.read("web/assets/index-CEFd-v_U.support-beta41.js")==open(sys.argv[2],"rb").read()
    print(json.dumps(dict(version=json.loads(z.read("version.json"))["version"],
                          css=z.read("web/assets/index-WlkB-kjt.css").decode("utf-8-sig"),
                          html=z.read("web/index.html").decode("utf-8-sig"))))
`,archive,script],{encoding:"utf8"}));
assert.equal(version,"v0.1.0-beta.41");
const assets=new Map([["index.html",html],["assets/index-WlkB-kjt.css",css],
  ["assets/index-CEFd-v_U.support-beta41.js",bundle]]);

async function exercise(browser,width,height,scenario){
  const ctx=await browser.newContext({offline:true,serviceWorkers:"block",viewport:{width,height}});
  const page=await ctx.newPage(),errors=[],moves=[],unexpected=[];
  const oldFolder="Factures/Fournisseur fictif/2025",next="Factures/Fournisseur fictif/2026";
  const filename="Facture fictive.pdf",current=oldFolder+"/"+filename;
  const replacement="Facture corrigée.pdf",target=next+"/"+replacement;
  const original={
    id:31,status:"FILED",dry_run:false,integrity_verified:true,source_format:"pdf",pdf_size:1234,
    created_at:"2026-11-09T08:10:12",updated_at:"2026-11-09T08:10:12",
    original_filename:"Courriel.pdf",proposed_path:oldFolder,proposed_filename:filename,
    final_filename:filename,final_path:current,legal_entity_id:1,creditor_id:2,
    legal_entity_name:"Fournisseur fictif",creditor_name:"Société de test",invoice_date:"2026-11-09",
    year:2026,currency:"CHF",amount_minor:2300,confidence:{archive_duplicate:{detail:'{"matches":[],"verification_complete":true}'}}
  };
  const duplicate={...original,id:81,status:"DUPLICATE",error_message:"Doublon du document #31",
    final_path:null,final_filename:null,integrity_verified:false};
  let docs=[],refreshed=false,originalReads=0,mode=scenario,reads=0;
  try{
    page.setDefaultTimeout(9000);
    page.on("pageerror",e=>errors.push(e.message));
    await ctx.route("**/*",async route=>{
      const req=route.request(),url=new URL(req.url());
      if(url.host!=="docpilot.invalid")return route.abort();
      const name=url.pathname.slice(1)||"index.html";
      if(assets.has(name))return route.fulfill({body:assets.get(name),contentType:name.endsWith(".js")?"text/javascript":name.endsWith(".css")?"text/css":"text/html;charset=utf-8"});
      const path=url.pathname.replace("/api/v1/","");
      if(!url.pathname.includes("/api/v1/"))return route.fulfill({status:204});
      let r={};
      if(path==="sync/status")r={client:{message:"Connecté",label:"Synology Drive"},files:[]};
      else if(path==="processing")r={jobs:[]};
      else if(path==="audit")r=[];
      else if(path==="documents"){r=docs;if(original.final_path===target)refreshed=true}
      else if(path==="documents/upload"){docs=[duplicate,original];r=duplicate}
      else if(/^documents\/(31|81)\/relocation$/.test(path)){
        const originalId=path.startsWith("documents/31/")?null:31;
        if(req.method()==="GET"){
          if(mode==="failure")return route.abort();
          reads++;
          if(url.search)unexpected.push("GET "+url.search);
          r={allowed:mode!=="multiple",reason:"",original_id:originalId,token:"token-"+reads,
            current_paths:mode==="multiple"?[current,target]:[current],folder:oldFolder,filename,
            folders:[oldFolder,next,"Factures/Société fictive/2024",...(reads>2?["Factures/Fournisseur fictif/2027"]:[])]};
        }else if(req.method()==="POST"){
          const body=req.postDataJSON();moves.push({path,...body});
          if(mode==="conflict")return route.fulfill({status:409,json:{detail:"Ce nom existe déjà."}});
          if(mode==="uncertain")return route.fulfill({json:{verified:false}});
          await new Promise(resolve=>setTimeout(resolve,500));
          original.final_path=target;original.final_filename=replacement;
          r={verified:true,from_path:current,to_path:target,original_id:originalId};
        }else unexpected.push(req.method()+" "+path);
      }else if(path.startsWith("documents/")&&req.method()!=="GET")unexpected.push(req.method()+" "+path);
      else if(path==="documents/31"){originalReads++;r=original}
      else if(path==="documents/81")r=duplicate;
      else if(path.endsWith("quick-filing"))r={ready:false};
      else if(path==="settings")r={storage_dry_run:false,auto_classify_enabled:false};
      else if(path.includes("update"))r={required:false,status:"current",current:version,latest:version,available:false};
      else if(path==="workspace")r={ready:true,configured:true,mode:"Synology Drive",synology:true};
      else if(path==="local-filing/status")r={interrupted:false,configured:true,pending:[],available:true};
      else if(path==="legal-entities")r=[{id:1,active:true,name:original.legal_entity_name}];
      else if(path==="creditors")r=[{id:2,active:true,name:original.creditor_name}];
      else if(/history|logs|companies|folders|documents\/|inbox/.test(path))r=[];
      await route.fulfill({json:r});
    });
    const ready=page.waitForResponse(r=>r.url().endsWith("/api/v1/documents"));
    await page.goto("https://docpilot.invalid/");
    await ready;
    const panel=page.locator("dialog.dp-flow39[open]");
    const action=name=>page.locator('[data-dp-relocate="'+name+'"]');
    const title=text=>panel.getByText(text,{exact:true}).waitFor();
    const folder=panel.locator("#dp-relocate41-folder"),name=panel.locator("#dp-relocate41-name");
    const waitPath=expected=>page.waitForFunction(text=>document.querySelector(".dp-relocate41-target")?.textContent===text,expected);
    await page.evaluate(filename=>{
      const dt=new DataTransfer();
      dt.items.add(new File(["%PDF-1.4\nTest\n%%EOF"],filename,{type:"application/pdf"}));
      window.dispatchEvent(new DragEvent("drop",{cancelable:true,bubbles:true,dataTransfer:dt}));
    },duplicate.original_filename);
    await title("Doublon détecté");
    if(scenario==="multiple"){
      await panel.getByText(/Plusieurs copies existent/).waitFor();
      assert.equal(await panel.locator(".dp-relocate41-current").count(),2);
      assert.equal(await action("preview").count(),0);
      assert(await panel.evaluate(e=>e.scrollWidth<=e.clientWidth+1));
      await action("keep").click();await panel.waitFor({state:"hidden"});
      assert.equal(moves.length,0);
    }else if(scenario==="failure"){
      await panel.getByText(/Vérifiez la connexion/).waitFor();
      assert.equal(await action("preview").count(),0);
      await action("original").click();
      await page.locator('[data-flow-document="31"]').waitFor();
      mode="conflict";
      await action("open").click();
      await title("Reclasser le document");
      await name.fill(replacement);await action("preview").click();await action("confirm").click();
      await title("Ce nom existe déjà.");
      assert.equal(moves.length,1);
      assert.equal(await action("confirm").count(),0);
      mode="uncertain";
      await action("refresh").click();
      await name.fill(replacement);await action("preview").click();await action("confirm").click();
      await panel.getByText(/déplacement n’est pas confirmé/).waitFor();
      await title("Emplacement initial");await title("Destination demandée");
      await waitPath(oldFolder+"/"+replacement);
      assert.equal(await action("confirm").count(),0);
      assert.equal(moves.length,2);
      await action("keep").click();
      await panel.waitFor({state:"hidden"});
      assert.equal(original.final_path,current);
      // A new user request may inspect the current file and start a fresh move.
      mode="original";
      await action("open").click();
      await waitPath(current);
      await folder.selectOption(next);
      await name.fill(replacement);
      await waitPath(target);
      await action("preview").click();await action("confirm").click();
      await title("Document déplacé");
      assert.equal(moves.length,3);
      assert.equal(moves[2].path,"documents/31/relocation");
      await panel.getByRole("button",{name:"Terminer",exact:true}).click();
      await page.locator(".pilot-detail-title h1").getByText(replacement,{exact:true}).waitFor();
      assert(originalReads>=2&&refreshed);
    }else{
      await waitPath(current);
      assert.equal(await panel.locator(".dp-relocate41-current").textContent(),current);
      assert(await action("preview").isDisabled());
      await action("document").click();
      await page.locator('[data-flow-document="81"]').waitFor();
      await action("open").click();
      await title("Doublon détecté");
      await waitPath(current);
      const search=panel.locator("#dp-relocate41-filter");
      await search.fill("INCONNU");assert(await action("preview").isDisabled());
      await search.fill("SOCIETE 2024");
      assert.equal(await folder.locator("option").count(),2);
      assert.equal(await folder.locator("option").last().innerText(),"Factures/Société fictive/2024");
      await search.fill("");
      assert.equal(reads,2);
      await folder.selectOption(oldFolder);
      await waitPath(current);
      await name.fill("../Facture.pdf");assert(await action("preview").isDisabled());
      await name.fill("Facture.xlsx");assert(await action("preview").isDisabled());
      await name.fill("Proposition.pdf");
      await action("preview").click();await action("confirm").waitFor();
      await name.fill(replacement);await action("preview").waitFor();
      await action("preview").click();await action("confirm").waitFor();
      await folder.selectOption(next);await waitPath(target);
      assert.equal(await action("confirm").count(),0);
      await action("preview").click();await action("confirm").waitFor();
      await search.fill("2026");
      await page.waitForFunction(()=>document.querySelector("#dp-relocate41-folder")?.options.length===2);
      await waitPath(target);
      assert.equal(await action("confirm").count(),0);
      assert.equal(reads,2);
      await action("preview").click();await action("confirm").waitFor();
      await action("refresh").click();
      await action("preview").waitFor();await waitPath(target);
      assert.equal(reads,3);assert.equal(await action("confirm").count(),0);
      await search.fill("");
      assert.equal(await folder.locator("option").last().innerText(),"Factures/Fournisseur fictif/2027");
      await search.fill("2026");
      await action("preview").dblclick();await action("confirm").waitFor();
      await page.waitForFunction(()=>document.querySelector('[data-dp-relocate="confirm"]')?.disabled===false);
      assert.equal(moves.length,0);
      assert(await panel.evaluate(e=>e.scrollWidth<=e.clientWidth+1));
      if(process.env.DOCPILOT_RELOCATION_PREVIEW)await page.screenshot({path:process.env.DOCPILOT_RELOCATION_PREVIEW,animations:"disabled"});
      await action("confirm").evaluate(btn=>{btn.click();btn.click()});
      await panel.getByText(/Déplacement en cours/).waitFor();
      await page.keyboard.press("Escape");
      await title("Document déplacé");
      assert.deepEqual(moves,[{path:"documents/81/relocation",confirmed:true,token:"token-3",folder:next,filename:replacement}]);
      await panel.getByRole("button",{name:"Ouvrir l’original"}).click();
      await page.locator('[data-flow-document="31"]').waitFor();
      await page.locator(".pilot-detail-title h1").getByText(replacement,{exact:true}).waitFor();
      assert(originalReads>0&&refreshed);
    }
    assert.deepEqual(unexpected,[]);
    assert.deepEqual(errors,[]);
    console.log("PASS",width,height,scenario,"verified duplicate relocation.");
  }catch(e){
    console.error(errors,unexpected,moves,(await page.locator("body").innerText()).slice(-1200));
    throw e;
  }finally{await ctx.close()}
}
(async()=>{
  const options={headless:true,args:["--disable-background-networking","--disable-sync","--no-first-run"]};
  const browser=await chromium.launch({...options,channel:"chrome"}).catch(e=>{
    if(process.platform!=="win32")throw e;
    return chromium.launch({...options,channel:"msedge"});
  });
  try{
    await exercise(browser,1366,768,"move");
    await exercise(browser,1024,600,"failure");
    await exercise(browser,480,720,"multiple");
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
