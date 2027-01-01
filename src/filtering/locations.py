"""Turns text such as "Austin, TX" into parts that can be compared."""
from dataclasses import dataclass

_STATES = """al alabama,ak alaska,az arizona,ar arkansas,ca california,co colorado,
ct connecticut,de delaware,dc district of columbia,fl florida,ga georgia,hi hawaii,id idaho,
il illinois,in indiana,ia iowa,ks kansas,ky kentucky,la louisiana,me maine,md maryland,
ma massachusetts,mi michigan,mn minnesota,ms mississippi,mo missouri,mt montana,ne nebraska,
nv nevada,nh new hampshire,nj new jersey,nm new mexico,ny new york,nc north carolina,
nd north dakota,oh ohio,ok oklahoma,or oregon,pa pennsylvania,ri rhode island,
sc south carolina,sd south dakota,tn tennessee,tx texas,ut utah,vt vermont,va virginia,
wa washington,wv west virginia,wi wisconsin,wy wyoming,pr puerto rico"""
STATES = dict(item.strip().split(" ", 1) for item in _STATES.split(","))
STATE_CODES = {name: code for code, name in STATES.items()} | {code: code for code in STATES}
COUNTRIES = {"us": "us", "usa": "us", "united states": "us", "united states of america": "us",
             "canada": "canada", "uk": "uk", "united kingdom": "uk", "india": "india",
             "germany": "germany", "ireland": "ireland", "france": "france",
             "israel": "israel", "singapore": "singapore", "australia": "australia"}
PROVINCES = {"on", "bc", "qc", "ab", "ontario", "british columbia", "quebec", "alberta"}
# Company boards often give only the city.
FOREIGN = {"toronto": "canada", "vancouver": "canada", "montreal": "canada", "london": "uk",
           "munich": "germany", "berlin": "germany", "dublin": "ireland", "paris": "france",
           "bangalore": "india", "bengaluru": "india", "hyderabad": "india", "pune": "india",
           "mumbai": "india", "chennai": "india", "gurgaon": "india", "tel aviv": "israel",
           "sydney": "australia", "tokyo": "japan", "amsterdam": "netherlands",
           "warsaw": "poland", "mexico city": "mexico", "sao paulo": "brazil"}
# "LA" alone is Los Angeles in the listings. "Monroe, LA" is still Louisiana.
NICKNAMES = {"san francisco": "san francisco, ca", "los angeles": "los angeles, ca",
             "san francisco bay area": "san francisco, ca", "bay area": "san francisco, ca",
             "san diego": "san diego, ca", "seattle": "seattle, wa", "boston": "boston, ma",
             "chicago": "chicago, il", "austin": "austin, tx", "new york city": "new york, ny",
             "la": "los angeles, ca", "nyc": "new york, ny", "sf": "san francisco, ca",
             "washington dc": "washington, dc", "washington d.c.": "washington, dc",
             # Neighborhoods, and a city the Census lists under its formal name
             "northridge, la": "los angeles, ca", "canoga park, la": "los angeles, ca",
             "brooklyn, ny": "new york, ny", "queens, ny": "new york, ny",
             "long island city, queens, ny": "new york, ny",
             "ventura, ca": "san buenaventura, ca"}


@dataclass(frozen=True)
class Place:
    """None means the text did not say."""
    city: str | None = None
    state: str | None = None
    country: str | None = None
    remote: bool = False

    @property
    def us_remote(self) -> bool:
        """Remote, and not clearly in another country."""
        return self.remote and self.country in (None, "us")


def parse(text: str) -> Place:
    text = " ".join(text.lower().split())
    if "remote" in text:
        rest = text.replace("remote", "").strip(" -,()").removeprefix("in ").strip()
        place = parse(rest) if rest else Place()
        return Place(place.city, place.state, place.country, remote=True)

    parts = [p.strip() for p in NICKNAMES.get(text, text).split(",") if p.strip()]
    if not parts:
        return Place()
    # Two-letter codes clash: "Toronto, ON, CA" is Canada and "Berlin, DE" is Germany.
    if parts[-1] == "ca" and len(parts) > 1 and parts[-2] in PROVINCES:
        return Place(parts[0], None, "canada")
    if parts[0] in FOREIGN and (len(parts) == 1 or parts[-1] in ("de", "in")):
        return Place(parts[0], None, FOREIGN[parts[0]])
    country = COUNTRIES.get(parts[-1])
    if country:
        parts.pop()
    if parts and country in (None, "us") and parts[-1] in STATE_CODES:
        state = STATE_CODES[parts.pop()]
        return Place(parts[-1] if parts else None, state, "us")
    if country:
        return Place(parts[0] if parts else None, None, country)
    # "Berlin, Germany" is clearly elsewhere. A lone "Springfield" is unknown.
    if len(parts) > 1:
        return Place(parts[0], None, parts[-1])
    return Place(city=parts[0])


def parse_wanted(text: str) -> Place:
    place = parse(text)
    if place.country is None or place.remote:
        raise ValueError(
            f'location "{text}" is unclear; use "US", "CA" or "Seattle, WA" '
            "(remote has its own setting)"
        )
    return place


def matches(place: Place, wanted: list[Place], remote: str) -> bool | None:
    """True or False when it is clear, None when the posting does not say enough."""
    if place.remote and remote == "exclude" or not place.remote and remote == "only":
        return False
    if not wanted:
        return True
    results = [_matches_one(place, w) for w in wanted]
    if True in results:
        return True
    return None if None in results else False


def _matches_one(place: Place, wanted: Place) -> bool | None:
    # A remote job only needs to be in the right country, unless it names a state.
    fields = ["country", "state", "city"]
    if place.remote and place.state is None:
        fields = ["country"]
    for name in fields:
        want, have = getattr(wanted, name), getattr(place, name)
        if want is None:
            continue
        if have is None:
            return None
        if want != have:
            return False
    return True
