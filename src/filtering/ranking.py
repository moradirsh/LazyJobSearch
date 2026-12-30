"""Orders the jobs that passed the rules and picks the ones to email.

Closest group first, then preferred roles, then newest:
  1. within nearby_miles of home
  2. within max_miles, even in another state
  3. the rest of the home state, and remote jobs
  4. everywhere else
"""
from collections import Counter

from config import Config
from filtering import locations
from filtering.distance import miles_between
from filtering.roles import match_title
from models import Job


def pick(jobs: list[Job], seen: set[str], cfg: Config) -> list[Job]:
    """The best jobs, skipping repeats and capping each company.

    `seen` holds the job IDs and fingerprints of everything already emailed.
    """
    picked, seen, per_company = [], set(seen), Counter()
    for job in sorted(jobs, key=lambda j: _sort_key(j, cfg)):
        if len(picked) == cfg.max_jobs:
            break
        company = job.company.lower()
        if {job.job_id, job.fingerprint} & seen or per_company[company] >= cfg.max_per_company:
            continue
        picked.append(job)
        seen |= {job.job_id, job.fingerprint}
        per_company[company] += 1
    return picked


def _sort_key(job: Job, cfg: Config) -> tuple:
    preferred = bool(match_title(job.title, cfg.prefer, []))
    return distance_group(job, cfg), not preferred, -job.date_posted.timestamp()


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
    remote = any(p.remote and p.country in (None, "us") for p in places)
    if remote or any(p.state == cfg.home.state for p in offices):
        return 3
    return 4
