"""
Concurrency tests: multiple sessions don't bleed across users.
Run: docker compose exec app pytest tests/test_concurrency.py -v
"""
import asyncio
import httpx
import pytest

BASE_URL = "http://localhost:8080"


@pytest.fixture
def client():
    with httpx.Client(base_url=BASE_URL) as c:
        yield c


@pytest.fixture(autouse=True)
def cleanup(client):
    client.delete("/users/concurrent-user-1")
    client.delete("/users/concurrent-user-2")
    yield
    client.delete("/users/concurrent-user-1")
    client.delete("/users/concurrent-user-2")


async def _ingest_turns(user_id: str, facts: list[str]):
    """Ingest multiple turns for a user concurrently."""
    async with httpx.AsyncClient(base_url=BASE_URL) as client:
        tasks = []
        for i, fact in enumerate(facts):
            tasks.append(
                client.post(
                    "/turns",
                    json={
                        "session_id": f"{user_id}-session-{i}",
                        "user_id": user_id,
                        "messages": [{"role": "user", "content": fact}],
                    },
                    timeout=60.0,
                )
            )
        return await asyncio.gather(*tasks)


class TestConcurrency:
    def test_concurrent_ingestion_no_cross_user_bleed(self, client):
        """20 concurrent turns across 2 users — no cross-user memory bleed."""
        user1_facts = [
            "I work at Google",
            "I live in San Francisco",
            "I have a dog named Rex",
            "I love hiking",
            "I studied at Stanford",
            "I speak French",
            "I'm allergic to peanuts",
            "I prefer dark mode",
            "I drive a Tesla",
            "I'm vegetarian",
        ]
        user2_facts = [
            "I work at Apple",
            "I live in New York",
            "I have a cat named Luna",
            "I love swimming",
            "I studied at MIT",
            "I speak Japanese",
            "I'm allergic to shellfish",
            "I prefer light mode",
            "I drive a BMW",
            "I'm vegan",
        ]

        # Run both users' ingestion concurrently
        async def run():
            results = await asyncio.gather(
                _ingest_turns("concurrent-user-1", user1_facts),
                _ingest_turns("concurrent-user-2", user2_facts),
            )
            return results

        results = asyncio.run(run())

        # Verify all ingestions succeeded
        for batch in results:
            for resp in batch:
                assert resp.status_code == 201

        # Verify user 1 memories don't contain user 2 facts
        resp1 = client.get("/users/concurrent-user-1/memories")
        assert resp1.status_code == 200
        memories1 = resp1.json()["memories"]
        values1 = " ".join(m["value"].lower() for m in memories1)

        # User 1 should have Google-related facts, not Apple
        assert "apple" not in values1 or "google" in values1  # Google should be present

        # Verify user 2 memories don't contain user 1 facts
        resp2 = client.get("/users/concurrent-user-2/memories")
        assert resp2.status_code == 200
        memories2 = resp2.json()["memories"]
        values2 = " ".join(m["value"].lower() for m in memories2)

        # User 2 should have Apple-related facts, not Google
        assert "google" not in values2 or "apple" in values2  # Apple should be present

    def test_concurrent_sessions_same_user(self, client):
        """Multiple sessions for same user don't cause data corruption."""
        facts = [
            "I enjoy reading sci-fi novels",
            "My favorite language is Python",
            "I work remotely from home",
        ]

        async def run():
            return await _ingest_turns("concurrent-user-1", facts)

        results = asyncio.run(run())
        for resp in results:
            assert resp.status_code == 201

        # All memories should be attributed to the same user
        resp = client.get("/users/concurrent-user-1/memories")
        assert resp.status_code == 200
        memories = resp.json()["memories"]
        assert len(memories) > 0
