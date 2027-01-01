"""The jobs page: what was found in the last 14 days, with buttons to answer each job.

It runs as its own Lambda with a public address. The link in the email carries a long
random code, which works like a password: without it, the page shows nothing. AWS only
lets this function read the records below, and change the "day:" ones.

  page             the code, and when the last run finished
  day:2027-01-02   that day's jobs ("cards") and your answers, by job ID
"""
import base64
import json
import os
import re
import secrets
from collections import Counter
from datetime import date, datetime, timedelta, timezone
from html import escape
from urllib.parse import parse_qs, urlencode

DAYS = 14
LATE_HOURS = 26  # the same as the alarm
MAX_NOTE = 200
REASONS = {"too_senior": "Too senior", "too_far": "Too far",
           "wrong_work": "Wrong kind of work", "company": "Don't like the company",
           "other": "Other"}

HEADERS = {
    "Content-Type": "text/html; charset=utf-8",
    "Cache-Control": "no-store",
    "Referrer-Policy": "no-referrer",  # never tell job sites the link, which has the code
    "X-Robots-Tag": "noindex",
    "Content-Security-Policy": "default-src 'none'; style-src 'unsafe-inline'; "
                               "form-action 'self'; base-uri 'none'; frame-ancestors 'none'",
}
STYLE = """
:root { color-scheme: light dark; --line: #8885; --soft: #8882; --quiet: #666; --blue: #1a5fb4 }
@media (prefers-color-scheme: dark) { :root { --quiet: #aaa; --blue: #8ab8f5 } }
body { font: 16px/1.5 system-ui, sans-serif; max-width: 44rem; margin: 2rem auto; padding: 0 1rem }
h1 { font-size: 1.5rem; margin: 0 }
h2 { font-size: 1.05rem; line-height: 1.35; margin: 0 }
p { margin: .35rem 0 }
a { color: var(--blue) }
.quiet { color: var(--quiet) }
summary { cursor: pointer; padding: .5rem 0 }
.day { border-top: 1px solid var(--line); margin-top: 1.5rem }
.day > summary { font-weight: 600 }
.job { border: 1px solid var(--line); border-radius: .5rem; padding: 1rem; margin: .5rem 0 1rem }
.fit { font-weight: 600 }
.answer { display: flex; flex-wrap: wrap; gap: .5rem; align-items: start; margin-top: .75rem }
.answer details[open] { flex-basis: 100% }
.answer details > summary, button, .apply { font: inherit; display: inline-block; list-style: none;
  padding: .45rem .9rem; border: 1px solid var(--line); border-radius: .4rem; background: var(--soft);
  color: inherit; cursor: pointer; text-decoration: none }
.apply { background: #1a5fb4; border-color: #1a5fb4; color: #fff }
form { display: inline }
.answer details form { display: flex; flex-wrap: wrap; gap: .5rem; margin-top: .5rem }
input[name=note] { font: inherit; padding: .45rem .6rem; flex: 1 1 12rem; min-width: 0;
  border: 1px solid var(--line); border-radius: .4rem }
"""


def handler(event, context):
    import boto3

    table = boto3.resource("dynamodb").Table(os.environ["TABLE_NAME"])
    body = event.get("body") or ""
    if event.get("isBase64Encoded"):
        body = base64.b64decode(body).decode("utf-8", "replace")
    status, extra, html = respond(
        event["requestContext"]["http"]["method"], _fields(event.get("rawQueryString") or ""),
        _fields(body), table, datetime.now(timezone.utc))
    return {"statusCode": status, "headers": HEADERS | extra, "body": html}


def respond(method: str, query: dict, form: dict, table, now: datetime) -> tuple[int, dict, str]:
    home = _get(table, "page")
    right, given = home.get("code", ""), query.get("code", "")
    # compare_digest takes the same time however much of the code is right.
    if not right or not secrets.compare_digest(right.encode(), given.encode()):
        return 404, {}, _page("This link doesn't work", "<p>Open it from your latest email.</p>")
    if method == "POST":
        if not _save_answer(table, form, now):
            return 400, {}, _page("That didn't save", "<p>Go back and try again.</p>")
        # Going back to the page by redirect means a refresh cannot send the answer twice.
        where = "?" + urlencode({"code": given, "day": form["day"]}) + f"#{form['day']}"
        return 303, {"Location": where}, ""

    days = []
    for back in range(DAYS):
        day = (now.date() - timedelta(days=back)).isoformat()
        if row := _get(table, f"day:{day}"):
            days.append((day, _loaded(row["cards"]), _loaded(row["answers"])))
    return 200, {}, show(days, datetime.fromisoformat(home["ran_at"]), now, query.get("day"))


