# Memory Service

A memory service for AI agents. Extracts, stores, and retrieves structured memories from conversations with full fact evolution (supersession) support.

> Detailed architecture, tradeoffs, and design decisions will be documented here after v1+.

## Quick Start

```bash
# Boot (Postgres + app on :8080)
docker compose up -d --build

# Health check
curl http://localhost:8080/health

# Run tests
docker compose exec app pytest -x tests/

# Run eval
docker compose exec app python tests/eval.py
```

## API

| Method | Path | Status | Description |
|--------|------|--------|-------------|
| GET | /health | 200 | Liveness check |
| POST | /turns | 201 | Ingest conversation turn |
| POST | /recall | 200 | Retrieve relevant context |
| POST | /search | 200 | Structured memory search |
| GET | /users/{id}/memories | 200 | List user's memories |
| DELETE | /sessions/{id} | 204 | Delete session data |
| DELETE | /users/{id} | 204 | Delete user data |

## Stack

- Python 3.12, FastAPI, uvicorn
- PostgreSQL 16 + pgvector + tsvector
- OpenAI text-embedding-3-small (embeddings)
- Anthropic claude-haiku-4-5 (extraction + reranking)

## Environment Variables

See `.env.example` for required configuration.
