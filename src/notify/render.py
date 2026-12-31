"""Builds the email. Listing text is untrusted, so the HTML version escapes it."""
from datetime import datetime
from html import escape

from models import Job
from notify.application import describe


def subject(jobs: list[Job]) -> str:
    return f"{len(jobs)} new job{'s' if len(jobs) != 1 else ''} for you"


def _ago(days: int) -> str:
    if days <= 0:
        return "today"
    return f"{days} day{'s' if days != 1 else ''} ago"


def _facts(job: Job, now: datetime) -> list[str]:
    if job.original_date:
        age = f"Posted {_ago((now.date() - job.original_date).days)}"
    else:
        age = (f"Added to list {_ago((now - job.date_posted).days)}, "
               "original posting date unknown")
    where = "; ".join(job.locations) or "Location not listed"
    if job.miles is not None:
        closest = "closest is " if len(job.locations) > 1 else ""
        away = f"about {job.miles} miles away" if job.miles > 1 else "in your area"
        where += f" ({closest}{away})"
    facts = [where,
             age, f"Matched: {', '.join(job.matched)}"]
    if application := describe(job.url):
        facts.append(f"Application: {application}")
    if job.notes:
        facts.append(f"Unknown: {'; '.join(job.notes)}")
    return facts


def text(jobs: list[Job], now: datetime) -> str:
    entries = []
    for number, job in enumerate(jobs, 1):
        lines = [f"{number}. {job.title} at {job.company}", *_facts(job, now), job.url]
        entries.append("\n   ".join(lines))
    return "\n\n".join(entries) + "\n"


def html(jobs: list[Job], now: datetime) -> str:
    entries = []
    for job in jobs:
        facts = "<br>".join(escape(f) for f in _facts(job, now))
        entries.append(
            f'<li style="margin-bottom:20px"><strong>{escape(job.title)}</strong> '
            f"at {escape(job.company)}<br>{facts}<br>"
            f'<a href="{escape(job.url)}">View and apply</a></li>'
        )
    return f'<ol style="font-family:sans-serif;line-height:1.5">{"".join(entries)}</ol>'
