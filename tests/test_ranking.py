import pytest

from filtering.distance import miles_between
from filtering.locations import parse
from filtering.ranking import pick


def order(jobs, cfg, seen=()):
    return [job.job_id for job in pick(jobs, set(seen), cfg)]


@pytest.mark.parametrize("a, b, low, high", [
    ("LA", "SF", 330, 365),
    ("NYC", "Boston, MA", 180, 200),
    ("Northridge, LA", "LA", 0, 0),
    ("Brooklyn, NY", "NYC", 0, 0),
    ("Ventura, CA", "LA", 50, 75),
    ("Saint Louis, MO", "St. Louis, MO", 0, 0),
])
def test_known_distances(a, b, low, high):
    assert low <= miles_between(parse(a), parse(b)) <= high


@pytest.mark.parametrize("text", ["California", "United States", "London, UK", "Nowhereville, TX"])
def test_unknown_distance_is_none(text):
    assert miles_between(parse("Austin, TX"), parse(text)) is None


def test_closest_group_first_even_when_older(make_job, make_config):
    jobs = [
        make_job("far", days_old=0, locations=["NYC"]),
        make_job("state", days_old=1, locations=["El Paso, TX"]),
        make_job("remote", days_old=2, locations=["Remote in USA"]),
        make_job("near-other-state", days_old=3, locations=["Lake Charles, LA"]),
        make_job("city", days_old=9, locations=["Round Rock, TX"]),
        make_job("many", days_old=10, locations=["NYC", "Austin, TX"]),
    ]
    cfg = make_config(home="Austin, TX", email={"max_jobs": 10})
    assert order(jobs, cfg) == ["city", "many", "near-other-state", "state", "remote", "far"]
    assert jobs[5].miles == 0 and jobs[2].miles is None


def test_remote_abroad_is_not_treated_as_close(make_job, make_config):
    jobs = [make_job("abroad", days_old=1, locations=["Remote in Canada"]),
            make_job("home", days_old=2, locations=["Remote in USA"])]
    assert order(jobs, make_config(home="Austin, TX")) == ["home", "abroad"]


def test_preferred_roles_lead_within_a_group_only(make_job, make_config):
    jobs = [make_job("near", locations=["Austin, TX"]),
            make_job("near-cloud", days_old=5, locations=["Austin, TX"], title="Cloud Engineer"),
            make_job("far-cloud", days_old=0, locations=["NYC"], title="Cloud Engineer")]
    cfg = make_config(home="Austin, TX", prefer=["devops"])
    assert order(jobs, cfg) == ["near-cloud", "near", "far-cloud"]
    assert "devops" in cfg.roles


def test_without_home_newest_first_and_limited(make_job, make_config):
    jobs = [make_job(str(n), days_old=n) for n in (3, 1, 7, 2, 5, 4, 6)]
    assert order(jobs, make_config()) == ["1", "2", "3", "4", "5"]


def test_caps_each_company(make_job, make_config):
    jobs = [make_job(str(n), company="Acme", title=f"Software Engineer {n}") for n in range(4)]
    assert len(order(jobs, make_config())) == 2


def test_skips_seen_ids_and_reposts(make_job, make_config):
    old, repost = make_job("old", company="Acme"), make_job("new-id", company="ACME")
    assert order([old], make_config(), {"old"}) == []
    assert order([repost], make_config(), {old.fingerprint}) == []
    assert len(order([old, repost], make_config())) == 1


def test_far_jobs_are_limited_instead_of_filling_the_email(make_job, make_config):
    jobs = [make_job(f"far{n}", days_old=n, locations=["NYC"]) for n in range(1, 5)]
    jobs += [make_job("near", days_old=9, locations=["Austin, TX"]),
             make_job("remote", days_old=9, locations=["Remote in USA"])]
    cfg = make_config(home="Austin, TX", max_far_jobs=2)
    assert order(jobs, cfg) == ["near", "remote", "far1", "far2"]
    assert order(jobs, make_config(home="Austin, TX", max_far_jobs=0)) == ["near", "remote"]


def test_far_limit_needs_a_home(make_job, make_config):
    jobs = [make_job(str(n), locations=["NYC"]) for n in range(4)]
    assert len(order(jobs, make_config(max_far_jobs=0))) == 4


def test_a_stale_far_job_does_not_use_up_the_limit(make_job, make_config):
    jobs = [make_job(str(n), days_old=n, locations=["NYC"]) for n in (1, 2, 3)]
    cfg = make_config(home="Austin, TX", max_far_jobs=1)
    assert [j.job_id for j in pick(jobs, set(), cfg, lambda job: job.job_id != "1")] == ["2"]
