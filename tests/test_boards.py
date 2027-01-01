import json
from collections import Counter
from datetime import date

import pytest

from conftest import NOW
from fetch import boards
from fetch.simplify import SourceError
from filtering.ranking import fresh
from filtering.rules import apply_rules
from links import Board, board_of, posting_key

GREENHOUSE = {"jobs": [
    {"id": 7, "title": "Software Engineer ", "absolute_url": "https://acme.com/jobs?gh_jid=7",
     "location": {"name": "Irvine, CA; Remote"}, "first_published": "2025-12-20T10:00:00-05:00",
     "updated_at": "2025-12-30T10:00:00-05:00", "content": "&lt;p&gt;Hello&lt;/p&gt;"},
    {"id": 8, "title": None},
]}
LEVER = [{"id": "AB-1", "text": "Backend Engineer", "hostedUrl": "https://jobs.lever.co/acme/ab-1",
          "categories": {"location": "Austin, TX"}, "createdAt": 1766188800000,
          "workplaceType": "on-site", "description": "<p>Hi</p>", "lists": []}]
ASHBY = {"jobs": [
    {"id": "cd-2", "title": "Data Engineer", "jobUrl": "https://jobs.ashbyhq.com/acme/cd-2",
     "location": "HQ", "publishedAt": "2025-12-20T00:00:00.000+00:00", "isRemote": True,
     "address": {"postalAddress": {"addressLocality": "San Mateo", "addressRegion": "California",
                                   "addressCountry": "United States"}},
     "secondaryLocations": [{"location": "Munich"}], "descriptionHtml": "<p>Hi</p>"}]}


def test_reads_each_service():
    [green] = boards.parse("greenhouse", "Acme", GREENHOUSE)  # the bad one is skipped
    assert (green.job_id, green.title) == ("greenhouse:7", "Software Engineer")
    assert green.locations == ["Irvine, CA", "Remote"]
    assert green.original_date == date(2025, 12, 20) and green.workplace is None
    [lever] = boards.parse("lever", "Acme", LEVER)
    assert (lever.job_id, lever.workplace) == ("lever:ab-1", "in person")
    assert lever.original_date == date(2025, 12, 20)
    [ashby] = boards.parse("ashby", "Acme", ASHBY)
    assert ashby.locations == ["Remote in San Mateo, California, United States",
                               "Remote in Munich"]


@pytest.mark.parametrize("url, board, key", [
    ("https://boards.greenhouse.io/Acme/jobs/7?x=1", Board("greenhouse", "acme"), "greenhouse:7"),
    ("https://job-boards.greenhouse.io/embed/job_app?for=acme&token=7",
     Board("greenhouse", "acme"), "greenhouse:7"),
    ("https://acme.com/careers?gh_jid=7", None, "greenhouse:7"),
    ("https://jobs.lever.co/acme/AB-1/apply", Board("lever", "acme"), "lever:ab-1"),
    ("https://jobs.ashbyhq.com/Acme%20Labs/cd-2/application", Board("ashby", "acme labs"),
     "ashby:cd-2"),
    ("https://acme.wd5.myworkdayjobs.com/x/job/1", None, None),
])
def test_links(url, board, key):
    assert board_of(url) == board and posting_key(url) == key


def keep_all(jobs):
    return jobs, Counter()


def test_fetch_survives_failures_but_check_reports_an_outage(monkeypatch):
    def download(board):
        if board.slug == "down":
            raise TimeoutError
        return json.dumps(GREENHOUSE).encode()

    monkeypatch.setattr(boards, "_download", download)
    up, down = Board("greenhouse", "acme"), Board("greenhouse", "down")
    both = {up: "Acme", down: "Down"}
    result = boards.fetch(both, keep_all)
    assert (len(result.jobs), result.failed) == (1, 1)
    boards.check(result, both)
    with pytest.raises(SourceError):
        boards.check(boards.fetch({down: "Down"}, keep_all), {down: "Down"})


def test_no_requests_after_the_time_budget(monkeypatch):
    monkeypatch.setattr(boards, "_download", lambda board: pytest.fail("made a request"))
    assert boards.fetch({Board("lever", "a"): "A"}, keep_all, budget_seconds=-1).failed == 1


def test_list_copy_of_a_board_job_is_dropped_and_counts_as_a_repeat(make_job):
    listed = make_job("uuid", url="https://boards.greenhouse.io/acme/jobs/7")
    other = make_job("other")
    result = boards.Result(open_keys={"greenhouse:7"})
    assert boards.without_copies([listed, other], result) == [other]
    [from_board] = boards.parse("greenhouse", "Acme", GREENHOUSE)
    assert from_board.keys & listed.keys == {"greenhouse:7"}


def test_known_date_uses_the_posting_limit_and_skips_the_page(make_job, make_config):
    cfg = make_config()
    jobs = [make_job("20", days_old=20, original_date=date(2025, 12, 12)),
            make_job("22", days_old=22, original_date=date(2025, 12, 10))]
    kept, removed = apply_rules(jobs, cfg, NOW)
    assert [j.job_id for j in kept] == ["20"] and removed["too_old"] == 1
    assert fresh(kept[0], cfg, NOW.date(), lambda url: pytest.fail("opened the page"))


@pytest.mark.parametrize("title, description, kept", [
    ("Software Engineer", "<li>3+ years of professional experience</li>", False),
    ("Software Engineer", "&lt;li&gt;5 - 7 years of software experience", False),
    ("Software Engineer", "1-3 years of experience, or 4 years of experience with Go", True),
    ("Software Engineer", "We have grown for 10 years. No experience needed", True),
    ("Software Engineer", "3-5 years building production APIs", False),
    ("Software Engineer", "3+ years in forward deployed engineering", False),
    ("Software Engineer", "0 to 2 years building software; 5+ years is a plus", True),
    ("Software Engineer", "", True),
    ("Junior Software Engineer", "3+ years of experience", True),
])
def test_experience_in_the_description(make_job, make_config, title, description, kept):
    job = make_job(title=title, description=description)
    assert bool(apply_rules([job], make_config(), NOW)[0]) is kept
