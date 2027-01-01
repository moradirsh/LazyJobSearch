import base64
import json
from datetime import timedelta

import pytest

from conftest import NOW
from main import cards
from models import Review
from storage.jobs import JobStore
from test_delivery import FakeTable
from web import page

DAY = "2026-01-01"


@pytest.fixture
def site(make_job):
    """A page with two picked jobs and one near miss."""
    table = FakeTable()
    review = Review("entry", "remote", "strong", "Uses <i>Python</i>.", "Go", "v", "CS degree", "$1")
    jobs = [make_job("greenhouse:7", title="<b>Engineer</b>", review=review), make_job("2")]
    store = JobStore(table)
    store.save_day(cards(jobs, [make_job("3")], NOW), NOW)
    table.code = store.finish_run(NOW)
    return table


def ask(table, method="GET", form=None, now=NOW, **query):
    return page.respond(method, {"code": table.code} | query, form or {}, table, now)


def answer(table, **form):
    return ask(table, "POST", {"day": DAY, "job": "greenhouse:7"} | form)


def saved(table):
    return {k: json.loads(v) for k, v in table.rows[f"day:{DAY}"]["answers"].items()}


def test_page_shows_the_jobs_safely(site):
    status, _, html = ask(site)
    assert status == 200 and "&lt;b&gt;Engineer&lt;/b&gt; at Company greenhouse:7" in html
    assert "<b>" not in html and "<i>" not in html
    for expected in ("Strong fit:", "CS degree", "$1", "(2 to answer)", "1 near miss:",
                     "Not read by Claude", "Thursday, January 1", "Checked just now."):
        assert expected in html


@pytest.mark.parametrize("code", ["", "wrong", "é"])
@pytest.mark.parametrize("method", ["GET", "POST"])
def test_without_the_code_nothing_is_shown_or_saved(site, code, method):
    form = {"day": DAY, "job": "2", "answer": "applied"}
    status, _, html = ask(site, method, form, code=code)
    assert status == 404 and "Engineer" not in html and saved(site) == {}


def test_before_the_first_run_no_code_works():
    assert page.respond("GET", {"code": ""}, {}, FakeTable(), NOW)[0] == 404


@pytest.mark.parametrize("form, expected", [
    ({"answer": "applied", "reason": "too_far", "note": "x"}, ("applied", "", "")),
    ({"answer": "passed", "reason": "too_far", "note": "x"}, ("passed", "too_far", "")),
    ({"answer": "passed", "reason": "other", "note": " a  b "}, ("passed", "other", "a b")),
    ({"answer": "passed", "reason": "other", "note": "x" * 999}, ("passed", "other", "x" * 200)),
])
def test_buttons_save_the_answer_and_undo_removes_it(site, form, expected):
    status, headers, _ = answer(site, **form)
    assert status == 303 and site.code in headers["Location"]
    value = saved(site)["greenhouse:7"]
    assert (value["answer"], value["reason"], value["note"]) == expected
    html = ask(site)[2]
    assert "(1 to answer)" in html and "1 answered" in html
    answer(site, answer="undo")
    assert saved(site) == {}


@pytest.mark.parametrize("form", [
    {}, {"answer": "deleted"}, {"answer": "passed"}, {"answer": "passed", "reason": "<b>"},
    {"answer": "applied", "job": "unknown"}, {"answer": "applied", "day": "2025-01-01"},
    {"answer": "applied", "day": "page"}])
def test_bad_forms_save_nothing(site, form):
    assert answer(site, **form)[0] == 400
    assert saved(site) == {} and set(site.rows) == {f"day:{DAY}", "page"}


def test_a_second_run_on_the_same_day_keeps_jobs_and_answers(site, make_job):
    answer(site, answer="applied")
    JobStore(site).save_day(cards([make_job("4")], [], NOW), NOW)
    assert len(site.rows[f"day:{DAY}"]["cards"]) == 4 and "greenhouse:7" in saved(site)


def test_week_line_counts_near_misses_apart(site):
    answer(site, answer="applied")
    answer(site, job="2", answer="passed", reason="company")
    answer(site, job="3", answer="applied")
    html = ask(site)[2]
    assert "Last 7 days: 2 jobs, 1 applied, 1 not interested." in html
    assert "You also applied to 1 near miss." in html
    later = ask(site, now=NOW + timedelta(days=7))[2]
    assert "Last 7 days: 0 jobs" in later and "something may be wrong" in later
    assert "No jobs yet" in ask(site, now=NOW + timedelta(days=14))[2]


def test_a_link_that_is_not_http_is_not_shown(site, make_job):
    JobStore(site).save_day(cards([make_job("5", url="javascript:alert(1)")], [], NOW), NOW)
    assert "javascript:" not in ask(site)[2]


def test_handler_reads_what_aws_sends(site, monkeypatch):
    import boto3

    monkeypatch.setenv("TABLE_NAME", "jobs")
    monkeypatch.setattr(boto3, "resource",
                        lambda name: type("R", (), {"Table": lambda self, n: site})())
    body = f"day={DAY}&job=greenhouse%3A7&answer=passed&reason=other&note=too+much+travel"
    reply = page.handler({"requestContext": {"http": {"method": "POST"}},
                          "rawQueryString": f"code={site.code}", "isBase64Encoded": True,
                          "body": base64.b64encode(body.encode()).decode()}, None)
    assert reply["statusCode"] == 303 and "Content-Security-Policy" in reply["headers"]
    assert saved(site)["greenhouse:7"]["note"] == "too much travel"
