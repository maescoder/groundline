"""Read-only order joins and policy decisions supported by the source's own wording."""

import calendar
import re
from datetime import date, datetime, time, timedelta, timezone
from decimal import Decimal, InvalidOperation
from difflib import get_close_matches

_TOPICS = {
    "warranty": "warranty warranties warrenty waranty guarantee guaranty garuntee",
    "returns": "return returns returning returned wapas vaapas",
    "exchange": "exchange exchanges replacement replacements",
    "trial": "trial trials",
    "cancel": "cancel cancellation cancellations cancelation cancelled canceled cancelling canceling",
    "emi": "emi emis instalment instalments installment installments financing",
    "assembly": "assembly assemble installation install fitting assembling assembled includedassembly",
    "refund": "refund refunds reimbursement",
    "delivery": "delivery shipping courier freight deliver deliverycharges deliveries",
}
_ALIASES = {word: topic for topic, words in _TOPICS.items() for word in words.split()}
_ALIASES.update(
    {
        word: key
        for key, values in {
            "cost": "fees fee charges charge cost costs price pricing paisa kitna",
            "time": "duration timings timeline leadtime eta kab when",
            "pet": "pets dogs dog cats cat",
            "payment": "payments pay paying paid",
            "allowed": "allow permitted permit accept accepted",
            "booking": "bookings reservation reservations",
            "change": "modify modification changes reschedule rescheduling",
        }.items()
        for word in values.split()
    }
)
_FILLER = set(
    "what where which when how are the your you our will have about and for any "
    "can with policy policies rules please mujhe kya hai hain order orders item items "
    "that from this there available does many much get tell after need ka ki ko hai "
    "i a my me do an on in at to is it be of us if or by we as".split()
)
_GENERIC = {"time", "cost", "allowed", "free", "booking", "change", "status"}


def _words(text, fuzzy=False):
    for word in re.findall(r"[^\W_]+", text.casefold()):
        if fuzzy and word not in _ALIASES and len(word) >= 6:
            close = get_close_matches(word, _ALIASES, n=1, cutoff=0.86)
            if close:
                word = close[0]
        yield _ALIASES.get(word, word)


def _policy(rows, topic, words):
    """Prefer a matching rule title. Only use body hits for an explicit topic."""
    candidates = []
    for row in rows:
        text = str(row.get("text") or "").strip()
        if not text:
            continue
        title = set(_words(str(row.get("key") or ""))) - _FILLER
        overlap = words & title
        if topic and topic not in title and topic not in set(_words(text)):
            continue
        if not topic and (not overlap - _GENERIC or len(overlap) < min(2, len(title))):
            continue
        score = 5 * (topic in title) + 2 * len(overlap) + (title <= words)
        candidates.append((score, text))
    if not candidates:
        return ""
    candidates.sort(reverse=True)
    if len(candidates) > 1 and candidates[0][0] == candidates[1][0]:
        return ""  # equally credible rules may conflict
    return candidates[0][1]


def _date(value):
    try:
        return date.fromisoformat(str(value)[:10])
    except ValueError:
        return None


def _when(value):
    return f"{value.day} {value:%b %Y}"


def _decimal(value):
    try:
        x = Decimal(str(value).replace(",", ""))
        if x.is_finite() and abs(x) < 10**15:
            return x
    except InvalidOperation:
        pass
    return None


def _money(value, currency=None):
    amount = _decimal(value)
    if amount is None:
        return ""
    currency = currency or "Rs"
    number = f"{amount:,.2f}".rstrip("0").rstrip(".")
    if currency in {"Rs", "Rs.", "INR", "₹"}:
        integer, sep, fraction = number.replace(",", "").partition(".")
        number = re.sub(r"(?<=\d)(?=(?:\d\d)*\d{3}$)", ",", integer) + sep + fraction
    return f"{currency} {number}"


def _label(item):
    details = ", ".join(str(item[k]) for k in ("size", "color") if item.get(k))
    return str(item.get("name") or item.get("sku") or "Item") + (f" ({details})" if details else "")


