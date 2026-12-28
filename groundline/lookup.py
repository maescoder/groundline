"""Extract requested attributes from public relations without a catalog template."""

import re
from datetime import date, time

from .schema import clean

NOISE = set(
    "what where is it how who show does give have are for which price cost when me the your this that you and with all tell about much from time any can".split()
)
SYNONYMS = [
    {"leave", "leaves", "depart", "departure", "departing", "start", "begin", "commence"},
    {"end", "arrive", "arrival", "reach", "finish", "until"},
    {"cost", "charge", "price", "fee", "amount", "fare", "rate"},
    {"howlong", "duration", "length", "minute", "hour"},
    {"teach", "instructor", "teacher", "faculty", "coach", "trainer"},
    {"availability", "available", "remaining", "vacant", "left"},
    {"place", "venue", "address", "location", "where", "city"},
    {"schedule", "when", "timing", "hour", "time", "date"},
]


def tokens(s):
    return {clean(w) for w in re.findall(r"[^\W_]+", str(s).lower()) if len(w) > 1}


def pretty(v):
    if isinstance(v, bool):
        return "yes" if v else "no"
    if isinstance(v, date):
        return v.strftime("%d %b %Y")
    if isinstance(v, time):
        return v.strftime("%I:%M %p").lstrip("0")
    return str(v).strip()


def lookup(q, data, history):
    """Require both a requested field and a matching entity. Abstain on ties."""
    words = tokens(re.sub("how long", "howlong", q.lower()))
    terms = words - NOISE
    if not terms and not history:
        return None
    fields = set(words)
    for group in SYNONYMS:
        if group & words:
            fields.update(group)
    matches = []
    for (_, name), rows in data.get("extra", {}).items():
        relation = tokens(name)
        for row in rows:
            attrs = {
                k: v
                for k, v in row.items()
                if v is not None and not k.endswith(("_id", "_ref", "_key")) and k != "id"
            }
            labels = {
                k: tokens(v) - NOISE
                for k, v in attrs.items()
                if isinstance(v, str) and len(v) <= 90
            }
            hit = set().union(*labels.values()) & terms
            if not hit and history and words & {"it", "that", "this", "there"}:
                hit = set().union(*labels.values()) & (tokens(history[-1]) - NOISE)
            if not hit:
                continue
            requested = [
                k
                for k in attrs
                if (tokens(k) - relation) & fields and not (labels.get(k, set()) & hit)
            ]
            if not requested:
                continue
            selected = [k for k in labels if labels[k] & hit]
            if not selected:
                continue
            score = (
                len(hit),
                len(relation & words),
                len(requested),
                sum(labels[k] <= hit for k in selected),
            )
            output = ", ".join(k.replace("_", " ") + " " + pretty(attrs[k]) for k in requested[:5])
            head = " · ".join(pretty(attrs[k]) for k in selected[:3])
            matches.append((score, head + " — " + output + "."))
    if not matches:
        return None
    best = max(m[0] for m in matches)
    answers = sorted({s for score, s in matches if score == best})
    if len(answers) == 1 or (len(answers) <= 5 and words & {"all", "list", "which", "show"}):
        return " ".join(answers)
