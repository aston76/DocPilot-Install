// Exercise the complete packaged app with an isolated profile and an in-memory API.
"use strict";
const assert=require("node:assert/strict");

module.exports=async function testFilingApp(browser,{html,css,bundle,version}){
  const assets=new Map([["index.html",html],["assets/index-WlkB-kjt.css",css],
    ["assets/index-CEFd-v_U.support-beta39.js",bundle]]);
  assert.equal(version,"v0.1.0-beta.39");
  let docs=[],blocked=false;
  let invoice={
    id:81,naming_choices:[],source_format:"pdf",pdf_size:14004,
    created_at:"2026-12-14T08:10:12",updated_at:"2026-12-14T08:10:12",
    original_filename:"Facture fictive 2026.pdf",status:"TO_VALIDATE",
    legal_entity_name:"Fournisseur fictif",creditor_name:"ViniWine Sàrl",legal_entity_id:1,creditor_id:2,
    invoice_date:"2026-12-14",year:2026,currency:"CHF",amount_minor:1234,
    proposed_filename:"Facture fictive 2026.pdf",proposed_path:"Factures/Fournisseur fictif/2026",
    confidence:{archive:{detail:JSON.stringify({document_type:"invoice"})},
      archive_duplicate:{detail:JSON.stringify({matches:[],verification_complete:true,scan_complete:true})}}
  };
  const ctx=await browser.newContext({offline:true,serviceWorkers:"block",viewport:{width:1280,height:640}});
  const errors=[],requests=[];
  const page=await ctx.newPage();
  const writes=()=>requests.filter(x=>x==="POST documents/81/validate").length;
  try {
    await ctx.route("**/*",async route=>{
      const req=route.request(),url=new URL(req.url());
      if(url.host!=="docpilot.invalid")return route.abort();
      const name=url.pathname.slice(1)||"index.html";
      if(assets.has(name))return route.fulfill({body:assets.get(name),contentType:name.endsWith(".js")?"text/javascript":name.endsWith(".css")?"text/css":"text/html;charset=utf-8"});
      const path=url.pathname.replace("/api/v1/","");
      if(!url.pathname.includes("/api/v1/"))return route.fulfill({status:204});
      requests.push(req.method()+" "+path);
      let r={};
      if(path==="sync/status")r={client:{message:"Connecté",label:"Synology Drive"},files:[]};
      else if(path==="processing")r={jobs:[]};
      else if(path==="audit")r=[];
      else if(path==="documents/81/quick-filing"&&req.method()==="GET")r={ready:false};
      else if(path==="documents")r=docs;
      else if(path==="documents/upload"){docs=[invoice];r=invoice}
      else if(path==="documents/81")r=invoice;
      else if(path==="documents/81/validate"||path.endsWith("quick-filing")){
        r={...invoice,status:"FILED",dry_run:false,integrity_verified:true,final_path:invoice.proposed_path+"/"+invoice.proposed_filename};docs=[r];invoice=r;
        // Store successfully but lose the response. Rechecking must never file twice.
        return route.abort("connectionfailed");
      }
      else if(path==="settings")r={storage_dry_run:false,auto_classify_enabled:false};
      else if(path.includes("update"))r={required:false,status:"current",current:version,latest:version,available:false};
      else if(path==="workspace"||path==="workspace/check")r={ready:true,configured:true,mode:"Synology Drive",synology:true};
      else if(path==="local-filing/status")r={interrupted:blocked,configured:true,pending:[],available:true};
      else if(path==="legal-entities")r=[{id:1,active:true,name:"Fournisseur fictif"}];
      else if(path==="creditors")r=[{id:2,active:true,name:"ViniWine Sàrl"}];
      else if(/history|logs|companies|folders|documents\/81\/|inbox/.test(path))r=[];
      await route.fulfill({json:r});
    });
    page.setDefaultTimeout(7000);
    page.on("pageerror",e=>errors.push(e.message));
    const ready=page.waitForResponse(r=>r.url().endsWith("/api/v1/documents"));
    await page.goto("https://docpilot.invalid/");
    await ready;
    const panel=page.locator("dialog.dp-flow39[open]");
    const action=panel.locator("[data-dp-filing-action]");
    const submit=page.getByRole("button",{name:"Valider et classer",exact:true});
    await page.evaluate(()=>{
      const dt=new DataTransfer();
      dt.items.add(new File(["%PDF-1.4\nTest\n%%EOF"],"Facture fictive 2026.pdf",{type:"application/pdf"}));
      window.dispatchEvent(new DragEvent("drop",{cancelable:true,bubbles:true,dataTransfer:dt}));
    });
    await panel.getByText(/Vérifiez la proposition/).waitFor();
    await action.click();
    await panel.waitFor({state:"hidden"});
    await submit.waitFor();
    blocked=true;
    await submit.click();
    await panel.getByText("Vérifier à nouveau",{exact:true}).waitFor();
    assert.match(await panel.innerText(),/Étape 3 sur 5/);
    assert.equal(writes(),0);
    blocked=false;
    const check=page.waitForResponse(r=>r.url().endsWith("/api/v1/documents/81"));
    await action.click();
    await check;
    await panel.waitFor({state:"hidden"});
    assert.equal(writes(),0);
    await submit.click();
    await panel.getByText("Vérifier le résultat",{exact:true}).waitFor();
    assert.match(await panel.innerText(),/Étape 5 sur 5/);
    assert.equal(writes(),1);
    await action.click();
    await panel.waitFor({state:"hidden"});
    await page.getByText(/Intégrité contrôlée au classement/).waitFor();
    const summary=await page.locator(".pilot-detail").innerText();
    assert.doesNotMatch(summary,/traitement n.a pas abouti|reste à vérifier|classement n.est pas confirmé|Signaler · Aide/i);
    assert.equal(writes(),1);
    assert.deepEqual(errors,[]);
    console.log("PASS: complete filing UI, lost folder, reconnect, lost response, one write, no stale error.");
  } finally {await ctx.close()}
};
