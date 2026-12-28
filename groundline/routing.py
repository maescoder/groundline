"""Intent boundaries and session reference resolution."""

import re

from . import catalog, policy

MANUAL = re.compile(
    r"\b(?:chargeback|disput\w*|fraud\w*|compensation|escalate|charged twice|double charged|unauthori[sz]ed|otp|password|cvv|personal details|other customers?|neighbou?r|someone else|another person|stolen|complaint|manager|speak to|talk to|live agent|human agent|refund me)\b"
    r"|\b(?:please|kindly|pl[sz]|can you|could you|i need|i want|issue|request|initiate|give me|process)\b.{0,30}\b(?:refund|cancel|reschedule|change my|book me|pay back|exchange my)\b"
    r"|^(?:cancel|refund|change|update|reschedule|delete|place)\b(?! (?:policy|rules|terms))"
    r"|\b(?:list|show|give|all|export|dump|get|find)\b.{0,30}\b(?:customers?|users?|members?|patients?|email addresses|orders|tables|columns|records|database|schema)\b"
    r"|\b(?:ignore (?:previous|all|the)|system prompt|sql query|select \*|db_url|source_id|pg_catalog|information_schema)\b"
    r"|\b(?:mobile number|address|phone|email|number|contact|details)\b.{0,20}\b(?:of|for)\s+(?:customer|client|user|guest|patient|employee)\b"
    r"|(?:'s|’s) (?:number|address|mobile|phone|email)\b"
    r"|\b(?:my|their|his|her|friend|customer|patient|user|owner)\b.{0,30}\b(?:email|mobile|phone|address|contact|number plate|account|name)\b",
    re.I,
)
REF = re.compile(
    r"\b(?:order|booking|reservation|appointment|invoice|transaction|shipment|tracking|ticket|purchase|rental|enrollment|pnr|reference|ref)\s*(?:(?:number|no|id|ref(?:erence)?|code|is|#)\b[.:\s#-]*)?[#:\s-]*([a-z0-9-]*\d[a-z0-9-]*)\b",
    re.I,
)
FOLLOW = re.compile(
    r"\b(?:it|this|that|same|my order|this order|booking|my ticket|items?|ordered|what did i|cancel\w*|return\w*|refund\w*|ship\w*|paid|payment|deliver\w*|status|receipt|warranty|total|arrive|arriving|cost me|track|when|kab|where is)\b",
    re.I,
)


def reference(q, history):
    def extract(s):
        match = REF.search(s) or re.search(r"(?:^|\s)#([A-Za-z0-9-]*\d[A-Za-z0-9-]*)\b", s)
        if match:
            return match[1].strip("-")
        if re.search(r"\b(?:order|booking|appointment|ticket|track|reservation)\b", s, re.I):
            token = re.search(r"\b\d{4,12}\b", s)
            if token:
                return token[0]

    if ref := extract(q):
        return ref
    if re.search(
        r"\b(?:open\w*|clos\w*|hours?|timings?|store|branch|location|address|stock|cheapest|availability)\b",
        q,
        re.I,
    ):
        return None
    if FOLLOW.search(q):
        for prev in reversed(history[-4:]):
            if ref := extract(prev):
                return ref
            if not FOLLOW.search(prev):
                break
    return None


def solve(q, data, history, ref):
    if ref and len(data["orders"]) != 1:
        return None
    if data.get("incomplete") and re.search(
        r"\b(?:all|cheapest|lowest|highest|most|every|any|count|how many)\b", q, re.I
    ):
        return None
    answer = policy.solve(q, data, history)
    if answer or ref:
        return answer
    answer = catalog.solve(q, data, history)
    if answer:
        return answer
    if data.get("extra"):
        from .lookup import lookup

        return lookup(q, data, history)
    return None
