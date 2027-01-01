# LazyJobSearch

Finds new grad tech jobs that match my preferences, puts them on a private page each morning and emails me the link. I review and apply to every job myself.

## How it works

    EventBridge Scheduler (daily) -> Lambda -> SES email with a link
                                       |             |
                                    DynamoDB  <-  Lambda (jobs page)

1. **Fetch** the [SimplifyJobs new grad list](https://github.com/SimplifyJobs/New-Grad-Positions), then the public job boards (Greenhouse, Lever, Ashby) of the companies in it.
2. **Filter** with plain rules. A job is dropped only if it clearly fails one. Missing details are noted in the email.
3. **Review** the top descriptions with Claude, which drops jobs at the wrong level or a weak fit, and sums up the requirements, pay, fit and gap of the rest. Each job is reviewed once.
4. **Rank** what is left: closest to home first, then best fit, then preferred roles, then newest. Skip jobs already sent and limit each company.
5. **Check the date** on the job's own page, following its robots.txt. Jobs posted too long ago are dropped; if there is no date, the job is kept and marked unknown.
6. **Show** the jobs on the page, then email the link. Each job is saved first, so a crash can never cause a repeat, and if the email fails the jobs are still on the page.

An alarm emails me if a run fails, or if nothing has run for 26 hours.

## Try it

Needs Python 3.12 or newer. In PowerShell:

    python -m venv .venv
    .venv\Scripts\Activate.ps1
    pip install -r requirements.txt
    copy config.example.yaml config.yaml   # then edit it
    python src/main.py                     # dry run: prints the email and saves the page, sends nothing
    pytest

## Tune it

Everything personal lives in `config.yaml`. The `tune` section is the main dial:

- `home`, `nearby_miles`, `max_miles` and `prefer` decide the **order**.
- `max_far_jobs` limits jobs from outside your area, so a slow day means a shorter email.
- `roles` and `levels` decide what **gets in**.

Distances are straight lines between cities, from US Census data stored in the repo, so no maps service is needed.

## Claude

Settings are under `claude` in `config.yaml`; a blank `model` turns it off. Reviewing 20 jobs with Claude Haiku 5.5 cost under 1 cent in testing. Set a spending limit in the Claude Console, because the AWS budget does not cover it.

The live key is an encrypted AWS setting (SSM SecureString) that you create yourself:

    aws ssm put-parameter --region us-west-2 --type SecureString --name /job-digest/claude-api-key --value YOUR_KEY

For a dry run on your computer, set `ANTHROPIC_API_KEY` instead. Without a key, jobs are emailed unreviewed.

## Jobs page

The page shows the last 14 days. Each job has **I applied** and **Not interested** buttons, and **Not interested** asks why. It also lists up to 3 **near misses** a day: right level, but Claude rated them a weak fit. If you keep liking those, Claude is too strict.

- The link in the email carries a long random code that works like a password. Anyone with the link can see the page and answer jobs, so do not share it. To replace it, delete the `page` record in the DynamoDB table; the next run makes a new one.
- The page is public, so it is a separate Lambda with its own code only. AWS lets it read just the records the page is made of, and change just the daily ones.

Answers do not change which jobs are picked yet.

## Deploy

Needs Node, AWS credentials and a bootstrapped CDK account in us-west-2. With the virtual environment active:

    npx aws-cdk@2 deploy

AWS then sends two kinds of email to confirm: one verifies each address in SES, the other subscribes you to alarms. Click both links. The "did not run" alarm may fire until the first run.

Settings are bundled at deploy time, so deploy again after editing `config.yaml`.