def _line_items(data, order):
    """Use the price paid, never the present price, when reconstructing a receipt."""
    items = {r.get("id"): r for r in data.get("items", [])}
    variants = {r.get("id"): r for r in data.get("variants", [])}
    lines = [r for r in data.get("lines", []) if r.get("order_id") == order["id"]]
    if not lines and (order.get("item_id") is not None or order.get("variant_id") is not None):
        lines = [{"item_id": order.get("item_id"), "variant_id": order.get("variant_id")}]
    for line in lines:
        variant = variants.get(line.get("variant_id"), {})
        item = items.get(variant.get("item_id", line.get("item_id")), {})
        row = {**item, **variant, **line, "price": line.get("unit_price")}
        if not row.get("currency"):
            row["currency"] = order.get("currency") or data.get("currency")
        yield row


def _receipt(lines):
    entries = []
    for line in lines:
        if not (line.get("name") or line.get("sku")):
            return None
        qty = line.get("qty")
        price = _money(line.get("price"), line.get("currency"))
        entry = (f"{qty} × " if qty and qty != 1 else "") + _label(line)
        if price:
            entry += f" at {price}" + (" each" if qty and qty != 1 else "")
        entries.append(entry)
    return ", ".join(entries) + "." if entries else None


def _coverage(items, rule, trial, delivered, today):
    groups = {}
    for item in items:
        months = _decimal(item.get("warranty_months"))
        if months is not None and months == int(months) and 0 <= months < 1200 and item.get("name"):
            groups.setdefault(int(months), set()).add(
                _label(item) if delivered else str(item["name"])
            )
    if not groups:
        return rule or None
    answers = []
    for months, names in groups.items():
        year = f" ({months // 12} years)" if months >= 24 and months % 12 == 0 else ""
        phrase = ", ".join(sorted(names)) + f" · {months} months{year} of warranty."
        if delivered and delivered <= today:
            y, m = divmod(delivered.year * 12 + delivered.month - 1 + months, 12)
            d = min(delivered.day, calendar.monthrange(y, m + 1)[1])
            end = date(y, m + 1, d)
            decision = "Yes, within" if today < end else "Outside"
            phrase = (
                f"{decision} the warranty period from delivery on {_when(delivered)}. "
                f"{phrase} The period ends on {_when(end)}."
            )
        answers.append(phrase)
    if trial:
        # Only append trial terms when the product category actually occurs there.
        for sentence in re.split(r"(?<=[.!?])\s+", trial):
            if "trial" not in sentence.lower():
                continue
            for item in items:
                category = str(item.get("category") or "").lower()
                if category and re.search(
                    r"\b" + re.escape(category) + r"(?:es|s)?\b", sentence.lower()
                ):
                    answers.append(sentence)
                    break
    return " ".join(answers + [rule]).strip()


def _returns(rule, delivered, today):
    if not rule:
        return None
    window = re.search(
        r"\bwithin\s+(\d{1,3})[ -]+days?\s+(?:of|from|after)\s+(?:the\s+)?delivery\b", rule, re.I
    )
    if not delivered or not window:
        return rule
    end = delivered + timedelta(days=int(window[1]))
    decision = (
        "The standard return window closed" if today > end else "The standard return window ends"
    )
    return f"{decision} on {_when(end)} for delivery on {_when(delivered)}. {rule}"


def _cancel(rule, order):
    if not rule or not order:
        return rule or None
    status = str(order.get("status") or "").replace("_", " ").lower()
    prefix = f"This is marked {status}. " if status else ""
    # Infer free cancellation only when both the stage and the rule support it.
    before_ship = re.search(
        r"\bfree\b[^.!?]{0,48}\b(?:until|before|prior to)\b[^.!?]{0,25}\bship", rule, re.I
    )
    if before_ship and status in {
        "processing",
        "pending",
        "unshipped",
        "not shipped",
        "awaiting shipment",
    }:
        prefix = f"Yes, it is still {status}, so you can cancel for free. "
    return prefix + rule


_CASH = r"(?P<currency>Rs\.?|INR|₹|USD|\$|€|£)\s*(?P<amount>\d[\d,]*(?:\.\d+)?)"


