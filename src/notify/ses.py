"""Sends the email through Amazon SES."""
from botocore.exceptions import ClientError


class EmailRejected(RuntimeError):
    """SES definitely did not accept the message, so it is safe to try again later."""


def make_client():
    import boto3
    from botocore.config import Config

    # No automatic retries: after a timeout we cannot know whether SES already
    # accepted the message, and retrying could send it twice.
    return boto3.client("sesv2", config=Config(retries={"total_max_attempts": 1}))


def send(client, sender: str, recipient: str, subject: str, text: str, html: str) -> None:
    def part(data: str) -> dict:
        return {"Data": data, "Charset": "UTF-8"}

    try:
        client.send_email(
            FromEmailAddress=sender,
            Destination={"ToAddresses": [recipient]},
            Content={"Simple": {"Subject": part(subject),
                                "Body": {"Text": part(text), "Html": part(html)}}},
        )
    except ClientError as e:
        if 400 <= e.response["ResponseMetadata"]["HTTPStatusCode"] < 500:
            raise EmailRejected(e.response["Error"]["Code"]) from e
        raise  # a server error is unclear, so treat it as possibly sent
