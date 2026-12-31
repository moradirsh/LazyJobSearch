"""Finds a job's real posting date on its own page.

The listings only say when a job was added to the list. Many job pages also carry
a "datePosted" tag meant for search engines. When a page is blocked, slow or has no
clear date, the answer is None (unknown) and the job is kept.
"""
import logging
import re
import time
import urllib.error
import urllib.request
from datetime import date, timedelta
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

USER_AGENT = "job-digest"
MAX_BYTES = 3_000_000
PAGE_SECONDS = 10
DATE_TAG = re.compile(r'\\?"datePosted\\?"\s*:\s*\\?"(\d{4}-\d\d-\d\d)')

log = logging.getLogger(__name__)


def find_date(html: str, today: date) -> date | None:
    """None if there is no date, or several different ones (such as related jobs)."""
    found = set(DATE_TAG.findall(html))
    if len(found) != 1:
        return None
    try:
        posted = date.fromisoformat(found.pop())
    except ValueError:
        return None
    # A day of slack for time zones. Anything later is a mistake on the page.
    return posted if posted <= today + timedelta(days=1) else None


class PostingDates:
    """Looks up one page at a time, politely, within a total time budget."""

    def __init__(self, today: date, budget_seconds: float = 75, pause_seconds: float = 1):
        self.today = today
        self.deadline = time.monotonic() + budget_seconds
        self.pause = pause_seconds
        self.robots: dict[str, RobotFileParser] = {}

    def lookup(self, url: str) -> date | None:
        if time.monotonic() > self.deadline:
            return None
        try:
            if not self._allowed(url):
                return None
            time.sleep(self.pause)
            return find_date(_download(url), self.today)
        except (OSError, ValueError) as e:  # network errors and malformed links
            log.info("no date from %s: %s", urlsplit(url).hostname, e)
            return None

    def _allowed(self, url: str) -> bool:
        """Follows the site's robots.txt."""
        parts = urlsplit(url)
        site = f"{parts.scheme}://{parts.netloc}"
        if site not in self.robots:
            rules = RobotFileParser()
            try:
                rules.parse(_download(f"{site}/robots.txt").splitlines())
            except urllib.error.HTTPError as e:
                # A missing file means no rules. Any other refusal means stay away.
                rules.parse([] if e.code in (404, 410) else ["User-agent: *", "Disallow: /"])
            self.robots[site] = rules
        return self.robots[site].can_fetch(USER_AGENT, url)


def _download(url: str) -> str:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    deadline, body = time.monotonic() + PAGE_SECONDS, b""
    with urllib.request.urlopen(request, timeout=PAGE_SECONDS) as response:
        while len(body) < MAX_BYTES and time.monotonic() < deadline:
            chunk = response.read1(65536)
            if not chunk:
                break
            body += chunk
    return body.decode("utf-8", "replace")
