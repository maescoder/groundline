"""Local, question-scoped entity linking over public catalog and location fields.

Intersect attribute postings before ranking by price. Only relax one named facet
when offering alternatives, and label that change in the response.
"""

from __future__ import annotations

import re
from collections import defaultdict
from decimal import Decimal, InvalidOperation
from difflib import get_close_matches
from unicodedata import normalize

_PLACE = r"\b(?:stores?|outlets?|locations?|cent(?:er|re)s?|branches|branch|shops?|showrooms?|clinics?|restaurants?|gyms?|offices?|warehouses?|hotels?|labs?|campus(?:es)?|studios?|venues?|theatres?|salons?|hubs?|stations?|libraries|library|pharmacies|pharmacy)\b"
_STOCK = r"\b(?:stocks?|inventory|qty|quantit\w*|seats?|slots?|spots?|available|availability|in hand|mil(?:ega|ta|ti)|bache|restock\w*|how many left|how many .* left)\b"
_HOURS = r"\b(?:hours?|timings?|time|open\w*|clos\w*|weekly off|khul\w*|band|baje|kab tak|working days?)\b"
_CONTACT = r"\b(?:contact|phone|telephone|mobile|number|call|address|located|directions)\b"
_LOW = (
    r"\b(?:cheap\w*|least expensive|lowest|most affordable|minimum price|sast\w*|budget friendly)\b"
)
_HIGH = r"\b(?:most expensive|costliest|highest pric\w*|maximum price|meh[ae]?ng\w*)\b"
_COMPARISON = r"\b(?:compar\w*|versus|vs|difference|cheaper|costlier|or|and)\b"
_DEALS = r"\b(?:biggest|largest|maximum|highest|best|most) (?:discounts?|savings?|deals?|offers?)\b|\b(?:on sale|discounted)\b"
_WEEK = ("monday", "tuesday", "wednesday", "thursday", "friday", "saturday", "sunday")
_SKIP = set(
    """the a an i you u ur your our my their do does did is are was were will would me we please
show tell list in of at from and or for as than on to have has with by about it this that these those
one any us what who how when where which many can could hai hain ka ki ko kya mein me se aur bhi ke
wala wali mil yes no today tomorrow now""".split()
)
_UNAVAILABLE = {
    "inactive",
    "retired",
    "discontinued",
    "disabled",
    "unavailable",
    "archived",
    "delisted",
    "suspended",
    "cancelled",
    "canceled",
    "closed",
    "draft",
    "deleted",
    "expired",
    "false",
    "0",
}
_ATTRS = (
    "category",
    "name",
    "brand",
    "size",
    "color",
    "material",
    "flavor",
    "flavour",
    "type",
    "model",
    "cuisine",
    "specialty",
    "speciality",
    "level",
    "mode",
    "duration",
    "format",
    "language",
    "city",
    "style",
    "package",
    "diet",
    "cuisine_type",
    "manufacturer",
    "department",
    "class",
    "medium",
    "plan_type",
    "variant",
    "subject",
    "room_type",
    "fuel_type",
    "transmission",
    "grade",
    "category_name",
)
# Positive lists keep free-form internal columns out of the customer response.
_FLAGS = set(
    """experience_zone parking free_parking wheelchair_accessible accessible pet_friendly
wifi free_wifi home_delivery delivery pickup dine_in takeaway home_collection home_sample_collection
open_24_hours twenty_four_hours swimming_pool pool gym locker lockers shower sauna trial_available
free_trial air_conditioned ac elevator lift breakfast_included refundable reschedulable cashless
online walk_in walk_ins walk_in_allowed walk_ins_allowed emergency_available emergency vegetarian veg
vegan eggless gluten_free dairy_free nut_free non_veg halal organic spicy sugar_free jain available
fasting_required fasting prescription_required certified certificate_included free_cancellation""".split()
)
_PROPERTIES = {
    r"duration|how long|time taken|minutes?|mins|length|hours?|lasts": "duration duration_min duration_mins duration_minutes duration_hours duration_days duration_weeks duration_months length_minutes",
    r"validity|valid|expires?|how long|days?|months?|years?": "validity validity_days validity_months valid_until valid_till expiry_date expires_on term_months",
    r"capacity|seats?|guests?|occupancy|people|persons?|fit": "capacity seating_capacity max_people max_guests max_occupancy seats available_seats seats_available seats_left",
    r"timings?|time|starts?|ends?|schedule|dates?|batches|sessions?": "start_date end_date start_time end_time starts_at ends_at schedule days weekdays available_days timings",
    r"weight|kg|dimensions?|height|length|width|depth|volume": "dimensions weight weight_kg height width depth volume",
    r"nutrition|calories|protein|kcal": "calories calories_kcal kcal protein_g",
    r"ratings?|stars?|rated": "rating stars avg_rating",
    r"languages?|medium": "language medium",
    r"brand|manufacturer|model": "brand manufacturer model",
    r"flavou?rs?|ingredients?|contains?|allergens?|cuisine|diet": "flavor flavour ingredients allergens cuisine diet",
    r"specialt[yies]+|specialit[yies]+|department|years?|experience|qualifications?": "specialty speciality department qualification qualifications years_experience experience_years",
    r"reports?|turnaround|results?|tat": "turnaround_hours turnaround_time report_hours report_time tat_hours",
    r"tests?|includes?|included|benefits?|features?|amenities|comes with": "includes inclusions tests_included amenities benefits features description",
    r"distance|range|mileage|fuel|transmission": "mileage fuel_type transmission range_km distance_km",
    r"age|ages|minimum age|maximum age": "age_group min_age max_age minimum_age maximum_age",
    r"fees?|deposit|charges?|rates?|rent": "deposit security_deposit rental_rate fee registration_fee joining_fee monthly_fee",
}
_REQUEST = set(
    """hi hello hey good morning evening ok okay only need looking want buy sell find get give show suggest
options option details detail types type all every anywhere other else nearby close nearest check best top
come comes available availability much range cheap cheaper cheapest expensive most highest lowest least
more less affordable budget max minimum maximum first price prices cost costs costing discount discounted discounts
offer offers sale mrp rs rupees inr usd per off unit units pcs pieces total rate rates under below above between over upto
within up around each made colors color colour colours sizes size model models variants sku product products item items
compare comparison vs versus different difference same stock inventory restocked enough quantity left qty stores store
branch branches outlet outlets shops shop location locations showroom showrooms near nearme city there here address
kitna kitne kitni daam dam kimat keemat kya chahiye kahan kaha konsa kaun kon si milega milenge milegi
milta milte milti mil raha rahi mujhe batao btao dikhao dikhado tak kam andar paas sasta saste sasti sabse bataiye
also plz pls ready right costlier bit kind kinds like describe description assembly warranty warranties warrenty eligible
material materials card paying payment plans plan consultation fee fees charges charge service services tests test
thousand lakh lac stockist altogether combined together include includes included menu selections choice choices got
priced biggest largest discounted saving savings deal deals purchases purchase purchasing second kahaan milega bata sakte
available current currently normally storewise india nearest tell courses course class classes program programs
programme programmes workshop workshops session sessions lessons lesson seats slots seats spots taught offered
conducted run held running classes schedule intake batches options subjects subject medium languages language""".split()
)
_BRANCH_TERMS = set(
    """open opening opened opens close closed closing closes timings timing hours hour time day days weekly
off khulte khulta khulti khulega kab baje band hota hoti till until walk visit reach there public working holiday off
contact telephone phone call mobile number address located directions nearest find provide share give location timings
details landmark exact area operate operational operating""".split()
)
_INF = Decimal("Infinity")


