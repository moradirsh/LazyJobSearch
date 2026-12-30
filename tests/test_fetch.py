import json
from pathlib import Path

import pytest

from fetch import simplify

SAMPLE = (Path(__file__).parent / "data" / "listings.json").read_bytes()


def test_normalizes_and_skips_one_bad_listing():
    jobs = simplify.parse(SAMPLE)
    assert [j.job_id for j in jobs] == ["a1", "a2", "a3", "a4", "a5"]  # a6 has a bad link
    assert jobs[1].title == "Backend Developer - Payments"
    assert jobs[0].date_posted.isoformat() == "2025-12-31T00:00:00+00:00"
    assert jobs[2].active is False


def test_missing_id_uses_a_stable_hash_of_the_url():
    item = json.loads(SAMPLE)[0]
    del item["id"]
    first = simplify.normalize(item).job_id
    item["url"] += "/"
    assert len(first) == 64 and simplify.normalize(item).job_id == first


@pytest.mark.parametrize("body", [b"[]", b"{}", b"<html>", b'[{"surprise": 1}]'])
def test_empty_or_unexpected_data_fails_the_run(body):
    with pytest.raises(simplify.SourceError):
        simplify.parse(body)


def test_renamed_active_field_fails_the_run():
    items = json.loads(SAMPLE)
    for item in items:
        item["is_open"] = item.pop("active")
    with pytest.raises(simplify.SourceError):
        simplify.parse(json.dumps(items).encode())
