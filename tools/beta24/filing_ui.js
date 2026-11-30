function detailFilingBlockers(doc, {supplier, creditor, kind, date, amount, currency}) {
  const reasons = [];
  const evidence = archiveDuplicateInfo(doc);
  if (evidence.matches?.length || archiveSemanticDuplicateReason(doc)) {
    reasons.push("Un doublon a été détecté.");
  } else if (evidence.verification_complete === false) {
    reasons.push("La vérification de l’archive est incomplète.");
  }
  if (!supplier) reasons.push("Choisissez le fournisseur.");
  if (!creditor) reasons.push("Choisissez la société créancière.");
  if (archiveMonetary(kind)) {
    if (!date) reasons.push("Saisissez la date de facture.");
    if (!amount.trim()) reasons.push("Saisissez le total à payer.");
    if (!currency) reasons.push("Choisissez la devise.");
  }
  return reasons;
}

function detailFilingSameProposal(doc, expected) {
  if (!expected || typeof expected !== "object") return false;
  return ["proposed_path", "proposed_filename", "legal_entity_id", "creditor_id", "invoice_date", "amount_minor", "currency"]
    .every(key => Object.hasOwn(expected, key) && (expected[key] ?? null) === (doc[key] ?? null));
}

async function detailFilingProposal(doc) {
  const response = await fetch(`/api/v1/documents/${doc.id}/quick-filing`, {cache: "no-store"});
  const proposal = await pilotApiJson(response);
  if (!response.ok) {
    throw Error(typeof proposal.detail === "string" ? proposal.detail : "Impossible de proposer un dossier de classement.");
  }
  if (!detailFilingSameProposal(doc, proposal.expected)) {
    throw Error("Les informations du document ont changé. Rouvrez-le pour vérifier le dossier de classement.");
  }
  return proposal;
}
