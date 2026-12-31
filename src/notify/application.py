"""Guesses how long an application takes from the hiring software in its link.

These are general expectations, not facts about one job, so they say "usually".
"""
from urllib.parse import urlsplit

QUICK = "usually quick (no account)"
LONG = "usually long (account needed)"
VARIES = "length varies (may need an account)"

SOFTWARE = {
    "greenhouse.io": ("Greenhouse", QUICK),
    "lever.co": ("Lever", QUICK),
    "ashbyhq.com": ("Ashby", QUICK),
    "myworkdayjobs.com": ("Workday", LONG),
    "myworkdaysite.com": ("Workday", LONG),
    "brassring.com": ("BrassRing", VARIES),
    "oraclecloud.com": ("Oracle", VARIES),
    "adp.com": ("ADP", VARIES),
    "ultipro.com": ("UltiPro", VARIES),
    "icims.com": ("iCIMS", VARIES),
}


def describe(url: str) -> str | None:
    """None when the link does not show which software is used."""
    host = urlsplit(url).hostname or ""
    for domain, (name, effort) in SOFTWARE.items():
        if host == domain or host.endswith("." + domain):
            return f"{name}, {effort}"
    return None
