import json
import sys
import time


def log(level: str, event: str, **fields) -> None:
    """One JSON object per line. Never pass raw document text or secrets here."""
    record = {"ts": round(time.time(), 3), "level": level, "event": event, **fields}
    print(json.dumps(record, sort_keys=True, default=str), file=sys.stderr, flush=True)
