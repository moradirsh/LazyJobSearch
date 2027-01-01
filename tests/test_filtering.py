import pytest

from conftest import NOW
from filtering.levels import levels_in
from filtering.locations import matches, parse, parse_wanted
from filtering.roles import match_title
from filtering.rules import apply_rules


def removed_by(job, cfg):
    kept, removed = apply_rules([job], cfg, NOW)
    return None if kept else next(k for k, v in removed.items() if v)


@pytest.mark.parametrize("values, rule", [
    ({}, None),
    ({"active": False}, "closed"),
    ({"days_old": 14}, None),
    ({"days_old": 15}, "too_old"),
    ({"company": "Badco"}, "muted_company"),
    ({"title": "Sr. Software Engineer"}, "wrong_level"),
    ({"title": "Software Engineer 2"}, "wrong_level"),
    ({"title": "Software Engineer, Leadership Program"}, None),
    ({"title": "Software Engineer 1/2"}, None),
    ({"title": "Software Engineer I - III"}, None),
    ({"title": "Senior Software Engineer 1"}, "wrong_level"),
    ({"title": "Staff Software Engineer"}, "wrong_level"),
    ({"title": "Member of Technical Staff - Software Engineer"}, None),
    ({"title": "Software Engineer Apprentice"}, "excluded_title"),
    ({"title": "Accountant"}, "wrong_role"),
    ({"locations": ["London, UK"]}, "wrong_location"),
    ({"locations": ["London, UK", "NYC"]}, None),
    ({"degrees": ["PhD"]}, "degree_too_high"),
    ({"degrees": ["Bachelor's", "PhD"]}, None),
])
def test_rules(make_job, make_config, values, rule):
    assert removed_by(make_job(**values), make_config(
        muted_companies=["BadCo"], excluded_title_words=["apprentice"])) == rule


def test_missing_information_keeps_the_job_with_notes(make_job, make_config):
    job = make_job(degrees=[], locations=[], title="Software Engineer 2027")
    cfg = make_config(needs_sponsorship=True, graduation_year=2026)
    assert removed_by(job, cfg) is None
    assert len(job.notes) == 5


def test_sponsorship_only_matters_when_needed(make_job, make_config):
    values = {"sponsorship": "Does Not Offer Sponsorship"}
    assert removed_by(make_job(**values), make_config()) is None
    assert removed_by(make_job(**values), make_config(needs_sponsorship=True)) == "no_sponsorship"


def test_roles_and_keywords():
    assert match_title("Back-End Engineer", ["backend"], []) == ["backend role"]
    assert match_title("Forward Deployed Engineer", ["backend"], ["forward deployed"])
    assert not match_title("Studios Manager", ["mobile"], [])  # contains "ios"


@pytest.mark.parametrize("place, wanted, remote, expected", [
    ("Austin, TX", "US", "include", True),
    ("Arlington County, Arlington, VA", "Arlington, VA", "include", True),
    ("California", "CA", "include", True),
    ("NYC", "New York, NY", "include", True),
    ("LA", "CA", "include", True),
    ("LA", "Louisiana", "include", False),
    ("Monroe, LA", "Louisiana", "include", True),
    ("Toronto, ON, Canada", "US", "include", False),
    ("Berlin, Germany", "US", "include", False),
    ("Portland, OR", "Seattle, WA", "include", False),
    ("United States", "Seattle, WA", "include", None),
    ("Springfield", "US", "include", None),
    ("Remote in USA", "Seattle, WA", "include", True),
    ("Remote in Canada", "US", "include", False),
    ("Toronto, ON, CA", "US", "include", False),
    ("Berlin, DE", "US", "include", False),
    ("Bengaluru", "US", "include", False),
    ("Dover, DE", "US", "include", True),
    ("Irvine, California, United States", "CA", "include", True),
    ("Remote", "US", "include", None),
    ("Remote in USA", "US", "exclude", False),
    ("Austin, TX", "US", "only", False),
])
def test_locations(place, wanted, remote, expected):
    assert matches(parse(place), [parse_wanted(wanted)], remote) is expected


@pytest.mark.parametrize("title, expected", [
    ("Software Engineer", set()),
    ("Software Engineer - Leadership Program", set()),
    ("Junior Developer", {"entry"}),
    ("Early-Career Engineer", {"entry"}),
    ("Software Engineer II", {"mid"}),
    ("Associate Engineer 2", {"mid"}),
    ("Software Engineer 1/2", {"entry", "mid"}),
    ("Senior Associate", {"senior"}),
    ("Senior Staff Engineer", {"lead"}),
    ("Software Engineering Internship", {"intern"}),
    ("Member of Technical Staff", set()),
    ("Senior Member of Technical Staff", {"senior"}),
    ("Software Engineering Manager", {"lead"}),
    ("Product Manager", set()),
])
def test_levels(title, expected):
    assert levels_in(title) == expected


def test_choosing_more_levels_lets_more_in(make_job, make_config):
    job = {"title": "Software Engineer 2"}
    assert removed_by(make_job(**job), make_config(levels=["entry", "mid"])) is None
