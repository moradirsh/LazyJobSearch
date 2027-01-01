import pytest

from config import ConfigError


@pytest.mark.parametrize("prefs", [
    {"roles": ["wizard"]}, {"roles": [], "keywords": []}, {"remote": "maybe"},
    {"degree": "none"}, {"max_age_days": 0}, {"max_posting_age_days": 0}, {"locations": ["Somewhere"]},
    {"levels": ["boss"]}, {"levels": []}, {"home": "Nowhereville, TX"}, {"home": "CA"},
    {"nearby_miles": 400}, {"max_far_jobs": -1},
])
def test_bad_preferences_are_rejected(make_config, prefs):
    with pytest.raises((ConfigError, ValueError)):
        make_config(**prefs)


def test_unquoted_time_is_rejected(make_config):
    with pytest.raises(ConfigError):
        make_config(email={"send_time": 480})
