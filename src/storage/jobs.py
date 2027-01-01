"""Remembers which jobs were shown or reviewed, in DynamoDB.

One table holds three kinds of record, told apart by their key:
  a job ID         one job: its status and Claude's review
  day:2027-01-02   the jobs shown that day, and your answers (see web/page.py)
  page             the page's code, and when the last run finished

Each job is saved as "sending" before it is shown and "sent" after the email goes out.
Either way it is never shown again. If a run dies in the moment between claiming a job
and putting it on the page, that job is lost: we would rather miss one than repeat one.
"""
import json
import secrets
from dataclasses import asdict
from datetime import datetime

from botocore.exceptions import ClientError

from links import posting_key
from models import Job, Review


class JobStore:
    def __init__(self, table):
        self.table = table  # a boto3 DynamoDB Table

    def load(self) -> tuple[set[str], dict[str, Review]]:
        """The keys of every job shown so far (see Job.keys), and saved reviews by job ID.

        A full scan is fine here: about 100 small rows a day at most.
        """
        seen, reviews = set(), {}
        args = {"ProjectionExpression": "job_id, fingerprint, #u, #s, review",
                "ExpressionAttributeNames": {"#u": "url", "#s": "status"},  # reserved words
                "ConsistentRead": True}
        while True:
            page = self.table.scan(**args)
            for row in page["Items"]:
                if "review" in row:
                    reviews[row["job_id"]] = Review(**json.loads(row["review"]))
                if row.get("status") in ("sending", "sent"):
                    seen |= {row["job_id"], row["fingerprint"], posting_key(row["url"])} - {None}
            if "LastEvaluatedKey" not in page:
                return seen, reviews
            args["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def save_review(self, job: Job, now: datetime) -> None:
        """So a job is never paid for twice. Never overwrites a job that was shown."""
        try:
            self._put(job, "reviewed", now)
        except ClientError as e:
            if e.response["Error"]["Code"] != "ConditionalCheckFailedException":
                raise

    def _put(self, job: Job, status: str, now: datetime) -> None:
        item = {"job_id": job.job_id, "fingerprint": job.fingerprint, "company": job.company,
                "title": job.title, "url": job.url, "status": status,
                "first_seen": now.isoformat()}
        if job.review:
            item["review"] = json.dumps(asdict(job.review))
        self.table.put_item(
            Item=item,
            ConditionExpression="attribute_not_exists(job_id) OR #s = :reviewed",
            ExpressionAttributeNames={"#s": "status"},
            ExpressionAttributeValues={":reviewed": "reviewed"},
        )

    def claim(self, job: Job, now: datetime) -> bool:
        """Reserve a job. False if another run already has it."""
        try:
            self._put(job, "sending", now)
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise

    def save_day(self, cards: dict[str, dict], now: datetime) -> None:
        """Puts jobs on the page. A second run on the same day adds to the first."""
        key = {"job_id": f"day:{now.date()}"}
        self.table.update_item(
            Key=key,
            UpdateExpression="SET cards = if_not_exists(cards, :none), "
                             "answers = if_not_exists(answers, :none)",
            ExpressionAttributeValues={":none": {}})
        for job_id, card in cards.items():
            self.table.update_item(
                Key=key, UpdateExpression="SET cards.#job = :card",
                ExpressionAttributeNames={"#job": job_id},
                ExpressionAttributeValues={":card": json.dumps(card)})

    def finish_run(self, now: datetime) -> str:
        """Records the time of this run. Returns the page's code, made on the first run.

        To replace the code, delete the "page" record: the next run makes a new one.
        """
        answer = self.table.update_item(
            Key={"job_id": "page"},
            UpdateExpression="SET #c = if_not_exists(#c, :new), ran_at = :now",
            ExpressionAttributeNames={"#c": "code"},
            ExpressionAttributeValues={":new": secrets.token_urlsafe(24), ":now": now.isoformat()},
            ReturnValues="ALL_NEW")
        return answer["Attributes"]["code"]

    def mark_sent(self, jobs: list[Job], now: datetime) -> None:
        for job in jobs:
            self.table.update_item(
                Key={"job_id": job.job_id},
                UpdateExpression="SET #s = :sent, emailed_at = :now",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":sent": "sent", ":now": now.isoformat()},
            )