def show(days: list[tuple[str, dict, dict]], ran_at: datetime, now: datetime,
         open_day: str | None = None) -> str:
    """`days` is newest first: the date, its cards and its answers, both by job ID."""
    hours = int((now - ran_at).total_seconds() // 3600)
    checked = f"Last checked {_count(hours, 'hour')} ago." if hours else "Checked just now."
    if hours > LATE_HOURS:
        checked += " That is longer than a day, so something may be wrong."
    top = (f'<h1>Your jobs</h1><p class="quiet">{checked}<br>{_week(days, now)}</p>')
    open_day = open_day or (days[0][0] if days else None)
    sections = "".join(_day(*day, now, day[0] == open_day) for day in days)
    return _page("Your jobs", top + (sections or "<p>No jobs yet. Check after the next run.</p>"),
                 heading=False)


def _week(days: list, now: datetime) -> str:
    """Near misses are counted apart: applying to them means Claude is too strict."""
    sent, near_applied, answers = 0, 0, Counter()
    for day, cards, answered in days:
        if (now.date() - date.fromisoformat(day)).days >= 7:
            continue
        for job_id, card in cards.items():
            answer = answered.get(job_id, {}).get("answer")
            if card["near"]:
                near_applied += answer == "applied"
            else:
                sent += 1
                answers[answer] += 1
    line = (f"Last 7 days: {_count(sent, 'job')}, {answers['applied']} applied, "
            f"{answers['passed']} not interested.")
    return line + (f" You also applied to {_count(near_applied, 'near miss', 'near misses')}."
                   if near_applied else "")


def _day(day: str, cards: dict, answers: dict, now: datetime, is_open: bool) -> str:
    ordered = sorted(cards.items(), key=lambda item: (item[1]["added"], item[1]["rank"]))
    todo = [(i, c) for i, c in ordered if i not in answers and not c["near"]]
    near = [(i, c) for i, c in ordered if i not in answers and c["near"]]
    done = [(i, c) for i, c in ordered if i in answers]
    when = date.fromisoformat(day)
    html = (f'<details class="day" id="{day}"{" open" if is_open else ""}>'
            f"<summary>{when:%A, %B} {when.day} "
            f'<span class="quiet">({len(todo)} to answer)</span></summary>')
    html += "".join(_job(day, i, c, None, now) for i, c in todo)
    if near:
        html += (f"<details><summary>{_count(len(near), 'near miss', 'near misses')}: right level, "
                 "but Claude rated them a weak fit</summary>"
                 + "".join(_job(day, i, c, None, now) for i, c in near) + "</details>")
    if done:
        html += (f"<details><summary>{len(done)} answered</summary>"
                 + "".join(_job(day, i, c, answers[i], now) for i, c in done) + "</details>")
    return html + "</details>"


def _job(day: str, job_id: str, card: dict, answer: dict | None, now: datetime) -> str:
    """Job text is untrusted, so everything is escaped."""
    age = (now.date() - date.fromisoformat(card["posted"])).days
    ago = "today" if age <= 0 else f"{_count(age, 'day')} ago"
    posted = f"posted {ago}" if card["posted_known"] else (
        f"added to the list {ago}, real posting date unknown")
    lines = [f'<p class="quiet">{escape(" · ".join([card["where"], card["workplace"], posted]))}</p>']
    for label, name in (("Pay", "pay"), ("Requires", "requires")):
        if card[name]:
            lines.append(f"<p><strong>{label}:</strong> {escape(card[name])}</p>")
    if card["fit"]:
        lines.append(f'<p><span class="fit">{escape(card["fit"].capitalize())} fit:</span> '
                     f'{escape(card["reason"])}</p>')
        if card["gap"]:
            lines.append(f"<p><strong>Gap:</strong> {escape(card['gap'])}</p>")
    else:
        lines.append(f"<p>Not read by Claude. Matched: {escape(card['matched'])}</p>")
    small = [x for x in (card["application"], card["notes"] and f"Unknown: {card['notes']}") if x]
    if small:
        lines.append(f'<p class="quiet">{escape(" · ".join(small))}</p>')
    link = ""
    if card["url"].startswith(("https://", "http://")):
        link = (f'<a class="apply" href="{escape(card["url"])}" target="_blank" '
                'rel="noopener noreferrer">View job</a>')
    return (f'<div class="job"><h2>{escape(card["title"])} at {escape(card["company"])}</h2>'
            f'{"".join(lines)}<div class="answer">{link}{_buttons(day, job_id, answer)}</div></div>')


def _buttons(day: str, job_id: str, answer: dict | None) -> str:
    hidden = (f'<input type="hidden" name="day" value="{day}">'
              f'<input type="hidden" name="job" value="{escape(job_id)}">')
    if answer:
        text = "You applied" if answer["answer"] == "applied" else (
            f"Not interested: {REASONS[answer['reason']]}")
        if answer["note"]:
            text += f" ({answer['note']})"
        return (f'<form method="post">{hidden}<button name="answer" value="undo">Undo</button>'
                f"</form><span>{escape(text)}</span>")
    passed = f'{hidden}<input type="hidden" name="answer" value="passed">'
    reasons = "".join(f'<button name="reason" value="{key}">{escape(text)}</button>'
                      for key, text in REASONS.items() if key != "other")
    # "Other" is its own form, so pressing Enter in the box cannot pick another reason.
    return (f'<form method="post">{hidden}<button name="answer" value="applied">I applied</button>'
            "</form><details><summary>Not interested</summary>"
            f'<form method="post">{passed}{reasons}</form>'
            f'<form method="post">{passed}<input name="note" maxlength="{MAX_NOTE}" '
            'aria-label="Another reason" placeholder="Another reason (optional)" autocomplete="off">'
            '<button name="reason" value="other">Other</button></form></details>')


def _save_answer(table, form: dict, now: datetime) -> bool:
    """False if the form makes no sense. The latest answer replaces any earlier one."""
    day, job_id, answer = form.get("day", ""), form.get("job", ""), form.get("answer")
    reason = form.get("reason", "") if answer == "passed" else ""
    if (not re.fullmatch(r"\d{4}-\d{2}-\d{2}", day) or answer not in ("applied", "passed", "undo")
            or (answer == "passed" and reason not in REASONS)
            or job_id not in _get(table, f"day:{day}").get("cards", {})):
        return False
    change = {"Key": {"job_id": f"day:{day}"}, "ExpressionAttributeNames": {"#job": job_id}}
    if answer == "undo":
        table.update_item(UpdateExpression="REMOVE answers.#job", **change)
        return True
    note = " ".join(form.get("note", "").split())[:MAX_NOTE] if reason == "other" else ""
    value = json.dumps({"answer": answer, "reason": reason, "note": note, "at": now.isoformat()})
    table.update_item(UpdateExpression="SET answers.#job = :value",
                      ExpressionAttributeValues={":value": value}, **change)
    return True


def _get(table, key: str) -> dict:
    return table.get_item(Key={"job_id": key}, ConsistentRead=True).get("Item") or {}


def _loaded(values: dict[str, str]) -> dict[str, dict]:
    return {key: json.loads(value) for key, value in values.items()}


def _count(number: int, one: str, many: str = "") -> str:
    return f"{number} {one if number == 1 else many or one + 's'}"


def _page(title: str, body: str, heading: bool = True) -> str:
    return ('<!doctype html><html lang="en"><meta charset="utf-8">'
            '<meta name="viewport" content="width=device-width, initial-scale=1">'
            f"<title>{title}</title><style>{STYLE}</style>"
            f"{f'<h1>{title}</h1>' if heading else ''}{body}</html>")


def _fields(text: str) -> dict[str, str]:
    return {key: values[0] for key, values in parse_qs(text, max_num_fields=10).items()}