def _num(value, default=None):
    try:
        number = Decimal(str(value).replace(",", ""))
        return number if number.is_finite() and abs(number) < 10**16 else default
    except (InvalidOperation, ValueError):
        return default


def _money(row, amount):
    currency = row.get("currency") or "Rs"
    number = f"{amount:,.2f}".removesuffix(".00")
    if currency in ("Rs", "INR", "₹"):
        integer, sep, fraction = number.replace(",", "").partition(".")
        number = re.sub(r"(?<=\d)(?=(?:\d\d)*\d{3}$)", ",", integer) + sep + fraction
    return f"{currency} {number}"


def _normalize(text):
    text = normalize("NFKC", str(text or "")).casefold().replace("×", "x").replace("’", "'")
    text = re.sub(r"(?<=\d),(?=\d)", "", text)
    text = re.sub(r"\b(rs|inr)\.?\s*(?=\d)", r"\1 ", text)
    text = re.sub(r"(?<=\d)\s*(?:x|by)\s*(?=\d)", "x", text)
    text = re.sub(r"(?<=\d)(?=seater|door|cm|ml|gb|kg|inch|ft|tier)", " ", text)
    text = re.sub(
        r"\b(two|three|four|five|six|seven|eight|nine|ten)\b",
        lambda m: str("zero one two three four five six seven eight nine ten".split().index(m[0])),
        text,
    )
    return " ".join(re.findall(r"[^\W_]+(?:[.]\d+)?", text.replace("gray", "grey")))


