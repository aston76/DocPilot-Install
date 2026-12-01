const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const bundle = fs.readFileSync(process.argv[2], 'utf8');
assert(bundle.includes('ArchiveDuplicateNotice,{doc:l,onArchiveChecked:recheckFilingArchive}'));
assert(bundle.includes('archiveDuplicateFound(corrected)'), 'Filing must still check duplicate evidence');
const source = bundle.slice(bundle.indexOf('function ArchiveVerificationErrors'), bundle.indexOf('function ArchiveDuplicateNotice'));
const responses = [
  {running: false, scan_errors: 9, scan_error_examples: ['Factures/test.pdf : Fichier uniquement en ligne.']},
  {running: true, total_files: 9, processed_files: 1},
  {running: false, verification_complete: true, scan_errors: 0, scan_error_examples: []},
];
const hooks = [], effect = [], calls = [];
let slot = 0, nextPoll, checked = 0;
const context = vm.createContext({
  N: {
    useState(initial) {
      const id = slot++;
      if (!(id in hooks)) hooks[id] = initial;
      return [hooks[id], update => hooks[id] = typeof update === 'function' ? update(hooks[id]) : update];
    },
    useRef(initial) {
      const id = slot++;
      return hooks[id] ??= {current: initial};
    },
    useEffect(fn, deps) {
      const id = slot++;
      if (!hooks[id]) {
        hooks[id] = deps;
        effect.push(fn);
      }
    },
  },
  o: {
    jsx: (type, props) => typeof type === 'function' ? type(props) : {type, props},
    jsxs: (type, props) => ({type, props}),
  },
  V: async (url, options) => {
    calls.push([url, options?.method || 'GET']);
    return responses.shift();
  },
  window: {setTimeout: fn => {nextPoll = fn; return 1;}, clearTimeout() {}},
});
vm.runInContext(source, context);

function render() {
  slot = 0;
  return context.DocumentArchiveScan({docId: 19, onChecked: () => {checked++;}}).props.children;
}

async function test() {
  const button = () => render().find(node => node?.type === 'button');
  assert(button().props.disabled);
  const cleanup = effect.shift()();
  await new Promise(setImmediate);
  assert.match(JSON.stringify(render()), /Détail des erreurs.*uniquement en ligne/);
  assert.equal(button().props.disabled, false);
  button().props.onClick();
  await new Promise(setImmediate);
  assert(button().props.disabled);
  assert.match(JSON.stringify(render()), /1 \/ 9 fichiers parcourus/);
  assert.equal(checked, 0);
  await nextPoll();
  assert.equal(checked, 1);
  assert.equal(button().props.disabled, false);
  assert.deepEqual(calls, [
    ['/api/v1/documents/19/archive-verification', 'GET'],
    ['/api/v1/documents/19/archive-verification', 'POST'],
    ['/api/v1/documents/19/archive-verification', 'GET'],
  ]);
  cleanup();
  console.log('PASS: detailed archive errors, document-scoped rescan, progress and evidence refresh.');
}

test().catch(error => { console.error(error); process.exitCode = 1; });
