"""Understands links to the three job board services that publish open data."""
import re
from typing import NamedTuple
from urllib.parse import parse_qs, unquote, urlsplit


class Board(NamedTuple):
    service: str  # greenhouse, lever or ashby
    slug: str  # the company's name on that service


HOSTS = {
    "boards.greenhouse.io": "greenhouse", "job-boards.greenhouse.io": "greenhouse",
    "jobs.lever.co": "lever", "jobs.ashbyhq.com": "ashby",
}


def board_of(url: str) -> Board | None:
    parts = urlsplit(url)
    service = HOSTS.get(parts.hostname or "")
    path = [unquote(p) for p in parts.path.split("/") if p]
    if service is None or not path:
        return None
    if path[0] == "embed":  # Greenhouse puts the company in the query instead
        company = parse_qs(parts.query).get("for")
        return Board(service, company[0].lower()) if company else None
    return Board(service, path[0].lower())


def posting_key(url: str) -> str | None:
    """The same key for one posting, whichever source or site linked to it."""
    parts = urlsplit(url)
    query = parse_qs(parts.query)
    # Companies show Greenhouse jobs on their own sites with the ID as gh_jid.
    if "gh_jid" in query:
        return f"greenhouse:{query['gh_jid'][0]}"
    service = HOSTS.get(parts.hostname or "")
    if service == "greenhouse":
        found = re.search(r"/jobs/(\d+)", parts.path)
        job_id = found[1] if found else query.get("token", [None])[0]
        return f"greenhouse:{job_id}" if job_id else None
    path = [p for p in parts.path.split("/") if p]
    return f"{service}:{path[1].lower()}" if service and len(path) > 1 else None
