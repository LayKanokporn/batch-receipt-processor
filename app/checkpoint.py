"""Remember finished rows so a re-run after a crash skips them (no double emails)."""
from __future__ import annotations

import json
import os
from pathlib import Path


class Checkpoint:
    def __init__(self, path: Path):
        self.path = path
        self.done: dict[str, str] = {}
        if path.exists():
            try:
                self.done = json.loads(path.read_text(encoding="utf-8"))
            except json.JSONDecodeError:
                self.done = {}  # a torn file means "start this workbook over", never crash

    def is_done(self, key: str) -> bool:
        return self.done.get(key) == "ok"  # failed rows are retried on the next run

    def mark(self, key: str, status: str) -> None:
        self.done[key] = status
        tmp = self.path.with_suffix(".tmp")
        tmp.write_text(json.dumps(self.done, sort_keys=True), encoding="utf-8")
        os.replace(tmp, self.path)  # atomic: a crash leaves the old file or the new one
