import json
import sys
import tempfile
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

from workflow_kit.hub import embedding

sys.path.insert(0, str(Path(__file__).resolve().parent))
from check_hub_core import Hub  # noqa: E402


def test_hub_hybrid_search_and_embedding_failure_fallback(monkeypatch):
    failures = [False]

    class Handler(BaseHTTPRequestHandler):
        def do_POST(self):
            if failures[0]:
                self.send_error(503)
                return
            request = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
            rows = []
            for index, text in enumerate(request["input"]):
                related = text.startswith("query: ") or "orbital commuter" in text
                vector = [1.0 if related else 0.0, 0.0 if related else 1.0] + [0.0] * 382
                rows.append({"index": index, "embedding": vector})
            body = json.dumps({"data": rows}).encode()
            self.send_response(200)
            self.send_header("Content-Type", "application/json")
            self.send_header("Content-Length", str(len(body)))
            self.end_headers()
            self.wfile.write(body)

        def log_message(self, *_args):
            return

    server = ThreadingHTTPServer(("127.0.0.1", 0), Handler)
    thread = threading.Thread(target=server.serve_forever, daemon=True)
    thread.start()
    monkeypatch.setenv("WORKFLOW_HUB_EMBEDDING_URL", f"http://127.0.0.1:{server.server_port}")
    monkeypatch.setenv("WORKFLOW_HUB_EMBEDDING_MODEL", "fixture-e5")
    try:
        with tempfile.TemporaryDirectory(prefix="hub-hybrid-search-") as directory:
            root = Path(__file__).resolve().parents[2]
            sys.path.insert(0, str(root / "workflow-source"))
            from workflow_kit.hub import db as hubdb

            database = Path(directory) / "hub.sqlite"
            hubdb.open_db(database, now=datetime.now(timezone.utc))
            hub = Hub(database)
            try:
                status, project, _ = hub.call(
                    "hub_project_register",
                    {
                        "remote_url": "git@github.com:acme/semantic.git",
                        "display_name": "Semantic search",
                        "callsign": "owner-human",
                        "kind": "human",
                    },
                )
                assert status == 200
                owner = project["token"]
                status, _, _ = hub.call(
                    "hub_knowledge_source_register",
                    {
                        "source_id": "docs",
                        "repo_key": "github.com/acme/semantic",
                        "allowlist": ["docs/design.md"],
                    },
                    owner,
                )
                assert status == 200
                status, _, _ = hub.call(
                    "hub_knowledge_sync",
                    {
                        "source_id": "docs",
                        "commit_sha": "a" * 40,
                        "documents": [
                            {
                                "path": "docs/design.md",
                                "title": "Orbital Transit",
                                "body": "An orbital commuter design uses a tethered passenger system.",
                            }
                        ],
                    },
                    owner,
                )
                assert status == 200
                status, result, _ = hub.call(
                    "hub_knowledge_search", {"query": "space elevator transport"}, owner
                )
                assert status == 200
                assert result["search_mode"] == "hybrid"
                assert result["hits"][0]["path"] == "docs/design.md"

                failures[0] = True
                status, result, _ = hub.call("hub_knowledge_search", {"query": "orbital"}, owner)
                assert status == 200
                assert result["search_mode"] == "keyword"
                assert result["hits"][0]["path"] == "docs/design.md"
            finally:
                hub.stop()
    finally:
        server.shutdown()
        server.server_close()
        thread.join(timeout=2)


def test_e5_embedding_uses_query_and_passage_prefixes(monkeypatch):
    monkeypatch.setenv("WORKFLOW_HUB_EMBEDDING_URL", "http://embedding.test")
    monkeypatch.setenv("WORKFLOW_HUB_EMBEDDING_MODEL", "fixture-e5")
    calls = []

    class Response:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return None

        def read(self, _limit):
            return json.dumps(
                {
                    "data": [
                        {"index": i, "embedding": [1.0] + [0.0] * 383}
                        for i, _ in enumerate(calls[-1]["input"])
                    ]
                }
            ).encode()

    def fake_urlopen(request, timeout):
        assert request.full_url == "http://embedding.test/v1/embeddings"
        assert timeout == 8
        calls.append(json.loads(request.data))
        return Response()

    monkeypatch.setattr(embedding.urllib.request, "urlopen", fake_urlopen)
    embedding._CACHE.clear()
    scores = embedding.rank("검색어", [("doc", "문서")])
    assert calls[0] == {"model": "fixture-e5", "input": ["passage: 문서"]}
    assert calls[1] == {"model": "fixture-e5", "input": ["query: 검색어"]}
    assert scores == [("doc", 1.0)]
