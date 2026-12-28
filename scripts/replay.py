"""Replay a supplied sprint-style JSON file on localhost. Prints aggregate results only."""

import json
import os
from pathlib import Path
from sys import argv
from time import monotonic
from urllib.request import Request, urlopen


def post(path, body):
    request = Request(
        "http://127.0.0.1:8000/" + path,
        data=json.dumps(body).encode(),
        headers={"Content-Type": "application/json"},
    )
    with urlopen(request, timeout=60 if path == "connect" else 30) as response:
        assert response.status == 200
        return json.load(response)


def main():
    cases = json.loads(Path(argv[1]).read_text(encoding="utf-8-sig"))
    source = post("connect", {"db_url": os.environ["TEST_DATABASE_URL"]})["source_id"]
    matched = 0
    times = []
    for case in cases:
        start = monotonic()
        result = post(
            "chat", dict(source_id=source, session_id=case["session_id"], message=case["message"])
        )
        times.append(monotonic() - start)
        assert set(result) == {"answer", "handoff"}
        assert isinstance(result["answer"], str) and 0 < len(result["answer"]) <= 1000
        assert type(result["handoff"]) is bool
        matched += result["handoff"] == case["handoff"]
    print(
        f"Valid responses: {len(times)}. Handoff agreement: {matched}/{len(times)}. Slowest: {max(times):.2f}s."
    )
    print("This checks response shape and routing only. Evaluate the answer text separately.")


if __name__ == "__main__":
    main()
