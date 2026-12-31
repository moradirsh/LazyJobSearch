import urllib.error
from datetime import date

import pytest

from conftest import NOW
from fetch import job_page
from fetch.job_page import PostingDates, find_date
from filtering.ranking import fresh, pick
from notify.application import describe

TODAY = NOW.date()  # 2026-01-01
URL = "https://jobs.example.com/1"
PAGE = '<script type="application/ld+json">{"datePosted": "2025-12-20"}</script>'


@pytest.mark.parametrize("html, expected", [
    (PAGE, date(2025, 12, 20)),
    ('{\\"datePosted\\":\\"2025-12-20T08:00:00Z\\"}', date(2025, 12, 20)),
    (PAGE + PAGE, date(2025, 12, 20)),
    ("<p>Posted 30+ days ago</p>", None),
    ('{"datePosted": "2025-13-45"}', None),
    ('{"datePosted": "2027-01-01"}', None),
    (PAGE + '{"datePosted": "2024-01-01"}', None),  # two dates: unclear
])
def test_find_date(html, expected):
    assert find_date(html, TODAY) == expected


def http_error(code):
    return urllib.error.HTTPError(URL, code, "", {}, None)


@pytest.mark.parametrize("robots, page, expected", [
    ("", PAGE, date(2025, 12, 20)),
    (http_error(404), PAGE, date(2025, 12, 20)),
    ("User-agent: *\nDisallow: /", PAGE, None),
    (http_error(403), PAGE, None),
    ("", http_error(429), None),
    (TimeoutError(), PAGE, None),
])
def test_lookup_follows_robots_and_survives_errors(monkeypatch, robots, page, expected):
    def download(url):
        result = robots if url.endswith("/robots.txt") else page
        if isinstance(result, Exception):
            raise result
        return result

    monkeypatch.setattr(job_page, "_download", download)
    assert PostingDates(TODAY, pause_seconds=0).lookup(URL) == expected


def test_no_requests_after_the_time_budget(monkeypatch):
    monkeypatch.setattr(job_page, "_download", lambda url: pytest.fail("made a request"))
    assert PostingDates(TODAY, budget_seconds=-1).lookup(URL) is None


@pytest.mark.parametrize("posted, expected", [
    (date(2025, 12, 11), True), (date(2025, 12, 10), False), (None, True),
])
def test_fresh_allows_21_days_and_unknown(make_job, make_config, posted, expected):
    assert fresh(make_job(), make_config(), TODAY, lambda url: posted) is expected


def test_stale_job_is_replaced_and_later_pages_are_not_opened(make_job, make_config):
    jobs, opened = [make_job(str(n), days_old=n) for n in range(1, 6)], []

    def is_fresh(job):
        opened.append(job.job_id)
        return job.job_id != "1"

    picked = pick(jobs, set(), make_config(email={"max_jobs": 2}), is_fresh)
    assert [j.job_id for j in picked] == ["2", "3"] and opened == ["1", "2", "3"]


@pytest.mark.parametrize("url, expected", [
    ("https://boards.greenhouse.io/acme/jobs/1", "Greenhouse, usually quick (no account)"),
    ("https://workforcenow.adp.com/x", "ADP, length varies (may need an account)"),
    ("https://notadp.com/x", None),
    ("https://careers.example.com/adp.com", None),
])
def test_application_software(url, expected):
    assert describe(url) == expected
