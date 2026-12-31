from datetime import date

import pytest
from botocore.exceptions import ClientError

from conftest import NOW
from main import deliver
from notify import render, ses
from storage.jobs import JobStore


class FakeTable:
    """Just enough of a DynamoDB table, returning one row per page."""

    def __init__(self):
        self.rows = {}

    def put_item(self, Item, ConditionExpression):
        if Item["job_id"] in self.rows:
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "PutItem")
        self.rows[Item["job_id"]] = Item

    def update_item(self, Key, ExpressionAttributeValues, **_):
        self.rows[Key["job_id"]] |= {"status": ExpressionAttributeValues[":sent"],
                                     "emailed_at": ExpressionAttributeValues[":now"]}

    def delete_item(self, Key):
        del self.rows[Key["job_id"]]

    def scan(self, ExclusiveStartKey=0, **_):
        rows = list(self.rows.values())
        page = {"Items": rows[ExclusiveStartKey:ExclusiveStartKey + 1]}
        if ExclusiveStartKey + 1 < len(rows):
            page["LastEvaluatedKey"] = ExclusiveStartKey + 1
        return page


class FakeSes:
    def __init__(self, status):
        self.status = status

    def send_email(self, **_):
        raise ClientError({"Error": {"Code": "X"},
                           "ResponseMetadata": {"HTTPStatusCode": self.status}}, "SendEmail")


def test_sent_jobs_are_recorded_and_never_sent_twice(make_job):
    table, sent = FakeTable(), []
    store, jobs = JobStore(table), [make_job("1"), make_job("2")]
    assert deliver(jobs, store, lambda *m: sent.append(m), NOW) == 2
    assert deliver(jobs, store, lambda *m: sent.append(m), NOW) == 0
    assert len(sent) == 1
    assert all(r["status"] == "sent" and r["emailed_at"] for r in table.rows.values())
    assert store.seen() == {"1", "2", jobs[0].fingerprint, jobs[1].fingerprint}


def test_unclear_send_failure_keeps_the_claim(make_job):
    table = FakeTable()

    def crash(*_):
        raise TimeoutError

    with pytest.raises(TimeoutError):
        deliver([make_job()], JobStore(table), crash, NOW)
    assert table.rows["1"]["status"] == "sending"


@pytest.mark.parametrize("status, rows_left", [(400, 0), (500, 1)])
def test_only_a_clear_rejection_releases_the_claim(make_job, status, rows_left):
    table = FakeTable()
    with pytest.raises((ses.EmailRejected, ClientError)):
        deliver([make_job()], JobStore(table),
                lambda *m: ses.send(FakeSes(status), "a@x.com", "b@x.com", *m), NOW)
    assert len(table.rows) == rows_left


def test_nothing_to_send_sends_nothing():
    assert deliver([], JobStore(FakeTable()), lambda *_: pytest.fail("sent"), NOW) == 0


def test_email_contents(make_job):
    job = make_job(title="<b>Engineer</b>", url='https://example.com/"x')
    job.matched, job.notes = ["software role"], ["Degree requirement not listed"]
    text = render.text([job], NOW)
    for expected in (job.company, "Seattle, WA", "Added to list 1 day ago, original posting date unknown", "software role",
                     "Degree requirement not listed", job.url):
        assert expected in text
    assert "Application:" not in text
    job.original_date = date(2025, 12, 23)
    job.url = "https://acme.wd1.myworkdayjobs.com/job/1"
    text = render.text([job], NOW)
    assert "Posted 9 days ago" in text and "Added to list" not in text
    assert "Application: Workday, usually long (account needed)" in text
    job.url = 'https://example.com/"x'
    job.miles = 0
    assert "Seattle, WA (in your area)" in render.text([job], NOW)
    job.miles = 43
    assert "Seattle, WA (about 43 miles away)" in render.text([job], NOW)
    html = render.html([job], NOW)
    assert "<b>" not in html and '/"x' not in html