def _active(row):
    return (
        str(row.get("status", "")).strip().casefold() not in _UNAVAILABLE
        and str(row.get("sellable", True)).lower() not in {"false", "0", "f", "no", "n"}
        and row.get("active") is not False
    )


def _flatten(data):
    items = {i["id"]: i for i in data.get("items", []) if i.get("id") is not None}
    for v in data.get("variants", []) or [dict(id=k, item_id=k) for k in items]:
        item = items.get(v.get("item_id"), {})
        if not item and not v.get("name"):
            continue
        row = {**item, **{k: val for k, val in v.items() if val is not None}}
        if row.get("name"):
            if data.get("currency") and not row.get("currency"):
                row["currency"] = data["currency"]
            if not _active(item):
                row["sellable"] = False
                row["status"] = item.get("status")
            yield row


def _lookup(word, terms):
    if word in terms:
        return word
    for tail, repl in (("ies", "y"), ("ves", "f"), ("es", ""), ("s", "")):
        if word.endswith(tail) and word[: -len(tail)] + repl in terms:
            return word[: -len(tail)] + repl
    if word + "s" in terms:
        return word + "s"
    if not 5 <= len(word) <= 48 or not word.isalpha():
        return None
    # Ambiguous misspellings should not accidentally choose a different product.
    candidates = (s for s in terms if s[0] == word[0] and abs(len(s) - len(word)) <= 2)
    near = get_close_matches(word, candidates, n=2, cutoff=0.84 if len(word) >= 6 else 0.875)
    return near[0] if len(near) == 1 else None


def _bounded(q):
    """Return a Decimal price predicate, keeping strict and inclusive bounds distinct."""
    value = r"(?:rs |inr )?(\d+(?:\.\d+)?)\s*(lakh|lac|thousand|k)?\b"

    def read(number, unit):
        return (
            Decimal(number)
            * {None: 1, "k": 1000, "thousand": 1000, "lac": 100000, "lakh": 100000}[unit]
        )

    if m := re.search(r"\b(?:between|from) " + value + r" (?:to|and) " + value, q):
        low, high = read(m[1], m[2] or m[4]), read(m[3], m[4])
        return lambda p: low <= p <= high
    if m := re.search(
        r"\b(under|below|less than|cheaper than|within|up to|upto|max|budget(?: of)?|"
        r"above|over|at least|more than) " + value,
        q,
    ):
        n = read(m[2], m[3])
        if m[1] in ("above", "over", "more than"):
            return lambda p: p > n
        if m[1] == "at least":
            return lambda p: p >= n
        if m[1] in ("under", "below", "less than", "cheaper than"):
            return lambda p: p < n
        return lambda p: p <= n
    if m := re.search(value + r" (?:se kam|tak|ke andar|or less)", q):
        n = read(m[1], m[2])
        return lambda p: p < n if "se kam" in q else p <= n
    return None


def _flags(rows, q):
    keys = {k for r in rows[:20] for k, v in r.items() if isinstance(v, bool)}
    found = {}
    for key in sorted(keys):
        short = re.sub(r"^(?:is_|has_|can_|offers_|supports_|allows_)", "", key)
        if short not in _FLAGS or short == "available":
            continue
        label = short.replace("_", " ")
        terms = {
            label,
            label.removesuffix(" required"),
            label.removesuffix(" included"),
            label.removesuffix(" available"),
        }
        if short in ("veg", "vegetarian"):
            terms.update(("veg", "vegetarian"))
        if short == "wheelchair_accessible":
            terms.add("wheelchair")
        if any(re.search(r"\b" + term + r"s?\b", q) for term in terms):
            found[key] = label
    return found


def _properties(rows, q):
    columns = {k for r in rows[:20] for k, v in r.items() if v is not None}
    return [
        key
        for pattern, keys in _PROPERTIES.items()
        if re.search(r"\b(?:" + pattern + r")\b", q)
        for key in keys.split()
        if key in columns
    ]


