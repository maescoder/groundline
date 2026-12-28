# Groundline

A PostgreSQL customer-support API for the Ekam AI Build Sprint. Try the [café sandbox](https://groundline-ekam-maescoder.vercel.app) or open the [API contract](https://groundline-ekam-maescoder.vercel.app/docs).

## Approach

Groundline builds a small model of each business at connection time. A character-trigram TF-IDF index ranks relation names against business roles. Column signatures and foreign-key direction refine the mapping. A branch, an outlet and a clinic can all become locations. Unknown relations have a conservative attribute lookup.

On each turn, a read-only PostgreSQL transaction projects public fields. The engine links words, misspellings and Hinglish phrases to live values, intersects filters and follows relationships. It computes prices, quantity totals, deadlines and eligibility in Python. If a variant is missing, it can relax one filter and explicitly label alternatives. No model provider receives the rows.

An encrypted source handle survives worker restarts when a shared key is configured. Sessions retain recent customer questions, never result rows. Order lookups require a reference. Disputes, private requests and missing evidence route to a person.

The system works best with descriptive schemas and bounded catalogs. Opaque names, very large tables, unfamiliar policies and ambiguous language can lead to a handoff or a missed match. Public endpoints are designed for the challenge. Use restricted read-only database roles and add identity checks before serving real orders.

## Run

Python 3.12 and PostgreSQL.

```sh
pip install -r requirements.txt
uvicorn app:app --no-access-log
```

Visit http://127.0.0.1:8000. Set `GROUNDLINE_LOCAL=1` only for local loopback testing. On Vercel, set `GROUNDLINE_KEY` to the output of `python -c "from cryptography.fernet import Fernet; print(Fernet.generate_key().decode())"`.

```sh
pip install pytest httpx
python -m pytest -q
```

For a local replay, set `TEST_DATABASE_URL` and run `python scripts/replay.py path/to/examples.json`. Check answer content independently of the routing score.