def _price_rule(topic, rule, items, order, q):
    """Evaluate only recognized inequalities. Quote the complete rule for its caveats."""
    if not rule:
        return None
    prices = {_decimal(i.get("price")) for i in items}
    total = _decimal(order.get("total")) if order else None
    currency = order.get("currency") if order else None
    prefix = "The order total"
    if not order and len(prices) == 1:
        total = next(iter(prices))
        currency = items[0].get("currency")
        prefix = _label(items[0]) if len(items) == 1 else "The price"
        count = re.search(
            r"\b(?:for|buy|want|need|order) (\d{1,4})\b(?![ -](?:seater|door|cm|inch|kg|ml|gb|tier|ft))",
            q,
        )
        if count and total and len(items) == 1:
            total *= int(count[1])
            prefix = f"The total for {count[1]} × {prefix}"
    elif not order and (stated := re.search(_CASH, q, re.I)):
        total = _decimal(stated["amount"])
        currency = stated["currency"].upper().replace("RS", "Rs")
        prefix = "Your stated amount"
    if total is None:
        return rule
    threshold = re.search(
        r"(?P<op>above|over|more than|greater than|at least|from|on orders of|of)\s+"
        + _CASH
        + r"(?P<inc>\s*(?:or more|or above|and above|\+))?",
        rule,
        re.I,
    )
    if not threshold or (threshold["op"].lower().endswith("of") and not threshold["inc"]):
        return f"{prefix} is {_money(total, currency)}. {rule}"
    floor = _decimal(threshold["amount"])

    def denomination(code):
        return {"rs": "inr", "₹": "inr", "$": "usd", "€": "eur", "£": "gbp"}.get(
            code.lower().rstrip("."), code.lower()
        )

    if floor is None or (
        currency and denomination(currency) != denomination(threshold["currency"])
    ):
        return rule
    inclusive = threshold["inc"] or threshold["op"].lower() in ("at least", "from")
    qualifies = total >= floor if inclusive else total > floor
    decision = ""
    if topic == "emi":
        decision = "It meets the price requirement." if qualifies else "Below the required price."
    elif (
        topic == "delivery"
        and re.search(r"free (?:delivery|shipping)", rule, re.I)
        and not re.search(r"\b(outside|beyond)\b", q)
    ):
        area = " within city limits" if "within city limits" in rule.lower() else ""
        fee = re.search(
            r"(?:below|under)[^.!?]{0,32}(?:pay|charged?|fee of)\s*" + _CASH, rule, re.I
        )
        if qualifies:
            decision = f"Delivery is free{area}."
        elif fee:
            decision = f"Delivery is {_money(fee['amount'], fee['currency'])}{area}."
    return f"{prefix} is {_money(total, threshold['currency'])}. {decision} {rule}".replace(
        "  ", " "
    )


def _schedule(value):
    if value is None:
        return ""
    if isinstance(value, time):
        return f"{value.hour % 12 or 12}:{value.minute:02} " + ("AM" if value.hour < 12 else "PM")
    if isinstance(value, datetime):
        return f"{_when(value)} at {value:%H:%M}"
    if isinstance(value, date):
        return _when(value)
    return str(value)


