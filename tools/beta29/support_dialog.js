function createDocPilotHelp({request,record,flush,ref,uuid}) {
  const box = document.createElement("dialog");
  box.id = "docpilot-support-dialog";
  box.setAttribute("aria-labelledby","dp-help-title");
  box.innerHTML = '<header><div><h2 id="dp-help-title">Assistance DocPilot</h2><p class="dp-note">Vos réponses restent sur ce poste. En cas d’erreur, le support reçoit jusqu’à trois vues masquées de DocPilot.</p></div><button type="button" data-close>Fermer</button></header><div class="dp-body"><div role="log" aria-label="Conversation" aria-live="polite" tabindex="0" class="dp-conversation"></div><div class="dp-choices" aria-label="Réponses proposées"></div><form><label for="dp-help-input">Votre réponse</label><div><input id="dp-help-input" maxlength="400" placeholder="Décrivez le problème dans DocPilot…" autocomplete="off"><button type="submit">Envoyer</button></div></form></div><footer><p role="status" class="dp-receipt"></p><button type="button" data-report>Signaler au support</button><button type="button" data-resolve hidden>Le nouvel essai a réussi</button></footer>';
  document.body.appendChild(box);
  const el = selector => box.querySelector(selector);
  const conversation = el(".dp-conversation"), choices = el(".dp-choices"), input = el("input"), form = el("form");
  const receipt = el(".dp-receipt"), report = el("[data-report]"), resolve = el("[data-resolve]");
  let item, topic, step, revision = 0, busy = false, interval, lastStatus, statusSequence = 0, turns = 0;
  function say(text,user=false) {
    const block = document.createElement("div");
    block.className = user ? "dp-turn user" : "dp-turn";
    const label = document.createElement("strong");
    label.textContent = user ? "Vous" : "Assistance DocPilot";
    block.append(label,document.createTextNode(text));
    conversation.appendChild(block);
    conversation.scrollTop = conversation.scrollHeight;
  }
  function receiptFields() {
    const value = item?.receipt;
    return ref(value?.reference) && uuid(value?.event_id) ? {reference:value.reference,event_id:value.event_id} : {};
  }
  async function status() {
    const token = revision, seq = ++statusSequence;
    if (!item) return;
    const fields = receiptFields();
    if (!fields.reference) {
      receipt.textContent = "Signalement en attente sur ce poste. DocPilot réessaie automatiquement.";
      report.hidden = true;
      void flush();
      return;
    }
    try {
      const result = await request("status?reference=" + fields.reference + "&event_id=" + fields.event_id);
      if (token !== revision || seq !== statusSequence || result.reference !== fields.reference || result.event_id !== fields.event_id) return;
      lastStatus = result;
      receipt.textContent = "Réf. " + fields.reference + " · " + (result.delivered === true ? "Reçu par le support." : "Enregistré sur le poste. Transmission en attente.") + (result.resolved === true ? " Nouvel essai confirmé." : "");
      resolve.hidden = result.resolved === true || !!choices.querySelector("[data-worked]");
    } catch {
      if (token === revision && seq === statusSequence) receipt.textContent = "Réf. " + fields.reference + " · Réception à vérifier à la reconnexion.";
    }
  }
  function startReport() {
    if (!item) item = record({event:"support.manual", stage:"support", source:"manual", code:"user_report"});
    report.hidden = true;
    void status();
  }
  async function confirm() {
    const fields = receiptFields(), token = revision;
    if (!fields.reference || lastStatus?.resolved || resolve.disabled) return;
    resolve.disabled = true;
    try {
      await request("resolve",{reference:fields.reference});
      if (token === revision) await status();
    } catch {
      if (token === revision) receipt.textContent = "Confirmation non enregistrée. Réessayez quand DocPilot répond.";
    } finally { if (token === revision) resolve.disabled = false; }
  }
  function addChoice(label, callback, id) {
    const option = document.createElement("button");
    if (id === "worked") {option.dataset.worked = ""; resolve.hidden = true;}
    option.type = "button"; option.textContent = label; option.onclick = callback;
    choices.appendChild(option);
  }
  async function turn(answer={}, label="") {
    if (busy || !box.open) return;
    const token = revision;
    busy = true; form.querySelector("button").disabled = true;
    choices.replaceChildren();
    if (label) { say(label,true); turns++; }
    const payload = {topic,...(step ? {step} : {}),...receiptFields(),...answer};
    try {
      const result = await request("help",payload);
      if (token !== revision) return;
      if (typeof result.message !== "string" || !Array.isArray(result.choices)) throw Error("invalid_help");
      topic = result.topic; step = result.step;
      say(result.message);
      if (result.step === "handoff") startReport();
      if (result.step === "worked" && result.offer_resolve) void confirm();
      for (const option of result.choices) addChoice(option.label, () => {
        void turn({choice:option.id},option.label);
      }, option.id);
      if (result.offer_support && !item) report.hidden = false;
    } catch {
      if (token !== revision) return;
      say("L’aide locale ne répond pas. Vérifiez que DocPilot est ouvert, puis réessayez.");
      addChoice("Réessayer", () => void turn(answer));
    } finally {
      if (token === revision) {busy = false; form.querySelector("button").disabled = false;}
    }
  }
  report.onclick = startReport;
  resolve.onclick = confirm;
  el("[data-close]").onclick = () => box.close();
  form.onsubmit = event => {
    event.preventDefault();
    const text = input.value.trim();
    if (!text || busy) return;
    input.value = "";
    void turn({text},text);
  };
  box.addEventListener("close", () => {
    revision++; clearInterval(interval);
    input.value = ""; conversation.replaceChildren(); choices.replaceChildren();
  });
  return (selected,selectedTopic) => {
    if (box.open) return;
    revision++; item = selected; topic = selectedTopic; step = null; busy = false; lastStatus = null; turns = 0;
    box.toggleAttribute("data-dark", Boolean(document.querySelector('[data-theme=dark]')));
    resolve.hidden = true; resolve.disabled = false; report.hidden = !!item;
    receipt.textContent = item ? "" : "Le support reçoit uniquement le diagnostic technique.";
    box.showModal();
    void status();
    const initialToken = revision;
    if (selected && !selected.receipt) {
      // Allow a just-created automatic ticket to acquire its local reference before the first question.
      const begin = Date.now();
      const start = () => {
        if (initialToken !== revision || !box.open) return;
        if (!selected.receipt && Date.now()-begin < 350) window.setTimeout(start,30);
        else {void status(); void turn({choice:"start"});}
      };
      start();
    } else void turn({choice:"start"});
    const token = revision;
    // The general help menu can also recover the most recent report after an update.
    // A contextual button is always pinned to its own occurrence.
    if (!selected) request("status").then(result=>{
      if (revision !== token || item || turns || !ref(result.reference) || !uuid(result.event_id)) return;
      const show = document.createElement("button");
      show.type = "button"; show.textContent = "Suivre " + result.reference;
      show.onclick = () => { item = {receipt:result}; report.hidden = true; show.remove(); void status(); };
      box.querySelector("footer").appendChild(show);
      box.addEventListener("close",()=>show.remove(),{once:true});
    }).catch(()=>{});
    interval = window.setInterval(status,3000);
  };
}
