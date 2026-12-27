"""Reconcile a withdrawn mandatory update without weakening the normal update gate."""
import marshal
import struct
import zlib

from build_beta37 import replace_one
from build_beta39 import action_gate


RECONCILE = '''
    def confirms_installed(self, state):
        return (state.get("status") == "current" and state.get("verification_status") == "ok"
                and state.get("available") is False and state.get("latest") == self.current)

    async def reconcile_withdrawal(self, expected):
        # Only release a persisted lock when two new, independent reads agree
        # with the running binary. An outage or a lower version proves nothing.
        try:
            version, stale = await asyncio.to_thread(self.lookup)
            if stale or version != self.current:
                return
            release = await asyncio.to_thread(self.updater.latest_release)
            if (release["tag_name"] != self.current or self.closing or self.latest != expected
                    or not self.confirms_installed(self.updater.update_status())
                    or self.active or self.busy()):
                return
            path = self.path()
            try:
                persisted = json.loads(path.read_text(encoding="ascii"))["version"]
            except FileNotFoundError:
                pass
            else:
                if persisted != expected:
                    return
                path.unlink(missing_ok=True)
            self.latest = self.current
            self.offline = False
            self.checked_at = time.monotonic()
            self.retry_probe_at = self.last_attempt = float("-inf")
            self.install_status = "waiting"
        except (OSError, ValueError, KeyError, TypeError, RecursionError, RuntimeError):
            # Keep both the in-memory and on-disk requirement on any uncertainty.
            return
'''


def gate_source():
    # A malformed or missing freshness flag cannot be used to revoke a lock.
    src = replace_one(action_gate(), 'info.get("stale") is True', 'info.get("stale") is not False')
    src = replace_one(src, "        self.closing = False", """        self.closing = False
        self.reconciliation = None
        self.next_reconciliation = float("-inf")""")
    src = replace_one(src, "    def update_if_safe(self):", RECONCILE + "\n    def update_if_safe(self):")
    # Let the normal first install attempt run. Re-check only while a known,
    # still higher requirement conflicts with the completed GitHub check.
    src = replace_one(src, '        if state.get("status") == "checking" or now - self.last_attempt < RETRY:',
                      '''        if (now - self.last_attempt < RETRY and self.confirms_installed(state)
                and now >= self.next_reconciliation
                and (self.reconciliation is None or self.reconciliation.done())):
            self.next_reconciliation = now + 60
            self.reconciliation = asyncio.create_task(self.reconcile_withdrawal(self.latest))
        if state.get("status") == "checking" or now - self.last_attempt < RETRY:''')
    return replace_one(src, "            gate.loop = None", """            if gate.reconciliation and not gate.reconciliation.done():
                gate.reconciliation.cancel()
                with suppress(asyncio.CancelledError):
                    await gate.reconciliation
            gate.loop = None""")


def patch_modules(pyz: bytes) -> bytes:
    entries = marshal.loads(pyz[struct.unpack_from("!i", pyz, 8)[0]:])
    output = bytearray(pyz[:12])
    updated = []
    target = "docpilot_action_update"
    if sum(name == target for name, _ in entries) != 1:
        raise ValueError("Expected a single action update gate")
    for name, (kind, start, size) in entries:
        data = pyz[start:start + size]
        if name == target:
            filename = target + ".py"
            if marshal.loads(zlib.decompress(data)) != compile(action_gate(), filename, "exec"):
                raise ValueError("Unexpected beta 49 action update gate")
            data = zlib.compress(marshal.dumps(compile(gate_source(), filename, "exec")), 6)
        updated.append((name, (kind, len(output), len(data))))
        output.extend(data)
    struct.pack_into("!i", output, 8, len(output))
    output.extend(marshal.dumps(updated))
    return bytes(output)


def patch_ui(source: str) -> str:
    # The ordinary status alone cannot lift the gate. Re-read the action
    # endpoint after a successful check, and never replay the interrupted action.
    source = replace_one(source, 'if(state.status==="retry" || (restartSeen && state.status==="current")) {',
                         '''if(state.status==="retry" || state.status==="current") {
        const blocked=mandatory;''')
    return replace_one(source, 'showMandatory({...next,status:next.status || "retry"},false);',
                       '''if(!blocked || mandatory!==blocked)return;
        if(next.required===false && next.current===oldVersion && next.latest===oldVersion && safeVersion(oldVersion)) {
          clearInterval(poll);poll=null;mandatory=null;
          restartSeen=false;oldVersion=null;newVersion=null;dpPercent=0;
          if(!saved)clearCheckpoint();
          tell("La mise à jour n’est plus requise. Vous pouvez reprendre votre action.",null,null,undefined,false);
          return;
        }
        showMandatory({...next,status:next.status || "retry"},false);''')
