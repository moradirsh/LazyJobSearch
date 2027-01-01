"""Works out the seniority levels named in a job title."""
import re

from filtering.roles import contains, normalize

LEVELS = {
    "intern": ["intern", "internship", "co op"],
    "entry": ["junior", "jr", "associate", "entry level", "new grad", "new college grad",
              "graduate", "early career"],
    "mid": ["mid level"],
    "senior": ["senior", "sr"],
    "lead": ["staff", "principal", "lead", "director", "architect", "engineering manager",
             "manager engineering", "manager software", "head of", "vice president", "vp"],
}
NUMBERS = {"0": "entry", "1": "entry", "i": "entry", "2": "mid", "ii": "mid",
           "3": "senior", "iii": "senior", "4": "senior", "iv": "senior",
           "5": "senior", "v": "senior"}


def levels_in(title: str) -> set[str]:
    """Every level the title is open to. Empty when it does not say."""
    # At AI labs this is an ordinary engineer title, not a "staff" level.
    title = re.sub("member of technical staff", "", normalize(title))
    named = {level for level, words in LEVELS.items() if any(contains(title, w) for w in words)}
    # The more senior word wins: "Senior Associate" is senior.
    for level in ("lead", "senior", "intern"):
        if level in named:
            return {level}
    # Numbers are more exact than words, and "1/2" is open to both.
    numbered = {NUMBERS[word] for word in title.split() if word in NUMBERS}
    return numbered or named
