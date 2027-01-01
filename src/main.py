"""The daily run: fetch -> filter -> rank -> skip repeats -> jobs page -> email.

AWS calls handler(). On your computer, `python src/main.py` is a dry run that
prints the email, saves the page as build/preview.html and touches nothing in AWS.
"""
import argparse
import logging
import os
import sys
from dataclasses import replace
from datetime import datetime, timezone
from pathlib import Path

import config
from fetch import boards, simplify
from fetch.job_page import PostingDates
from filtering.ranking import fresh, pick, shortlist
from filtering.rules import apply_rules, suits, underpaid
from models import Job
from notify import render
from web import page

log = logging.getLogger("job_digest")
NEAR_MISSES = 3


def choose(listed: list[Job], seen: set[str], cfg: config.Config, now: datetime,
           find_date, board_result: boards.Result | None = None,
           review=None) -> tuple[list[Job], list[Job]]:
    """Filters the list, adds the board jobs (already filtered), has Claude read the
    top ones if `review` is given, and ranks what is left.

    Also returns a few near misses: the right level, but rated a weak fit. Seeing them
    is how you notice that Claude is too strict."""
    found = board_result or boards.Result()
    kept, removed = apply_rules(boards.without_copies(listed, found), cfg, now)
    log.info("list: listings=%d passed=%d removed=%s", len(listed), len(kept), dict(removed))
    if board_result:
        log.info("boards: passed=%d removed=%s", len(found.jobs), dict(found.removed))
    candidates, near = kept + found.jobs, []
    if review:
        candidates = shortlist(candidates, seen, cfg)
        review(candidates)
        unsuitable = [f"{j.title} at {j.company} ({j.review.level}, {j.review.fit}"
                      f"{', underpaid' if underpaid(j, cfg) else ''})"
                      for j in candidates if not suits(j, cfg)]
        near = [j for j in candidates
                if j.review and j.review.fit == "weak" and j.review.level in cfg.levels
                and not underpaid(j, cfg)]
        candidates = [job for job in candidates if suits(job, cfg)]
        log.info("claude dropped %d: %s", len(unsuitable), unsuitable)
    stale = []

    def is_fresh(job: Job) -> bool:
        if fresh(job, cfg, now.date(), find_date):
            return True
        stale.append(f"{job.title} at {job.company} ({job.original_date})")
        return False

    picked = pick(candidates, seen, cfg, is_fresh)
    near = pick(near, seen.union(*(job.keys for job in picked)),
                replace(cfg, max_jobs=NEAR_MISSES), is_fresh)
    log.info("picked=%d, real posting date known for %d; dropped as too old: %s",
             len(picked), sum(job.original_date is not None for job in picked), stale)
    return picked, near


def deliver(picked: list[Job], near: list[Job], store, send, page_url: str, now: datetime) -> int:
    """Claims the jobs, puts them on the page, then emails. See storage/jobs.py for why.

    The page comes first, so if the email fails you can still see the jobs."""
    picked = [job for job in picked if store.claim(job, now)]
    near = [job for job in near if store.claim(job, now)]
    if picked or near:
        store.save_day(cards(picked, near, now), now)
    link = f"{page_url}?code={store.finish_run(now)}"
    if picked:
        send(render.subject(picked), render.text(picked, link), render.html(picked, link))
    store.mark_sent(picked + near, now)
    log.info("emailed %d jobs, plus %d near misses on the page", len(picked), len(near))
    return len(picked)


def cards(picked: list[Job], near: list[Job], now: datetime) -> dict[str, dict]:
    return {job.job_id: render.card(job, now, rank, near=rank >= len(picked))
            for rank, job in enumerate(picked + near)}


def handler(event, context):
    """Any exception here fails the run, which triggers the alarm.

    Invoke it with {"preview": true} to see the next email without sending it.
    """
    import boto3

    from notify import ses
    from scoring.claude import Reviewer
    from storage.jobs import JobStore

    logging.getLogger().setLevel(logging.INFO)
    cfg = config.load(Path(__file__).with_name("config.json"))
    now = datetime.now(timezone.utc)
    store = JobStore(boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"]))

    listed = simplify.fetch()
    companies = boards.discover(listed)
    found = boards.fetch(companies, lambda jobs: apply_rules(jobs, cfg, now))
    seen, saved = store.load()
    reviewer = Reviewer(_claude_key(), cfg.claude_model, cfg.profile) if cfg.claude_model else None

    def review(jobs: list[Job]) -> None:
        for job in jobs:
            old = saved.get(job.job_id)
            job.review = old if old and old.version == reviewer.version else None
        new = [job for job in jobs if job.review is None]
        reviewer.review_all(new)
        for job in new:
            if job.review:
                store.save_review(job, now)

    picked, near = choose(listed, seen, cfg, now, PostingDates(now.date()).lookup, found,
                          review if reviewer else None)
    if isinstance(event, dict) and event.get("preview") is True:
        log.info("preview: nothing sent or marked as sent")
        return {"preview": render.text(picked, "(link)"), "cards": cards(picked, near, now),
                "boards_failed": found.failed,
                "reviewed": reviewer.done if reviewer else 0,
                "reviews_failed": reviewer.failed if reviewer else 0}
    sent = deliver(
        picked, near, store,
        lambda *message: ses.send(ses.make_client(), cfg.sender, cfg.recipient, *message),
        os.environ["PAGE_URL"], now)
    # Checked last: if the boards or Claude fail, the email still goes out first and
    # then the alarm fires.
    boards.check(found, companies)
    if reviewer:
        reviewer.check()
    return {"emailed": sent}


def _claude_key() -> str:
    """A placeholder if it cannot be read: reviews then fail, and the email still goes out."""
    import boto3
    from botocore.exceptions import ClientError

    try:
        answer = boto3.client("ssm").get_parameter(
            Name=os.environ["CLAUDE_KEY_NAME"], WithDecryption=True)
        return answer["Parameter"]["Value"].strip()
    except ClientError as e:
        log.error("could not read the Claude key: %s", e.response["Error"]["Code"])
        return "missing"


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
    if args.file:
        picked, near = choose(jobs, set(), cfg, now, lambda url: None)
    else:
        companies = boards.discover(jobs)
        found = boards.fetch(companies, lambda batch: apply_rules(batch, cfg, now))
        key, review = os.environ.get("ANTHROPIC_API_KEY"), None
        if key and cfg.claude_model:
            from scoring.claude import Reviewer

            review = Reviewer(key, cfg.claude_model, cfg.profile).review_all
        else:
            print("ANTHROPIC_API_KEY is not set, so Claude will not review these jobs.")
        picked, near = choose(jobs, set(), cfg, now, PostingDates(now.date()).lookup, found,
                              review)
        boards.check(found, companies)
    print("\n--- DRY RUN: nothing sent, past emails not checked ---")
    if picked:
        print(f"Subject: {render.subject(picked)}\n\n{render.text(picked, '(link)')}")
    else:
        print("No matches, so no email would be sent.")
    preview = Path("build/preview.html")
    preview.parent.mkdir(exist_ok=True)
    preview.write_text(page.show([(str(now.date()), cards(picked, near, now), {})], now, now),
                       encoding="utf-8")
    print(f"Jobs page (its buttons do nothing here): {preview.resolve()}")


if __name__ == "__main__":
    dry_run()
