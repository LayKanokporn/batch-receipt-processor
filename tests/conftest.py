import pytest

from app.ports import PermanentError, TransientError

PDF = b"%PDF-1.4\n" + b"x" * 200


class FakePortal:
    def __init__(self, script=None):
        self.script = script or {}   # ref -> results (bytes or Exception), consumed in order
        self.logins = self.logouts = 0
        self.fetches = []

    def login(self):
        self.logins += 1

    def logout(self):
        self.logouts += 1

    def fetch_receipt(self, ref):
        self.fetches.append(ref)
        queue = self.script.get(ref)
        if not queue:
            return PDF
        item = queue.pop(0) if len(queue) > 1 else queue[0]
        if isinstance(item, Exception):
            raise item
        return item


class FakeMailer:
    def __init__(self, fail_on=None):
        self.sent = []
        self.fail_on = fail_on

    def send(self, to, ref, pdf):
        if ref == self.fail_on:
            raise KeyboardInterrupt("simulated crash")   # not an Exception: models a hard stop
        self.sent.append((to, ref))


class Env:
    def __init__(self, root):
        self.inbox, self.receipts = root / "in", root / "receipts"
        self.output, self.review, self.state = root / "out", root / "review", root / "state"
        self.inbox.mkdir()

    def workbook(self, name, rows, header="ref,email"):
        body = "\n".join(f"{r},{e}" for r, e in rows)
        (self.inbox / name).write_text(f"{header}\n{body}\n", encoding="utf-8")

    def run(self, portal, mailer, sleep=lambda s: None):
        from app.processor import run_batch
        return run_batch(self.inbox, self.receipts, self.output, self.review, self.state,
                         portal, mailer, sleep)


@pytest.fixture
def env(tmp_path):
    return Env(tmp_path)


__all__ = ["PDF", "FakePortal", "FakeMailer", "PermanentError", "TransientError"]
