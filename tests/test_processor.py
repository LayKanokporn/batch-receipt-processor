import json

import pytest

from app.processor import fetch_with_retry
from tests.conftest import PDF, FakeMailer, FakePortal, PermanentError, TransientError

A = ("R0000001", "a@example.com")
B = ("R0000002", "b@example.com")


def test_happy_path_sends_everything_and_files_the_workbook(env):
    env.workbook("w1.csv", [A, B])
    portal, mailer = FakePortal(), FakeMailer()
    s = env.run(portal, mailer)
    assert s.rows_ok == 2 and s.workbooks_ok == 1 and s.workbooks_review == 0
    assert (env.output / "w1.csv").exists() and not (env.inbox / "w1.csv").exists()
    assert (env.receipts / "R0000001.pdf").read_bytes() == PDF
    assert [r for _, r in mailer.sent] == ["R0000001", "R0000002"]


def test_one_login_for_many_workbooks_and_always_logout(env):
    env.workbook("w1.csv", [A])
    env.workbook("w2.csv", [B])
    portal = FakePortal()
    env.run(portal, FakeMailer())
    assert portal.logins == 1 and portal.logouts == 1


def test_logout_happens_even_when_the_run_crashes(env):
    env.workbook("w1.csv", [A])
    portal = FakePortal()
    with pytest.raises(KeyboardInterrupt):
        env.run(portal, FakeMailer(fail_on="R0000001"))
    assert portal.logouts == 1


def test_transient_errors_retry_with_backoff_then_succeed(env):
    env.workbook("w1.csv", [A])
    portal = FakePortal({"R0000001": [TransientError(), TransientError(), PDF]})
    waits = []
    s = env.run(portal, FakeMailer(), sleep=waits.append)
    assert s.rows_ok == 1 and waits == [0.5, 1.0]


def test_transient_error_that_never_clears_fails_the_row_not_the_run(env):
    env.workbook("w1.csv", [A, B])
    portal = FakePortal({"R0000001": [TransientError()]})
    mailer = FakeMailer()
    s = env.run(portal, mailer)
    assert s.rows_failed == 1 and s.rows_ok == 1
    assert [r for _, r in mailer.sent] == ["R0000002"]         # the next row still ran
    assert (env.review / "w1.csv").exists()


def test_permanent_error_is_not_retried(env):
    env.workbook("w1.csv", [A])
    portal = FakePortal({"R0000001": [PermanentError("not found")]})
    env.run(portal, FakeMailer())
    assert portal.fetches == ["R0000001"]


def test_non_pdf_download_is_rejected_and_nothing_is_written_or_sent(env):
    env.workbook("w1.csv", [A])
    mailer = FakeMailer()
    s = env.run(FakePortal({"R0000001": [b"<html>Server busy</html>" * 10]}), mailer)
    assert s.rows_failed == 1 and mailer.sent == []
    assert not (env.receipts / "R0000001.pdf").exists()


def test_bad_reference_or_email_never_reaches_the_portal(env):
    env.workbook("w1.csv", [("oops", "a@example.com"), ("R0000003", "not-an-email")])
    portal = FakePortal()
    s = env.run(portal, FakeMailer())
    assert s.rows_failed == 2 and portal.fetches == []


def test_workbook_with_wrong_columns_goes_to_review(env):
    env.workbook("bad.csv", [A], header="id,address")
    s = env.run(FakePortal(), FakeMailer())
    assert (env.review / "bad.csv").exists() and s.workbooks_review == 1


def test_crash_then_rerun_does_not_email_twice(env):
    env.workbook("w1.csv", [A, B, ("R0000003", "c@example.com")])
    mailer = FakeMailer(fail_on="R0000002")
    with pytest.raises(KeyboardInterrupt):
        env.run(FakePortal(), mailer)
    assert [r for _, r in mailer.sent] == ["R0000001"]
    assert (env.inbox / "w1.csv").exists()                      # not filed, so it will be re-run

    mailer2 = FakeMailer()
    s = env.run(FakePortal(), mailer2)
    assert [r for _, r in mailer2.sent] == ["R0000002", "R0000003"]   # R0000001 not sent again
    assert s.rows_skipped_resume == 1 and s.workbooks_ok == 1


def test_failed_rows_are_retried_on_the_next_run(env):
    env.workbook("w1.csv", [A])
    env.run(FakePortal({"R0000001": [PermanentError("down for maintenance")]}), FakeMailer())
    (env.inbox / "w1.csv").write_bytes((env.review / "w1.csv").read_bytes())  # operator re-queues
    s = env.run(FakePortal(), FakeMailer())
    assert s.rows_ok == 1 and (env.output / "w1.csv").exists()


def test_torn_checkpoint_file_means_start_over_not_crash(env):
    env.workbook("w1.csv", [A])
    env.state.mkdir(parents=True)
    (env.state / "w1.checkpoint.json").write_text("{not json", encoding="utf-8")
    assert env.run(FakePortal(), FakeMailer()).rows_ok == 1


def test_summary_file_lists_failures_with_reasons(env):
    env.workbook("w1.csv", [("oops", "a@example.com")])
    env.run(FakePortal(), FakeMailer())
    data = json.loads((env.state / "run_summary.json").read_text(encoding="utf-8"))
    assert data["rows_failed"] == 1 and "unexpected format" in data["failures"][0]["reason"]


def test_empty_inbox_does_not_log_in(env):
    portal = FakePortal()
    env.run(portal, FakeMailer())
    assert portal.logins == 0


def test_fetch_with_retry_gives_up_after_the_limit():
    portal = FakePortal({"R1": [TransientError()]})
    with pytest.raises(TransientError):
        fetch_with_retry(portal, "R1", attempts=3, sleep=lambda s: None)
    assert len(portal.fetches) == 3
