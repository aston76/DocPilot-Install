"""Closed vocabulary shared by the Windows client and the support receiver."""
import re
import uuid
from datetime import datetime

EVENTS = frozenset({
    "ui.error", "ui.unhandled_rejection", "import.error", "import.pdf_link",
    "import.empty_drop", "scan.error", "archive.error", "filing.error",
    "filing.proposal_error", "filing.archive_blocked", "support.manual",
    "support.retest", "api.error",
})
STAGES = frozenset({"interface", "import", "scan", "archive", "filing", "support"})
STATUSES = frozenset({"failed", "error", "blocked", "unavailable", "cancelled", "resolved"})
SOURCES = frozenset({"drop", "picker", "scanner", "browser", "backend", "manual"})
CODES = frozenset({
    "http_error", "internal_error", "network_error", "empty_drop", "pdf_link",
    "unhandled_rejection", "script_error", "user_report", "archive_incomplete",
    "device_unavailable", "user_confirmed", "timeout_10060", "sqlite_busy", "sqlite_error",
    "archive_unreadable", "wia_offline", "wia_communication", "wia_busy", "wia_warmup",
    "wia_empty", "wia_jam", "wia_cover", "wia_lamp", "wia_driver", "permission_denied",
})
_FIELDS = {"event": EVENTS, "stage": STAGES, "status": STATUSES, "source": SOURCES, "code": CODES}
_METRICS = {"http_status": (100, 599), "count": (0, 1000), "line": (1, 10_000_000), "column": (1, 10_000_000)}
REFERENCE = re.compile(r"DP-[A-F0-9]{12}")
VERSION = re.compile(r"v[0-9]{1,3}\.[0-9]{1,3}\.[0-9]{1,3}(?:-beta\.[0-9]{1,4})?")
_TIMESTAMP = re.compile(r"\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}Z", re.ASCII)
_ENVELOPE = {"schema", "reference", "event_id", "occurred_at", "version"}


def valid_event(value):
    if not isinstance(value, dict) or "event" not in value:
        return False
    for key, item in value.items():
        if key in _FIELDS:
            if not isinstance(item, str) or item not in _FIELDS[key]:
                return False
        elif key == "site":
            if not isinstance(item, str) or not re.fullmatch(r"[a-f0-9]{12}", item):
                return False
        elif key in _METRICS:
            lower, upper = _METRICS[key]
            if type(item) is not int or not lower <= item <= upper:
                return False
        else:
            return False
    return (value["event"] == "support.retest") == (value.get("status") == "resolved")


def validate_report(report):
    if not isinstance(report, dict) or not _ENVELOPE.issubset(report):
        return False
    if type(report["schema"]) is not int or report["schema"] != 1:
        return False
    for key, pattern in (("reference", REFERENCE), ("version", VERSION), ("occurred_at", _TIMESTAMP)):
        if not isinstance(report[key], str) or not pattern.fullmatch(report[key]):
            return False
    try:
        identifier = uuid.UUID(report["event_id"])
        if identifier.version != 4 or str(identifier) != report["event_id"]:
            return False
        datetime.strptime(report["occurred_at"], "%Y-%m-%dT%H:%M:%SZ")
    except (ValueError, TypeError, AttributeError):
        return False
    return valid_event({key: val for key, val in report.items() if key not in _ENVELOPE})
