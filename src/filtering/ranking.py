"""Orders the jobs that passed the rules and picks the ones to email.

Closest group first, then best fit, then preferred roles, then newest:
  1. within nearby_miles of home
  2. within max_miles, even in another state
  3. the rest of the home state, and remote jobs
  4. everywhere else, at most max_far_jobs per email
"""
from collections import Counter
from collections.abc import Callable
from dataclasses import replace
from datetime import date

from config import Config
from filtering import locations
from filtering.distance import miles_between
from filtering.roles import match_title
from models import Job

FAR = 4
FIT_ORDER = {"strong": 0, "possible": 1, "weak": 2}


def pick(jobs: list[Job], seen: set[str], cfg: Config,
         is_fresh: Callable[[Job], bool] = lambda job: True) -> list[Job]:
    """The best jobs, skipping repeats and capping each company.

    `seen` holds the keys (see Job.keys) of everything already emailed.
    `is_fresh` opens the job page, so it runs last and only on jobs about to be picked.
    """
    picked, seen, per_company, far_jobs = [], set(seen), Counter(), 0
    for job in sorted(jobs, key=lambda j: _sort_key(j, cfg)):
        if len(picked) == cfg.max_jobs:
            break
        company = job.company.lower()
        if job.keys & seen or per_company[company] >= cfg.max_per_company:
            continue
        far = distance_group(job, cfg) == FAR
        if far and far_jobs >= cfg.max_far_jobs:
            break  # only far jobs are left, because the closest groups come first
        if not is_fresh(job):
            continue
        far_jobs += far
        picked.append(job)
        seen |= job.keys
        per_company[company] += 1
    return picked


def shortlist(jobs: list[Job], seen: set[str], cfg: Config) -> list[Job]:
    """The top jobs for Claude to read: more than we need, since some will be dropped."""
    wider = replace(cfg, max_jobs=cfg.max_reviews, max_per_company=cfg.max_per_company * 2,
                    max_far_jobs=cfg.max_far_jobs * 4)
    return pick(jobs, seen, wider)


def fresh(job: Job, cfg: Config, today: date,
          find_date: Callable[[str], date | None]) -> bool:
    """False only when the company clearly posted the job too long ago."""
    if job.original_date is None:  # job boards already give the real date
        job.original_date = find_date(job.url)
    if job.original_date is None:
        return True
    return (today - job.original_date).days <= cfg.max_posting_age_days


def _sort_key(job: Job, cfg: Config) -> tuple:
    preferred = bool(match_title(job.title, cfg.prefer, []))
    fit = FIT_ORDER[job.review.fit if job.review else "possible"]  # unreviewed: middle
    return distance_group(job, cfg), fit, not preferred, -job.date_posted.timestamp()


def distance_group(job: Job, cfg: Config) -> int:
    """1 is closest. Also saves the miles on the job, to show in the email."""
    if cfg.home is None:
        return 1  # no home set, so distance does not affect the order
    places = [locations.parse(text) for text in job.locations]
    offices = [p for p in places if not p.remote]
    distances = [m for p in offices if (m := miles_between(cfg.home, p)) is not None]
    job.miles = min(distances, default=None)

    if job.miles is not None and job.miles <= cfg.nearby_miles:
        return 1
    if job.miles is not None and job.miles <= cfg.max_miles:
        return 2
    if any(p.us_remote for p in places) or any(p.state == cfg.home.state for p in offices):
        return 3
    return FAR
