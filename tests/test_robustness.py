"""
Robustness tests: malformed input, unicode, oversized payloads.
Run: docker compose exec app pytest tests/test_robustness.py -v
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
    client.delete("/users/robust-user")


class TestMalformedInput:
    def test_invalid_json_returns_422(self, client):
        resp = client.post(
            "/turns",
            content=b"not json at all",
            headers={"Content-Type": "application/json"},
        )
        assert resp.status_code == 422

    def test_missing_required_fields_returns_422(self, client):
        resp = client.post("/turns", json={"session_id": "s1"})
        assert resp.status_code == 422

    def test_empty_messages_returns_422(self, client):
        resp = client.post(
            "/turns",
            json={
                "session_id": "s1",
                "user_id": "u1",
                "messages": [],
            },
        )
        assert resp.status_code == 422

    def test_missing_recall_fields_returns_422(self, client):
        resp = client.post("/recall", json={"query": "test"})
        assert resp.status_code == 422

    def test_missing_search_fields_returns_422(self, client):
        resp = client.post("/search", json={})
        assert resp.status_code == 422


class TestUnicode:
    def test_unicode_emoji_in_messages(self, client):
        resp = client.post(
            "/turns",
            json={
                "session_id": "unicode-session",
                "user_id": "robust-user",
                "messages": [
                    {"role": "user", "content": "I love 🍕 pizza and 🎵 music! My name is José María 你好"}
                ],
            },
            timeout=60.0,
        )
        assert resp.status_code == 201

    def test_rtl_text_in_messages(self, client):
        resp = client.post(
            "/turns",
            json={
                "session_id": "rtl-session",
                "user_id": "robust-user",
                "messages": [
                    {"role": "user", "content": "مرحبا بالعالم - أنا أعمل في جوجل"}
                ],
            },
            timeout=60.0,
        )
        assert resp.status_code == 201

    def test_mixed_scripts(self, client):
        resp = client.post(
            "/turns",
            json={
                "session_id": "mixed-session",
                "user_id": "robust-user",
                "messages": [
                    {"role": "user", "content": "I study 日本語 at university. Très bien! Спасибо!"}
                ],
            },
            timeout=60.0,
        )
        assert resp.status_code == 201


class TestToolMessages:
    def test_tool_message_with_name(self, client):
        """Tool messages with name field should be accepted."""
        resp = client.post(
            "/turns",
            json={
                "session_id": "tool-session",
                "user_id": "robust-user",
                "messages": [
                    {"role": "user", "content": "What's the weather?"},
                    {"role": "tool", "name": "get_weather", "content": "72°F and sunny in SF"},
                    {"role": "assistant", "content": "It's 72°F and sunny in San Francisco!"},
                ],
            },
            timeout=60.0,
        )
        assert resp.status_code == 201


class TestNullableFields:
    def test_null_user_id_accepted(self, client):
        resp = client.post(
            "/turns",
            json={
                "session_id": "null-user-session",
                "user_id": None,
                "messages": [{"role": "user", "content": "Hello"}],
            },
            timeout=60.0,
        )
        assert resp.status_code == 201

    def test_missing_user_id_accepted(self, client):
        resp = client.post(
            "/turns",
            json={
                "session_id": "no-user-session",
                "messages": [{"role": "user", "content": "Hello"}],
            },
            timeout=60.0,
        )
        assert resp.status_code == 201

    def test_null_metadata_accepted(self, client):
        resp = client.post(
            "/turns",
            json={
                "session_id": "null-meta-session",
                "user_id": "robust-user",
                "messages": [{"role": "user", "content": "Hello"}],
                "metadata": None,
            },
            timeout=60.0,
        )
        assert resp.status_code == 201

    def test_empty_metadata_accepted(self, client):
        resp = client.post(
            "/turns",
            json={
                "session_id": "empty-meta-session",
                "user_id": "robust-user",
                "messages": [{"role": "user", "content": "Hello"}],
                "metadata": {},
            },
            timeout=60.0,
        )
        assert resp.status_code == 201

    def test_recall_with_null_user_id(self, client):
        resp = client.post(
            "/recall",
            json={
                "session_id": "null-recall",
                "user_id": None,
                "query": "anything",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["context"] == ""

    def test_timestamp_field_accepted(self, client):
        resp = client.post(
            "/turns",
            json={
                "session_id": "ts-session",
                "user_id": "robust-user",
                "messages": [{"role": "user", "content": "Hello"}],
                "timestamp": "2025-03-15T10:30:00Z",
            },
            timeout=60.0,
        )
        assert resp.status_code == 201


class TestColdSessions:
    def test_recall_unknown_user_returns_empty(self, client):
        resp = client.post(
            "/recall",
            json={
                "session_id": "cold-session",
                "user_id": "nonexistent-user-12345",
                "query": "anything",
            },
        )
        assert resp.status_code == 200
        data = resp.json()
        assert data["context"] == ""
        assert data["citations"] == []

    def test_search_unknown_user_returns_empty(self, client):
        resp = client.post(
            "/search",
            json={
                "user_id": "nonexistent-user-12345",
                "query": "anything",
            },
        )
        assert resp.status_code == 200
        assert resp.json()["results"] == []

    def test_memories_unknown_user_returns_empty(self, client):
        resp = client.get("/users/nonexistent-user-12345/memories")
        assert resp.status_code == 200
        assert resp.json()["memories"] == []