class _Query:
    """Ephemeral inverted index. Context stores only questions between requests."""

    def __init__(self, q, data, history):
        self.data = data
        self.rows = list(_flatten(data))
        self.places = data.get("locations", [])
        self.terms = defaultdict(set)
        self.facets = defaultdict(set)
        self.geography = defaultdict(set)
        self.skus = {}
        normalized = {}
        for n, row in enumerate(self.rows):
            if row.get("sku"):
                self.skus[_normalize(row["sku"])] = n
            for field in _ATTRS:
                val = row.get(field)
                if not val or len(str(val)) > 96:
                    continue
                value = str(val)
                if value not in normalized:
                    normalized[value] = _normalize(value).split()
                for token in normalized[value]:
                    if token not in _SKIP:
                        self.terms[token].add(n)
                        self.facets[token].add(field)
        for n, place in enumerate(self.places):
            for field in ("name", "city", "state", "area", "locality", "postcode", "pincode"):
                for token in _normalize(place.get(field)).split():
                    if token not in _SKIP and not re.fullmatch(_PLACE, token):
                        self.geography[token].add(n)
        self.slots = {}
        self.geo = set()
        self.stock = False
        self.bound = None
        self.unknown = set()
        self.flags = {}
        self.multi = set()
        for question in [*history[-4:], q]:
            self._turn(_normalize(question))

    def _turn(self, text):
        self.q = text
        words = text.split()
        # Match a brand written as two words when the source spells it as one.
        for i in range(len(words) - 1, 0, -1):
            merged = words[i - 1] + words[i]
            if len(merged) >= 5 and (merged in self.terms or merged in self.geography):
                words[i - 1 : i + 1] = [merged]
        slots = defaultdict(set)
        self.unknown = set()
        self.unmatched_size = False
        places = []
        sku = next((s for s in self.skus if s and f" {s} " in f" {text} "), None)
        if sku:
            slots["sku"].add(sku)
        for i, word in enumerate(words):
            if word in _SKIP:
                continue
            nxt = words[i + 1] if i + 1 < len(words) else ""
            if word == "off" and nxt not in self.terms:
                continue
            place = (
                (word if word in self.geography else None)
                if word in _REQUEST
                else _lookup(word, self.geography)
            )
            if word == "new" and not self.geography[word].intersection(self.geography.get(nxt, ())):
                place = None
            if place and (
                word not in self.terms or i and words[i - 1] in ("in", "at", "near", "from")
            ):
                places.append(self.geography[place])
                continue
            if sku and word in sku.split():
                continue
            term = (
                (word if word in self.terms else None)
                if word in _REQUEST
                else _lookup(word, self.terms)
            )
            if word.isdecimal() and re.fullmatch(
                r"seaters?|doors?|cm|kg|ml|gb|inch|tiers?|ft|litres?|liters?", nxt
            ):
                if not self.terms.get(term, set()) & self.terms.get(
                    _lookup(nxt, self.terms), set()
                ):
                    self.unmatched_size = True
            if term is None:
                self.unknown.add(word)
                continue
            if word.isdecimal() and not (i and words[i - 1] in ("size", "no", "number", "model")):
                # A count ("for 4 ...") and a dimension ("4 seats") are different.
                next_term = _lookup(nxt, self.terms)
                if not next_term or not self.terms[term] & self.terms[next_term]:
                    continue
                if not self.facets[term] & self.facets[next_term]:
                    continue
            field = next(k for k in _ATTRS if k in self.facets[term])
            slots[field].add(term)
        any_place = re.search(
            r"\b(?:all|other|which|what|else|every|any other)\b.*" + _PLACE + r"|\bwhere else\b",
            text,
        )
        is_follow_up = bool(
            re.search(
                r"^(?:and|also|what about|how about|aur|at |in )|\b(?:it|this|that|same|these|those|there|its|other|one)\b",
                text,
            )
        )
        if "name" in slots or "sku" in slots or ("category" in slots and not is_follow_up):
            self.slots, self.bound, self.flags, self.multi = {}, None, {}, set()
            if not is_follow_up:
                self.geo, self.stock = set(), False
        if (
            not slots
            and not is_follow_up
            and re.search(_HOURS + "|" + _CONTACT + "|" + _PLACE, text)
        ):
            self.slots, self.bound, self.stock, self.flags = {}, None, False, {}
        if places:
            self.geo = set.intersection(*places) or set.union(*places)
        elif any_place:
            self.geo = set()
        self.multi.difference_update(slots)
        if re.search(_COMPARISON, text):
            for key, terms in slots.items():
                if len(terms) > 1 and all(
                    self.terms[a].isdisjoint(self.terms[b]) for a in terms for b in terms if a != b
                ):
                    self.multi.add(key)
        self.slots.update(slots)
        self.flags.update(_flags(self.rows, text))
        self.properties = _properties(self.rows, text)
        if (
            (re.search(_STOCK, text) and not (self.bound or re.search(_LOW + "|" + _HIGH, text)))
            or any_place
            or places
            and self.slots
        ):
            self.stock = True
        elif re.search(
            r"\b(price|cost|discount|mrp|charge|how much|rate|kitne ka)\b", text
        ) or re.search(_LOW + "|" + _HIGH, text):
            self.stock = False
        self.bound = _bounded(text) or self.bound

    def candidates(self, skip=None, active=True):
        if self.unmatched_size and skip != "size":
            return []
        postings = []
        for key, terms in self.slots.items():
            if key == skip:
                continue
            choices = [self.terms[t] if key != "sku" else {self.skus[t]} for t in terms]
            postings.append(
                set.union(*choices) if key in self.multi else set.intersection(*choices)
            )
        if (
            not postings
            and not self.bound
            and not self.flags
            and not re.search(_LOW + "|" + _HIGH + "|" + _DEALS, self.q)
        ):
            return []
        indices = sorted(set.intersection(*postings)) if postings else range(len(self.rows))
        found = [self.rows[n] for n in indices if not active or _active(self.rows[n])]
        if self.bound:
            found = [r for r in found if (p := _num(r.get("price"))) is not None and self.bound(p)]
        if self.geo and any(r.get("location_id") is not None for r in found):
            ids = {self.places[n].get("id") for n in self.geo}
            found = [r for r in found if r.get("location_id") in ids]
        for field in self.flags:
            if "name" not in self.slots:
                found = [r for r in found if r.get(field) is True]
        return sorted(found, key=lambda r: _num(r.get("price"), _INF))

    def unsupported(self, place_flags=None):
        """Avoid turning unsupported qualifiers into silent wildcard matches."""
        extra = self.unknown - _REQUEST
        if place_flags is not None:
            extra.difference_update(_BRANCH_TERMS)
            for label in place_flags.values():
                extra.difference_update(label.split())
                extra.discard(label.split()[-1] + "s")
            extra = {w for w in extra if w.rstrip("s") not in _WEEK}
        for label in self.flags.values():
            extra.difference_update(label.split())
            extra.discard(label.split()[-1] + "s")
        if self.flags:
            extra.difference_update(("veg", "vegetarian", "vegan", "free", "friendly"))
        for pattern, keys in _PROPERTIES.items():
            if self.properties and set(keys.split()).intersection(self.properties):
                extra = {word for word in extra if not re.fullmatch(pattern, word)}
                if re.search(r"\bhow long\b", self.q):
                    extra.discard("long")
        return any(
            len(w) >= 3
            and not re.fullmatch(r"\d+(?:\.\d+)?(?:k|lakh|lac)?", w)
            and not re.fullmatch(_PLACE + "|" + _STOCK, w)
            for w in extra
        )


