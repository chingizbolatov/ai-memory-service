-- Enable extensions
CREATE EXTENSION IF NOT EXISTS vector;
CREATE EXTENSION IF NOT EXISTS pg_trgm;

-- Raw conversation turns
CREATE TABLE IF NOT EXISTS turns (
    id          UUID PRIMARY KEY,
    session_id  TEXT NOT NULL,
    user_id     TEXT NOT NULL,
    messages    JSONB NOT NULL,
    metadata    JSONB DEFAULT '{}',
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_turns_session ON turns (session_id);
CREATE INDEX IF NOT EXISTS idx_turns_user    ON turns (user_id);
CREATE INDEX IF NOT EXISTS idx_turns_created ON turns (user_id, created_at DESC);

-- Structured extracted memories
CREATE TABLE IF NOT EXISTS memories (
    id          UUID PRIMARY KEY,
    user_id     TEXT NOT NULL,
    session_id  TEXT NOT NULL,
    scope       TEXT NOT NULL CHECK (scope IN ('user', 'session')),
    type        TEXT NOT NULL CHECK (type IN ('fact', 'preference', 'opinion', 'event', 'correction')),
    subject     TEXT NOT NULL,
    predicate   TEXT NOT NULL,
    value       TEXT NOT NULL,
    confidence  REAL NOT NULL CHECK (confidence >= 0.0 AND confidence <= 1.0),
    evidence    TEXT NOT NULL,
    embedding   vector(1536),
    tsv         tsvector,
    source_turn UUID NOT NULL REFERENCES turns(id) ON DELETE CASCADE,
    supersedes  UUID REFERENCES memories(id),
    active      BOOLEAN NOT NULL DEFAULT true,
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now(),
    updated_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_memories_user_active ON memories (user_id, active);
CREATE INDEX IF NOT EXISTS idx_memories_session     ON memories (session_id);
CREATE INDEX IF NOT EXISTS idx_memories_tsv         ON memories USING gin (tsv);

-- HNSW index for vector similarity search (works on empty tables unlike IVFFlat)
CREATE INDEX IF NOT EXISTS idx_memories_embedding
    ON memories USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);

-- Memory relationship graph: connects co-occurring and related memories
CREATE TABLE IF NOT EXISTS memory_links (
    id          UUID PRIMARY KEY DEFAULT gen_random_uuid(),
    source_id   UUID NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    target_id   UUID NOT NULL REFERENCES memories(id) ON DELETE CASCADE,
    link_type   TEXT NOT NULL CHECK (link_type IN ('same_turn', 'same_topic', 'temporal')),
    strength    REAL NOT NULL DEFAULT 1.0 CHECK (strength >= 0.0 AND strength <= 1.0),
    created_at  TIMESTAMPTZ NOT NULL DEFAULT now()
);

CREATE INDEX IF NOT EXISTS idx_memory_links_source ON memory_links (source_id);
CREATE INDEX IF NOT EXISTS idx_memory_links_target ON memory_links (target_id);
CREATE UNIQUE INDEX IF NOT EXISTS idx_memory_links_pair ON memory_links (source_id, target_id, link_type);
