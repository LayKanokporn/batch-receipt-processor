# batch-receipt-processor

[![CI](https://github.com/LayKanokporn/batch-receipt-processor/actions/workflows/ci.yml/badge.svg)](https://github.com/LayKanokporn/batch-receipt-processor/actions/workflows/ci.yml) ![Python 3.10+](https://img.shields.io/badge/python-3.10%2B-3776ab?logo=python&logoColor=white) ![pytest](https://img.shields.io/badge/tested_with-pytest-0a9edc?logo=pytest&logoColor=white)

Processes a folder of spreadsheets on a schedule. Each row names a receipt: the
tool downloads it from a portal, checks it is a real PDF, emails it, and records
the row. It survives crashes without sending anything twice.

> **Clean-room project.** Written from scratch against an invented portal and
> mail interface (fakes in the tests). No code, data, system names or URLs from
> any employer or client.

## Behaviour

- One portal login per batch, always logged out afterwards (even after a crash).
- Transient errors retry with exponential backoff; permanent ones fail the row immediately.
- A bad row never stops the rest of its workbook.
- Downloads are written to a temp file then renamed, so a half file never looks complete.
- A per-workbook checkpoint records finished rows. After a crash, a re-run skips
  them, so nobody gets a second email. Failed rows are retried.
- Workbooks with any failure go to a `review` folder; clean ones go to `out`.
- `run_summary.json` lists every failure with its row number and reason.

## Run

```bash
pip install -r requirements-dev.txt
pytest -q
```

15 tests, including the crash-and-resume case. I broke each safeguard on purpose
(resume, logout, PDF check, backoff, retry limit) and confirmed a test failed each time.

## Limits

- The portal and mailer are interfaces; real adapters (browser automation, SMTP) are not included.
- A crash between "email sent" and "checkpoint written" can still send one duplicate.
  Fixing that needs the mail system to support an idempotency key.
- Single process only. Two instances on the same folder would race.
