"""Read-only typed PostgreSQL projections. Neither URL options nor questions become SQL."""

import ipaddress
import os
import re
import socket
import time
from urllib.parse import parse_qs, unquote, urlsplit

import psycopg
from psycopg import sql
from psycopg.rows import dict_row

from .schema import CONTACT, PRIVATE, ROLES, Table, clean, infer, snake_dimension

DISCOVERY = """
SELECT n.nspname AS ns, c.relname AS tbl, a.attname AS col, typ.typname AS kind,
       EXISTS (SELECT 1 FROM pg_index i WHERE i.indrelid=c.oid AND i.indisprimary
                 AND a.attnum=ANY(i.indkey)) AS pk,
       fn.nspname AS fns, fc.relname AS ftbl, fa.attname AS fcol
FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid=c.relnamespace
JOIN pg_catalog.pg_attribute a ON a.attrelid=c.oid
JOIN pg_catalog.pg_type typ ON typ.oid=a.atttypid
LEFT JOIN pg_catalog.pg_constraint f ON f.conrelid=c.oid AND f.contype='f'
       AND a.attnum=ANY(f.conkey)
LEFT JOIN pg_catalog.pg_class fc ON fc.oid=f.confrelid
LEFT JOIN pg_catalog.pg_namespace fn ON fn.oid=fc.relnamespace
LEFT JOIN pg_catalog.pg_attribute fa ON fa.attrelid=fc.oid
       AND fa.attnum=f.confkey[array_position(f.conkey,a.attnum)]
WHERE c.relkind IN ('r','p','v','m') AND NOT c.relispartition
  AND n.nspname NOT IN ('information_schema','auth','storage','realtime','extensions','vault')
  AND n.nspname !~ '^pg_' AND a.attnum>0 AND NOT a.attisdropped
  AND has_schema_privilege(n.oid,'USAGE') AND has_table_privilege(c.oid,'SELECT')
ORDER BY (n.nspname='public') DESC, c.oid, a.attnum LIMIT 4000
"""


def settings(url):
    u = urlsplit(url)
    if u.scheme not in ("postgres", "postgresql") or not u.hostname or not u.username:
        raise ValueError("Invalid database URL")
    port = u.port or 5432
    host = u.hostname
    local = os.getenv("GROUNDLINE_LOCAL") == "1" and host in {"127.0.0.1", "localhost", "::1"}
    if not local and port not in (5432, 5433, 6432, 6543, 25060, 5434, 5439):
        raise ValueError("Use a PostgreSQL port")
    if not re.fullmatch(r"[A-Za-z0-9.:-]+", host):
        raise ValueError("Invalid server")
    addresses = [
        ipaddress.ip_address(info[4][0])
        for info in socket.getaddrinfo(host, port, type=socket.SOCK_STREAM)
    ]
    if not addresses or (
        not local and any(not addr.is_global or addr.is_multicast for addr in addresses)
    ):
        raise ValueError("Private destinations are disabled")
    # Pin the resolved IP to avoid a second name lookup. Strip libpq options
    # such as service, passfile, hostaddr, sslkey, and arbitrary startup flags.
    addr = min(addresses, key=lambda a: a.version)
    mode = parse_qs(u.query).get("sslmode", ["prefer"])[0]
    if mode not in ("disable", "prefer", "require", "verify-ca", "verify-full"):
        mode = "prefer"
    opts = dict(
        host=host,
        hostaddr=str(addr),
        port=port,
        user=unquote(u.username),
        password=unquote(u.password or ""),
        dbname=unquote(u.path.lstrip("/") or u.username),
        connect_timeout=6,
        sslmode=mode,
        application_name="groundline",
        gssencmode="disable",
        passfile=os.devnull,
    )
    if mode in ("verify-ca", "verify-full"):
        import certifi

        opts["sslrootcert"] = certifi.where()
    if mode == "verify-ca":
        opts["sslmode"] = "verify-full"
    return opts


def connection(url):
    return psycopg.connect(**settings(url), prepare_threshold=None, row_factory=dict_row)


def read_only(db):
    db.execute("SET TRANSACTION ISOLATION LEVEL REPEATABLE READ, READ ONLY")
    db.execute("SET LOCAL statement_timeout = '4500ms'")
    db.execute("SET LOCAL lock_timeout = '1200ms'")
    db.execute("SET LOCAL search_path = pg_catalog")


def discover(db):
    tables = {}
    for row in db.execute(DISCOVERY):
        t = tables.setdefault((row["ns"], row["tbl"]), Table(row["ns"], row["tbl"]))
        c = row["col"]
        t.columns[c] = row["kind"]
        if row["pk"] and c not in t.pk:
            t.pk.append(c)
        if row["ftbl"]:
            t.refs[c] = (row["fns"], row["ftbl"], row["fcol"])
    return infer(list(tables.values()))


def snake(name):
    return re.sub("[^a-z0-9]+", "_", re.sub("([a-z0-9])([A-Z])", r"\1_\2", name).lower()).strip("_")


# Extra public fields can be useful even on tables with no known business role.
PUBLIC = re.compile(
    r"(?:^|_)(?:name|title|category|description|summary|cuisine|duration|hour|minute|day|fee|rate|fare|amount|price|distance|capacity|stock|weight|unit|level|mode|start|end|time|date|departure|arrival|destination|origin|source|route|city|location|venue|availability|board|class|grade|type|specialty|speciality|department|specialization|qualification|experience|language|rating|model|author|publisher|genre|flavor|flavour|option|plan|validity|speed|size|warranty|diet|ingredient|allergen|calorie|discount|facility|amenity|parking|wifi|accessible|accessibility|delivery|seating|color|colour|format|age|seat|season|limit|minimum|maximum|feature|schedule|timing|included|open|close|closing|opening|checkin|checkout|available|slot|start|finish|area|distance|weekday|weekend|stop|frequency|service|room|code|policy|region|status|active|days|check_in|check_out)(?:_|$)"
)


