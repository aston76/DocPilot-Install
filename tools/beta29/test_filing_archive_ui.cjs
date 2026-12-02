const assert = require("node:assert/strict");
const fs = require("node:fs");
const vm = require("node:vm");

const bundle = fs.readFileSync(process.argv[2], "utf8");
function section(start, end) {
  const first = bundle.indexOf(start);
  const last = bundle.indexOf(end, first + start.length);
  assert(first >= 0 && last > first, "Missing active bundle section: " + start);
  return bundle.slice(first, last);
}

let freshDocument;
let validates = 0;
const context = vm.createContext({
  docPilotContext: {action: () => null},
  archiveMonetary: kind => kind === "invoice",
  archiveDocumentInfo: () => ({document_type: "invoice"}),
  DocumentArchiveScan: () => undefined,
  InlineDestination: () => undefined,
  DocDiagnostics: () => undefined,
  Mc: value => value,
  Ic: value => value,
  N: {useState: initial => [initial, () => {}]},
  o: {
    jsx: (type, props) => ({type, props}),
    jsxs: (type, props) => ({type, props}),
  },
  F: {
    document: async () => freshDocument,
    validate: async () => { validates++; return {status: "FILED", final_path: "Factures/Fixture/2026/facture.pdf"}; },
  },
});

const source = [
  section("function archiveDuplicateInfo", "function ArchiveVerificationErrors"),
  section("function filingArchiveCheckPending", "function detailFilingSameProposal"),
  section("function ArchiveDuplicateNotice", "function ArchiveScanControl"),
  section("function quickFilingReady", "async function docPilotFetch"),
].join("\n");
vm.runInContext(source, context);

const details = {supplier: 1, creditor: 2, kind: "invoice", date: "2026-07-06", amount: "88.85", currency: "CHF"};
function doc(evidence, otherConfidence = {}) {
  return {
    id: 42, status: "TO_VALIDATE", legal_entity_id: 1, creditor_id: 2,
    proposed_filename: "facture.pdf", proposed_path: "Factures/Fixture/2026",
    invoice_date: details.date, amount_minor: 8885, currency: "CHF",
    confidence: {archive_duplicate: {detail: JSON.stringify(evidence)}, ...otherConfidence},
  };
}
const legacy = doc({matches: [], verification_complete: false});
const verified = doc({matches: [], verification_complete: true, scan_complete: false, scan_message: "Scan incomplet : 419 erreurs"});
const unknown = doc({matches: [], verification_complete: false, scan_complete: false, targeted_message: "Une copie possible est inaccessible."});
const duplicate = doc({matches: ["Factures/Copie.pdf"], verification_complete: true, scan_complete: false});
const semantic = doc({matches: [], verification_complete: true, scan_complete: false}, {
  automatic: {detail: JSON.stringify({reasons: ["Même fournisseur, société et numéro de facture."]})},
});

function blockers(document, fields = details) {
  return Array.from(context.detailFilingBlockers(document, fields));
}
assert.deepEqual(blockers(verified), [], "Unreadable files unrelated to this invoice must not disable filing");
assert.match(blockers(verified, {...details, amount: ""})[0], /total/);
assert.deepEqual(blockers(unknown), ["Une copie possible est inaccessible."]);
assert.match(blockers(duplicate)[0], /doublon/);
assert.match(blockers(semantic)[0], /doublon/);
assert.match(blockers(doc({verification_complete: true}))[0], /contrôle des doublons/);
assert.match(blockers({...verified, confidence: {}})[0], /contrôle des doublons/);
const generalNotice = context.ArchiveDuplicateNotice({doc: verified});
assert.equal(generalNotice.props.role, "status");
assert.match(JSON.stringify(generalNotice), /Scan général de l’archive incomplet/);
assert.equal(context.ArchiveDuplicateNotice({doc: duplicate}).props.role, "alert");
assert.equal(context.ArchiveDuplicateNotice({doc: semantic}).props.role, "alert");
assert.match(JSON.stringify(context.ArchiveDuplicateNotice({doc: unknown})), /Une copie possible est inaccessible/);

function filingButton(node) {
  if (Array.isArray(node)) return node.map(filingButton).find(Boolean);
  if (!node || typeof node !== "object") return undefined;
  if (node.type === "button" && node.props.children === "Valider et classer") return node;
  return filingButton(node.props?.children);
}
function queueButton(document) {
  return filingButton(context.QuickFiling({docs: [document], onChanged: () => {}, onOpen: () => {}, simulation: false}));
}

(async function testQueue() {
  assert.equal(queueButton(unknown), undefined);
  assert.equal(queueButton(duplicate), undefined);
  assert.equal(queueButton(semantic), undefined);
  const button = queueButton(legacy);
  assert(button, "The queue offers a fresh check when only legacy archive evidence is available");
  freshDocument = unknown;
  await button.props.onClick();
  assert.equal(validates, 0, "The queue must not submit filing with an inaccessible candidate");
  freshDocument = duplicate;
  await button.props.onClick();
  assert.equal(validates, 0, "The queue must not submit filing with a confirmed duplicate");
  freshDocument = verified;
  await button.props.onClick();
  assert.equal(validates, 1, "A positive check permits filing while the general archive scan is incomplete");
  const review = section("Ol=async E=>", "const filingBlockers=");
  assert(review.indexOf("filingArchiveCheckPending(corrected)") < review.indexOf("F.validate(l.id,E)"));
  console.log("PASS: the detail and queue use the document result without hiding unrelated archive errors.");
})().catch(error => { console.error(error); process.exitCode = 1; });
