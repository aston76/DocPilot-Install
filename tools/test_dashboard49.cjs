// Exercise the packaged list refresh, transport, banner and help button without a backend.
const assert = require("node:assert/strict");
const vm = require("node:vm");
const source = require("node:fs").readFileSync(process.argv[2], "utf8").replaceAll("\r\n", "\n");
const baseline = process.argv[3] === "--baseline";
function section(start, stop) {
  const i = source.indexOf(start), j = source.indexOf(stop, i);
  assert.ok(i >= 0 && j > i, start);
  return source.slice(i, j);
}

const events = [], reads = [], store = new Map();
let offline = true;
const localStorage = {
  get length() { return store.size; },
  key: i => [...store.keys()][i],
  getItem: k => store.get(k),
  setItem: (k, v) => store.set(k, v),
  removeItem: k => store.delete(k),
};
const window = {
  setTimeout() {}, setInterval() {}, addEventListener() {},
  async fetch(path, options) {
    if (path.startsWith("/api/v1/support/status?")) return new Response(null, {status: 404});
    if (path === "/api/v1/support/events") {
      const id = options.headers["Idempotency-Key"];
      events.push({id, ...JSON.parse(options.body)});
      return Response.json({reference: "DP-" + "0".repeat(12), event_id: id});
    }
    reads.push([path, options.method || "GET"]);
    if (offline) throw new TypeError("Simulated interruption");
    return Response.json([{id: 1}]);
  }
};
function jsx(type, props) {
  return typeof type === "function" ? type(props) : Object.freeze({type, props});
}
const help = [];
const env = {
  window, localStorage, sessionStorage: localStorage, location: new URL("http://localhost/"),
  crypto, URL, Headers, AbortController, AbortSignal, setTimeout, clearTimeout,
  fetch: (...args) => window.fetch(...args),
  N: {useRef: () => ({current: null}), useEffect: f => f(), useCallback: f => f},
  o: {jsx, jsxs: jsx}, createDocPilotHelp: () => (item, topic) => help.push([item.id, topic]),
};
vm.runInNewContext([
  section("const docPilotContext =", "function createDocPilotHelp"),
  section("const transport = window.fetch.bind(window);", "function archive(state)"),
  section("async function docPilotFetch(", "function DocDiagnostics("),
  section("async function dpRouteJson44(", "function destinationHint("),
  section("async function V(e,t)", "function Ic("),
  baseline ? "" : section("const documentListAlerts=", "function Dp()"),
  "let L=null; const i=docs=>{this.docs=docs}, O=fn=>{L=typeof fn==='function'?fn(L):fn};",
  "const " + section("te=N.useCallback(", ";N.useEffect(()=>dpFilingFlow.subscribe") + ";",
  "this.refresh=te; this.setAlert=O; this.getAlert=()=>L;",
  "this.render=()=>" + section('L&&o.jsxs("div",{className:"pilot-alert error"', ',\n  _&&o.jsxs') + ";",
  'this.link=()=>docPilotContext.message(docPilotContext.record({event:"import.pdf_link",source:"drop",stage:"import",code:"pdf_link"}),"import","link");',
].join("\n"), env);
const tick = () => new Promise(resolve => setImmediate(resolve));
async function main() {
  await env.refresh();
  const button = env.render().props.children[1];
  await tick();
  assert.equal(events[0].code, "network_error");
  assert.equal(events[0].stage, "interface");
  assert.deepEqual(reads, [["/api/v1/documents", "GET"]]);
  if (baseline) {
    assert.deepEqual(events.map(e => e.stage), ["interface", "import"]);
    assert.equal(events[1].code, "user_report");
    assert.equal(events[1].status, "failed");
    console.log("Reproduced spurious import on beta 48 from one failed GET");
    return;
  }
  assert.equal(events.length, 1);
  button.props.onClick({stopPropagation() {}});
  assert.deepEqual(help, [[events[0].id, "interface"]]);
  await env.refresh();
  env.render();
  await tick();
  assert.equal(events.length, 1);
  offline = false;
  await env.refresh();
  assert.equal(env.docs[0].id, 1);
  assert.equal(env.getAlert(), null);
  offline = true;
  await env.refresh();
  env.render();
  await tick();
  assert.equal(events.length, 2);
  assert.notEqual(events[1].id, events[0].id);
  const link = env.link();
  env.setAlert(link);
  await env.refresh();
  assert.equal(env.getAlert(), link);
  offline = false;
  await env.refresh();
  assert.equal(env.getAlert(), link);
  env.render().props.children[1].props.onClick({stopPropagation() {}});
  await tick();
  assert.equal(events.length, 3);
  assert.equal(events[2].code, "pdf_link");
  assert.deepEqual(help[1], [events[2].id, "import"]);
  assert.deepEqual(reads, Array(6).fill(["/api/v1/documents", "GET"]));
  console.log("PASS connection receipt, help topic, polling, recovery, recurrence and independent import alert");
}
main().catch(error => { console.error(error); process.exitCode = 1; });