def projection(t):
    fields = dict(t.fields)
    if t.role == "orders":
        for col in t.columns:
            n = snake(col)
            if n in {
                "appointment_date",
                "scheduled_for",
                "check_in",
                "check_out",
                "starts_at",
                "ends_at",
                "duration",
                "appointment_time",
                "slot",
            }:
                fields[n] = col
    if t.role in {"orders", "lines", "stock", "policies"}:
        return fields
    for col, kind in t.columns.items():
        n = snake(col)
        if not n or col in fields.values() or PRIVATE.search(clean(col)) or CONTACT.search(n):
            continue
        if col in t.pk and len(t.pk) == 1:
            fields.setdefault("id", col)
        elif col in t.refs:
            fields.setdefault(n, col)
        elif PUBLIC.search(clean(n)) or kind == "bool":
            fields.setdefault(n, col)
    return fields


def fetch(db, t, limit, where=None):
    fields = projection(t)
    if not fields:
        return []
    expressions = []
    for alias, col in fields.items():
        operand = sql.Identifier(col)
        if t.columns[col] in ("text", "varchar", "bpchar", "citext"):
            operand = sql.SQL("left({}::text, 1400)").format(operand)
        expressions.append(sql.SQL("{} AS {}").format(operand, sql.Identifier(alias)))
    statement = sql.SQL("SELECT {} FROM {}").format(
        sql.SQL(", ").join(expressions), sql.Identifier(*t.key)
    )
    values = []
    if where:
        col, value = where
        statement += sql.SQL(" WHERE lower({}::text) = lower(%s)").format(sql.Identifier(col))
        values = [str(value)]
    if t.pk:
        statement += sql.SQL(" ORDER BY ") + sql.SQL(", ").join(map(sql.Identifier, t.pk))
    statement += sql.SQL(" LIMIT %s")
    return db.execute(statement, values + [limit]).fetchall()


LIMITS = {
    "items": 2500,
    "variants": 5500,
    "stock": 18000,
    "locations": 500,
    "policies": 300,
    "orders": 2,
    "lines": 100,
    "other": 500,
}


def read_evidence(db, graph, ref):
    """All returned business records are scoped to a single question."""
    data = {key: [] for key in ROLES}
    data["extra"] = {}
    stop = time.monotonic() + 10
    for t in sorted(graph.values(), key=lambda t: t.role in {"lines", "other"}):
        if time.monotonic() > stop:
            raise TimeoutError
        where = None
        if t.role == "orders":
            ident = t.fields.get("reference") or t.fields.get("id")
            if not ref or not ident:
                continue
            where = (ident, ref)
        if t.role == "lines":
            if len(data["orders"]) != 1 or "order_id" not in t.fields:
                continue
            where = (t.fields["order_id"], data["orders"][0].get("id"))
        limit = LIMITS[t.role]
        if t.role == "other" and len(data["extra"]) >= 10:
            continue
        if t.role != "other" and len(data[t.role]) >= limit:
            continue
        rows = fetch(db, t, limit + 1, where)
        if t.role == "stock":
            quantity = snake(t.fields.get("qty", ""))
            unit = next(
                (word for word in ("seat", "room", "slot", "ticket") if word in quantity), None
            )
            if unit:
                for row in rows:
                    row["stock_unit"] = unit + "s"
        if len(rows) > limit:
            data.setdefault("incomplete", set()).add(t.role)
            rows = rows[:limit]
        if t.role == "other":
            if rows:
                data["extra"][t.key] = rows
        else:
            data[t.role].extend(rows)
    if len(data["orders"]) > 1:
        raise ValueError("Ambiguous reference")
    enrich_dimensions(data, graph)
    normalize(data)
    return data


def enrich_dimensions(data, graph):
    """Resolve normalized category and brand attributes by FK, never by row position."""
    for key, rows in data.get("extra", {}).items():
        dim = graph[key]
        if clean(dim.name) not in {
            "category",
            "brand",
            "department",
            "genre",
            "cuisine",
            "specialty",
            "material",
        }:
            continue
        field = snake_dimension(dim.name)
        labels = {}
        for row in rows:
            label = next(
                (
                    v
                    for k, v in row.items()
                    if k in ("title", "name", "label") or k.endswith("_name")
                ),
                None,
            )
            if row.get("id") is not None and label:
                labels[row["id"]] = label
        for item in data["items"]:
            if (value := labels.get(item.get(field + "_id"))) is not None:
                item.setdefault(field, value)


def normalize(data):
    for i, item in enumerate(data["items"]):
        item.setdefault("id", f"row-{i}")
        if isinstance(item.get("status"), bool):
            item["status"] = "active" if item["status"] else "inactive"
    if not data["variants"]:
        for r in data["items"]:
            row = {
                k: r[k]
                for k in (
                    "id",
                    "sku",
                    "price",
                    "mrp",
                    "color",
                    "size",
                    "qty",
                    "currency",
                    "sellable",
                )
                if k in r
            }
            row["item_id"] = r["id"]
            data["variants"].append(row)
    for i, row in enumerate(data["variants"]):
        row.setdefault("id", f"v-{i}")
        if row.get("price") is None and row.get("mrp") is not None:
            row["price"] = row["mrp"]
    for order in data["orders"]:
        if "reference" in order:
            for line in data["lines"]:
                if line["order_id"] == order["id"]:
                    line["order_id"] = order["reference"]
            order["id"] = order["reference"]
