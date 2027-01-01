"""Builds what you read: a short email, and a "card" of facts per job for the page.

Listing text is untrusted, so the HTML email escapes it. web/page.py does the same.
"""
from datetime import datetime
from html import escape

from filtering.locations import parse
from models import Job
from notify.application import describe


def card(job: Job, now: datetime, rank: int, near: bool = False) -> dict:
    """Everything the page shows about one job. `near` marks a near miss."""
    review, notes = job.review, job.notes
    if review:
        # Claude read the description, so these title-based notes no longer help.
        notes = [n for n in notes if not n.startswith(("Level", "Degree"))]
        if review.level == "unclear":
            notes.append("Level not stated")
    return {
        "title": job.title, "company": job.company, "url": job.url,
        "where": _where(job), "workplace": _workplace(job),
        "posted": (job.original_date or job.date_posted.date()).isoformat(),
        "posted_known": job.original_date is not None,
        "pay": review.pay if review else "", "requires": review.requires if review else "",
        "fit": review.fit if review else "", "reason": review.reason if review else "",
        "gap": review.gap if review else "",
        "matched": ", ".join(job.matched), "notes": "; ".join(notes),
        "application": describe(job.url) or "",
        "near": near, "rank": rank, "added": now.isoformat(),
    }


def subject(jobs: list[Job]) -> str:
    return f"{len(jobs)} new job{'s' if len(jobs) != 1 else ''} for you"


def text(jobs: list[Job], link: str) -> str:
    lines = [f"- {job.title} at {job.company} ({_summary(job)})" for job in jobs]
    return "\n".join(lines) + f"\n\nOpen your jobs page: {link}\n"


def html(jobs: list[Job], link: str) -> str:
    items = "".join(f"<li><strong>{escape(job.title)}</strong> at {escape(job.company)}<br>"
                    f"{escape(_summary(job))}</li>" for job in jobs)
    return ('<div style="font-family:sans-serif;line-height:1.5">'
            f'<p><a href="{escape(link)}"><strong>Open your jobs page</strong></a></p>'
            f"<ul>{items}</ul></div>")


def _summary(job: Job) -> str:
    place = "remote" if _workplace(job) == "remote" else _where(job)
    return f"{place}, {job.review.fit} fit" if job.review else place


def _remote(job: Job) -> bool:
    return any(parse(text).us_remote for text in job.locations)


def _workplace(job: Job) -> str:
    if job.review and job.review.workplace != "not stated":
        return job.review.workplace  # from the description, so more reliable
    return "remote" if _remote(job) else job.workplace or "hybrid or in person not stated"


def _where(job: Job) -> str:
    places = job.locations[:4]
    where = "; ".join(places) or "Location not listed"
    if more := len(job.locations) - len(places):
        where += f"; and {more} more"
    if job.miles is not None:
        closest = "closest is " if len(job.locations) > 1 else ""
        if _remote(job):
            closest = "closest office is "
        away = f"about {job.miles} miles away" if job.miles > 1 else "in your area"
        where += f" ({closest}{away})"
    return where
