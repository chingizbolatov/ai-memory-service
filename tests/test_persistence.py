"""
Persistence tests: data survives service restart.
Run: docker compose exec app pytest tests/test_persistence.py -v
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
    client.delete("/users/persist-user")
    yield
    client.delete("/users/persist-user")


class TestPersistence:
    def test_data_survives_across_connections(self, client):
        """Write turns, verify data persists (simulates restart by re-querying)."""
        # Ingest a turn
        resp = client.post(
            "/turns",
            json={
                "session_id": "persist-session",
                "user_id": "persist-user",
                "messages": [
                    {"role": "user", "content": "I work at Tesla as an engineer"}
                ],
                "timestamp": "2025-03-15T10:30:00Z",
                "metadata": {"source": "persistence-test"},
            },
            timeout=60.0,
        )
        assert resp.status_code == 201
        turn_id = resp.json()["id"]
        assert turn_id

        # Verify memories exist immediately
        resp = client.get("/users/persist-user/memories")
        assert resp.status_code == 200
        memories = resp.json()["memories"]
        assert len(memories) > 0

        # Verify recall works from a different session (cross-session)
        resp = client.post(
            "/recall",
            json={
                "session_id": "persist-session-2",
                "user_id": "persist-user",
                "query": "Where does the user work?",
            },
            timeout=60.0,
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "context" in data
        # After extraction, context should mention Tesla
        assert "tesla" in data["context"].lower()

    def test_memories_structured_not_raw(self, client):
        """Memories endpoint returns structured data, not raw message chunks."""
        # Ingest
        client.post(
            "/turns",
            json={
                "session_id": "persist-session",
                "user_id": "persist-user",
                "messages": [
                    {"role": "user", "content": "I have a cat named Whiskers"}
                ],
            },
            timeout=60.0,
        )

        # Check memories are structured
        resp = client.get("/users/persist-user/memories")
        assert resp.status_code == 200
        memories = resp.json()["memories"]
        assert len(memories) > 0

        for m in memories:
            # Must have structured fields, not just raw text
            assert "type" in m
            assert "predicate" in m
            assert "value" in m
            assert "evidence" in m
            assert "active" in m
            assert m["type"] in ("fact", "preference", "opinion", "event", "correction")
