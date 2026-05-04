"""
Contract tests: every endpoint, every shape, every status code.
Run: docker compose exec app pytest tests/test_contract.py -v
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
    yield
    # Cleanup after each test
    client.delete("/users/test-user")
    client.delete("/sessions/test-session")


class TestHealth:
    def test_health_returns_200(self, client):
        resp = client.get("/health")
        assert resp.status_code == 200
        data = resp.json()
        assert "status" in data


class TestTurns:
    def test_ingest_turn_201(self, client):
        resp = client.post(
            "/turns",
            json={
                "session_id": "test-session",
                "user_id": "test-user",
                "messages": [{"role": "user", "content": "Hello world"}],
            },
        )
        assert resp.status_code == 201
        data = resp.json()
        assert "id" in data
        assert isinstance(data["id"], str)
        assert len(data["id"]) > 0

    def test_ingest_turn_with_metadata(self, client):
        resp = client.post(
            "/turns",
            json={
                "session_id": "test-session",
                "user_id": "test-user",
                "messages": [{"role": "user", "content": "Hello"}],
                "metadata": {"source": "test"},
            },
        )
        assert resp.status_code == 201

    def test_ingest_turn_missing_fields_422(self, client):
        resp = client.post("/turns", json={"session_id": "s1"})
        assert resp.status_code == 422

    def test_ingest_turn_empty_messages_422(self, client):
        resp = client.post(
            "/turns",
            json={
                "session_id": "test-session",
                "user_id": "test-user",
                "messages": [],
            },
        )
        assert resp.status_code == 422

    def test_ingest_turn_malformed_json_422(self, client):
        resp = client.post(
            "/turns",
            content=b"not json",
            headers={"Content-Type": "application/json"},
        )
        assert resp.status_code == 422


class TestRecall:
    def test_recall_cold_session_200(self, client):
        resp = client.post(
            "/recall",
            json={
                "session_id": "nonexistent",
                "user_id": "nonexistent",
                "query": "anything",
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["context"] == ""
        assert data["citations"] == []

    def test_recall_returns_correct_shape(self, client):
        # Ingest first
        client.post(
            "/turns",
            json={
                "session_id": "test-session",
                "user_id": "test-user",
                "messages": [{"role": "user", "content": "I work at Notion"}],
            },
        )
        resp = client.post(
            "/recall",
            json={
                "session_id": "test-session",
                "user_id": "test-user",
                "query": "Where does the user work?",
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "context" in data
        assert "citations" in data
        assert isinstance(data["citations"], list)

    def test_recall_missing_fields_422(self, client):
        resp = client.post("/recall", json={"query": "test"})
        assert resp.status_code == 422


class TestSearch:
    def test_search_returns_correct_shape(self, client):
        resp = client.post(
            "/search",
            json={"user_id": "test-user", "query": "test"},
        )
        assert resp.status_code == 200
        data = resp.json()
        assert "results" in data
        assert isinstance(data["results"], list)

    def test_search_missing_fields_422(self, client):
        resp = client.post("/search", json={})
        assert resp.status_code == 422


class TestUserMemories:
    def test_get_memories_empty(self, client):
        resp = client.get("/users/nonexistent/memories")
        assert resp.status_code == 200
        data = resp.json()
        assert data["memories"] == []

    def test_get_memories_shape(self, client):
        resp = client.get("/users/test-user/memories")
        assert resp.status_code == 200
        data = resp.json()
        assert "memories" in data
        assert isinstance(data["memories"], list)


class TestDelete:
    def test_delete_session_204(self, client):
        resp = client.delete("/sessions/test-session")
        assert resp.status_code == 204

    def test_delete_user_204(self, client):
        resp = client.delete("/users/test-user")
        assert resp.status_code == 204

    def test_delete_nonexistent_session_204(self, client):
        resp = client.delete("/sessions/nonexistent-session")
        assert resp.status_code == 204

    def test_delete_nonexistent_user_204(self, client):
        resp = client.delete("/users/nonexistent-user")
        assert resp.status_code == 204
