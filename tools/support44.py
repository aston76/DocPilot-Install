"""Coalesce recurring filing locks without changing the API response or local history."""
from build_beta37 import replace_one
from build_beta38 import support_source as source38


def support_source():
    src = replace_one(source38(), "        self.last_poll = OrderedDict()", """        self.last_poll = OrderedDict()
        self.filing_locks = OrderedDict()""")
    return replace_one(src, "            if not poll:", '''            if stage == "filing" and not poll:
                key = (method, path)
                if status == 423:
                    # No path or text leaves the process. Different reasons, documents
                    # and operations still get separate reports. Never replay a write.
                    detail = payload.get("detail")
                    reason = hashlib.sha256(json.dumps(detail, sort_keys=True).encode()).digest()
                    async with self.poll_lock:
                        prior = self.filing_locks.get(key)
                        if prior and prior[0] == reason and time.monotonic() - prior[1] < 120:
                            result = prior[2]
                        else:
                            result = await self.record(dict(base,code=code,http_status=status,**extra), op_uid)
                            if result:
                                self.filing_locks[key] = (reason, time.monotonic(), result)
                                self.filing_locks.move_to_end(key)
                                if len(self.filing_locks) > 128:
                                    self.filing_locks.popitem(last=False)
                    await activity(status, True)
                    return result
                self.filing_locks.pop(key, None)
            if not poll:''')
