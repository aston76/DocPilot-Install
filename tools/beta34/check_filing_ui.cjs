const assert = require('node:assert/strict');
const fs = require('node:fs');
const vm = require('node:vm');

const bundle = fs.readFileSync(process.argv[2], 'utf8');
const rules = /const ci=e=>[^\n]+;\s*[\s\S]*?(?=function ArchiveVerificationErrors)/.exec(bundle)[0];
const notice = /function ArchiveDuplicateNotice\(\{doc,onArchiveChecked\}\)\{[\s\S]*?\n\}/.exec(bundle)[0];
const scanNotice = /function showFilingArchiveScanNotice\(doc, info\) \{[\s\S]*?\n\}/.exec(bundle)[0];
const component = (_, props) => props;
const runtime = {o: {jsx: component, jsxs: component}, Ic: String, DocumentArchiveScan() {}};
vm.runInNewContext(rules + notice + scanNotice + '\nthis.evaluate = doc => ({\n'
  + 'notice: ArchiveDuplicateNotice({doc, onArchiveChecked: () => {}}),\n'
  + 'attention: ci(doc), duplicate: archiveDuplicateConfirmed(doc)\n'
  + '});', runtime);

const evidence = (matches, complete = true) => ({
  archive_duplicate: {detail: JSON.stringify({
    matches, scan_complete: complete, verification_complete: complete,
  })},
});
const matched = evidence(['Factures/Test/2026/Fixture.pdf'], false);
const filed = {status: 'FILED', integrity_verified: true, confidence: matched};
const result = runtime.evaluate(filed);
assert.equal(result.notice, null);
assert.equal(result.attention, false);
assert.equal(result.duplicate, false);
assert.equal(runtime.evaluate({...filed, status: 'STORED'}).duplicate, false);

for (const status of ['TO_VALIDATE', 'VALIDATED', 'DUPLICATE']) {
  const pending = runtime.evaluate({...filed, status});
  assert.equal(pending.notice.role, 'alert');
  assert.equal(pending.attention, true);
  assert.equal(pending.duplicate, true);
}
assert.equal(runtime.evaluate({...filed, integrity_verified: false}).notice.role, 'alert');
assert.equal(runtime.evaluate({status: 'TO_VALIDATE', confidence: evidence([], false)}).notice.role, 'status');
assert.equal(runtime.evaluate({status: 'TO_VALIDATE', confidence: evidence([])}).notice, null);
console.log('Verified document is silent; actual duplicates and incomplete checks remain visible.');
