"use strict";
const {chromium}=require("playwright-core");
const {execFileSync}=require("node:child_process");
const fs=require("node:fs"), assert=require("node:assert/strict");

const [, , script, archive] = process.argv;
const bundle=fs.readFileSync(script,"utf8");
const {html,css,version}=JSON.parse(execFileSync(process.platform==="win32"?"python":"python3",["-B","-c",`
import json,sys,zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    assert z.read("web/assets/index-CEFd-v_U.support-beta43.js")==open(sys.argv[2],"rb").read()
    print(json.dumps(dict(version=json.loads(z.read("version.json"))["version"],
                          css=z.read("web/assets/index-WlkB-kjt.css").decode("utf-8-sig"),
                          html=z.read("web/index.html").decode("utf-8-sig"))))
`,archive,script],{encoding:"utf8"}));
assert.equal(version,"v0.1.0-beta.43");
const assets=new Map([["index.html",html],["assets/index-WlkB-kjt.css",css],
  ["assets/index-CEFd-v_U.support-beta43.js",bundle]]);

async function exercise(browser,width,height,scenario){
  const ctx=await browser.newContext({offline:true,serviceWorkers:"block",viewport:{width,height}});
  const page=await ctx.newPage(),errors=[],calls=[],leaks=[];
  const marker="RAPPORT_LOCAL_TEST_43";
  const root="SynologyDrive/Société fictive/Fournisseurs-Créanciers";
  const workspace=()=>({ready,configured:true,mode:"Synology Drive",root,synology:true,
    message:ready?"Dossier vérifié":"Dossier indisponible",choices:[]});
  let ready=scenario==="ready",unavailable=scenario==="unavailable";
  const report=()=>marker+"\n"+root+"\n"+(ready?"accessible":"à vérifier")+"\n<em>texte brut</em>";
  try{
    page.setDefaultTimeout(8000);
    page.on("pageerror",e=>errors.push(e.message));
    await page.addInitScript(deny=>{
      window.written=[];
      Object.defineProperty(navigator,"clipboard",{value:{writeText:async value=>{
        if(deny)throw Error("denied");
        window.written.push(value);
      }}});
    },scenario==="blocked");
    await ctx.route("**/*",async route=>{
      const req=route.request(),url=new URL(req.url());
      if(req.url().includes(marker)||req.postData()?.includes(marker))leaks.push(url.pathname);
      if(url.host!=="docpilot.invalid")return route.abort();
      const name=url.pathname.slice(1)||"index.html";
      if(assets.has(name))return route.fulfill({body:assets.get(name),contentType:name.endsWith(".js")?"text/javascript":name.endsWith(".css")?"text/css":"text/html;charset=utf-8"});
      const path=url.pathname.replace("/api/v1/","");
      if(!url.pathname.includes("/api/v1/"))return route.fulfill({status:204});
      let r={};
      if(path==="sync/status")r={client:{message:"Connecté",label:"Synology Drive"},files:[]};
      else if(path==="processing")r={jobs:[]};
      else if(path==="documents"||path==="audit")r=[];
      else if(path==="settings")r={storage_dry_run:false,auto_classify_enabled:false};
      else if(path.includes("update"))r={required:false,status:"current",current:version,latest:version,available:false};
      else if(path==="workspace")r=workspace();
      else if(path==="workspace/diagnostic"){
        calls.push(req.method()+" diagnostic");
        if(unavailable)return route.fulfill({status:503,json:{detail:"indisponible"}});
        r={ready,title:ready?"NAS accessible":"Classement en attente",report:report(),
           message:ready?"Le dossier est accessible.":"Vérifiez la connexion dans Synology Drive Client."};
      }else if(path==="workspace/check"){
        calls.push(req.method()+" check");ready=true;unavailable=false;r=workspace();
      }else if(path==="local-filing/status")r={interrupted:false,configured:true,pending:[],available:true};
      else if(/history|logs|companies|folders|inbox|creditors|legal-entities/.test(path))r=[];
      await route.fulfill({json:r});
    });
    await page.goto("https://docpilot.invalid/");
    const home=page.locator(".wine-stats");
    await home.getByRole("button",{name:"Diagnostic NAS"}).waitFor();
    assert.deepEqual(calls,[]);
    if(ready){
      await home.getByRole("button",{name:"Diagnostic NAS"}).click();
      await home.getByText("NAS accessible",{exact:true}).waitFor();
      await home.getByRole("button",{name:"Fermer",exact:true}).click();
      await home.locator("#dp-nas43-panel").waitFor({state:"hidden"});
      assert.deepEqual(calls.splice(0),["GET diagnostic"]);
    }
    await page.locator(".wine-stats .wine-stat").first().click();
    const gate=page.locator(".pilot-workspace-gate");
    const panel=page.locator("#dp-nas43-panel");
    const button=name=>page.getByRole("button",{name,exact:true});
    await gate.getByText(ready?/Dossier vérifié/:/Dossier indisponible/).waitFor({state:"attached"});
    if(ready)assert.equal(await gate.evaluate(el=>el.matches("details:not([open])")),true);
    assert(await button("Diagnostic NAS").isVisible());
    assert.deepEqual(calls,[]);
    await button("Diagnostic NAS").click();
    if(unavailable){
      await panel.getByText(/Diagnostic indisponible/).waitFor();
      assert.equal(await button("Copier le rapport").count(),0);
    }else{
      await panel.getByText(ready?"NAS accessible":"Classement en attente",{exact:true}).waitFor();
      assert.equal(await panel.locator("details").evaluate(el=>el.open),false);
      assert.deepEqual(await page.evaluate(()=>window.written),[]);
      await button("Copier le rapport").click();
      if(scenario==="blocked"){
        await panel.getByText(/Ctrl\+C/).waitFor();
        assert.equal(await page.evaluate(()=>window.getSelection().toString()),report());
        assert.equal(await panel.locator("pre em").count(),0);
      }else{
        await panel.getByText("Rapport copié.",{exact:true}).waitFor();
        assert.deepEqual(await page.evaluate(()=>window.written),[report()]);
      }
    }
    assert.deepEqual(calls,["GET diagnostic"]);
    assert.equal(await button("Relancer la détection").count(),1);
    const checked=page.waitForResponse(response=>response.url().endsWith("/api/v1/workspace/check"));
    await button("Relancer la détection").click();
    await checked;
    await panel.getByText("NAS accessible",{exact:true}).waitFor();
    await page.waitForFunction(()=>document.querySelector(".pilot-workspace-gate.ready"));
    assert.deepEqual(calls,["GET diagnostic","POST check","GET diagnostic"]);
    assert.equal(await panel.locator("pre").textContent(),report());
    assert.equal(await panel.evaluate(el=>el.scrollWidth<=el.clientWidth+1),true);
    await button("Fermer").click();
    await panel.waitFor({state:"hidden"});
    assert.equal(await panel.locator("pre").count(),0);
    assert(await button("Diagnostic NAS").isVisible());
    await gate.locator("summary").first().click();
    await button("Relancer la détection").waitFor();
    assert.equal(await page.evaluate(key=>JSON.stringify(localStorage).includes(key),marker),false);
    assert.deepEqual(leaks,[]);assert.deepEqual(errors,[]);
    console.log("PASS",width,height,scenario,"NAS diagnosis, local report, recheck and workspace");
  }catch(error){
    console.error(errors,calls,(await page.locator("body").innerText()).slice(-900));
    throw error;
  }finally{await ctx.close()}
}
(async()=>{
  const options={headless:true,args:["--disable-background-networking","--disable-sync","--no-first-run"]};
  const browser=await chromium.launch({...options,channel:"chrome"}).catch(e=>{
    if(process.platform!=="win32")throw e;
    return chromium.launch({...options,channel:"msedge"});
  });
  try{
    await exercise(browser,1366,768,"ready");
    await exercise(browser,1024,600,"blocked");
    await exercise(browser,480,720,"unavailable");
  }finally{await browser.close()}
})().catch(e=>{console.error(e);process.exitCode=1});