def resolve(q: str, data: dict, history: list[str]) -> list[dict]:
    """Return matching, sellable variants for a separate policy calculation."""
    return _Query(q, data, history).candidates()


def _clock(value):
    m = re.fullmatch(r"(\d\d?):(\d\d)(?::\d\d)?", str(value))
    if not m:
        return str(value)
    h = int(m[1])
    return f"{h % 12 or 12}" + (f":{m[2]}" if m[2] != "00" else "") + (" PM" if h >= 12 else " AM")


def _list(parts, prefix=""):
    # Return only complete entries, including an explicit overflow count.
    parts = list(dict.fromkeys(p for p in parts if p))
    if not parts:
        return None
    out = prefix
    for i, part in enumerate(parts):
        if len(out) + len(part) > 950:
            if not i:
                return None
            return out + f". {len(parts) - i} more matches."
        out += ("; " if i else "") + part
    return out.rstrip(".") + "."


def _locations(search):
    q = search.q
    rows = [search.places[i] for i in sorted(search.geo)] if search.geo else search.places
    flags = _flags(rows, q)
    if search.unsupported(flags):
        return None
    if (
        not search.geo
        and not flags
        and not re.search(r"\b(?:all|which|list|how many|where are|show me|what are)\b", q)
    ):
        return None
    if not search.geo and re.search(r"\b(?:in|near|at|around) [a-z]+", q):
        return None
    if not search.geo and not flags and not re.search(_PLACE, q):
        return None
    if flags and (not search.geo or len(rows) > 1):
        rows = [r for r in rows if all(r.get(f) for f in flags)]
    details = []
    weekday = next((d for d in _WEEK if d in q), None)
    for loc in rows:
        label = str(loc.get("name") or loc.get("address") or loc.get("city") or "")
        if not label:
            continue
        if loc.get("city") and str(loc["city"]) not in label:
            label += f" ({loc['city']})"
        parts = []
        if re.search(_HOURS, q):
            start, end, off = (loc.get(k) for k in ("opens_at", "closes_at", "weekly_off"))
            if weekday and off is not None:
                day_off = weekday in str(off).casefold()
                if len(rows) > 1 and ((day_off and "open" in q) or (not day_off and "closed" in q)):
                    continue
                if not day_off and start and end:
                    parts.append(f"normally open on {weekday.title()}")
            if start or end:
                if start:
                    parts.append("opens at " + _clock(start))
                if end:
                    parts.append("closes at " + _clock(end))
            if off and str(off).casefold() not in ("none", "no", "never", "nil", "-"):
                parts.append(f"closed on {off}")
            elif off is not None:
                parts.append("no weekly closure")
            if loc.get("hours"):
                parts.append(str(loc["hours"]))
            if not parts:
                continue
        if re.search(r"\b(?:phone|contact|call|mobile|number|telephone)\b", q):
            if not loc.get("phone"):
                continue
            parts.append(str(loc["phone"]))
        if re.search(r"\b(?:address|where|directions|located)\b", q):
            if loc.get("address"):
                parts.append(str(loc["address"]))
            elif "address" in q:
                continue
        if flags:
            if any(loc.get(k) is None for k in flags):
                continue
            parts.append(", ".join(("" if loc[k] else "no ") + label for k, label in flags.items()))
        details.append(label + (" " + ", ".join(parts) if parts else ""))
    prefix = f"{len(details)} locations. " if "how many" in q and details else ""
    return _list(details, prefix)