def _order_answer(q, order, lines, locations, history):
    label = "Order"
    for message in [q] + history[::-1]:
        matched = re.search(
            r"\b(order|booking|reservation|appointment|ticket|shipment|invoice|rental|enrollment|transaction)\b",
            message,
            re.I,
        )
        if matched:
            label = matched[0].capitalize()
            break
    prefix = f"{label} {order['id']}"
    receipt = _receipt(lines)
    if re.search(
        r"\b(items?|contents?|bought|buy|mangaya|liya|receipt)\b|what (?:did|do) (?:i|we) (?:order|book|purchase)|what.s in|what was (?:in|ordered|purchased)|kya order",
        q,
    ):
        return f"{prefix} includes {receipt}" if receipt else None
    if re.search(
        r"\b(cost|total|paid|amount|bill|payment|pay|kitne|price|charged|mode|how much)\b", q
    ):
        total, mode = _money(order.get("total"), order.get("currency")), order.get("payment_mode")
        if not total and not mode:
            return None
        return (
            f"{prefix} "
            + ", ".join(x for x in [f"total {total}" if total else "", str(mode or "")] if x)
            + "."
        )
    fields = []
    if receipt and label in {
        "Reservation",
        "Appointment",
        "Booking",
        "Rental",
        "Enrollment",
        "Ticket",
    }:
        fields.append(receipt.rstrip("."))
    if order.get("status"):
        fields.append(str(order["status"]).replace("_", " "))
    delivered = _date(order.get("delivered_on"))
    promised = _date(order.get("promised_delivery"))
    placed = _date(order.get("order_date"))
    if placed:
        fields.append("placed " + _when(placed))
    if delivered:
        fields.append("delivered " + _when(delivered))
    if promised:
        fields.append("promised delivery " + _when(promised))
    if promised and delivered and re.search(r"\b(late|early|on time|delay\w*)\b", q):
        delta = (delivered - promised).days
        if not delta:
            fields.append("on time")
        else:
            fields.append(
                f"{abs(delta)} day{'s' if abs(delta) != 1 else ''} {'late' if delta > 0 else 'early'}"
            )
    for key, title in [
        ("scheduled_for", "scheduled for"),
        ("appointment_date", "appointment on"),
        ("appointment_time", "at"),
        ("check_in", "check-in"),
        ("check_out", "check-out"),
        ("starts_at", "starts"),
        ("ends_at", "ends"),
        ("slot", "slot"),
        ("duration", "duration"),
    ]:
        if order.get(key) is not None:
            fields.append(f"{title} {_schedule(order[key])}")
    if re.search(
        r"\b(?:tracking number|tracking link|tracking code|driver|courier number|delivery agent)\b",
        q,
    ):
        return None
    location = next(
        (s.get("name") for s in locations if s.get("id") == order.get("location_id")), None
    )
    if location:
        fields.append("from " + str(location))
    return f"{prefix} — " + ", ".join(fields) + "." if fields else None


def solve(q: str, data: dict[str, list[dict]], history: list[str]) -> str | None:
    """Answer from a scoped order or public terms. An empty result means no evidence."""
    q = q.lower().strip()
    words = set(_words(q, fuzzy=True)) - _FILLER
    orders = data.get("orders", [])
    order = orders[0] if len(orders) == 1 else None
    lines = list(_line_items(data, order)) if order else []
    topic = next((t for t in _TOPICS if t in words), None)
    if order and re.search(r"\b(?:is|was|has|already)\b.{0,40}\b(?:cancell?ed|returned)\b", q):
        topic = None
    if (
        topic == "delivery"
        and order
        and not re.search(r"\b(fees?|cost|free|charges?|policy|shipping cost)\b", q)
    ):
        topic = None
    if not topic and order:
        return _order_answer(q, order, lines, data.get("locations", []), history)
    rules = data.get("policies", [])
    rule = _policy(rules, topic, words)
    if not topic:
        return rule or None
    if topic == "delivery" and re.search(
        r"\b(how long|how soon|time|when|kab|days?|eta|tomorrow|today|fast)\b", q
    ):
        if not re.search(r"\b(days?|weeks?|hours?|minutes?|same.day|next.day)\b", rule, re.I):
            return None
    delivered = _date(order.get("delivered_on")) if order else None
    today = (
        _date(data.get("today")) or datetime.now(timezone(timedelta(hours=5, minutes=30))).date()
    )
    if topic == "cancel":
        return _cancel(rule, order)
    if topic == "returns":
        return _returns(rule, delivered, today)
    if topic in {"warranty", "delivery", "emi", "assembly"}:
        if order:
            items = lines
        else:
            from .catalog import resolve

            items = resolve(q, data, history)
        if topic == "warranty":
            trial = _policy(rules, "trial", words)
            return _coverage(items, rule, trial, delivered, today)
        if topic == "assembly":
            flags = {i.get("assembly") for i in items}
            if flags in ({True}, {False}):
                answer = "Assembly is included." if True in flags else "Assembly is not included."
                return (answer + " " + rule).strip()
        elif order or items or re.search(_CASH, q, re.I):
            return _price_rule(topic, rule, items, order, q)
    return rule or None
