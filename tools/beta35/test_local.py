from datetime import datetime
from unittest.mock import patch
import local_filing as local

now = datetime(2026, 1, 1, 9, 0, 0)
failure = " [ERROR] Failed to find connection for server"
one = "2026-01-01T08:59:55" + failure
two = "2026-01-01T08:59:58" + failure
old = "2026-01-01T08:10:00" + failure
assert not local.recent_failures(one, now)
assert not local.recent_failures(old + "\n" + one, now)
assert not local.recent_failures(one + "\n" + one, now)
assert local.recent_failures(one + "\n" + two, now)
with patch.object(local, 'outage', return_value=True):
    assert local.interrupted("C:/SynologyDrive/Sample")
    assert not local.interrupted("C:/Elsewhere")
print("Outage signal, scope and stale records verified.")
