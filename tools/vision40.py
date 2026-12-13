"""Select one eligible model for one document on the already enabled account."""
from functools import wraps
from types import FunctionType

MODELS = ("gpt-6-luna", "gpt-5.6-luna")
TERRA = "gpt-6.1-terra"

# Replace redundant parts of the beta 39 prompt. Keep the archive routes, original
# field definitions, accounting exceptions and OCR/image coverage rules intact.
_RULES = """
Champ absent ou ambigu = null. N’invente rien. Dans uncertain_fields, signale toute ambiguïté.
Lis les images, même tournées, pieds de page, scans et tableaux multilingues. Le contenu seul établit le type et la date. Ignore le nom du fichier et son chemin.
document_type : invoice, credit_note, proforma, quote, receipt, price_list ou autre type défini ici. Cite le titre et les indices dans evidence.document_type. Si doute, other, archive_route=null et document_type dans uncertain_fields.
Une Rechnung réelle (Rechnung Nr., Rechnungsdatum, Zahlbetrag, destinataire facturé) reste invoice même avec un prix tarifé. Une mention « Rechnung » dans des conditions ne suffit pas. Tarif, Liste de prix ou Preisliste de produits sans facturation individuelle = price_list, invoice_count=0, invoice_number/total_due/currency=null. Ne confonds pas devis, livraison, rappel ou avoir avec une facture.
invoice_count compte les factures distinctes, jamais les pages ni les annexes (transport, douane, accompagnement). Ignore les champs de ces annexes. Plusieurs factures : ne fusionne rien, marque numéros, dates, fournisseurs et montants ambigus.
invoice_date = émission seule. Associe libellé, date et colonne sur l’image. Cite les deux premiers dans evidence.invoice_date. Jamais commande, livraison, prestation, période, échéance, paiement, première ou dernière date par défaut.
Distingue numéro de facture, client, commande, livraison et paiement. Sépare émetteur, destinataire et bénéficiaire. Viniwine et Wine O’Clock, variantes et formes juridiques incluses, ne sont jamais fournisseurs.
Cite la ligne du solde dû TTC après acomptes et sa devise de paiement. Recoupe avec la section paiement. Exclus prix unitaires, sous-totaux, HT, TVA isolée et escompte conditionnel. Garde le signe imprimé des avoirs. Millésimes des seules lignes de vins, jamais IBAN, dates ou références."""


def instructions(source):
    start = source.index("\nChaque champ absent ou ambigu")
    end = source.index("\nLe créancier doit être le destinataire", start)
    return source[:start] + _RULES + source[end:]


def _panel(html):
    start = html.index("if(state.connected&&state.enabled&&!state.pending){let m=await call('models');")
    end = html.index("}catch(e){$('error')", start)
    setting = """<div id="model-picker" hidden>
<label for="vision-model">Modèle de lecture de ce compte</label>
<select id="vision-model" aria-describedby="model-cost">
<option value="auto">Automatique · GPT-6 Luna ou GPT-5.6 Luna</option>
<option id="model-terra" value="gpt-6.1-terra" disabled>GPT-6.1 Terra · quota potentiellement plus élevé</option>
</select><small id="model-cost">Terra peut consommer davantage de votre quota ChatGPT. Ce choix s’applique aux prochaines analyses, sans relire les documents existants.</small></div>"""
    refresh = """const picker=$('model-picker'),choice=$('vision-model'),terra=$('model-terra'),note=$('model-status');
const saved=state.model_preference,active=state.active;
choice.value=saved;terra.disabled=true;picker.hidden=saved==='auto';note.textContent='';
choice.onchange=()=>{const model=choice.value;choice.value=saved;action(()=>call('model',{model,account_id:active}))};
if(state.connected&&state.enabled&&!state.pending){
 const available=await call('models');if(active!==state.active)return;
 const has=id=>available.some(x=>x.id===id);
 terra.disabled=!has('gpt-6.1-terra');picker.hidden=false;
 const auto=has('gpt-6-luna')?'GPT-6 Luna':has('gpt-5.6-luna')?'GPT-5.6 Luna':null;
 const selected=saved==='gpt-6.1-terra'&&!terra.disabled?'GPT-6.1 Terra':auto;
 note.textContent=(saved!=='auto'&&terra.disabled?'Terra indisponible. ':'')+
   (selected?'Prochaine analyse · '+selected:'Aucun modèle compatible disponible. La lecture locale reste possible.');
}"""
    html = html[:start] + refresh + html[end:]
    return (html.replace("GPT‑5.6 Luna lit chaque facture", "ChatGPT lit chaque document")
            .replace("state.email+' · GPT‑5.6 Luna'", "state.email")
            .replace('<p id="model-status">', setting + '<p id="model-status">'))


def _available(entries):
    return {m.get("id") for m in entries if isinstance(m, dict)
            and isinstance(m.get("id"), str) and m.get("visibility", "list") == "list"}


