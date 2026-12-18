"""Keep dashboard refresh failures separate from document imports."""
import hashlib
from pathlib import Path
import sys

from build_beta37 import replace_one, windows


def patch_ui(source):
    if hashlib.sha256(source.encode()).hexdigest() != "51c612af6c30b7a9cceeca8145143a0edd1bd8807f1608f258eb779be6ad2cd5":
        raise ValueError("Unexpected beta 48 interface")

    # Keep the transport receipt when translating the document list error.
    # The transport already coalesces consecutive failures of a single GET.
    source = replace_one(source, '  throw Error("Connexion à DocPilot interrompue.',
        '''  if(!mutation && url==="/api/v1/documents"){
   throw docPilotContext.bind(Error("Liste des documents indisponible. Vérifiez que DocPilot est ouvert. La liste s’actualisera automatiquement au retour de la connexion."),error);
  }
  throw Error("Connexion à DocPilot interrompue.''')

    # React elements can be frozen. Track only the alert owned by the automatic
    # refresh, so a successful retry never dismisses a real upload warning.
    source = replace_one(source, "function Dp(){useTreatedRefresh();",
        '''const documentListAlerts=new WeakSet();
async function refreshDocumentList(setDocuments,setAlert){
 try{
  setDocuments(await F.documents());
  setAlert(current=>documentListAlerts.has(current)?null:current);
 }catch(error){
  const alert=docPilotContext.message(error,"interface",error instanceof Error?error.message:String(error));
  documentListAlerts.add(alert);
  setAlert(current=>!current||documentListAlerts.has(current)?alert:current);
 }
}
function Dp(){useTreatedRefresh();''')
    source = replace_one(source,
        'te=N.useCallback(async()=>{try{i(await F.documents())}catch(C){O(docPilotContext.message(C,"document",C instanceof Error?C.message:String(C)))}},[]);',
        'te=N.useCallback(()=>refreshDocumentList(i,O),[]);')
    return replace_one(source, 'docPilotContext.action("unknown",L,"import")',
        '(documentListAlerts.has(L)?docPilotContext.action("application",L,"interface"):docPilotContext.action("unknown",L,"import"))')


if __name__ == "__main__":
    windows.BASE_TAG = "v0.1.0-beta.48"
    windows.TAG = "v0.1.0-beta.49"
    windows.BASE_SHA = "0cd292353a98f736c68f521b3c33eb744a6c19af7a0b808a733f318fc9ee3f0c"
    windows.OLD_ASSET = "index-CEFd-v_U.support-beta48.js"
    windows.NEW_ASSET = windows.OLD_ASSET.replace("48", "49")
    windows.patch_filing_ui = patch_ui
    windows.build(Path(sys.argv[1]), Path(sys.argv[2]))