def _label(r):
    return " ".join(
        str(r[k])
        for k in ("name", "size", "color")
        if r.get(k) and str(r[k]).casefold() != "standard"
    )


def _availability(name, qty, unit):
    """Use a source-provided counting unit. Ordinary inventory keeps stock wording."""
    if unit in {
        "seats",
        "slots",
        "rooms",
        "spots",
        "copies",
        "tickets",
        "units",
        "beds",
        "places",
        "vehicles",
    }:
        noun = unit if qty != 1 else "copy" if unit == "copies" else unit[:-1]
        return f"{name} has {qty} {noun} available"
    return f"{name} has {qty} in stock" if qty else f"{name} is out of stock (0)"


def _stock(search, rows):
    places = {r.get("id"): r for r in search.places}
    focus = {search.places[n].get("id") for n in search.geo}
    offers = {r.get("id"): r for r in rows}
    groups = defaultdict(list)
    units = set()
    for cell in search.data.get("stock", []):
        loc, variant = cell.get("location_id"), cell.get("variant_id")
        if variant not in offers or loc not in places or not places[loc].get("name"):
            continue
        if (qty := _num(cell.get("qty"))) is not None:
            groups[loc].append((offers[variant], qty, cell.get("last_restocked_on")))
            if cell.get("stock_unit"):
                units.add(cell["stock_unit"])
    if not groups:
        if focus and not all(r.get("location_id") in focus for r in rows):
            return None
        facts = []
        for row in rows:
            if (qty := _num(row.get("qty"))) is None or qty < 0:
                continue
            label = _label(row)
            if row.get("location_id") in places and places[row["location_id"]].get("name"):
                label += " at " + places[row["location_id"]]["name"]
            if (price := _num(row.get("price"))) is not None:
                label += " " + _money(row, price)
            if row.get("stock_unit"):
                facts.append(_availability(label, qty, row["stock_unit"]))
            else:
                facts.append(label + (" is out of stock (0)" if not qty else f", {qty} available"))
        return _list(facts)

    def total(loc):
        return sum(v for _, v, _ in groups[loc])

    selected = sorted(
        focus.intersection(groups) if focus else groups,
        key=lambda k: (-total(k), places[k]["name"]),
    )
    if not selected:
        return None
    single = len(rows) == 1
    unit = next(iter(units)) if len(units) == 1 else None
    info = []
    for loc in selected:
        name = places[loc]["name"]
        if "restock" in search.q:
            info.extend(
                f"{name} last received {_label(r)} on {str(d)[:10]}" for r, _, d in groups[loc] if d
            )
        elif single or total(loc) == 0:
            info.append(_availability(name, total(loc), unit))
        elif unit:
            info.extend(
                _availability(f"{_label(r)} at {name}", qty, unit)
                for r, qty, _ in groups[loc]
                if qty
            )
        else:
            info.extend(f"{name} has {qty} {_label(r)}" for r, qty, _ in groups[loc] if qty)
    if not info:
        return None
    if focus and not any(total(k) for k in selected) and "restock" not in search.q:
        cities = {places[k]["city"] for k in selected if places[k].get("city")}
        alternatives = [
            k for k in groups if k not in focus and total(k) and places[k].get("city") in cities
        ]
        info.extend(_availability(places[k]["name"], total(k), unit) for k in alternatives[:3])
    heading = ""
    if single:
        heading = _label(rows[0])
        if rows[0].get("language") and "language" in search.slots:
            heading += f" in {rows[0]['language']}"
        if (price := _num(rows[0].get("price"))) is not None:
            heading += f" at {_money(rows[0], price)} each"
        heading += ". "
    elif len({r["name"] for r in rows}) == 1:
        heading = str(rows[0]["name"])
        if len({r.get("size") for r in rows}) == 1 and rows[0].get("size"):
            heading += f" {rows[0]['size']}"
        heading += ". "
    if re.search(r"\b(?:total|combined|altogether|together)\b", search.q):
        heading += f"{sum(total(k) for k in selected)} in total across the listed locations. "
    return _list(info, heading)


