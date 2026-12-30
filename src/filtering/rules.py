"""Plain filtering rules.

Each rule returns True to drop a job, and only does so on a clear failure.
When the posting does not say, the rule adds a note and keeps the job.
"""
import re
from collections import Counter
from datetime import datetime, timedelta

from config import DEGREES, Config
from filtering import locations
from filtering.levels import levels_in
from filtering.roles import contains, match_title
from models import Job


def closed(job: Job, cfg: Config, now: datetime) -> bool:
    return not job.active


def too_old(job: Job, cfg: Config, now: datetime) -> bool:
    return now - job.date_posted > timedelta(days=cfg.max_age_days)


def muted_company(job: Job, cfg: Config, now: datetime) -> bool:
    return job.company.lower() in cfg.muted_companies


def excluded_title(job: Job, cfg: Config, now: datetime) -> bool:
    return any(contains(job.title, word) for word in cfg.excluded_title_words)


def wrong_level(job: Job, cfg: Config, now: datetime) -> bool:
    found = levels_in(job.title)
    if not found:
        job.notes.append("Level not stated")
        return False
    return not found & set(cfg.levels)


def wrong_role(job: Job, cfg: Config, now: datetime) -> bool:
    job.matched = match_title(job.title, cfg.roles, cfg.keywords)
    return not job.matched


def wrong_location(job: Job, cfg: Config, now: datetime) -> bool:
    results = [locations.matches(locations.parse(x), cfg.locations, cfg.remote)
               for x in job.locations]
    if True in results:
        return False
    if None in results or not results:
        job.notes.append("Exact location is unclear")
        return False
    return True


def degree_too_high(job: Job, cfg: Config, now: datetime) -> bool:
    levels = [_degree_level(d) for d in job.degrees]
    known = [level for level in levels if level]
    if not known:
        job.notes.append("Degree requirement not listed")
        return False
    return min(known) > DEGREES[cfg.degree]


def no_sponsorship(job: Job, cfg: Config, now: datetime) -> bool:
    if not cfg.needs_sponsorship:
        return False
    text = job.sponsorship.lower()
    if "not offer" in text or "citizenship" in text:
        return True
    if "offers sponsorship" not in text:
        job.notes.append("Visa sponsorship not stated")
    return False


def check_graduation_year(job: Job, cfg: Config, now: datetime) -> bool:
    """Only flags. A year in a title may be a start date, so it never drops."""
    years = re.findall(r"\b20[2-3]\d\b", job.title)
    if cfg.graduation_year and years and str(cfg.graduation_year) not in years:
        job.notes.append(f"Title mentions {', '.join(years)}: check the graduation date")
    return False


# Order matters only for the counts: a job is counted under the first rule it fails.
RULES = [closed, too_old, muted_company, excluded_title, wrong_level, wrong_role, wrong_location,
         degree_too_high, no_sponsorship, check_graduation_year]


def apply_rules(jobs: list[Job], cfg: Config, now: datetime) -> tuple[list[Job], Counter]:
    """Returns the jobs that passed and how many each rule removed."""
    kept, removed = [], Counter({rule.__name__: 0 for rule in RULES})
    for job in jobs:
        failed = next((rule for rule in RULES if rule(job, cfg, now)), None)
        if failed:
            removed[failed.__name__] += 1
        else:
            kept.append(job)
    return kept, removed


def _degree_level(text: str) -> int | None:
    text = text.lower()
    if "mba" in text:
        return DEGREES["master"]
    return next((level for name, level in DEGREES.items() if name in text), None)
