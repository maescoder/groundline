"""End-to-end contract tests with no hosted credentials or competition data."""

from concurrent.futures import ThreadPoolExecutor

import pytest
from app import Question, app, chat_sync
from fastapi.testclient import TestClient
from groundline.database import enrich_dimensions, projection, settings
from groundline.lookup import lookup
from groundline.routing import reference
from groundline.schema import Table, infer


def test_source_isolation_and_followup():
    with TestClient(app) as client:
        ids = [client.post("/demo", json={}).json()["source_id"] for _ in range(2)]
        assert ids[0] != ids[1]

        def ask(q, idx=0, s="s"):
            r = client.post("/chat", json={"source_id": ids[idx], "session_id": s, "message": q})
            assert r.status_code == 200
            result = r.json()
            assert set(result) == {"answer", "handoff"}
            assert type(result["handoff"]) is bool and 1 <= len(result["answer"]) <= 1000
            return result

        assert "8046" in ask("Where is my order 8046?")["answer"]
        assert "Croissant" in ask("what did I order in it")["answer"]
        assert ask("what did I order in it", 1)["handoff"]
        assert ask("what did I order in it", s="new")["handoff"]
        assert ask("Where is order 8900991?")["handoff"]
        assert ask("Please cancel my order 8046")["handoff"]
        assert "8046" not in ask("When does the Kothrud store close?")["answer"]


def test_contract_redacts_connection_errors():
    with TestClient(app) as client:
        sentinel = "private-test-string"
        for payload in ({"db_url": "bad://" + sentinel}, {"db_url": {"secret": sentinel}}):
            r = client.post("/connect", json=payload)
            assert r.status_code in (400, 422)
            assert sentinel not in r.text
        r = client.post(
            "/chat", json={"source_id": "bad", "session_id": "s", "message": "How much?"}
        )
        assert r.status_code == 200 and r.json()["handoff"]


def test_guard_does_not_visit_private_addresses(monkeypatch):
    monkeypatch.delenv("GROUNDLINE_LOCAL", raising=False)
    for url in (
        "postgres://a:b@127.0.0.1/test",
        "postgres://a:b@[::1]/test",
        "postgres://a:b@169.254.169.254/test",
        "postgres://a:b@10.2.1.4/test",
    ):
        with pytest.raises(ValueError):
            settings(url)
    params = settings("postgres://a:b@8.8.8.8/db?hostaddr=127.0.0.1&options=override&sslkey=bad")
    assert params["hostaddr"] == "8.8.8.8"
    assert "sslkey" not in params and "options" not in params


def test_concurrent_sessions():
    with TestClient(app) as c:
        source = c.post("/demo", json={}).json()["source_id"]

    def run(i):
        def ask(q):
            return chat_sync(Question(source_id=source, message=q, session_id=str(i)))

        if i % 2 == 0:
            ask("Where is my order 8046?")
        return ask("what did i order in it")["handoff"]

    with ThreadPoolExecutor(max_workers=6) as pool:
        assert list(pool.map(run, range(12))) == [False, True] * 6


def test_graph_inference_with_different_names():
    def relation(name, cols, pk, links=None):
        return Table("shop", name, dict.fromkeys(cols.split(), "text"), [pk], links or {})

    locations = relation(
        "outlets", "place_code display_name town open_time close_time", "place_code"
    )
    categories = relation("categories", "id category_name", "id")
    items = relation(
        "menu_items",
        "dish title group_ref fee customer_name is_active",
        "dish",
        {"group_ref": ("shop", "categories", "id")},
    )
    levels = relation(
        "availability",
        "sku_ref venue_ref units_available",
        "sku_ref",
        {"sku_ref": ("shop", "menu_items", "dish"), "venue_ref": ("shop", "outlets", "place_code")},
    )
    sensitive = relation("clients", "uid full_name mobile", "uid")
    graph = infer([levels, items, categories, locations, sensitive])
    assert sensitive.key not in graph
    assert "customer_name" not in projection(items).values()
    assert items.fields["name"] == "title" and items.fields["price"] == "fee"
    assert locations.fields["city"] == "town"
    assert levels.fields["variant_id"] == "sku_ref" and levels.fields["location_id"] == "venue_ref"
    assert items.fields["category_id"] == "group_ref"
    d = {
        "items": [{"category_id": 5}],
        "extra": {categories.key: [{"id": 5, "category_name": "Dessert"}]},
    }
    enrich_dimensions(d, graph)
    assert d["items"][0]["category"] == "Dessert"


def test_reference_changes():
    history = ["Where is my booking AB-340?"]
    assert reference("And when is it?", history) == "AB-340"
    assert reference("What is the status of order #203?", history) == "203"
    assert reference("Which store is open tomorrow?", history) is None


def test_generic_route_lookup_and_ambiguity():
    rows = [{"route_name": "Meadow Express", "departure_time": "08:30", "destination": "Dehradun"}]
    data = {"extra": {("public", "trains"): rows}}
    assert "08:30" in lookup("When does Meadow Express leave?", data, [])
    rows.append(
        {"route_name": "Meadow Express", "departure_time": "09:30", "destination": "Dehradun"}
    )
    assert lookup("When does Meadow Express leave?", data, []) is None
