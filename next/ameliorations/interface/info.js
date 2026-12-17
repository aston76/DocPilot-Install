    o.jsxs("div",{className:"simple-line simple-info",children:[
      o.jsx("span",{id:"filing-detail-blockers",role:"status",children:simpleBusy?"Vérification en cours…":simpleIssue||
        (simplePlace?(te?"Dossier choisi · ":"Dossier · ")+simplePlace:"DocPilot va rechercher le dossier.")}),
      ...(!simpleBusy&&guidance48?.buttons||[]),
      !simpleIssue&&simplePlace&&o.jsx("button",{className:"pilot-text-button",disabled:simpleBusy,onClick:()=>focusDetail("folder"),children:"Modifier le dossier"})
    ]}),
