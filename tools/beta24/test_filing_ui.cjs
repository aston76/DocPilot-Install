const assert = require('node:assert/strict');
const fs = require('node:fs');
const path = require('node:path');
const { spawnSync } = require('node:child_process');
const vm = require('node:vm');

function patchedBundle() {
  if (process.argv[2]) return fs.readFileSync(process.argv[2], 'utf8');
  const python = process.env.PYTHON || (process.platform === 'win32' ? 'python' : 'python3');
  const result = spawnSync(python, ['-c', [
    'from pathlib import Path',
    'from tools.beta24.patch_detail import patch_detail',
    'import sys',
    'source = Path("tools/beta20/web/assets/index-CEFd-v_U.js").read_text(encoding="utf-8")',
    'sys.stdout.buffer.write(patch_detail(source).encode("utf-8"))',
  ].join('\n')], { cwd: path.resolve(__dirname, '../..'), encoding: 'utf8' });
  assert.equal(result.status, 0, result.stderr || String(result.error || ''));
  return result.stdout;
}

const bundle = patchedBundle();
const start = bundle.indexOf('function detailFilingBlockers(');
const end = bundle.indexOf('function Np()', start);
const creditor = bundle.match(/function archiveCreditorAllowed\(name\)\{[^}]+\}/)?.[0];
assert(start > 0 && end > start && creditor);
const detail = bundle.slice(start, end) + '\n' + creditor;
const fields = ['proposed_path', 'proposed_filename', 'legal_entity_id', 'creditor_id', 'invoice_date', 'amount_minor', 'currency'];
const target = 'Factures/Fournisseur/2026';
const complete = { method: 'sha256', detail: JSON.stringify({ matches: [], verification_complete: true }) };
const incomplete = { method: 'sha256', detail: JSON.stringify({ matches: [], verification_complete: false }) };

function harness(initial, serverPath = target) {
  let stored = {
    id: 19, status: 'TO_VALIDATE', original_filename: 'scan.pdf',
    proposed_filename: 'scan.pdf', proposed_path: null, naming_choices: [],
    legal_entity_id: 3, creditor_id: 4, invoice_date: '2026-11-30', year: 2026,
    invoice_number: 'F2026', amount_minor: 12345, currency: 'CHF',
    confidence: { archive_duplicate: complete }, ...initial,
  };
  const events = [];
  const states = [], effectDeps = [];
  let stateIndex, effectIndex, effects;
  let proposalPath = target, mismatched = false;
  const placeholder = () => null;
  const element = (type, props) => ({ type, props });
  const context = vm.createContext({
    o: { Fragment: 'fragment', jsx: element, jsxs: element },
    N: {
      useState(initialValue) {
        const index = stateIndex++;
        if (!(index in states)) states[index] = initialValue;
        return [states[index], next => { states[index] = typeof next === 'function' ? next(states[index]) : next; }];
      },
      useEffect(effect, deps) {
        const index = effectIndex++;
        if (!effectDeps[index] || deps.some((value, i) => value !== effectDeps[index][i])) {
          effectDeps[index] = deps;
          effects.push(effect);
        }
      },
    },
    F: {
      document: async () => ({ ...stored }),
      entities: async () => [{ id: 3, name: 'Fournisseur', active: true }],
      creditors: async () => [{ id: 4, name: 'ViniWine Sàrl', active: true }],
      createEntity: async name => { events.push(['create', name]); return { id: 5, name, active: true }; },
      pdfUrl: id => `/pdf/${id}`,
      correct: async (id, updates) => {
        events.push(['correct', JSON.parse(JSON.stringify(updates))]);
        const { amount, ...fields } = updates;
        stored = { ...stored, ...fields, amount_minor: Math.round(Number(amount) * 100),
          proposed_filename: updates.proposed_filename || 'Fournisseur 2026-11-30.pdf',
          proposed_path: updates.proposed_path || serverPath };
        return { ...stored };
      },
      validate: async id => { events.push(['validate', id]); return { ...stored, status: 'FILED' }; },
    },
    fetch: async () => ({ ok: true, json: async () => ({
      root: 'C:/Archive', path: proposalPath,
      expected: { ...Object.fromEntries(fields.map(key => [key, stored[key]])), ...(mismatched ? { creditor_id: 9 } : {}) },
    }) }),
    pilotApiJson: response => response.json(),
    saveArchiveDocumentType: async () => {},
    archiveDocumentTypes: [['invoice', 'Facture']],
    archiveDocumentInfo: () => ({ document_type: 'invoice' }),
    archiveMonetary: kind => kind === 'invoice',
    archiveDuplicateInfo: doc => JSON.parse(doc.confidence?.archive_duplicate?.detail || '{}'),
    archiveSemanticDuplicateReason: () => '',
    archiveDuplicateFound: doc => {
      const evidence = JSON.parse(doc.confidence?.archive_duplicate?.detail || '{}');
      return evidence.matches?.length || evidence.verification_complete === false;
    },
    ga: value => value == null ? '' : String(value / 100),
    jp: value => value ? `${value}.pdf` : '', Ic: String, Mc: String, Fc: {},
    ge: placeholder, ProgramTrashButton: placeholder, ArchiveDuplicateNotice: placeholder, DocDiagnostics: placeholder,
  });
  vm.runInContext(detail, context);
  const render = () => {
    stateIndex = effectIndex = 0;
    effects = [];
    const tree = context.kp({ id: 19, onBack() {}, onChanged() {}, onDelete() {} });
    effects.forEach(effect => effect());
    return tree;
  };
  const settle = () => new Promise(resolve => setImmediate(resolve));
  function find(tree, predicate) {
    if (!tree || typeof tree !== 'object') return;
    if (predicate(tree)) return tree;
    for (const child of Array.isArray(tree) ? tree : [tree.props?.children]) {
      const match = find(child, predicate);
      if (match) return match;
    }
  }
  const input = predicate => find(render(), node => node.type === 'input' && predicate(node.props));
  const button = label => find(render(), node => node.type === 'button' && node.props.children === label);
  const setInput = (predicate, value) => input(predicate).props.onChange({ target: { value } });
  return {
    events, button, input, setInput,
    open: async () => { render(); await settle(); render(); await settle(); },
    text: () => JSON.stringify(render()),
    setProposal(path, mismatch = false) { proposalPath = path; mismatched = mismatch; },
    addArchiveEvidence(evidence) { stored = { ...stored, confidence: { archive_duplicate: evidence } }; },
  };
}

