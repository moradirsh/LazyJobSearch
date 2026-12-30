import copy
from datetime import datetime, timedelta, timezone
from pathlib import Path

import pytest

import config
from models import Job

ROOT = Path(__file__).parent.parent
RAW = config.read_raw(ROOT / "config.example.yaml")
NOW = datetime(2026, 1, 1, tzinfo=timezone.utc)


@pytest.fixture
def make_config():
    def make(email=None, **settings):
        raw = copy.deepcopy(RAW)
        for name, value in settings.items():
            raw["tune" if name in raw["tune"] else "preferences"][name] = value
        raw["email"].update(email or {})
        return config.parse(raw)
    return make


@pytest.fixture
def make_job():
    def make(job_id="1", days_old=1, **values):
        defaults = dict(company=f"Company {job_id}", title="Software Engineer",
                        locations=["Seattle, WA"], url=f"https://example.com/{job_id}",
                        source="test", active=True, degrees=["Bachelor's"])
        return Job(job_id=job_id, date_posted=NOW - timedelta(days=days_old),
                   **(defaults | values))
    return make
