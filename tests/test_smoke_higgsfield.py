"""
Exact replication of the Higgsfield smoke test from the challenge brief.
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
    # Clean before and after
    client.delete("/users/smoke-user")
    yield
    client.delete("/users/smoke-user")


class TestHiggsfieldSmoke:
    def test_health(self, client):
        """Health endpoint returns 200."""
        resp = client.get("/health")
        assert resp.status_code == 200

    def test_ingest_and_cross_session_recall(self, client):
        """
        Ingest with session smoke-1, recall with smoke-2.
        Must return 200 with correct shape. In v0, context is empty.
        In v1+, context must include 'Notion'.
        """
        # Ingest
        resp = client.post(
            "/turns",
            json={
                "session_id": "smoke-1",
                "user_id": "smoke-user",
                "messages": [
                    {"role": "user", "content": "I work at Notion as a PM"}
                ],
            },
        )
        assert resp.status_code == 201
        data = resp.json()
        assert "id" in data

        # Recall from different session (cross-session trap)
        resp = client.post(
            "/recall",
            json={
                "session_id": "smoke-2",
                "user_id": "smoke-user",
                "query": "Where does the user work?",
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "context" in data
        assert "citations" in data
        assert isinstance(data["context"], str)
        assert isinstance(data["citations"], list)

    def test_delete_session(self, client):
        """DELETE /sessions/{id} returns 204."""
        resp = client.delete("/sessions/smoke-1")
        assert resp.status_code == 204

    def test_delete_user(self, client):
        """DELETE /users/{id} returns 204."""
        resp = client.delete("/users/smoke-user")
        assert resp.status_code == 204

    def test_memories_shape(self, client):
        """GET /users/{id}/memories returns correct shape."""
        resp = client.get("/users/smoke-user/memories")
        assert resp.status_code == 200
        data = resp.json()
        assert "memories" in data
        assert isinstance(data["memories"], list)
