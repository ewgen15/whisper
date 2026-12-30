"""State of the home server's nightly backup, for the daily alert (.github/workflows/backup-check.yml)."""
import os
import time

_DEFAULT = "/data/backup-status/last-status"   # "OK <unix time>" or "FAIL <unix time>"
_MAX_AGE = 26 * 3600                           # nightly, with some slack


def backup_state() -> str:
    """ok | failed | stale | unknown (no readable status file)."""
    try:
        with open(os.getenv("BACKUP_STATUS_FILE", _DEFAULT)) as f:
            result, stamp = f.read().split()[:2]
        age = time.time() - int(stamp)
    except (OSError, ValueError):
        return "unknown"
    if result == "FAIL":
        return "failed"
    if result != "OK":
        return "unknown"
    return "ok" if age < _MAX_AGE else "stale"
