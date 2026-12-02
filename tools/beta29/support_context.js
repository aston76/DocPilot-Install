// Use opaque receipts to link a visible error to its own occurrence across concurrent requests.
const docPilotContext = (() => {
  const references = new WeakMap();
  const queue = [];
  const pendingKey = "docpilot.support.outbox.v2";
  const uuid = value => typeof value === "string" && /^[0-9a-f]{8}-[0-9a-f]{4}-4[0-9a-f]{3}-[89ab][0-9a-f]{3}-[0-9a-f]{12}$/.test(value);
  const ref = value => typeof value === "string" && /^DP-[A-F0-9]{12}$/.test(value);
  const makeId = () => crypto.randomUUID();
  const object = value => value !== null && (typeof value === "object" || typeof value === "function");
  let busy = false;
  let opener;
  function ticket(id, fields, recover = false) {
    const item = {id, fields, recover};
    references.set(item, item);
    return item;
  }
  function from(value) {
    if (!object(value)) return null;
    const known = references.get(value);
    if (known) return known;
    const reference = value.headers?.get?.("X-DocPilot-Support-Reference");
    const id = value.headers?.get?.("X-DocPilot-Support-Event");
    if (!ref(reference) || !uuid(id)) return null;
    const item = ticket(id);
    item.receipt = {reference, event_id:id};
    if (typeof docPilotScreens !== "undefined") docPilotScreens.onIncident(id);
    references.set(value, item);
    return item;
  }
  function bind(value, source) {
    const item = from(source);
    if (object(value) && item) references.set(value, item);
    return value;
  }
  function message(error, scope, text) {
    return bind(o.jsx(o.Fragment, {children:text}), error);
  }
  async function request(path, body, key) {
    const options = {cache:"no-store", signal:AbortSignal.timeout(8000)};
    if (body) {
      options.method = "POST";
      options.headers = {"Content-Type":"application/json"};
      if (key) options.headers["Idempotency-Key"] = key;
      options.body = JSON.stringify(body);
    }
    const response = await window.fetch("/api/v1/support/" + path, options);
    if (!response.ok) {
      const error = Error("support_api");
      error.status = response.status;
      throw error;
    }
    return await response.json();
  }
  const allowed = {
    event:["ui.error","ui.unhandled_rejection","import.error","import.pdf_link","import.empty_drop","scan.error","archive.error","filing.error","filing.proposal_error","filing.archive_blocked","support.manual"],
    source:["drop","picker","scanner","browser","manual"], stage:["interface","import","scan","archive","filing","support"],
    status:["blocked","failed"],
    code:["http_error","internal_error","network_error","empty_drop","pdf_link","script_error","unhandled_rejection","user_report","archive_incomplete","device_unavailable","timeout_10060"]
  };
  function safe(fields) {
    if (!fields || !allowed.event.includes(fields.event)) return false;
    const bounds = {http_status:[400,599],count:[0,1000],line:[1,10000000],column:[1,10000000]};
    return Object.entries(fields).every(([key,value]) => allowed[key]?.includes(value) ||
      (bounds[key] && Number.isInteger(value) && value >= bounds[key][0] && value <= bounds[key][1]));
  }
  const entryPrefix = pendingKey + ".";
  function persist({id,fields,recover}) {
    try { localStorage.setItem(entryPrefix + id, JSON.stringify({id,fields,recover})); } catch {}
  }
  function restore() {
    try {
      for (let n=0; n<localStorage.length; n++) {
        const key = localStorage.key(n);
        if (!key?.startsWith(entryPrefix)) continue;
        let entry;
        try { entry = JSON.parse(localStorage.getItem(key)); } catch { continue; }
        if (uuid(entry?.id) && key === entryPrefix + entry.id && safe(entry.fields)) {
          queue.push(ticket(entry.id,entry.fields,entry.recover === true));
        }
      }
      const legacy = JSON.parse(sessionStorage.getItem("docpilot.support.pending.v1") || "[]");
      for (const fields of legacy) if (safe(fields)) {
        const item = ticket(makeId(),fields);
        queue.push(item); persist(item);
      }
      if (legacy.length) sessionStorage.removeItem("docpilot.support.pending.v1");
    } catch {}
  }
  async function flush() {
    if (busy) return;
    busy = true;
    try {
      while (queue.length) {
        const item = queue[0];
        let result;
        if (item.recover) {
          try { result = await request("status?event_id=" + item.id); }
          catch (error) { if (error.status !== 404) throw error; }
        }
        if (!result) result = await request("events", item.fields, item.id);
        if (!ref(result.reference) || result.event_id !== item.id) break;
        item.receipt = result;
        queue.shift();
        try { localStorage.removeItem(entryPrefix + item.id); } catch {}
      }
    } catch {} finally { busy = false; }
  }
  function record(fields, id = makeId(), recover = false) {
    const item = ticket(id, fields, recover);
    if (!safe(fields)) return item;
    queue.push(item);
    persist(item);
    if (typeof docPilotScreens !== "undefined") docPilotScreens.onIncident(id);
    void flush();
    return item;
  }
  const topics = {scanner:"scan", printer:"scan", storage:"archive", network:"network", document:"document", application:"interface", update:"interface", unknown:"unknown"};
  const scopeTopics = {import:"import", scan:"scan", archive:"archive", filing:"filing", sync:"network", settings:"interface", update:"interface", document:"document", printer:"scan"};
  function routeTopic(category, scope) {
    if (category === "document" && scope !== "import") return "document";
    return scopeTopics[scope] || topics[category] || "unknown";
  }
  function genericFields(topic,category) {
    const stages = {import:"import", scan:"scan", archive:"archive", filing:"filing", document:"filing", network:"interface", interface:"interface"};
    return {event:"support.manual", stage:stages[topic] || "support", source:"browser", code:"user_report", status:category === "document" ? "blocked" : "failed"};
  }
  function Button({category,value,scope}) {
    const linked = from(value);
    const state = N.useRef(null);
    const topic = routeTopic(category,scope);
    // React can render twice or pass a new state object on each device poll.
    const identity = linked?.id || (typeof value === "string" ? value : value?.props?.children);
    const ensure = () => {
      if (linked) return linked;
      if (!state.current || state.current.identity !== identity || state.current.topic !== topic) {
        const item = from(value) || record(genericFields(topic,category));
        bind(value,item);
        state.current = {identity,topic,item};
      }
      return state.current.item;
    };
    N.useEffect(() => { ensure(); }, [identity,topic,linked]);
    return o.jsx("button", {type:"button", className:"dp-error-help", "data-docpilot-support":"",
      onClick:event=>{event.stopPropagation();open(ensure(),topic);},children:"Signaler · Aide"});
  }
  function action(category,value,scope) { return o.jsx(Button,{category,value,scope}); }
  function open(item, topic) {
    if (!opener) opener = createDocPilotHelp({request,record,flush,ref,uuid});
    opener(item,topic || "unknown");
  }
  restore();
  window.addEventListener("online", flush);
  window.setInterval(flush, 30000);
  window.setTimeout(flush, 0);
  return {action, bind, from, message, record, open, request, flush, makeId};
})();
