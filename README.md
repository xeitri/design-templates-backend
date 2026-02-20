# Design Templates Backend

Modular backend for managing, parsing, describing, and searching design templates.

## Architecture

```
┌─────────────────────────────────────────────────────────────────┐
│                         FastAPI (Port 8000)                      │
├──────────────┬──────────────┬──────────────┬────────────────────┤
│  /templates  │   /parser    │   /search    │ /converter  /dl    │
│   CRUD +     │ Envato /     │  Qdrant      │ Preview    Temp    │
│   Upload     │ Freepik      │  Vector      │ Generate   Links   │
└──────┬───────┴──────┬───────┴──────┬───────┴──────┬────────────┘
       │              │              │              │
       ▼              ▼              ▼              ▼
  PostgreSQL     Parser        Qdrant DB       Local FS
  (templates,    Module        (768-dim        (storage/)
  temp_links,               vectors, AI
  parser_sessions)          descriptions)

                              ▲
                    AI Description Module
                    (Ollama Gemma 3 12B)
                              ▲
                    AI Worker Script (PC)
                    scripts/ai_worker.py
```

## Modules

| Module | Location | Description |
|--------|----------|-------------|
| **Converter** | `app/modules/converter/` | PDF→PNG, PSD→PNG, AI/EPS→PNG, SVG→PNG, ZIP |
| **Parser** | `app/modules/parser/` | Envato + Freepik API scrapers |
| **AI Description** | `app/modules/ai_description/` | Ollama Gemma 3 12B — returns JSON, saves nothing |
| **AI Worker** | `scripts/ai_worker.py` | Local PC script — batch-processes pending templates |

## Quick Start

### 1. Prerequisites

- Docker + Docker Compose
- [Ollama](https://ollama.ai) running locally with models pulled:
  ```bash
  ollama pull gemma3:12b
  ollama pull nomic-embed-text
  ```

### 2. Configure

```bash
cp .env.example .env
# Edit .env — set DB password, API keys, BASE_URL, etc.
```

### 3. Start services

```bash
docker compose up -d
```

API: http://localhost:8000
Swagger docs: http://localhost:8000/docs

### 4. Run AI Worker (local PC)

```bash
pip install -r requirements-worker.txt

# Run forever (processes all pending items)
python scripts/ai_worker.py

# Process 10 items then stop
python scripts/ai_worker.py --batch 10

# Only process my_designs
python scripts/ai_worker.py --source my_designs

# Also retry failed items
python scripts/ai_worker.py --retry-failed
```

Press `Ctrl+C` at any time — the current item resets to `pending` and will be retried next run.

## API Reference

### Templates

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/templates` | List templates (filter by source, category, ai_status) |
| `GET` | `/templates/{id}` | Get single template |
| `POST` | `/templates` | Create template record |
| `PATCH` | `/templates/{id}` | Update metadata |
| `DELETE` | `/templates/{id}` | Delete template + files |
| `POST` | `/templates/{id}/upload` | Upload original file (auto-generates preview) |
| `POST` | `/templates/{id}/generate-preview` | Re-run converter |

### Parser

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/parser/search` | Start background parse job |
| `GET` | `/parser/sessions` | List all parser sessions |
| `GET` | `/parser/sessions/{id}` | Get session status + stats |

### Search (Vector)

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/search` | Semantic search via Qdrant + Ollama embeddings |

### Storage

| Method | Endpoint | Description |
|--------|----------|-------------|
| `GET` | `/files/{path}` | Serve any stored file |
| `POST` | `/storage/links` | Create temporary download link |
| `GET` | `/dl/{token}` | Download via temp link |

### Converter

| Method | Endpoint | Description |
|--------|----------|-------------|
| `POST` | `/converter/preview` | Upload file → get PNG preview URLs |

## Database Schema

```
templates          — all design templates regardless of source
temp_links         — expiring download tokens
parser_sessions    — parser run tracking

Views:
  v_ai_pending     — templates waiting for AI description
  v_source_stats   — counts by source + AI status
```

## Storage Layout

```
storage/
  originals/   — original uploaded / downloaded files
  previews/    — generated PNG previews
  temp/        — scratch space for converter
```

## Flow: Adding My Designs

1. `POST /templates` — create record (source=my_designs)
2. `POST /templates/{id}/upload` — upload file, preview auto-generated
3. `ai_desc_status` = `pending`
4. Run `scripts/ai_worker.py` on local PC → description + Qdrant index

## Flow: Parser (Envato / Freepik)

1. `POST /parser/search` — start background job
2. Parser: finds → downloads previews → AI description → saves to DB + Qdrant
3. `GET /parser/sessions/{id}` — check progress

## Flow: Search

```
POST /search  {"query": "modern business presentation"}
→ embed query (nomic-embed-text via Ollama)
→ Qdrant cosine similarity search
→ fetch Template rows from PostgreSQL
→ return ranked results with score
```

## Docker Services

| Service | Port | Description |
|---------|------|-------------|
| `postgres` | 5432 | PostgreSQL 16 |
| `qdrant` | 6333 | Qdrant vector DB |
| `redis` | 6379 | Redis (caching) |
| `api` | 8000 | FastAPI backend |

Ollama runs on your host machine (not in Docker) — the API connects via `host.docker.internal`.
