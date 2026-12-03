"""Text normalization shared by the search index builder and the deck's search
service, so "1420 Oak Street" and "1420 oak st" find the same thing."""
import re
import unicodedata

WORDS = {
    "street": "st", "avenue": "ave", "av": "ave", "road": "rd", "drive": "dr", "lane": "ln",
    "boulevard": "blvd", "court": "ct", "place": "pl", "highway": "hwy", "parkway": "pkwy",
    "circle": "cir", "terrace": "ter", "trail": "trl", "square": "sq", "expressway": "expy",
    "freeway": "fwy", "turnpike": "tpke", "route": "rte", "mount": "mt", "fort": "ft",
    "saint": "st", "north": "n", "south": "s", "east": "e", "west": "w", "northeast": "ne",
    "northwest": "nw", "southeast": "se", "southwest": "sw", "first": "1st", "second": "2nd",
    "third": "3rd", "fourth": "4th", "fifth": "5th", "sixth": "6th", "seventh": "7th",
    "eighth": "8th", "ninth": "9th", "tenth": "10th",
}

STATE_ABBR = {
    "AL": "Alabama", "AK": "Alaska", "AZ": "Arizona", "AR": "Arkansas", "CA": "California",
    "CO": "Colorado", "CT": "Connecticut", "DE": "Delaware", "DC": "District of Columbia",
    "FL": "Florida", "GA": "Georgia", "HI": "Hawaii", "ID": "Idaho", "IL": "Illinois",
    "IN": "Indiana", "IA": "Iowa", "KS": "Kansas", "KY": "Kentucky", "LA": "Louisiana",
    "ME": "Maine", "MD": "Maryland", "MA": "Massachusetts", "MI": "Michigan", "MN": "Minnesota",
    "MS": "Mississippi", "MO": "Missouri", "MT": "Montana", "NE": "Nebraska", "NV": "Nevada",
    "NH": "New Hampshire", "NJ": "New Jersey", "NM": "New Mexico", "NY": "New York",
    "NC": "North Carolina", "ND": "North Dakota", "OH": "Ohio", "OK": "Oklahoma", "OR": "Oregon",
    "PA": "Pennsylvania", "RI": "Rhode Island", "SC": "South Carolina", "SD": "South Dakota",
    "TN": "Tennessee", "TX": "Texas", "UT": "Utah", "VT": "Vermont", "VA": "Virginia",
    "WA": "Washington", "WV": "West Virginia", "WI": "Wisconsin", "WY": "Wyoming",
}
STATE_NAMES = {v.lower(): k.lower() for k, v in STATE_ABBR.items()}


def tokens(text):
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    text = text.replace("'", "")
    return re.findall(r"[a-z0-9]+", text)


def normalize(text):
    """Lower-case words with common US abbreviations applied, space separated."""
    toks = tokens(text)
    # full state names -> two-letter codes ("new york" -> "ny")
    out, i = [], 0
    while i < len(toks):
        for span in (3, 2, 1):
            phrase = " ".join(toks[i:i + span])
            if span > 1 and phrase in STATE_NAMES:
                out.append(STATE_NAMES[phrase]); i += span; break
        else:
            t = toks[i]
            out.append(STATE_NAMES.get(t, WORDS.get(t, t)))
            i += 1
    return " ".join(out)
