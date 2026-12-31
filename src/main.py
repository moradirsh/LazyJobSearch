"""The daily run: fetch -> filter -> skip repeats -> email.

AWS calls handler(). On your computer, `python src/main.py` is a dry run that
prints the email and touches nothing in AWS.
"""
import argparse
import logging
import os
import sys
from datetime import datetime, timezone
from pathlib import Path

import config
from fetch import simplify
from fetch.job_page import PostingDates
from filtering.ranking import fresh, pick
from filtering.rules import apply_rules
from models import Job
from notify import render

log = logging.getLogger("job_digest")


def choose(jobs: list[Job], seen: set[str], cfg: config.Config, now: datetime,
           find_date) -> list[Job]:
    kept, removed = apply_rules(jobs, cfg, now)
    stale = []

    def is_fresh(job: Job) -> bool:
        if fresh(job, cfg, now.date(), find_date):
            return True
        stale.append(f"{job.title} at {job.company} ({job.original_date})")
        return False

    picked = pick(kept, seen, cfg, is_fresh)
    log.info("listings=%d passed=%d picked=%d removed=%s",
             len(jobs), len(kept), len(picked), dict(removed))
    log.info("real posting date known for %d of %d picked; dropped as too old: %s",
             sum(job.original_date is not None for job in picked), len(picked), stale)
    return picked


def deliver(picked: list[Job], store, send, now: datetime) -> int:
    """Claim, send, then mark as sent. See storage/jobs.py for why."""
    from notify.ses import EmailRejected

    claimed = [job for job in picked if store.claim(job, now)]
    if not claimed:
        log.info("nothing new to send")
        return 0
    try:
        send(render.subject(claimed), render.text(claimed, now), render.html(claimed, now))
    except EmailRejected:
        store.release(claimed)
        raise
    store.mark_sent(claimed, now)
    log.info("emailed %d jobs", len(claimed))
    return len(claimed)


def handler(event, context):
    """Any exception here fails the run, which triggers the alarm."""
    import boto3

    from notify import ses
    from storage.jobs import JobStore

    logging.getLogger().setLevel(logging.INFO)
    cfg = config.load(Path(__file__).with_name("config.json"))
    now = datetime.now(timezone.utc)
    store = JobStore(boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"]))
    client = ses.make_client()

    picked = choose(simplify.fetch(), store.seen(), cfg, now,
                    PostingDates(now.date()).lookup)
    sent = deliver(
        picked, store,
        lambda *message: ses.send(client, cfg.sender, cfg.recipient, *message), now)
    return {"emailed": sent}


def dry_run() -> None:
    parser = argparse.ArgumentParser(description="Print today's email without sending it.")
    parser.add_argument("--config", type=Path, default=Path("config.yaml"))
    parser.add_argument("--file", type=Path, help="use a saved listings file and skip all network checks")
    args = parser.parse_args()

    sys.stdout.reconfigure(encoding="utf-8")
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    cfg = config.load(args.config)
    now = datetime.now(timezone.utc)
    jobs = simplify.parse(args.file.read_bytes()) if args.file else simplify.fetch()
    find_date = (lambda url: None) if args.file else PostingDates(now.date()).lookup
    picked = choose(jobs, set(), cfg, now, find_date)
    print("\n--- DRY RUN: nothing sent, past emails not checked ---")
    if picked:
        print(f"Subject: {render.subject(picked)}\n\n{render.text(picked, now)}")
    else:
        print("No matches, so no email would be sent.")


if __name__ == "__main__":
    dry_run()
