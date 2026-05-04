-- HNSW index for vector similarity search.
-- HNSW works on empty tables (unlike IVFFlat) and provides better recall.
CREATE INDEX IF NOT EXISTS idx_memories_embedding
    ON memories USING hnsw (embedding vector_cosine_ops)
    WITH (m = 16, ef_construction = 64);
