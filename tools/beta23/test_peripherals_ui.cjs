const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const source = fs.readFileSync(`${__dirname}/scanner_ui.js`, 'utf8').replace('export function', 'function');
const scannerId = 'escl-api:scanner';
const secondScanner = 'wia:scanner';
const printerId = 'windows:printer';
const secondPrinter = 'windows:second-printer';

async function main() {
  let scanners = {
    devices: [
      { id: scannerId, name: 'Scanner réseau', backend: 'escl', approved: true, detected: true },
      { id: secondScanner, name: 'Scanner USB', backend: 'wia', detected: true },
    ],
    default_device_id: scannerId,
  };
  let printers = {
    supported: true,
    detected: true,
    devices: [
      { id: printerId, name: 'Imprimante réseau', windows_default: true },
      { id: secondPrinter, name: 'Imprimante USB' },
    ],
    selected_device_id: printerId,
    preferred_device_id: null,
    preferred_device_name: null,
    message: 'Imprimante détectée par Windows.',
  };
  const scanState = { supported: true, running: false, pages: 1, pdf_available: true, session: 'previous' };
  const values = [], refs = [], effects = [], urls = [], mutations = [];
  const timers = new Map(), handlers = new Map();
  let stateIndex, refIndex, effectIndex;
  let pendingPrinterRead;
  let delayPrinterRead = false;

  const response = value => ({ ok: true, json: async () => value });
  const renderNode = (type, props) => ({ type, props });
  const context = vm.createContext({
    encodeURIComponent,
    window: {
      setInterval: (fn, delay) => { timers.set(delay, fn); return delay; },
      clearInterval: delay => timers.delete(delay),
      addEventListener: (event, fn) => handlers.set(event, fn),
      removeEventListener: event => handlers.delete(event),
    },
    fetch: async (url, options = {}) => {
      urls.push(url);
      if (options.method === 'POST') {
        const body = JSON.parse(options.body);
        mutations.push({ url, body });
        if (url === '/api/v1/printers') {
          printers = { ...printers, preferred_device_id: body.device, selected_device_id: body.device || printerId };
          return response(printers);
        }
        scanners.default_device_id = body.device;
        return response(scanState);
      }
      if (url.startsWith('/api/v1/printers')) {
        if (delayPrinterRead) {
          const snapshot = printers;
          return new Promise(resolve => { pendingPrinterRead = () => resolve(response(snapshot)); });
        }
        return response(printers);
      }
      return response(url.startsWith('/api/v1/scanner/devices') ? scanners : scanState);
    },
    N: {
      useState: initial => {
        const index = stateIndex++;
        values[index] ??= initial;
        return [values[index], next => { values[index] = typeof next === 'function' ? next(values[index]) : next; }];
      },
      useRef: initial => {
        const index = refIndex++;
        return refs[index] ?? (refs[index] = { current: initial });
      },
      useEffect: effect => { effects[effectIndex++] ??= effect; },
    },
    o: { Fragment: 'fragment', jsx: renderNode, jsxs: renderNode },
  });
  vm.runInContext(source, context);

  const props = { onChanged() {}, onImportFile() {}, renderDocument() {} };
  const render = () => {
    stateIndex = refIndex = effectIndex = 0;
    return context.ScannerPanel(props);
  };
  function find(node, predicate) {
    if (!node || typeof node !== 'object') return;
    if (predicate(node)) return node;
    for (const child of Array.isArray(node) ? node : [node.props?.children]) {
      const match = find(child, predicate);
      if (match) return match;
    }
  }
  const control = id => find(render(), node => node.props?.id === id);
  const button = name => find(render(), node => node.type === 'button' && node.props.children === name);
  const settle = () => new Promise(resolve => setImmediate(resolve));
  const select = (id, value) => control(id).props.onChange({ target: { value } });

  render();
  const cleanups = effects.map(effect => effect());
  await settle();
  assert.equal(control('scanner-device').props.value, scannerId);
  assert.equal(control('printer-device').props.value, '');
  assert.match(JSON.stringify(control('printer-device')), /Sélection automatique · Imprimante réseau/);
  const preview = find(render(), node => node.type === 'iframe');
  assert.equal(preview.props.style.maxWidth, 720);
  assert.match(preview.props.src, /#toolbar=0&navpanes=0&view=Fit$/);

  delayPrinterRead = true;
  handlers.get('focus')();
  await settle();
  assert.equal(button('Recherche des imprimantes…').props.disabled, true);
  await select('printer-device', secondPrinter);
  delayPrinterRead = false;
  pendingPrinterRead();
  await settle();
  assert.equal(control('printer-device').props.value, secondPrinter, 'A stale background read cannot undo a new printer choice');
  assert.equal(control('scanner-device').props.value, scannerId, 'Changing the printer preserves the scanner');

  await select('scanner-device', secondScanner);
  assert.equal(control('scanner-device').props.value, secondScanner);
  assert.equal(control('printer-device').props.value, secondPrinter, 'Changing the scanner preserves the printer');
  assert.deepEqual(mutations, [
    { url: '/api/v1/printers', body: { device: secondPrinter } },
    { url: '/api/v1/scanner', body: { action: 'select', device: secondScanner } },
  ]);

  scanState.running = true;
  await timers.get(1500)();
  const previousRequestCount = urls.length;
  timers.get(60_000)();
  await settle();
  assert.deepEqual(urls.slice(previousRequestCount), ['/api/v1/printers'], 'Printer discovery stays independent of scanner acquisition');
  scanState.running = false;
  await timers.get(1500)();

  printers = { ...printers, devices: printers.devices.filter(device => device.id !== secondPrinter), preferred_device_name: 'Imprimante USB', selected_device_id: null, message: 'Imprimante mémorisée introuvable.' };
  scanners = { ...scanners, devices: scanners.devices.map(device => device.id === secondScanner ? { ...device, detected: false } : device) };
  timers.get(60_000)();
  await settle();
  assert.equal(control('printer-device').props.value, secondPrinter);
  assert.match(JSON.stringify(control('printer-device')), /Imprimante USB · non détectée/);
  assert.equal(control('scanner-device').props.value, secondScanner);
  assert.equal(button('Ajouter une page').props.disabled, true);
  assert.equal(button('Analyser et classer ici').props.disabled, false, 'A missing scanner must leave earlier captures usable');

  printers = { ...printers, detected: false, message: 'Windows ne répond pas à la recherche d’imprimantes.' };
  timers.get(60_000)();
  await settle();
  assert.match(JSON.stringify(control('printer-device')), /Imprimante USB · statut inconnu/);

  scanners = { ...scanners, devices: scanners.devices.map(device => ({ ...device, detected: true })) };
  await button('Actualiser les scanners').props.onClick();
  await button('Actualiser les imprimantes').props.onClick();
  assert.equal(button('Ajouter une page').props.disabled, false);
  assert(urls.includes('/api/v1/scanner/devices?refresh=true') && urls.includes('/api/v1/printers?refresh=true'));
  scanners = { ...scanners, devices: scanners.devices.map(device => ({ ...device, available: false })) };
  await button('Actualiser les scanners').props.onClick();
  assert.match(control('scanner-detection-status').props.children, /n’a pas pu être vérifiée/);
  assert.equal(button('Tester la connexion').props.disabled, false);

  await select('printer-device', '');
  assert.deepEqual(mutations.at(-1), { url: '/api/v1/printers', body: { device: null } });
  assert.equal(control('printer-device').props.value, '');

  cleanups.forEach(cleanup => cleanup?.());
  assert.equal(timers.size, 0);
  assert.equal(handlers.size, 0);
  console.log('PASS: independent device selections, stale discovery protection, automatic detection, missing device handling and scan preview preservation.');
}

main().catch(error => { console.error(error); process.exitCode = 1; });
