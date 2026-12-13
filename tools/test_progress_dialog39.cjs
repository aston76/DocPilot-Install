// Real React, controller and CSS. Only the fixture drives the flow, with no application API.
const assert = require("node:assert/strict");
const {execFileSync} = require("node:child_process");
const fs = require("node:fs");
const path = require("node:path");
const {chromium} = require("playwright-core");

const [, , scriptPath, packagePath] = process.argv;
const readText = file => fs.readFileSync(file, "utf8").replace(/\r\n/g,"\n");
const bundle = readText(scriptPath);
const load = name => readText(path.join(__dirname, name)).trim();
function section(start, end) {
  const i = bundle.indexOf(start), j = bundle.indexOf(end, i + start.length);
  assert(i >= 0 && j > i, "Missing bundled code at " + start);
  return bundle.slice(i, j);
}
const react = section("function Kc(e){", "async function V(e,t){");
const success = section("function filingSucceeded(", "function archiveDuplicateFound(");
const {version, css, html} = JSON.parse(execFileSync(process.platform === "win32" ? "python" : "python3", ["-B","-c",`
import sys, json, zipfile
with zipfile.ZipFile(sys.argv[1]) as z:
    sheets=[z.read(f).decode("utf-8-sig") for f in z.namelist() if f.startswith("web/assets/") and f.endswith(".css")]
    assert sheets
    print(json.dumps({"html":z.read("web/index.html").decode("utf-8-sig"),"version":json.loads(z.read("version.json"))["version"],"css":"\\n".join(sheets)}))
`,packagePath],{encoding:"utf8"}));
// For a released candidate use the entire injected block, including its style installation.
const packaged = bundle.includes("const dpFlowStyle39=");
assert(packaged || version==="v0.1.0-beta.38", "Progress controller absent from the packaged application");
const feature = packaged ? section("const dpFlowStyle39=", "const docPilotActionGate =")
  : load("filing_flow39.js")+"\n"+load("filing_progress39.js");
const styles = packaged ? "" : load("filing_progress39.css");
const fixture = `
const invoice={id:81,proposed_filename:"Facture fictive 2026.pdf",
 proposed_path:"Factures/Fournisseur fictif/2026"};
const trigger=document.getElementById("start");
const editor=document.getElementById("editor");
window.opened=[];
trigger.onclick=()=>{window.run=dpFilingFlow.begin(invoice)};
window.showReason=(state)=>run.stop(3,
 state==="review"?"La proposition reste à vérifier.":"Une copie possible reste à vérifier.",
 "Ouvrir la fiche",()=>{opened.push(!document.querySelector("dialog[open]")); editor.focus()},state);
window.finish=dry=>run.finish({...invoice,status:"FILED",integrity_verified:true,dry_run:dry,
 final_path:invoice.proposed_path+"/"+invoice.proposed_filename});
window.snapshot=()=>dpFilingFlow.get()?.state??null;
const testRoot=di.createRoot(document.getElementById("root"));
testRoot.render(o.jsx(N.StrictMode,{children:o.jsx(FilingProgressDialog,{})}));
`;
const dialog="dialog.dp-flow39";
const control = action => '[data-dp-filing-view="'+action+'"]';
const correct = "[data-dp-filing-action]";

