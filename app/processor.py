"""Process a folder of workbooks: fetch each receipt, verify it, email it, record it.

A workbook is a CSV with columns: ref, email. A workbook with any failed row is
moved to the review folder, otherwise to the output folder.
"""
from __future__ import annotations

import csv
import json
import os
import re
import time
from collections.abc import Callable
from dataclasses import dataclass, field
from pathlib import Path

from .checkpoint import Checkpoint
from .log import log
from .ports import Mailer, PermanentError, Portal, TransientError

REF_RE = re.compile(r"^R\d{6,10}$")
EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


@dataclass
class Summary:
    workbooks_ok: int = 0
    workbooks_review: int = 0
    rows_ok: int = 0
    rows_failed: int = 0
    rows_skipped_resume: int = 0
    logins: int = 0
    failures: list[dict] = field(default_factory=list)


def fetch_with_retry(portal: Portal, ref: str, attempts: int = 3, base: float = 0.5,
                     sleep: Callable[[float], None] = time.sleep) -> bytes:
    for attempt in range(1, attempts + 1):
        try:
            return portal.fetch_receipt(ref)
        except TransientError as exc:
            if attempt == attempts:
                raise
            delay = base * 2 ** (attempt - 1)
            log("WARNING", "fetch_retry", ref=ref, attempt=attempt, delay=delay,
                error=type(exc).__name__)
            sleep(delay)
    raise AssertionError("unreachable")


def check_pdf(data: bytes) -> None:
    if not data.startswith(b"%PDF-") or len(data) < 100:
        raise PermanentError("downloaded file is not a valid PDF")


def read_rows(path: Path) -> list[dict]:
    with path.open(newline="", encoding="utf-8") as fh:
        reader = csv.DictReader(fh)
        if reader.fieldnames is None or not {"ref", "email"} <= set(reader.fieldnames):
            raise ValueError("workbook must have columns: ref, email")
        return list(reader)


def write_atomic(path: Path, data: bytes) -> None:
    tmp = path.with_suffix(path.suffix + ".part")
    tmp.write_bytes(data)
    os.replace(tmp, path)


def run_batch(inbox: Path, receipts: Path, output: Path, review: Path, state: Path,
              portal: Portal, mailer: Mailer,
              sleep: Callable[[float], None] = time.sleep) -> Summary:
    for d in (receipts, output, review, state):
        d.mkdir(parents=True, exist_ok=True)
    summary = Summary()
    workbooks = sorted(inbox.glob("*.csv"))
    log("INFO", "batch_start", workbooks=len(workbooks))
    if not workbooks:
        return summary

    portal.login()               # one login for the whole batch, not one per workbook
    summary.logins += 1
    try:
        for wb in workbooks:
            _run_workbook(wb, receipts, output, review, state, portal, mailer, summary, sleep)
    finally:
        portal.logout()          # always release the session, even after a crash
    (state / "run_summary.json").write_text(
        json.dumps(summary.__dict__, indent=2, sort_keys=True), encoding="utf-8")
    log("INFO", "batch_end", ok=summary.workbooks_ok, review=summary.workbooks_review,
        rows_ok=summary.rows_ok, rows_failed=summary.rows_failed)
    return summary


def _run_workbook(wb, receipts, output, review, state, portal, mailer, summary, sleep):
    try:
        rows = read_rows(wb)
    except (ValueError, UnicodeDecodeError, csv.Error) as exc:
        log("ERROR", "workbook_invalid", workbook=wb.name, error=str(exc))
        summary.failures.append({"workbook": wb.name, "row": 0, "reason": "invalid workbook"})
        summary.workbooks_review += 1
        os.replace(wb, review / wb.name)
        return

    ckpt = Checkpoint(state / f"{wb.stem}.checkpoint.json")
    failed_here = 0
    for n, row in enumerate(rows, start=2):  # row 1 is the header
        ref, email = (row.get("ref") or "").strip(), (row.get("email") or "").strip()
        if ckpt.is_done(ref) and ref:
            summary.rows_skipped_resume += 1
            continue
        try:
            if not REF_RE.match(ref):
                raise PermanentError("reference has an unexpected format")
            if not EMAIL_RE.match(email):
                raise PermanentError("email address is not valid")
            pdf = fetch_with_retry(portal, ref, sleep=sleep)
            check_pdf(pdf)
            write_atomic(receipts / f"{ref}.pdf", pdf)
            mailer.send(email, ref, pdf)
            ckpt.mark(ref, "ok")
            summary.rows_ok += 1
            log("INFO", "row_ok", workbook=wb.name, row=n, ref=ref)
        except (PermanentError, TransientError) as exc:
            failed_here += 1
            summary.rows_failed += 1
            # Keep going: one bad row must not block the rest of the workbook.
            reason = str(exc) if isinstance(exc, PermanentError) else "portal kept failing"
            summary.failures.append({"workbook": wb.name, "row": n, "ref": ref, "reason": reason})
            ckpt.mark(ref or f"row{n}", "failed")
            log("ERROR", "row_failed", workbook=wb.name, row=n, ref=ref, reason=reason)

    if failed_here or any(v == "failed" for v in ckpt.done.values()):
        summary.workbooks_review += 1
        os.replace(wb, review / wb.name)
    else:
        summary.workbooks_ok += 1
        os.replace(wb, output / wb.name)
