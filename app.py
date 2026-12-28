"""Groundline HTTP contract. Never log bodies, credentials, exceptions or query results."""

import asyncio
import hashlib
import json
import os
import re
from collections import OrderedDict
from pathlib import Path
from threading import RLock
from time import monotonic
from typing import Annotated

from cryptography.fernet import Fernet
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from groundline import database, routing
from pydantic import BaseModel, Field

app = FastAPI(
    title="Groundline",
    version="1.0.0",
    description="Ask a read-only PostgreSQL database in plain language.",
)
ROOT = Path(__file__).parent / "groundline"
KEY = os.getenv("GROUNDLINE_KEY")
if os.getenv("VERCEL") and not KEY:
    raise RuntimeError("Configure GROUNDLINE_KEY for all instances")
box = Fernet(KEY.encode() if KEY else Fernet.generate_key())
HANDOFF = {
    "answer": "I can’t confirm that from the available information. A team member will help you with this.",
    "handoff": True,
}
REVIEW = {
    "answer": "A team member will help with this request and verify any details privately.",
    "handoff": True,
}


class Source(BaseModel):
    db_url: Annotated[str, Field(min_length=1, max_length=4096, repr=False)]


class Question(BaseModel):
    source_id: Annotated[str, Field(min_length=1, max_length=8192, repr=False)]
    session_id: Annotated[str, Field(min_length=1, max_length=256)]
    message: Annotated[str, Field(min_length=1, max_length=1200, repr=False)]


class Reply(BaseModel):
    answer: str
    handoff: bool


class Connected(BaseModel):
    source_id: str


@app.middleware("http")
async def headers(request: Request, call_next):
    if int(request.headers.get("content-length", "0")) > 32768:
        return JSONResponse({"detail": "Body too large"}, status_code=413)
    response = await call_next(request)
    response.headers["Cache-Control"] = "no-store"
    response.headers["Referrer-Policy"] = "no-referrer"
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "DENY"
    return response


@app.exception_handler(RequestValidationError)
async def bad_input(request, exc):
    return JSONResponse({"detail": "Check the required JSON fields."}, status_code=422)


@app.get("/", response_class=HTMLResponse, include_in_schema=False)
def home():
    return (ROOT / "index.html").read_text(encoding="utf-8")


@app.get("/health")
def health():
    return {"status": "ok", "service": "groundline"}


@app.post("/demo", response_model=Connected)
def demo():
    """Start an isolated session against the fictional café fixture."""
    return {"source_id": box.encrypt(b"demo").decode()}


guard = RLock()
schemas = OrderedDict()
sessions = OrderedDict()
session_locks = [RLock() for _ in range(127)]
cache = None
if os.getenv("VERCEL"):
    try:
        from vercel.functions import RuntimeCache

        cache = RuntimeCache(namespace="groundline-v1")
    except ImportError:
        pass


def remember(store, key, value, capacity):
    with guard:
        store[key] = (monotonic(), value)
        store.move_to_end(key)
        while len(store) > capacity:
            store.popitem(last=False)


def recall(store, key, ttl):
    with guard:
        if key in store:
            timestamp, value = store[key]
            if monotonic() - timestamp < ttl:
                store.move_to_end(key)
                return value
            del store[key]
    return None


def digest(s):
    return hashlib.sha256(s.encode()).hexdigest()


def register(url):
    with database.connection(url) as db:
        database.read_only(db)
        graph = database.discover(db)
    source = box.encrypt(url.encode()).decode()
    remember(schemas, digest(source), graph, 64)
    return {"source_id": source}


@app.post("/connect", response_model=Connected)
async def connect(body: Source):
    """Inspect the schema and return an opaque, encrypted source handle."""
    try:
        return await asyncio.wait_for(asyncio.to_thread(register, body.db_url.strip()), timeout=45)
    except Exception:
        return JSONResponse(
            {"detail": "Unable to connect to that PostgreSQL source."}, status_code=400
        )


def history_for(key):
    # Only prior questions. No query results, assistant replies or connection URLs.
    if cache:
        try:
            value = cache.get(key)
            if isinstance(value, str):
                return json.loads(box.decrypt(value.encode(), ttl=3600))
        except Exception:
            pass
    return recall(sessions, key, 3600) or []


def keep(key, history):
    history = history[-5:]
    remember(sessions, key, history, 2048)
    if cache:
        try:
            cache.set(key, box.encrypt(json.dumps(history).encode()).decode(), {"ttl": 3600})
        except Exception:
            pass


def evidence(source, url, ref):
    if url == "demo":
        data = json.loads((ROOT / "demo.json").read_text(encoding="utf-8"))
        data["orders"] = [r for r in data["orders"] if str(r["id"]) == ref]
        data["lines"] = [r for r in data["lines"] if str(r["order_id"]) == ref]
        return data
    with database.connection(url) as db:
        database.read_only(db)
        graph = recall(schemas, source, 900)
        if graph is None:
            graph = database.discover(db)
            remember(schemas, source, graph, 64)
        return database.read_evidence(db, graph, ref)


def chat_sync(body):
    q = " ".join(body.message.split())
    if not q or routing.MANUAL.search(q):
        return REVIEW
    url = box.decrypt(body.source_id.encode(), ttl=14 * 86400).decode()
    source = digest(body.source_id)
    key = digest(source + "\0" + body.session_id)
    with session_locks[int(key[:8], 16) % len(session_locks)]:
        history = history_for(key)
        ref = routing.reference(q, history)
        data = evidence(source, url, ref)
        answer = routing.solve(q, data, history, ref)
        if not answer:
            return HANDOFF
        answer = " ".join(str(answer).split())
        answer = re.sub(r"[*\x60#<>]", "", answer)
        if not answer:
            return HANDOFF
        if len(answer) > 1000:
            answer = answer[:970].rsplit(" ", 1)[0] + "…"
        keep(key, history + [q])
        return {"answer": answer, "handoff": False}


@app.post("/chat", response_model=Reply)
async def chat(body: Question):
    """Answer from live evidence in this source and session, or request a person."""
    try:
        return await asyncio.wait_for(asyncio.to_thread(chat_sync, body), timeout=24)
    except Exception:
        return HANDOFF
