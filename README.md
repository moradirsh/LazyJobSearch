# LazyJobSearch

Emails me up to 5 new grad tech jobs a day that match my preferences. I review and apply to every job myself.

## How it works

    EventBridge Scheduler (daily) -> Lambda -> SES email
                                       |
                                    DynamoDB (jobs already sent)

1. **Fetch** the [SimplifyJobs new grad list](https://github.com/SimplifyJobs/New-Grad-Positions).
2. **Filter** with plain rules. A job is dropped only if it clearly fails one. Missing details are noted in the email.
3. **Rank** what is left: closest to home first, then preferred roles, then newest. Skip jobs already sent and limit each company.
4. **Check the date** on the job's own page, following its robots.txt. Jobs posted too long ago are dropped; if there is no date, the job is kept and marked unknown.
5. **Send**, saving each job before and after so a crash can never cause a repeat.

An alarm emails me if a run fails, or if nothing has run for 26 hours.

## Try it

Needs Python 3.12 or newer. In PowerShell:

    python -m venv .venv
    .venv\Scripts\Activate.ps1
    pip install -r requirements.txt
    copy config.example.yaml config.yaml   # then edit it
    python src/main.py                     # dry run: prints the email, sends nothing
    pytest

## Tune it

Everything personal lives in `config.yaml`. The `tune` section is the main dial:

- `home`, `nearby_miles`, `max_miles` and `prefer` decide the **order**.
- `roles` and `levels` decide what **gets in**.

Distances are straight lines between cities, from US Census data stored in the repo, so no maps service is needed.

## Deploy

Needs Node, AWS credentials and a bootstrapped CDK account in us-west-2. With the virtual environment active:

    npx aws-cdk@2 deploy

AWS then sends two kinds of email to confirm: one verifies each address in SES, the other subscribes you to alarms. Click both links. The "did not run" alarm may fire until the first run.

Settings are bundled at deploy time, so deploy again after editing `config.yaml`.
