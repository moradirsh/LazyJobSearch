import copy
import re
from dataclasses import replace
from datetime import date

import pytest
from botocore.exceptions import ClientError

from conftest import NOW
from main import deliver
from models import Review
from notify import render, ses
from storage.jobs import JobStore

URL = "https://page.example/"


class FakeTable:
    """Just enough of a DynamoDB table, returning one row per page."""

    def __init__(self):
        self.rows = {}

    def get_item(self, Key, **_):
        row = self.rows.get(Key["job_id"])
        return {"Item": copy.deepcopy(row)} if row else {}

    def put_item(self, Item, **_):
        if self.rows.get(Item["job_id"], {"status": "reviewed"})["status"] != "reviewed":
            raise ClientError({"Error": {"Code": "ConditionalCheckFailedException"}}, "PutItem")
        self.rows[Item["job_id"]] = Item

    def update_item(self, Key, UpdateExpression, ExpressionAttributeValues=None,
                    ExpressionAttributeNames=None, **_):
        row = self.rows.setdefault(Key["job_id"], dict(Key))

        def find(path):
            *parents, last = [(ExpressionAttributeNames or {}).get(p, p) for p in path.split(".")]
            spot = row
            for name in parents:
                spot = spot[name]
            return spot, last

        if UpdateExpression.startswith("REMOVE "):
            spot, name = find(UpdateExpression.removeprefix("REMOVE "))
            spot.pop(name, None)
        for path, default, value in re.findall(
                r"([#\w.]+) = (?:if_not_exists\([^,]+, (:\w+)\)|(:\w+))", UpdateExpression):
            spot, name = find(path)
            if value or name not in spot:
                spot[name] = copy.deepcopy(ExpressionAttributeValues[value or default])
        return {"Attributes": row}

    def scan(self, ExclusiveStartKey=0, **_):
        rows = list(self.rows.values())
        page = {"Items": rows[ExclusiveStartKey:ExclusiveStartKey + 1]}
        if ExclusiveStartKey + 1 < len(rows):
            page["LastEvaluatedKey"] = ExclusiveStartKey + 1
        return page


def test_sent_jobs_are_recorded_and_never_sent_twice(make_job):
    table, sent = FakeTable(), []
    store, jobs = JobStore(table), [make_job("1"), make_job("2")]

    def run():
        return deliver(jobs[:1], jobs[1:], store, lambda *m: sent.append(m), URL, NOW)

    assert (run(), run()) == (1, 0)
    [(subject, text, html)] = sent
    link = f"{URL}?code={table.rows['page']['code']}"
    assert subject == "1 new job for you" and link in text and link in html
    assert "Company 1" in text and "Company 2" not in text  # the near miss is page only
    assert all(table.rows[i]["status"] == "sent" for i in "12")
    assert set(table.rows["day:2026-01-01"]["cards"]) == {"1", "2"}
    assert store.load()[0] == {"1", "2", jobs[0].fingerprint, jobs[1].fingerprint}


def test_if_the_email_fails_the_jobs_are_on_the_page_and_not_repeated(make_job):
    table = FakeTable()

    def crash(*_):
        raise TimeoutError

    with pytest.raises(TimeoutError):
        deliver([make_job()], [], JobStore(table), crash, URL, NOW)
    assert table.rows["1"]["status"] == "sending" and "1" in JobStore(table).load()[0]
    assert "1" in table.rows["day:2026-01-01"]["cards"]


def test_nothing_new_sends_nothing_but_records_the_run():
    table = FakeTable()
    assert deliver([], [], JobStore(table), lambda *_: pytest.fail("sent"), URL, NOW) == 0
    assert list(table.rows) == ["page"] and table.rows["page"]["ran_at"] == NOW.isoformat()


def test_the_page_code_stays_the_same():
    store = JobStore(FakeTable())
    first = store.finish_run(NOW)
    assert len(first) >= 32 and store.finish_run(NOW) == first


def test_email_escapes_job_text(make_job):
    job = make_job(title="<b>Engineer</b>")
    assert "<b>" not in render.html([job], URL)


def test_card_facts(make_job):
    job = make_job(url="https://acme.wd1.myworkdayjobs.com/job/1", workplace="in person")
    job.matched, job.notes = ["software role"], ["Level not stated", "Visa not stated"]
    card = render.card(job, NOW, 0)
    assert (card["posted"], card["posted_known"]) == ("2025-12-31", False)
    assert card["application"] == "Workday, usually long (account needed)"
    assert card["matched"] == "software role" and "Level" in card["notes"]
    job.original_date, job.miles = date(2025, 12, 23), 43
    job.review = Review("entry", "hybrid", "strong", "Fits.", "Go", "v", "Python", "$90,000")
    card = render.card(job, NOW, 0)
    assert (card["posted"], card["posted_known"]) == ("2025-12-23", True)
    assert card["where"] == "Seattle, WA (about 43 miles away)"
    assert (card["workplace"], card["pay"], card["requires"]) == ("hybrid", "$90,000", "Python")
    assert card["notes"] == "Visa not stated"  # Claude read the level, so no title guess


def test_remote_jobs_are_labelled_and_miles_refer_to_an_office(make_job):
    job = make_job(locations=["Remote in USA", "NYC"])
    job.miles = 1500
    card = render.card(job, NOW, 0)
    assert card["workplace"] == "remote"
    assert "(closest office is about 1500 miles away)" in card["where"]
    for place in ("NYC", "Remote in Canada"):
        card = render.card(make_job(locations=[place]), NOW, 0)
        assert card["workplace"] == "hybrid or in person not stated"


def test_long_location_lists_are_shortened(make_job):
    card = render.card(make_job(locations=list("abcdef")), NOW, 0)
    assert card["where"] == "a; b; c; d; and 2 more"


def test_preview_sends_and_claims_nothing(monkeypatch, make_config, make_job):
    import boto3

    import config
    import main
    from fetch import boards, simplify

    table = FakeTable()
    cfg = make_config()
    monkeypatch.setenv("TABLE_NAME", "jobs")
    monkeypatch.setattr(boto3, "resource",
                        lambda name: type("R", (), {"Table": lambda self, n: table})())
    monkeypatch.setattr(config, "load", lambda path: replace(cfg, claude_model=""))
    monkeypatch.setattr(ses, "make_client", lambda: pytest.fail("made an email client"))
    monkeypatch.setattr(simplify, "fetch", lambda: [make_job()])
    monkeypatch.setattr(boards, "fetch", lambda companies, screen: boards.Result())
    monkeypatch.setattr(main, "choose", lambda *args: ([make_job()], []))
    assert "Company 1" in main.handler({"preview": True}, None)["preview"]
    assert table.rows == {}