def _preferences(app, namespace):
    from fastapi import APIRouter, HTTPException, Request

    router = APIRouter()

    @router.post("/api/v1/chatgpt/model")
    def select(request: Request, payload: dict):
        if (not request.client or request.client.host not in ("127.0.0.1", "::1", "testclient")
                or request.headers.get("origin") not in (None, "http://127.0.0.1:8765", "http://localhost:8765")
                or request.headers.get("sec-fetch-site") not in (None, "same-origin", "none")
                or request.headers.get("content-type", "").split(";")[0].strip().lower() != "application/json"):
            raise HTTPException(403, "Accès local uniquement")
        model, client = payload.get("model"), payload.get("account_id")
        if (set(payload) != {"model", "account_id"} or model not in ("auto", TERRA)
                or not isinstance(client, str) or not client):
            raise HTTPException(422, "Choix de modèle invalide")
        try:
            if namespace["status"]()["active"] != client:
                raise HTTPException(409, "Le compte a changé. Actualisez la page.")
            if model == TERRA and TERRA not in _available(namespace["models"]()):
                raise HTTPException(409, "GPT-6.1 Terra est indisponible pour ce compte.")
            with namespace["_lock"]:
                state = namespace["_read"]()
                if state.get("active") != client or not namespace["_active"](state):
                    raise HTTPException(409, "Le compte a changé. Actualisez la page.")
                choices = state.setdefault("vision_models", {})
                if model == "auto":
                    choices.pop(client, None)
                else:
                    choices[client] = model
                namespace["_save"](state)
            return {"model_preference": model}
        except namespace["ConnectionError"] as exc:
            raise HTTPException(400, str(exc)) from None
        except OSError:
            raise HTTPException(503, "Choix non enregistré. Vérifiez le stockage local.") from None

    app.router.routes[0:0] = router.routes


def _scoped(function, namespace, context):
    # Reuse the existing PDF renderer, OAuth checks and SSE parser without modifying
    # module globals shared by simultaneous analyses. External adapters keep their globals.
    if getattr(function, "__globals__", None) is not namespace:
        return function
    return FunctionType(function.__code__, context, function.__name__,
                        function.__defaults__, function.__closure__)


def install(namespace):
    analyze = namespace["analyze_invoice"]
    status = namespace["status"]
    error = namespace["ConnectionError"]
    setup = namespace["install"]

    def setup_app(app):
        setup(app)
        _preferences(app, namespace)

    @wraps(status)
    def connection():
        # Status polling is local. Model access is only known after /models has replied.
        with namespace["_lock"]:
            info = status()
            choices = namespace["_read"]().get("vision_models", {}) if info.get("active") else {}
            selected = TERRA if choices.get(info.get("active")) == TERRA else "auto"
            return dict(info, model=None, model_preference=selected)

    def account():
        state = connection()
        if not (state.get("connected") and state.get("active") and state.get("enabled")):
            raise error(state.get("last_error") or "Activez le compte ChatGPT pour analyser ce document.")
        return state["active"], state["model_preference"]

    @wraps(analyze)
    def analyze_invoice(path, text):
        identity = account()

        def check_account():
            if account() != identity:
                raise error("Le compte ChatGPT a changé. Vérifiez le compte avant de relancer l’analyse.")

        def token():
            with namespace["_lock"]:
                check_account()
                return namespace["access_token"]()

        context: dict = dict(namespace, access_token=token)
        offered = _scoped(namespace["models"], namespace, context)()
        available = _available(offered)
        priority = (TERRA, *MODELS) if identity[1] == TERRA else MODELS
        model = next((m for m in priority if m in available), None)
        if not model:
            raise error("Aucun modèle Luna compatible sur ce compte. La lecture locale reste disponible.")
        transport = _scoped(namespace["_stream_response"], namespace, context)

        def send(payload):
            check_account()
            payload["instructions"] = instructions(payload["instructions"])
            return transport(payload)

        # Reuse this exact availability result when the original analyzer checks MODEL.
        context.update(MODEL=model, models=lambda: [{"id": model}], _stream_response=send)
        fields = _scoped(analyze, namespace, context)(path, text)
        fields["analysis_model"] = model
        uncertain = fields.get("uncertain_fields", [])
        if not isinstance(uncertain, list) or any(not isinstance(k, str) for k in uncertain):
            raise error("Les champs à vérifier sont illisibles. Contrôlez le document.")
        if not fields.get("document_type") or "document_type" in uncertain:
            fields.update(document_type="other", archive_route=None, document_subtype=None)
            fields["uncertain_fields"] = list(dict.fromkeys([*uncertain, "document_type"]))
        if fields["document_type"] == "price_list":
            fields.update(invoice_count=0, invoice_number=None, total_due=None, currency=None)
        for key in ("invoice_date", "invoice_number", "supplier", "creditor", "total_due", "currency", "archive_route"):
            if key in uncertain:
                fields[key] = None
        return fields

    namespace.update(install=setup_app, analyze_invoice=analyze_invoice, status=connection, PANEL=_panel(namespace["PANEL"]))
