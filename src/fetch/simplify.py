"""Source adapter for the SimplifyJobs new grad list on GitHub."""
import hashlib
import json
import logging
import time
import urllib.request
from datetime import datetime, timezone
from urllib.parse import urlsplit

from models import Job

URL = ("https://raw.githubusercontent.com/SimplifyJobs/New-Grad-Positions/"
       "dev/.github/scripts/listings.json")
MAX_BAD_SHARE = 0.2  # more bad listings than this means the format changed

log = logging.getLogger(__name__)


class SourceError(RuntimeError):
    """The source is down, empty or in an unexpected format. The run must fail."""


def fetch(attempts: int = 3) -> list[Job]:
    for attempt in range(1, attempts + 1):
        try:
            request = urllib.request.Request(URL, headers={"User-Agent": "job-digest"})
            with urllib.request.urlopen(request, timeout=20) as response:
                return parse(response.read())
        except OSError as e:  # network and HTTP errors
            log.warning("fetch attempt %d failed: %s", attempt, e)
            if attempt == attempts:
                raise SourceError("could not download the listings") from e
            time.sleep(2 * attempt)


def parse(body: bytes) -> list[Job]:
    try:
        raw = json.loads(body)
    except ValueError as e:
        raise SourceError("the listings are not valid JSON") from e
    if not isinstance(raw, list) or not raw:
        raise SourceError("expected a non-empty list of listings")

    jobs, bad = [], 0
    for item in raw:
        try:
            jobs.append(normalize(item))
        except (KeyError, TypeError, ValueError, AttributeError, OverflowError, OSError) as e:
            bad += 1
            if bad <= 10:
                log.warning("skipped a bad listing: %r", e)
    if bad / len(raw) > MAX_BAD_SHARE:
        raise SourceError(f"{bad} of {len(raw)} listings were unreadable")
    log.info("fetched %d listings, skipped %d bad", len(jobs), bad)
    return jobs


def normalize(item: dict) -> Job:
    url = item["url"].strip()
    if urlsplit(url).scheme not in ("http", "https"):
        raise ValueError("the link is not http or https")
    company, title = _clean(item["company_name"]), _clean(item["title"])
    if not company or not title:
        raise ValueError("company or title is blank")
    # Without this check, a renamed field would look like "every job is closed".
    if not isinstance(item["active"], bool):
        raise ValueError("active is not true or false")
    return Job(
        job_id=item.get("id") or hashlib.sha256(url.lower().rstrip("/").encode()).hexdigest(),
        company=company,
        title=title,
        locations=[_clean(x) for x in item.get("locations") or []],
        url=url,
        date_posted=datetime.fromtimestamp(item["date_posted"], timezone.utc),
        source="simplify",
        active=item["active"] and item.get("is_visible", True),
        degrees=item.get("degrees") or [],
        sponsorship=item.get("sponsorship") or "",
    )


def _clean(text: str) -> str:
    return " ".join(text.split())
