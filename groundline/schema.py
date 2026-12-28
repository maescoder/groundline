"""Infer business roles from relation names, types, foreign keys and column context."""

import re
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from functools import lru_cache
from math import log, sqrt

# Short lexical prototypes, independent of any one database. A role is scored
# jointly with its columns and the direction of relationships to other roles.
ROLES = {
    "locations": "store shop branch outlet location centre center clinic campus venue salon hotel restaurant hub showroom warehouse office studio facility depot gym site lab pharmacy hospital library station counter theater theatre",
    "items": "product item offering catalog catalogue service treatment course plan dish menu_item book package class room_type vehicle subscription listing activity program procedure test medicine tour event membership_plan model equipment title meal product_master appointment_type",
    "variants": "variant sku option configuration product_variant item_variant edition price_list pricing fare rate size_option product_option menu_variant room_rate item_price",
    "stock": "inventory stock availability stock_level balance inventory_level branch_stock warehouse_inventory capacity room_availability seat_inventory",
    "orders": "order purchase booking reservation appointment enrollment rental shipment invoice subscription_order ticket transaction sale ride registration delivery consignment",
    "lines": "order_item line line_item order_line sale_line purchase_item booking_item order_detail invoice_item invoice_line booking_detail cart_item transaction_item",
    "policies": "policy faq rule term condition guideline help article knowledge_base question answer policy_document information store_policy business_rule",
}

COLUMNS = {
    "name": "name title display_name label item_name full_title model_name menu_name",
    "category": "category type group department kind family product_type classification genre cuisine specialty section segment service_type class",
    "material": "material fabric composition ingredient construction",
    "warranty_months": "warranty_months guarantee_months warranty_in_months warranty_period_months",
    "assembly": "assembly_included includes_assembly free_assembly installation_included assembly",
    "status": "status state availability_status lifecycle current_status is_active active is_enabled enabled",
    "launched_on": "launched_on launch_date release_date introduced_on available_from",
    "description": "description details summary overview features",
    "brand": "brand make manufacturer publisher",
    "price": "sale_price selling_price final_price current_price discounted_price selling_price_inr offer_price net_price price unit_price retail_price price_inr fee amount rate fare tariff cost monthly_fee consultation_fee base_price tuition_fee price_per_night price_per_unit rental_price admission_fee charges charge fees",
    "mrp": "mrp list_price regular_price original_price retail_mrp msrp full_price marked_price max_retail_price",
    "sku": "sku sku_code item_code model_number product_code barcode",
    "size": "size dimensions dimension volume weight capacity portion pack_size serving_size format duration_label",
    "color": "color colour shade finish",
    "sellable": "is_sellable sellable is_active active is_available available for_sale enabled can_order is_orderable bookable",
    "qty": "qty_available available_qty available_quantity quantity_available in_stock_qty units_available available_units on_hand quantity_on_hand stock_quantity stock_qty stock_count available_count seats_available remaining_seats seats_left available_seats rooms_available available_slots slots_left capacity_left qty quantity count stock units inventory available in_stock",
    "last_restocked_on": "last_restocked_on restocked_at updated_on last_restock restock_date",
    "city": "city town locality district municipality",
    "state": "state region province",
    "opens_at": "opens_at open_at opening_time opens opening_hours open_time start_time opening opens_on open_from",
    "closes_at": "closes_at close_at closing_time closes close_time end_time closing open_till open_until",
    "weekly_off": "weekly_off weekly_holiday weekly_closure closed_on day_off closed_day closed_days off_day weekly_closed_day",
    "phone": "phone telephone contact_number phone_number helpline contact_no landline store_phone contact",
    "experience_zone": "has_experience_zone experience_zone experience_centre has_experience_center",
    "address": "address street_address street address_line location_address",
    "order_date": "order_date ordered_at placed_on placed_at purchase_date booking_date created_at booked_on date_ordered",
    "promised_delivery": "promised_delivery promised_delivery_date estimated_delivery delivery_eta expected_delivery eta due_date expected_delivery_date expected_on delivery_by estimated_delivery_date",
    "delivered_on": "delivered_on delivery_date delivered_at actual_delivery_date delivered_date completed_on",
    "payment_mode": "payment_mode payment_method paid_via payment_type",
    "total": "order_total grand_total total_amount total_price amount_paid total paid_amount total_cost amount",
    "unit_price": "unit_price price_each sale_price price selling_price price_at_purchase booked_price rate",
    "key": "policy_key key topic subject category policy_type code rule_name question name title type",
    "text": "policy_text text content body answer response rule_text description details terms value policy_value rule policy",
    "currency": "currency currency_code currency_symbol",
}
FIELDS = {
    "items": "name category material warranty_months assembly status launched_on description brand currency price mrp sku qty",
    "variants": "sku size color mrp price sellable currency qty",
    "stock": "qty last_restocked_on",
    "locations": "name city state opens_at closes_at weekly_off phone experience_zone address",
    "orders": "order_date status promised_delivery delivered_on payment_mode total currency",
    "lines": "qty unit_price currency",
    "policies": "key text",
}
EDGES = {
    "variants": {"items": "item_id"},
    "stock": {"locations": "location_id", "variants": "variant_id", "items": "variant_id"},
    "orders": {"locations": "location_id", "items": "item_id", "variants": "variant_id"},
    "lines": {"orders": "order_id", "items": "variant_id", "variants": "variant_id"},
    "items": {"locations": "location_id"},
}
PRIVATE = re.compile(
    r"(?:^|_)(?:customer|client|guest|patient|user|student|buyer|member|staff|employee|person|people|account|admin|auth|secret|credential|login|password|token|session|profile|address_book|payment|wallet|audit|log|private|internal|contact_list|history|lead|subscriber|recipient|visitor|supplier|vendor|payroll|salary|card|otp|pin|email|mobile|dob|birth|passport|notes?|aadhaar|metadata|payload|hash|tax_id|profit|margin|cost_price|wholesale|encrypted|ssn|api_key)(?:_|$)"
)
CONTACT = re.compile(
    r"phone|e_?mail|address|contact|telephone|landline|whatsapp|postal|emergency|full_name|first_name|last_name"
)