def _display(search, rows, prefix=""):
    q = search.q
    if re.search(_DEALS, q):
        rows = [r for r in rows if _num(r.get("mrp"), 0) > _num(r.get("price"), _INF)]
        if rows and re.search(r"\b(?:biggest|largest|maximum|highest|best|most)\b", q):

            def saving(row):
                amount = _num(row["mrp"]) - _num(row["price"])
                return amount if "saving" in q else amount / _num(row["mrp"])

            rows = [max(rows, key=saving)]
    if re.search(r"\b(?:price range|range of prices|cost range)\b", q):
        priced = [r for r in rows if _num(r.get("price")) is not None]
        if not priced or priced[0].get("currency") != priced[-1].get("currency"):
            return None
        low, high = priced[0], priced[-1]
        return (
            f"{_money(low, _num(low['price']))} ({_label(low)}) to "
            f"{_money(high, _num(high['price']))} ({_label(high)})."
        )
    if re.search(_LOW + "|" + _HIGH, q) and not search.multi:
        rows = [r for r in rows if _num(r.get("price")) is not None]
        if re.search(_HIGH, q):
            rows.reverse()
        n = re.search(r"\b(?:top |first )?(\d+) (?:cheapest|least|most|lowest|costliest|best)\b", q)
        rows = rows[: int(n[1]) if n else 1]
    if not rows:
        return None
    if re.search(r"\b(?:colors?|colours?|shades?|sizes?|materials?)\b", q) and re.search(
        r"\b(?:what|which|all|available|made of|made from)\b", q
    ):
        key = (
            "material" if "material" in q else "color" if re.search("colou?r|shade", q) else "size"
        )
        if not any(r.get(key) for r in rows):
            return None
    qty = re.search(
        r"\b(?:for|buy|want|need|cost of|price of|total for|how much (?:would|will|do|are)) "
        r"(\d{1,4})\b(?! (?:seaters?|doors?|cm|inch|kg|ml|gb|tiers?|ft|days?|months?|minutes?|"
        r"hours?|people|guests?|persons?|seats?|nights?)\b)",
        q,
    )
    if qty and len(rows) == 1 and (price := _num(rows[0].get("price"))) is not None:
        n = int(qty[1])
        return f"{_label(rows[0])}. {n} x {_money(rows[0], price)} = {_money(rows[0], n * price)}."
    parts = []
    show_price = bool(
        re.search(
            r"\b(?:how much|prices?|costs?|mrp|discounts?|off|fees?|charges?|rates?|kitne|daam|dam|keemat|kitna)\b",
            q,
        )
    )
    for row in rows:
        desc = _label(row)
        if (
            row.get("language")
            and "language" in search.slots
            and "language" not in search.properties
        ):
            desc += f" in {row['language']}"
        if search.geo and row.get("location_id") is not None:
            loc = next(
                (p.get("name") for p in search.places if p.get("id") == row["location_id"]), None
            )
            if loc:
                desc += f" at {loc}"
        if row.get("material") and (
            "material" in q or "made" in q or len(rows) > 1 and not show_price
        ):
            desc += f" ({row['material']})"
        price, mrp = _num(row.get("price")), _num(row.get("mrp"))
        if ("mrp" in q or "discount" in q) and mrp is None:
            continue
        if price is not None:
            desc += " " + _money(row, price)
            if mrp and mrp > price and (show_price or len(rows) <= 2):
                delta = mrp - price
                percent = (delta * 100 / mrp).quantize(Decimal(".01"))
                desc += (
                    f" ({_money(row, delta)} off MRP {_money(row, mrp)}, {percent.normalize():f}%)"
                )
            elif mrp == price and ("discount" in q or " off " in q):
                desc += " (no discount)"
            elif mrp == price and "mrp" in q:
                desc += " (same as MRP)"
        elif mrp is not None and "mrp" in q:
            desc += " MRP " + _money(row, mrp)
        elif show_price:
            continue
        if re.search(r"\bwarr[a-z]+\b", q) and row.get("warranty_months") is not None:
            desc += f", {row['warranty_months']} months warranty"
        if "assembly" in q and row.get("assembly") is not None:
            desc += ", assembly included" if row["assembly"] else ", assembly not included"
        if "sku" in q and row.get("sku"):
            desc += f", SKU {row['sku']}"
        if re.search(r"\b(?:describe|description|details|about)\b", q) and row.get("description"):
            desc += ", " + str(row["description"])
        if any(row.get(k) is None for k in search.flags):
            continue
        for key, label in search.flags.items():
            desc += f", {label} " + ("yes" if row[key] else "no")
        for key in search.properties:
            if row.get(key) is not None:
                prop, _, unit = key.rpartition("_")
                if unit in {
                    "minutes",
                    "hours",
                    "days",
                    "months",
                    "years",
                    "weeks",
                    "mins",
                    "min",
                    "kg",
                    "km",
                }:
                    label = unit.removesuffix("s") if row[key] == 1 else unit
                    desc += f", {prop.replace('_', ' ')} {row[key]} {label}"
                else:
                    desc += f", {key.replace('_', ' ')} {row[key]}"
        parts.append(desc)
    if (
        search.multi
        and len(parts) == len(rows) == 2
        and rows[0].get("currency") == rows[1].get("currency")
    ):
        a, b = [_num(r.get("price")) for r in rows]
        if (
            a is not None
            and b is not None
            and re.search(r"compare|difference|cheaper|costlier|versus|\bvs\b", q)
        ):
            parts.append("Price difference " + _money(rows[0], b - a))
    return _list(parts, prefix)


