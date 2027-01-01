"""Source adapter for company job boards on Greenhouse, Lever and Ashby.

These services publish each company's open jobs as public data, with no key.
The companies come from links in the SimplifyJobs list, so there is no list to keep.
"""
import json
import logging
import time
import urllib.request
from collections import Counter
from collections.abc import Callable
from concurrent.futures import ThreadPoolExecutor
from dataclasses import dataclass, field
from datetime import datetime, timezone
from http.client import HTTPException
from threading import Lock
from urllib.parse import quote

from fetch.simplify import SourceError
from links import Board, board_of, posting_key
from models import Job

URLS = {
    "greenhouse": "https://boards-api.greenhouse.io/v1/boards/{}/jobs?content=true",
    "lever": "https://api.lever.co/v0/postings/{}?mode=json",
    "ashby": "https://api.ashbyhq.com/posting-api/job-board/{}",
}
AT_ONCE = 6  # requests at a time to each service
WORKPLACES = {"remote": "remote", "hybrid": "hybrid", "onsite": "in person"}

log = logging.getLogger(__name__)
Screen = Callable[[list[Job]], tuple[list[Job], Counter]]


@dataclass
class Result:
    jobs: list[Job] = field(default_factory=list)  # passed the rules
    removed: Counter = field(default_factory=Counter)
    open_keys: set[str] = field(default_factory=set)  # every open posting
    failed: int = 0


def discover(jobs: list[Job]) -> dict[Board, str]:
    """Each board linked from the list, with the company name used there."""
    return {board: job.company for job in jobs if (board := board_of(job.url))}


def fetch(companies: dict[Board, str], screen: Screen, budget_seconds: float = 100) -> Result:
    """Downloads several boards at once, but unpacks and screens them one at a time,
    so tens of thousands of descriptions are never all in memory."""
    deadline = time.monotonic() + budget_seconds
    result = Result()
    one_at_a_time = Lock()

    def read(item: tuple[Board, str]):
        board, company = item
        if time.monotonic() > deadline:
            return None
        try:
            body = _download(board)
        except (OSError, HTTPException) as e:
            log.debug("%s board %s failed: %r", board.service, board.slug, e)
            return None
        with one_at_a_time:
            try:
                jobs = parse(board.service, company, json.loads(body))
            except (ValueError, KeyError, TypeError, AttributeError) as e:
                log.debug("%s board %s is unreadable: %r", board.service, board.slug, e)
                return None
            kept, removed = screen(jobs)
            return kept, removed, {job.job_id for job in jobs}

    pools = {service: ThreadPoolExecutor(AT_ONCE) for service in URLS}
    waiting = [pools[item[0].service].submit(read, item) for item in companies.items()]
    for future in waiting:
        answer = future.result()
        if answer is None:
            result.failed += 1
            continue
        result.jobs += answer[0]
        result.removed += answer[1]
        result.open_keys |= answer[2]
    for pool in pools.values():
        pool.shutdown()
    log.info("boards=%d failed=%d open=%d passed=%d", len(companies), result.failed,
             len(result.open_keys), len(result.jobs))
    return result


def check(result: Result, companies: dict[Board, str]) -> None:
    """A few closed boards are normal. Most of them failing is not."""
    if not result.open_keys or result.failed > len(companies) / 2:
        raise SourceError(f"{result.failed} of {len(companies)} job boards failed")


def parse(service: str, company: str, data) -> list[Job]:
    """One bad posting is skipped, not fatal."""
    jobs = []
    for item in data if service == "lever" else data["jobs"]:
        try:
            jobs.append(PARSERS[service](company, item))
        except (KeyError, TypeError, ValueError, AttributeError) as e:
            log.debug("skipped a bad %s posting: %r", service, e)
    return jobs


def _greenhouse(company: str, item: dict) -> Job:
    published = item.get("first_published")
    return _job(company, item["title"], f"greenhouse:{item['id']}", item["absolute_url"],
                _split(item["location"]["name"]), published or item["updated_at"],
                bool(published), item.get("content") or "")


def _lever(company: str, item: dict) -> Job:
    where = item["categories"]
    posted = datetime.fromtimestamp(item["createdAt"] / 1000, timezone.utc).isoformat()
    lists = " ".join(part.get("content", "") for part in item.get("lists") or [])
    return _job(company, item["text"], f"lever:{item['id'].lower()}", item["hostedUrl"],
                where.get("allLocations") or _split(where.get("location") or ""), posted, True,
                f"{item.get('description') or ''} {lists}", item.get("workplaceType"))


def _ashby(company: str, item: dict) -> Job:
    places = [item, *(item.get("secondaryLocations") or [])]
    workplace = item.get("workplaceType") or ("remote" if item.get("isRemote") else None)
    return _job(company, item["title"], f"ashby:{item['id'].lower()}", item["jobUrl"],
                [_ashby_place(p) for p in places], item["publishedAt"], True,
                item.get("descriptionHtml") or "", workplace)


PARSERS = {"greenhouse": _greenhouse, "lever": _lever, "ashby": _ashby}


def _ashby_place(place: dict) -> str:
    address = place.get("address") or {}
    address = address.get("postalAddress") or address
    parts = [address.get(k) for k in ("addressLocality", "addressRegion", "addressCountry")]
    return ", ".join(parts) if all(parts) else place.get("location") or ""


def _job(company, title, key, url, locations, posted, date_known, description,
         workplace=None) -> Job:
    when = datetime.fromisoformat(posted.replace("Z", "+00:00"))
    workplace = WORKPLACES.get((workplace or "").lower().replace("-", "").replace("_", ""))
    locations = [" ".join(text.split()) for text in locations if text.strip()]
    if workplace == "remote":
        locations = [t if "remote" in t.lower() else f"Remote in {t}" for t in locations]
        locations = locations or ["Remote"]
    return Job(job_id=key, company=company, title=" ".join(title.split()), locations=locations,
               url=url, date_posted=when, source="boards", active=True,
               original_date=when.date() if date_known else None,
               workplace=workplace, description=description)


def _split(text: str) -> list[str]:
    for mark in (" or ", "|", " / "):
        text = text.replace(mark, ";")
    return [part.strip() for part in text.split(";") if part.strip()]


def _download(board: Board) -> bytes:
    url = URLS[board.service].format(quote(board.slug, safe=""))
    request = urllib.request.Request(url, headers={"User-Agent": "job-digest"})
    with urllib.request.urlopen(request, timeout=15) as response:
        return response.read()


def without_copies(jobs: list[Job], result: Result) -> list[Job]:
    """Drops list entries we also read from the board, which has the real date."""
    return [job for job in jobs if posting_key(job.url) not in result.open_keys]
