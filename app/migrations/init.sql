-- ═══════════════════════════════════════════════════════════════════════════
-- Design Templates Backend — Initial Schema
-- PostgreSQL 16
-- ═══════════════════════════════════════════════════════════════════════════

-- Extensions
CREATE EXTENSION IF NOT EXISTS "uuid-ossp";
CREATE EXTENSION IF NOT EXISTS "pg_trgm";    -- trigram index for LIKE/ILIKE search

-- ─────────────────────────────────────────────────────────────────────────────
-- templates
-- ─────────────────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS templates (
    id                  UUID            PRIMARY KEY DEFAULT gen_random_uuid(),

    -- Source
    source              VARCHAR(50)     NOT NULL DEFAULT 'my_designs',
    -- my_designs | envato | freepik | telegram
    external_id         VARCHAR(500),

    -- Basic info
    title               VARCHAR(1000),
    description         TEXT,
    category            VARCHAR(255),
    subcategory         VARCHAR(255),
    tags                TEXT[]          NOT NULL DEFAULT '{}',
    author              VARCHAR(500),
    license_type        VARCHAR(255),

    -- Original file (relative to STORAGE_PATH)
    original_file_path  TEXT,
    original_file_size  BIGINT,
    original_file_type  VARCHAR(100),   -- psd | ai | pdf | svg | zip …

    -- Previews (relative paths)
    preview_path        TEXT,
    preview_paths       TEXT[]          NOT NULL DEFAULT '{}',

    -- AI Description (Gemma 3 12B via Ollama)
    ai_desc_status      VARCHAR(50)     NOT NULL DEFAULT 'pending',
    -- pending | processing | done | failed
    ai_description      JSONB,
    ai_processed_at     TIMESTAMPTZ,
    ai_error            TEXT,

    -- Qdrant vector point id
    qdrant_id           UUID,

    -- Source metadata
    source_url          TEXT,
    source_metadata     JSONB           NOT NULL DEFAULT '{}',

    -- Stats
    downloads_count     INTEGER         NOT NULL DEFAULT 0,

    created_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW(),
    updated_at          TIMESTAMPTZ     NOT NULL DEFAULT NOW()
);

-- ── Indexes ──────────────────────────────────────────────────────────────────

CREATE INDEX IF NOT EXISTS idx_tpl_source
    ON templates (source);

CREATE INDEX IF NOT EXISTS idx_tpl_ai_status
    ON templates (ai_desc_status);

CREATE INDEX IF NOT EXISTS idx_tpl_category
    ON templates (category);

CREATE INDEX IF NOT EXISTS idx_tpl_created
    ON templates (created_at DESC);

-- Deduplicate by source + external_id
CREATE UNIQUE INDEX IF NOT EXISTS idx_tpl_source_ext
    ON templates (source, external_id)
    WHERE external_id IS NOT NULL;

-- GIN index for array containment (@>) queries on tags
CREATE INDEX IF NOT EXISTS idx_tpl_tags_gin
    ON templates USING GIN (tags);

-- Trigram index for fuzzy title search
CREATE INDEX IF NOT EXISTS idx_tpl_title_trgm
    ON templates USING GIN (title gin_trgm_ops);

-- ─────────────────────────────────────────────────────────────────────────────
-- temp_links
-- ─────────────────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS temp_links (
    id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    template_id     UUID        NOT NULL
                                REFERENCES templates (id) ON DELETE CASCADE,
    token           VARCHAR(500) UNIQUE NOT NULL,
    expires_at      TIMESTAMPTZ NOT NULL,
    downloads_count INTEGER     NOT NULL DEFAULT 0,
    max_downloads   INTEGER,                        -- NULL = unlimited
    created_at      TIMESTAMPTZ NOT NULL DEFAULT NOW()
);

CREATE INDEX IF NOT EXISTS idx_tl_token
    ON temp_links (token);

CREATE INDEX IF NOT EXISTS idx_tl_expires
    ON temp_links (expires_at);

CREATE INDEX IF NOT EXISTS idx_tl_template
    ON temp_links (template_id);

-- ─────────────────────────────────────────────────────────────────────────────
-- parser_sessions
-- ─────────────────────────────────────────────────────────────────────────────

CREATE TABLE IF NOT EXISTS parser_sessions (
    id              UUID        PRIMARY KEY DEFAULT gen_random_uuid(),
    source          VARCHAR(100) NOT NULL,
    status          VARCHAR(50)  NOT NULL DEFAULT 'running',
    -- running | completed | failed | cancelled
    query_params    JSONB        NOT NULL DEFAULT '{}',
    found_count     INTEGER      NOT NULL DEFAULT 0,
    saved_count     INTEGER      NOT NULL DEFAULT 0,
    failed_count    INTEGER      NOT NULL DEFAULT 0,
    started_at      TIMESTAMPTZ  NOT NULL DEFAULT NOW(),
    finished_at     TIMESTAMPTZ,
    error           TEXT,
    metadata        JSONB        NOT NULL DEFAULT '{}'
);

CREATE INDEX IF NOT EXISTS idx_ps_source
    ON parser_sessions (source);

CREATE INDEX IF NOT EXISTS idx_ps_status
    ON parser_sessions (status);

CREATE INDEX IF NOT EXISTS idx_ps_started
    ON parser_sessions (started_at DESC);

-- ─────────────────────────────────────────────────────────────────────────────
-- Trigger: auto-update updated_at on templates
-- ─────────────────────────────────────────────────────────────────────────────

CREATE OR REPLACE FUNCTION fn_set_updated_at()
RETURNS TRIGGER LANGUAGE plpgsql AS $$
BEGIN
    NEW.updated_at = NOW();
    RETURN NEW;
END;
$$;

DROP TRIGGER IF EXISTS trg_templates_updated_at ON templates;
CREATE TRIGGER trg_templates_updated_at
    BEFORE UPDATE ON templates
    FOR EACH ROW
    EXECUTE FUNCTION fn_set_updated_at();

-- ─────────────────────────────────────────────────────────────────────────────
-- Useful views
-- ─────────────────────────────────────────────────────────────────────────────

-- Templates waiting for AI description
CREATE OR REPLACE VIEW v_ai_pending AS
SELECT id, source, title, preview_path, created_at
FROM   templates
WHERE  ai_desc_status IN ('pending', 'failed')
  AND  preview_path IS NOT NULL
ORDER BY created_at;

-- Per-source counts
CREATE OR REPLACE VIEW v_source_stats AS
SELECT
    source,
    COUNT(*)                                           AS total,
    COUNT(*) FILTER (WHERE ai_desc_status = 'done')   AS ai_done,
    COUNT(*) FILTER (WHERE ai_desc_status = 'pending') AS ai_pending,
    COUNT(*) FILTER (WHERE qdrant_id IS NOT NULL)      AS in_qdrant
FROM templates
GROUP BY source;