def clean(s):
    s = re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s)
    s = re.sub("[^a-z0-9]+", "_", s.lower()).strip("_")

    def singular(w):
        if w.endswith("ies"):
            return w[:-3] + "y"
        if w.endswith(("ches", "xes", "sses", "shes")):
            return w[:-2]
        return (
            w[:-1]
            if len(w) > 3 and w.endswith("s") and not w.endswith(("ss", "us", "is", "es_at"))
            else w
        )

    return "_".join(map(singular, s.split("_")))


def features(word):
    word = "^" + word + "$"
    return Counter(word[i : i + 3] for i in range(len(word) - 2))


class RoleIndex:
    """Character n-gram TF-IDF nearest prototype model for new relation names."""

    def __init__(self):
        self.docs = [(r, clean(w)) for r, words in ROLES.items() for w in words.split()]
        df = Counter(f for _, w in self.docs for f in features(w))
        self.idf = {f: 1 + log((len(self.docs) + 1) / (v + 1)) for f, v in df.items()}
        self.vectors = [self.vector(w) for _, w in self.docs]

    def vector(self, word):
        raw = {k: v * self.idf.get(k, 4) for k, v in features(word).items()}
        norm = sqrt(sum(v * v for v in raw.values())) or 1
        return {k: v / norm for k, v in raw.items()}

    @lru_cache(maxsize=2048)
    def predict(self, name):
        v = self.vector(name)
        scores = defaultdict(float)
        for (role, w), vec in zip(self.docs, self.vectors):
            sim = sum(val * v.get(k, 0) for k, val in vec.items())
            score = (
                10 if name == w else 6 if name.endswith("_" + w) else 4 * sim if sim > 0.55 else 0
            )
            scores[role] = max(score, scores[role])
        return dict(scores)


INDEX = RoleIndex()
LEX = {k: [clean(x) for x in v.split()] for k, v in COLUMNS.items()}


@dataclass
class Table:
    schema: str
    name: str
    columns: dict = field(default_factory=dict)
    pk: list = field(default_factory=list)
    refs: dict = field(default_factory=dict)
    role: str = ""
    fields: dict = field(default_factory=dict)

    @property
    def key(self):
        return (self.schema, self.name)


