"""The one job shape every other module uses."""
import hashlib
from dataclasses import dataclass, field
from datetime import datetime


@dataclass
class Job:
    job_id: str
    company: str
    title: str
    locations: list[str]
    url: str
    date_posted: datetime
    source: str
    active: bool
    degrees: list[str] = field(default_factory=list)
    sponsorship: str = ""
    matched: list[str] = field(default_factory=list)  # why it passed
    notes: list[str] = field(default_factory=list)  # what is unknown
    miles: int | None = None  # from home to the closest office

    @property
    def fingerprint(self) -> str:
        """Same company, title and locations = same job, even with a new ID."""
        parts = [self.company, self.title, *sorted(self.locations)]
        text = "|".join(" ".join(p.lower().split()) for p in parts)
        return hashlib.sha256(text.encode()).hexdigest()