async function runCase(browser, width, height, reducedMotion) {
  const context = await browser.newContext({offline:true,serviceWorkers:"block",viewport:{width,height},reducedMotion});
  const errors=[];
  await context.route("**/*", route=>route.abort());
  try {
    const page = await context.newPage();
    page.on("pageerror",e=>errors.push(e.message));
    page.setDefaultTimeout(4000);
    const focused=sel=>page.waitForFunction(s=>document.activeElement?.matches(s),sel);
    const panel=page.locator(dialog);
    const start=async()=>{
      await page.locator("#start").click();
      await panel.waitFor();
      await focused(control("minimize"));
      assert(await panel.evaluate(d=>d.matches(":modal") && document.getElementById(d.getAttribute("aria-labelledby"))?.textContent.trim().length>0));
    };
    const checkLayout=async()=>{
      await panel.evaluate(d=>new Promise(resolve=>requestAnimationFrame(()=>requestAnimationFrame(resolve))));
      const metrics=await panel.evaluate(d=>{
        const r=d.getBoundingClientRect();
        return {fits:r.left>=-1 && r.right<=innerWidth+1 && r.top>=-1 && r.bottom<=innerHeight+1,
          overflow:d.scrollWidth-d.clientWidth, scrollable:[d,...d.querySelectorAll("*")].some(el=>
            el.scrollHeight>el.clientHeight+1 && /auto|scroll/.test(getComputedStyle(el).overflowY)),
          animations:d.getAnimations({subtree:true}).filter(a=>a.playState==="running"&&a.effect.getTiming().duration>20).length};
      });
      assert(metrics.fits && metrics.overflow<=1,JSON.stringify(metrics));
      return metrics;
    };
    await page.setContent(`<!doctype html><html lang="fr"><head><meta charset="utf-8">
      <meta name="viewport" content="width=device-width,initial-scale=1">
      <meta http-equiv="Content-Security-Policy" content="default-src 'none'; style-src 'unsafe-inline'; script-src 'unsafe-inline'; img-src data:">
      </head><body><button id="start">Classer</button><button id="editor">Fiche fictive</button><div id="root"></div></body></html>`);
    await page.addStyleTag({content:css+"\n"+styles});
    await page.addScriptTag({content:"(()=>{\n"+[react,success,feature,fixture].join("\n")+"\n})();"});
    await start();
    const stage=panel.locator(".dp-flow39-steps li");
    assert.equal(await stage.count(),5);
    const initial=await checkLayout();
    if (reducedMotion==="reduce") assert.equal(initial.animations,0);
    else assert(initial.animations>0,"Running phase is not animated");
    for (let step=0;step<5;step++) {
      await page.evaluate(i=>run.at(i),step);
      await stage.nth(step).locator("xpath=self::*[@aria-current='step']").waitFor({state:"attached"});
      assert.equal(await panel.locator("li[aria-current=step]").count(),1);
    }
    await page.keyboard.press("Escape");
    await page.locator(control("restore")).waitFor();
    assert.equal(await page.evaluate(()=>snapshot()),"running");
    await page.locator(control("restore")).click();
    await focused(control("minimize"));
    await page.locator(control("minimize")).click();
    await page.locator(control("restore")).click();
    await focused(control("minimize"));
    await page.evaluate(()=>finish(false));
    await focused(control("close"));
    assert.equal(await page.evaluate(()=>snapshot()),"done");
    await page.keyboard.press("Enter");
    await panel.waitFor({state:"hidden"});
    assert.equal(await page.evaluate(()=>snapshot()),null);

    await start();
    await page.evaluate(()=>run.at(2,{proposed_filename:"Facture "+("é".repeat(120))+".pdf"},"Factures/"+("SousDossier".repeat(20))+"/2026"));
    await page.evaluate(()=>showReason("blocked"));
    await focused(correct);
    assert.match(await panel.locator(".dp-flow39-reason").innerText(),/copie possible/);
    const blocked=await checkLayout();
    const active=await page.locator(correct).boundingBox();
    assert(active.y>=0 && active.y+active.height<=height+1,"Primary action hidden");
    assert(blocked.scrollable,"Long file details need a scrollable area");
    const details=panel.locator(".dp-flow39-files");
    await details.scrollIntoViewIfNeeded();
    const scroll=await details.evaluate(files=>{
      const nested=files.scrollHeight>files.clientHeight+1 && /auto|scroll/.test(getComputedStyle(files).overflowY);
      const node=nested?files:files.closest("dialog");
      const box=node.getBoundingClientRect();
      return {selector:nested?".dp-flow39-files":"dialog.dp-flow39",top:node.scrollTop,
        down:node.scrollTop < (node.scrollHeight-node.clientHeight)/2,
        x:nested?box.x+box.width/2:4,y:(Math.max(0,box.top)+Math.min(innerHeight,box.bottom))/2};
    });
    await page.mouse.move(scroll.x,scroll.y);
    await page.mouse.wheel(0,scroll.down?280:-280);
    await page.waitForFunction(({selector,top})=>Math.abs(document.querySelector(selector).scrollTop-top)>1,scroll);
    assert.equal(await page.evaluate(()=>document.scrollingElement.scrollTop),0);
    await page.keyboard.press("Tab");
    assert(!await page.evaluate(()=>document.activeElement?.matches("#editor,#start")),"Focus escaped to application");
    await page.keyboard.press("Shift+Tab");
    await focused(correct);
    await page.keyboard.press("Enter");
    await panel.waitFor({state:"hidden"});
    await focused("#editor");
    assert.deepEqual(await page.evaluate(()=>opened),[true],"Action must run once after native dialog closes");

    await start();
    await page.evaluate(()=>showReason("review"));
    await panel.locator('li[data-stage="review"]').waitFor();
    await page.locator(correct).click();
    await focused("#editor");
    assert.deepEqual(await page.evaluate(()=>opened),[true,true]);
    await start();
    await page.evaluate(()=>finish(true));
    await panel.locator('li[data-stage="simulated"]').waitFor();
    assert.match(await panel.innerText(),/simulation/i);
    await page.keyboard.press("Escape");
    await panel.waitFor({state:"hidden"});
    await focused("#start");
    assert.equal(await page.evaluate(()=>snapshot()),null);
    assert.deepEqual(errors,[]);
    console.log("PASS",width+"x"+height,reducedMotion,JSON.stringify({initial,blocked}));
  } catch (e) {
    if(errors.length)console.error(errors);
    throw e;
  } finally {await context.close()}
}

(async()=>{
  const channel=process.env.DOCPILOT_TEST_BROWSER||"chrome";
  const options={headless:true,args:["--disable-background-networking","--disable-component-update","--disable-sync","--no-first-run"]};
  const browser=await chromium.launch({...options,channel}).catch(error=>{
    if(process.env.DOCPILOT_TEST_BROWSER || process.platform!=="win32") throw error;
    return chromium.launch({...options,channel:"msedge"});
  });
  try {
    await runCase(browser,1366,768,"no-preference");
    await runCase(browser,1280,640,"no-preference");
    await runCase(browser,320,460,"reduce");
    if(packaged)await require("./test_filing_app39.cjs")(browser,{html,css,bundle,version});
  } finally {await browser.close()}
})().catch(error=>{console.error(error);process.exitCode=1});