def solve(q: str, data: dict, history: list[str]) -> str | None:
    search = _Query(q, data, history)
    text = search.q
    if re.search(
        r"\b(?:custom|bespoke|launch\w*|predict|future|expected|personalise\w*|personaliz\w*|refund|charged|dispute|order|delivery|ship\w*|return\w*|cancel\w*|emi|back in stock|will .*restock)\b",
        text,
    ):
        return None
    if (
        not search.slots
        and not search.flags
        and not search.bound
        and not re.search(_LOW + "|" + _HIGH + "|" + _DEALS, text)
    ):
        return _locations(search)
    if (
        search.geo
        and not search.properties
        and re.search(_HOURS + "|" + _CONTACT, text)
        and not re.search(_STOCK, text)
    ):
        return _locations(search)
    if search.unsupported():
        return None
    rows = search.candidates()
    if not rows:
        raw = search.candidates(active=False)
        if raw and len({row["name"] for row in raw}) == 1 and "name" in search.slots:
            item = raw[0]
            status = (
                item.get("status")
                if _normalize(item.get("status")) in _UNAVAILABLE
                else "unavailable in that option"
            )
            similar = [
                r["name"]
                for r in search.rows
                if _active(r)
                and r.get("category")
                and r["category"] == item.get("category")
                and r.get("material") == item.get("material")
                and r.get("name") != item["name"]
            ]
            suffix = (
                " Similar options include " + ", ".join(list(dict.fromkeys(similar))[:3]) + "."
                if similar
                else ""
            )
            return f"{item['name']} is {status}." + suffix
        for field in ("color", "size", "material"):
            if field in search.slots and (remaining := search.candidates(skip=field)):
                value = " ".join(t for t in text.split() if t in search.slots[field]) or field
                if field == "size" and search.unmatched_size:
                    value = "size"
                return _display(
                    search, remaining, f"No matching {value} option. Alternatives include "
                )
        return None
    if (
        search.stock
        and not search.flags
        and not search.properties
        and not re.search(r"\b(?:colors?|colours?|sizes|materials?)\b", text)
    ):
        if result := _stock(search, rows):
            return result
        if search.geo and not all(r.get("location_id") is not None for r in rows):
            return None
        if re.search(r"\b(?:stock|inventory|qty|quantity|restock\w*)\b", text):
            return None
    return _display(search, rows)
