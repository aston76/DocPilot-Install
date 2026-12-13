"use strict";
const {chromium}=require("playwright-core");
const {execFileSync}=require("node:child_process");
const fs=require("node:fs"), assert=require("node:assert/strict");

const [, , script, archive] = process.argv;
const bundle=fs.readFileSync(script,"utf8");
const {html,css,version}=JSON.parse(execFileSync(process.platform==="win32"?"python":"python3",["-B","-c",`
import json,sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.read("web/assets/index-CEFd-v_U.support-beta40.js")==open(sys.argv[2],"rb").read()
    print(json.dumps(dict(version=json.loads(z.read("version.json"))["version"],
                          css=z.read("web/assets/index-WlkB-kjt.css").decode("utf-8-sig"),
                          html=z.read("web/index.html").decode("utf-8-sig"))))
`,archive,script],{encoding:"utf8"}));
assert.equal(version,"v0.1.0-beta.40");
const assets=new Map([["index.html",html],["assets/index-WlkB-kjt.css",css],
  ["assets/index-CEFd-v_U.support-beta40.js",bundle]]);

async function exercise(browser,width,height,conflict){
  const ctx=await browser.newContext({offline:true,serviceWorkers:"block",viewport:{width,height}});
  const page=await ctx.newPage(),errors=[],edits=[],answers=[];
  let count=0,docs=[];
  const proposed="Fournisseur fictif - Liste de prix - 09.11.2026.pdf";
  const doc={
    id:81,naming_choices:[],source_format:"pdf",pdf_size:1240,
    created_at:"2026-11-09T08:10:12",updated_at:"2026-11-09T08:10:12",
    original_filename:"RS Nr. 1234567 vom 10.11.2026.pdf",status:"TO_VALIDATE",
    legal_entity_name:"Fournisseur fictif",creditor_name:"ViniWine Sàrl",legal_entity_id:1,creditor_id:2,
    invoice_date:"2026-11-09",year:2026,currency:null,amount_minor:null,
    automatic_filename:proposed,proposed_filename:proposed,proposed_path:"Tarifs-Liste de prix fournisseurs/Fournisseur fictif",
    confidence:{archive:{detail:JSON.stringify({document_type:"price_list"})},
      archive_duplicate:{detail:JSON.stringify({matches:[],verification_complete:true,scan_complete:true})}}
  };
  if(conflict)doc.confidence.naming_review={detail:"Le contenu indique une facture. Vérifiez le type."};
  try{
    page.setDefaultTimeout(7000);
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
      else if(path==="documents/81/quick-filing"&&req.method()==="GET")r={ready:false};
      else if(path==="documents")r=docs;
      else if(path==="documents/upload"){docs=[doc];r=doc}
      else if(path==="documents/81/archive"){
        const body=req.postDataJSON();answers.push(body);
        if(body.confirm_type)delete doc.confidence.naming_review;
        r=doc;
      }else if(path==="documents/81"){
        if(req.method()==="PUT"){
          const body=req.postDataJSON();edits.push(body);
          if(Object.hasOwn(body,"proposed_filename"))doc.proposed_filename=body.proposed_filename||proposed;
        }
        r=doc;
      }else if(path==="documents/81/validate"||path.endsWith("quick-filing")){
        count++;r={...doc,status:"FILED",dry_run:false,integrity_verified:true,final_path:doc.proposed_path+"/"+doc.proposed_filename};docs=[r];
      }
      else if(path==="settings")r={storage_dry_run:false,auto_classify_enabled:false};
      else if(path.includes("update"))r={required:false,status:"current",current:version,latest:version,available:false};
      else if(path==="workspace")r={ready:true,configured:true,mode:"Synology Drive",synology:true};
      else if(path==="local-filing/status")r={interrupted:false,configured:true,pending:[],available:true};
      else if(path==="legal-entities")r=[{id:1,active:true,name:"Fournisseur fictif"}];
      else if(path==="creditors")r=[{id:2,active:true,name:"ViniWine Sàrl"}];
      else if(/history|logs|companies|folders|documents\/81\/|inbox/.test(path))r=[];
      await route.fulfill({json:r});
    });
    const ready=page.waitForResponse(r=>r.url().endsWith("/api/v1/documents"));
    await page.goto("https://docpilot.invalid/");
    await ready;
    const panel=page.locator("dialog.dp-flow39[open]");
    const btn=name=>page.getByRole("button",{name,exact:true}).first();
    const preview=expected=>page.waitForFunction(name=>document.querySelector(".dp-name40-preview")?.innerText===name,expected);
    const box=page.locator(".dp-name40-preview"), submit=btn("Valider et classer");
    await page.evaluate(name=>{
      const dt=new DataTransfer();
      dt.items.add(new File(["%PDF-1.4\nTest\n%%EOF"],name,{type:"application/pdf"}));
      window.dispatchEvent(new DragEvent("drop",{cancelable:true,bubbles:true,dataTransfer:dt}));
    },doc.original_filename);
    await panel.locator("[data-dp-filing-action]").click();
    await panel.waitFor({state:"hidden"});await box.waitFor();
    assert.equal(await box.innerText(),proposed);
    assert.equal(await page.locator("#dp-name40-kind").inputValue(),"price_list");
    assert.equal(await page.locator(".dp-name40").evaluate(e=>e.scrollWidth<=e.clientWidth+1),true);
    assert(await btn("Réanalyser le contenu").isVisible());
    if(process.env.DOCPILOT_NAMING_PREVIEW && width===1366){
      await page.locator(".dp-name40").screenshot({path:process.env.DOCPILOT_NAMING_PREVIEW,animations:"disabled"});
    }
    if(conflict){
      assert(await submit.isDisabled());
      await btn("Confirmer ce type").click();
      await page.getByText("Type confirmé pour ce classement.",{exact:true}).waitFor();
    }
    await btn("Garder le nom d’origine").click();
    await preview(doc.original_filename);
    await btn("Renommer").click();
    const input=page.locator("#pilot-custom-filename");
    await input.fill("../x");
    assert(await submit.isDisabled());
    await input.fill("Catalogue local");
    await preview("Catalogue local.pdf");
    if(!conflict){await btn("Nom automatique").click();await preview(proposed)}
    assert.equal(count,0);
    await submit.click();
    await panel.getByText("Document classé",{exact:true}).waitFor();
    assert.equal(count,1);
    assert.equal(edits[0].proposed_filename,conflict?"Catalogue local.pdf":null);
    assert.equal(answers[0].confirm_type,conflict?true:undefined);
    assert.deepEqual(errors,[]);
    console.log("PASS",width,height,"mail attachment, rename, original, automatic, type review, one write.");
  }catch(e){
    console.error(errors,(await page.locator("body").innerText()).slice(-850));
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
    await exercise(browser,1366,768,true);
    await exercise(browser,1024,600,false);
    await exercise(browser,480,720,true);
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