def map_fields(t, role, graph):
    mapping = {}
    names = {clean(c): c for c in t.columns}
    base = clean(t.name)
    if len(t.pk) == 1:
        mapping["id"] = t.pk[0]
    else:
        for choice in ("id", base + "_id", base + "_code", base + "_no", base + "_number", "code"):
            if choice in names and names[choice] not in t.refs:
                mapping["id"] = names[choice]
                break
    if role == "orders":
        for c in (
            "order_number",
            "booking_reference",
            "reservation_code",
            "tracking_number",
            "booking_code",
            "reference_no",
            "order_no",
            "confirmation_code",
            "pnr",
            "reference",
        ):
            if c in names:
                mapping["reference"] = names[c]
                break
    for key, dst in t.refs.items():
        parent = graph.get(dst[:2])
        if parent and parent.role in EDGES.get(role, {}):
            mapping[EDGES[role][parent.role]] = key
    for r, field_name in EDGES.get(role, {}).items():
        if field_name in mapping:
            continue
        candidates = [clean(p.name) for p in graph.values() if p.role == r] + [
            clean(w) for w in ROLES[r].split()
        ]
        for prefix in candidates:
            match = next(
                (
                    names[prefix + s]
                    for s in ("_id", "_key", "_code", "_no", "_ref")
                    if prefix + s in names
                ),
                None,
            )
            if match and match not in mapping.values():
                mapping[field_name] = match
                break
    for f in FIELDS[role].split():
        options = []
        for n, col in names.items():
            if col in mapping.values() and not (f == "key" and mapping.get("id") == col):
                continue
            if col in t.refs or (PRIVATE.search(n) and not (f == "payment_mode" and n in LEX[f])):
                continue
            for i, term in enumerate(LEX[f]):
                if n == term or n == base + "_" + term:
                    options.append((0, i, col))
                elif (
                    len(term) > 2
                    and n.endswith("_" + term)
                    and not n.endswith("_id")
                    and n not in {x for k in FIELDS[role].split() if k != f for x in LEX[k]}
                ):
                    options.append((1, i, col))
        if options:
            mapping[f] = min(options)[2]
    return mapping


def infer(tables):
    # A reference-scoped order is safe to project even when its table name
    # includes the word "customer". Never read the customer relation itself.
    def public_relation(t):
        name = clean(t.name)
        return not PRIVATE.search(name) or bool(
            re.fullmatch(
                r"(?:customer|client|guest|member)_(?:order|reservation|booking|appointment)", name
            )
        )

    graph = {t.key: t for t in tables if public_relation(t)}
    for t in graph.values():
        scores = INDEX.predict(clean(t.name)).copy()
        names = {clean(c) for c in t.columns}
        for role, groups in {
            "locations": ["opens_at", "closes_at", "weekly_off", "city", "address"],
            "variants": ["size", "color", "sku", "sellable", "mrp"],
            "orders": ["order_date", "delivered_on", "promised_delivery", "payment_mode", "total"],
            "items": ["name", "category", "material", "brand", "warranty_months", "description"],
            "stock": ["qty", "last_restocked_on"],
            "policies": ["key", "text"],
            "lines": ["unit_price", "qty"],
        }.items():
            hits = sum(bool(names.intersection(LEX[k])) for k in groups)
            scores[role] += min(hits, 4) * (1.6 if role != "policies" else 0.6)
        if names.intersection(
            {"policy_key", "faq", "question", "rule_name", "topic"}
        ) and names.intersection(LEX["text"]):
            scores["policies"] += 9
        if any(n.endswith(("_name", "_title")) for n in names) and names.intersection(LEX["price"]):
            scores["items"] += 4
        if names.intersection(LEX["price"]) and names.intersection(LEX["name"]):
            scores["items"] += 4
        if names.intersection(LEX["qty"]) and len(t.refs) >= 2:
            scores["stock"] += 4
        role = max(scores, key=scores.get)
        t.role = role if scores[role] >= 4 else "other"
    for t in graph.values():
        linked = {graph[v[:2]].role for v in t.refs.values() if v[:2] in graph}
        ns = {clean(c) for c in t.columns}
        if "orders" in linked and ("items" in linked or "variants" in linked):
            t.role = "lines"
        elif (
            "locations" in linked
            and ("items" in linked or "variants" in linked)
            and ns.intersection(LEX["qty"])
        ):
            t.role = "stock"
        elif "items" in linked and t.role == "other" and ns.intersection(LEX["price"]):
            t.role = "variants"
    for t in graph.values():
        if t.role in FIELDS:
            t.fields = map_fields(t, t.role, graph)
        if t.role == "items":
            for col, ref in t.refs.items():
                parent = graph.get(ref[:2])
                if parent and clean(parent.name) in {
                    "category",
                    "brand",
                    "department",
                    "genre",
                    "cuisine",
                    "specialty",
                    "material",
                }:
                    t.fields[snake_dimension(parent.name) + "_id"] = col
    return graph


def snake_dimension(name):
    field = clean(name)
    return field if field in {"material", "brand"} else "category"