async function main() {
  const novel = harness({ legal_entity_id: null });
  await novel.open();
  assert.equal(novel.button('Préparer le classement').props.disabled, true);
  assert.match(novel.text(), /Choisissez le fournisseur/);
  assert.match(novel.text(), /ViniWine Sàrl/);
  novel.setInput(props => props.placeholder === 'Ou saisir le fournisseur', 'Nouveau fournisseur');
  assert.equal(novel.button('Préparer le classement').props.disabled, false);
  await novel.button('Préparer le classement').props.onClick();
  assert.deepEqual(novel.events.map(([method]) => method), ['create', 'correct']);
  assert.match(novel.text(), /Factures\/Fournisseur\/2026/);
  assert.match(novel.text(), /Fournisseur 2026-11-30\.pdf/);
  await novel.button('Valider et classer').props.onClick();
  assert.deepEqual(novel.events.map(([method]) => method), ['create', 'correct', 'correct', 'validate']);

  const fallback = harness({}, null);
  await fallback.open();
  await fallback.button('Préparer le classement').props.onClick();
  assert.equal(fallback.events.length, 1);
  assert(!Object.hasOwn(fallback.events[0][1], 'proposed_path'));
  assert.equal(fallback.input(props => props.placeholder === 'Factures/Fournisseur/2026').props.value, target);
  await fallback.button('Valider et classer').props.onClick();
  assert.equal(fallback.events[1][1].proposed_path, target);
  assert.equal(fallback.events[2][0], 'validate');

  const stale = harness({}, null);
  await stale.open();
  stale.setProposal(target, true);
  await stale.button('Préparer le classement').props.onClick();
  assert.match(stale.text(), /Les informations du document ont changé/);
  assert.equal(stale.button('Valider et classer'), undefined);

  const archive = harness({ confidence: { archive_duplicate: incomplete } });
  await archive.open();
  archive.setInput(props => props.placeholder === '629.80', '70.50');
  assert.equal(archive.button('Préparer le classement').props.disabled, true);
  assert.match(archive.text(), /La vérification de l’archive est incomplète/);
  archive.addArchiveEvidence(complete);
  await archive.button('Vérifier de nouveau l’archive').props.onClick();
  assert.equal(archive.input(props => props.placeholder === '629.80').props.value, '70.50');
  assert.equal(archive.button('Préparer le classement').props.disabled, false);
  assert.equal(archive.events.length, 0);

  const manual = harness({ proposed_path: target });
  await manual.open();
  manual.setInput(props => props.placeholder === 'Factures/Fournisseur/2026', 'Factures/Wine O Clock/2026');
  manual.setInput(props => props.id === 'pilot-custom-filename', 'Nom choisi');
  await manual.button('Valider et classer').props.onClick();
  assert.equal(manual.events[0][1].proposed_path, 'Factures/Wine O Clock/2026');
  assert.equal(manual.events[0][1].proposed_filename, 'Nom choisi');
  assert.equal(manual.events[1][0], 'validate');

  const changed = harness({ proposed_path: 'Factures/Ancien/2026' });
  await changed.open();
  await changed.button('Valider et classer').props.onClick();
  assert.deepEqual(changed.events.map(([method]) => method), ['correct']);
  assert.match(changed.text(), /Factures\/Fournisseur\/2026/);
  await changed.button('Valider et classer').props.onClick();
  assert.equal(changed.events.at(-1)[0], 'validate');

  console.log('PASS: Windows detail filing with absent, changed, manual and stale paths; live duplicate evidence preserves entered fields.');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
