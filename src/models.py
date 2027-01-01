"""The one job shape every other module uses."""
import hashlib
import html
import re
from dataclasses import dataclass, field
from datetime import date, datetime

from links import posting_key


@dataclass(frozen=True)
class Review:
    """Claude's reading of one job. See scoring/claude.py for what each value means."""
    level: str
    workplace: str
    fit: str  # strong, possible or weak
    reason: str
    gap: str
    version: str
    requires: str = ""
    pay: str = ""


@dataclass
class Job:
    job_id: str
    company: str
    title: str
    locations: list[str]
    url: str
    date_posted: datetime  # when it was added to the source list
    source: str
    active: bool
    degrees: list[str] = field(default_factory=list)
    sponsorship: str = ""
    matched: list[str] = field(default_factory=list)  # why it passed
    notes: list[str] = field(default_factory=list)  # what is unknown
    original_date: date | None = None  # when the company posted it, if known
    workplace: str | None = None  # remote, hybrid or in person, if stated
    description: str = ""  # raw HTML, only from job boards
    review: Review | None = None
    miles: int | None = None  # from home to the closest office

    @property
    def fingerprint(self) -> str:
        """Same company, title and locations = same job, even with a new ID."""
        parts = [self.company, self.title, *sorted(self.locations)]
        text = "|".join(" ".join(p.lower().split()) for p in parts)
        return hashlib.sha256(text.encode()).hexdigest()

    @property
    def plain_description(self) -> str:
        text = re.sub(r"<[^>]+>", " ", html.unescape(self.description))
        return " ".join(html.unescape(text).split())

    @property
    def keys(self) -> set[str]:
        """Anything that identifies this job. Sharing one key means a repeat."""
        return {self.job_id, self.fingerprint, posting_key(self.url)} - {None}
