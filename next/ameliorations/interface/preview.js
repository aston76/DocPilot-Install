// Each page owns its load state. A late response for the previous page
// cannot cover the current image or its error message.
function DpPreviewPage48({id,page}){
  const [failed,setFailed]=N.useState(false);
  const url="/api/v1/documents/"+encodeURIComponent(id)+"/preview/"+page;
  if(failed)return o.jsxs("div",{className:"dp-preview-error",role:"alert",children:[
    o.jsx("span",{children:"Impossible d’afficher la page "+page+". Ouvrez le PDF ou réessayez."}),
    o.jsx("button",{type:"button",className:"pilot-secondary","data-dp-filing-view":"preview",
      onClick:()=>setFailed(false),children:"Réessayer"})
  ]});
  return o.jsx("img",{className:"dp-preview-page",src:url,alt:"Aperçu du document, page "+page,
    loading:"lazy",decoding:"async",onError:()=>setFailed(true)});
}

function DpPreview48({doc}){
  const total=Number(doc.page_count);
  const pages=Number.isSafeInteger(total)&&total>1?total:1;
  const [selected,setSelected]=N.useState(1);
  const page=Math.min(selected,pages);
  const copy=doc.status==="DUPLICATE";
  function move(step){setSelected(current=>Math.min(pages,Math.max(1,Math.min(current,pages)+step)))}
  function arrow(step,label){
    return o.jsx("button",{type:"button","aria-label":label,title:label,"data-dp-filing-view":"preview",
      disabled:step<0?page===1:page===pages,onClick:()=>move(step),children:step<0?"‹":"›"});
  }
  return o.jsxs("section",{className:"pilot-pdf-card","aria-label":"Aperçu du PDF",children:[
    o.jsxs("div",{className:"pilot-card-caption",children:[
      o.jsx(ge,{name:"invoices",size:19}),"Aperçu du PDF",
      !copy&&pages>1&&o.jsxs("div",{className:"dp-preview-nav",role:"group","aria-label":"Pages du document",children:[
        arrow(-1,"Page précédente"),
        o.jsx("span",{"aria-live":"polite","aria-atomic":"true",children:"Page "+page+" / "+pages}),
        arrow(1,"Page suivante")
      ]}),
      !copy&&o.jsx("a",{href:F.pdfUrl(doc.id),target:"_blank",rel:"noopener noreferrer",
        "data-dp-filing-view":"preview",children:"Ouvrir le PDF"})
    ]}),
    copy?o.jsx("p",{children:"Ce fichier est déjà présent dans DocPilot."}):
      o.jsx(DpPreviewPage48,{id:doc.id,page},page)
  ]});
}
