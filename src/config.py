"""Loads and checks settings.

You edit config.yaml. Deploying converts it to config.json inside the Lambda
package, so the Lambda does not need a YAML library.
"""
import json
import re
from dataclasses import dataclass
from pathlib import Path

from filtering.distance import coordinates
from filtering.levels import LEVELS
from filtering.locations import Place, parse_wanted
from filtering.roles import ROLES

DEGREES = {"associate": 1, "bachelor": 2, "master": 3, "phd": 4}


class ConfigError(ValueError):
    pass


@dataclass(frozen=True)
class Config:
    sender: str
    recipient: str
    send_hour: int
    send_minute: int
    max_jobs: int
    max_per_company: int
    home: Place | None
    nearby_miles: int
    max_miles: int
    max_far_jobs: int
    prefer: list[str]
    roles: list[str]  # includes prefer
    levels: list[str]
    keywords: list[str]
    excluded_title_words: list[str]
    locations: list[Place]
    remote: str
    max_age_days: int
    max_posting_age_days: int
    max_experience_years: int
    min_pay: int  # yearly; 0 means no minimum
    degree: str
    graduation_year: int | None
    needs_sponsorship: bool
    muted_companies: list[str]
    claude_model: str  # empty means Claude is not used
    max_reviews: int
    profile: str


def read_raw(path: Path) -> dict:
    text = path.read_text(encoding="utf-8")
    if path.suffix == ".json":
        return json.loads(text)
    import yaml  # local only

    return yaml.safe_load(text)


def load(path: Path) -> Config:
    return parse(read_raw(path))


def parse(raw: dict) -> Config:
    try:
        email, tune, prefs = raw["email"], raw["tune"], raw["preferences"]
        claude = raw["claude"]
        prefer = _words(tune["prefer"])
        time = re.fullmatch(r"([01]?\d|2[0-3]):([0-5]\d)", str(email["send_time"]))
        if not time:
            raise ConfigError('send_time must look like "08:00", with quotes')
        config = Config(
            sender=email["sender"],
            recipient=email["recipient"],
            send_hour=int(time[1]),
            send_minute=int(time[2]),
            max_jobs=int(email["max_jobs"]),
            max_per_company=int(email["max_per_company"]),
            home=parse_wanted(str(tune["home"])) if tune["home"] else None,
            nearby_miles=int(tune["nearby_miles"]),
            max_miles=int(tune["max_miles"]),
            max_far_jobs=int(tune["max_far_jobs"]),
            prefer=prefer,
            # Preferring a role also means being open to it.
            roles=list(dict.fromkeys(prefer + _words(tune["roles"]))),
            levels=_words(tune["levels"]),
            keywords=_words(prefs["keywords"]),
            excluded_title_words=_words(prefs["excluded_title_words"]),
            locations=[parse_wanted(str(x)) for x in prefs["locations"] or []],
            remote=prefs["remote"],
            max_age_days=int(prefs["max_age_days"]),
            max_posting_age_days=int(prefs["max_posting_age_days"]),
            max_experience_years=int(prefs["max_experience_years"]),
            min_pay=int(prefs["min_pay"] or 0),
            degree=prefs["degree"],
            graduation_year=prefs["graduation_year"],
            needs_sponsorship=bool(prefs["needs_sponsorship"]),
            muted_companies=_words(prefs["muted_companies"]),
            claude_model=claude["model"] or "",
            max_reviews=int(claude["max_reviews"]),
            profile=claude["profile"] or "",
        )
    except KeyError as e:
        raise ConfigError(f"missing setting: {e}") from e

    unknown = set(config.roles) - set(ROLES)
    if unknown:
        raise ConfigError(
            f"unknown roles {sorted(unknown)}; put them under keywords, "
            f"or pick from {sorted(ROLES)}"
        )
    if not config.roles and not config.keywords:
        raise ConfigError("set at least one role or keyword")
    if not config.levels or set(config.levels) - set(LEVELS):
        raise ConfigError(f"levels must be one or more of {list(LEVELS)}")
    if config.home and coordinates(config.home) is None:
        raise ConfigError('home must be a US city, such as "Austin, TX"; '
                          "if yours is not found, use a larger one nearby")
    if not 0 <= config.nearby_miles <= config.max_miles:
        raise ConfigError("nearby_miles cannot be more than max_miles")
    if config.max_far_jobs < 0 or config.max_experience_years < 0:
        raise ConfigError("max_far_jobs and max_experience_years cannot be negative")
    if config.min_pay and config.min_pay < 15_000:
        raise ConfigError("min_pay is yearly, such as 60000; leave it blank for no minimum")
    if config.claude_model and (not config.profile.strip() or config.max_reviews < 1):
        raise ConfigError("Claude needs a profile and max_reviews of 1 or more")
    if config.remote not in ("include", "only", "exclude"):
        raise ConfigError("remote must be include, only or exclude")
    if config.degree not in DEGREES:
        raise ConfigError(f"degree must be one of {list(DEGREES)}")
    if min(config.max_jobs, config.max_per_company, config.max_age_days,
           config.max_posting_age_days) < 1:
        raise ConfigError("the max_ settings for jobs and days must be 1 or more")
    return config


def _words(values: list | None) -> list[str]:
    return [str(v).strip().lower() for v in values or [] if str(v).strip()]
