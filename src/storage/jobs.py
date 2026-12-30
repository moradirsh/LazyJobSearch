"""Remembers which jobs were emailed, in DynamoDB.

Each job is saved as "sending" before the email goes out and "sent" after.
If a run dies in between, the job stays "sending" and is never emailed again:
we would rather miss a job than repeat one, and the failure alarm says so.
"""
from datetime import datetime

from botocore.exceptions import ClientError

from models import Job


class JobStore:
    def __init__(self, table):
        self.table = table  # a boto3 DynamoDB Table

    def seen(self) -> set[str]:
        """IDs and fingerprints of every job emailed so far.

        A full scan is fine here: 5 jobs a day is under 2,000 small rows a year.
        """
        seen, args = set(), {"ProjectionExpression": "job_id, fingerprint",
                             "ConsistentRead": True}
        while True:
            page = self.table.scan(**args)
            for row in page["Items"]:
                seen |= {row["job_id"], row["fingerprint"]}
            if "LastEvaluatedKey" not in page:
                return seen
            args["ExclusiveStartKey"] = page["LastEvaluatedKey"]

    def claim(self, job: Job, now: datetime) -> bool:
        """Reserve a job. False if another run already has it."""
        try:
            self.table.put_item(
                Item={"job_id": job.job_id, "fingerprint": job.fingerprint,
                      "company": job.company, "title": job.title, "url": job.url,
                      "status": "sending", "first_seen": now.isoformat()},
                ConditionExpression="attribute_not_exists(job_id)",
            )
            return True
        except ClientError as e:
            if e.response["Error"]["Code"] == "ConditionalCheckFailedException":
                return False
            raise

    def mark_sent(self, jobs: list[Job], now: datetime) -> None:
        for job in jobs:
            self.table.update_item(
                Key={"job_id": job.job_id},
                UpdateExpression="SET #s = :sent, emailed_at = :now",
                ExpressionAttributeNames={"#s": "status"},
                ExpressionAttributeValues={":sent": "sent", ":now": now.isoformat()},
            )

    def release(self, jobs: list[Job]) -> None:
        """Undo a claim after SES clearly refused the email."""
        for job in jobs:
            self.table.delete_item(Key={"job_id": job.job_id})
