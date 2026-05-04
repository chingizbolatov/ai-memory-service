"""
Exact replication of the Higgsfield smoke test from §7 of the challenge brief.
Cross-session trap: ingest with smoke-1, recall with smoke-2.

Run: docker compose exec app pytest tests/test_smoke_higgsfield.py -v
"""
import httpx
import pytest

BASE_URL = "http://localhost:8080"


@pytest.fixture
def client():
    with httpx.Client(base_url=BASE_URL) as c:
        yield c


@pytest.fixture(autouse=True)
def cleanup(client):
    client.delete("/users/user-1")
    client.delete("/users/smoke-user")
    yield
    client.delete("/users/user-1")
    client.delete("/users/smoke-user")


class TestHiggsfieldSmoke:
    def test_health(self, client):
        """Health endpoint returns 200."""
        resp = client.get("/health")
        assert resp.status_code == 200

    def test_brief_smoke_test_verbatim(self, client):
        """
        Exact replication of the §7 smoke test from the challenge brief.
        Uses user-1, includes timestamp and metadata.
        """
        # Ingest — exact shape from brief §7
        resp = client.post(
            "/turns",
            json={
                "session_id": "smoke-1",
                "user_id": "user-1",
                "messages": [
                    {"role": "user", "content": "I just moved to Berlin from NYC last month. Loving it so far."},
                    {"role": "assistant", "content": "That sounds exciting! Berlin is a great city. How are you settling in?"},
                ],
                "timestamp": "2025-03-15T10:30:00Z",
                "metadata": {},
            },
            timeout=60.0,
        )
        assert resp.status_code == 201
        data = resp.json()
        assert "id" in data

        # Recall from different session — exact shape from brief §7
        resp = client.post(
            "/recall",
            json={
                "query": "Where does this user live?",
                "session_id": "smoke-2",
                "user_id": "user-1",
                "max_tokens": 512,
            },
            timeout=60.0,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "context" in data
        assert "citations" in data
        # Should mention Berlin
        assert "berlin" in data["context"].lower()

        # Memories inspection — must show structured data
        resp = client.get("/users/user-1/memories")
        assert resp.status_code == 200
        data = resp.json()
        assert "memories" in data
        assert len(data["memories"]) > 0
        # Must have structured fields, not raw text
        for m in data["memories"]:
            assert "type" in m
            assert "predicate" in m
            assert "value" in m

    def test_cross_session_recall(self, client):
        """Ingest with smoke-1, recall with smoke-2 for same user."""
        resp = client.post(
            "/turns",
            json={
                "session_id": "smoke-1",
                "user_id": "smoke-user",
                "messages": [
                    {"role": "user", "content": "I work at Notion as a PM"}
                ],
            },
            timeout=60.0,
        )
        assert resp.status_code == 201

        resp = client.post(
            "/recall",
            json={
                "session_id": "smoke-2",
                "user_id": "smoke-user",
                "query": "Where does the user work?",
            },
            timeout=60.0,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "context" in data
        assert isinstance(data["citations"], list)

    def test_delete_session(self, client):
        resp = client.delete("/sessions/smoke-1")
        assert resp.status_code == 204

    def test_delete_user(self, client):
        resp = client.delete("/users/smoke-user")
        assert resp.status_code == 204

    def test_memories_shape(self, client):
        resp = client.get("/users/smoke-user/memories")
        assert resp.status_code == 200
        data = resp.json()
        assert "memories" in data
        assert isinstance(data["memories"], list)
