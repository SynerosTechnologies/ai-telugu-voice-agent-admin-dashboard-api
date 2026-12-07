# Developer Handoff & Implementation Guide — Telugu Voice Agent Admin Dashboard API

This document describes the current API-level implementation, the PostgreSQL schema (`temple` schema), the tables that still need to be applied to the live database, and the remaining work across the backend, voice-agent RAG sync, and frontend UI.

---

## 1. Architecture Overview

This service (`ai-telugu-voice-agent-admin-dashboard-api`) is the FastAPI backend for the Admin Dashboard. It connects to the shared `temple_voice` PostgreSQL database (`temple` schema) created by the sibling repository (`ai-telugu-voice-agent`).

* **Analytics / Read-Only Endpoints** use `get_readonly_session()` (`app/db/session.py`), which enforces `SET SESSION CHARACTERISTICS AS TRANSACTION READ ONLY` and `SET TRANSACTION READ ONLY`.
* **Management / Write Endpoints** use `get_write_session()` (`app/db/session.py`) for `POST` and `PATCH` operations.
* **Department-Based RBAC:** Access control is organized around **Departments**. Each department owns a set of permissions (`department_permissions`), and each dashboard user belongs to **one** department and inherits **only that department's permissions**. Temple scoping is controlled by `departments.all_temples` and `user_temple_access`.

---

## 2. What Is Already Done (API Level)

### 2.1 Database Models & Auto-Initialization Scripts
* **ORM Models (`app/db/models.py`):** Mirrors the 8 existing core tables from `ai-telugu-voice-agent` and defines the 7 new RBAC and Knowledgebase tables in the `temple` schema.
* **Auto-Init & Seeding (`app/db/init_db.py`):**
  * `inspect_schema_tables()` checks `information_schema` / SQLAlchemy inspector for missing tables without modifying existing ones.
  * `ensure_tables_sync()` / `ensure_database_schema()` creates **only missing tables** (`checkfirst=True`), validates DDL privileges (`has_schema_privilege` / `has_database_privilege`), and idempotently seeds default departments and permissions (`ON CONFLICT DO NOTHING`).
  * `migrate_sqlite_users()` copies existing users and temple assignments from legacy `./data/auth.db` into `temple.dashboard_users` and `temple.user_temple_access` without overwriting existing PostgreSQL users.
* **Startup Hook (`app/main.py`):** Optionally runs `ensure_database_schema(settings)` on boot when `DB_AUTO_CREATE_TABLES=true`, and runs `bootstrap_users_pg(settings)` when `AUTH_BACKEND=postgres`.
* **CLI & SQL Scripts:**
  * `scripts/init_db.py` (`--check`, `--print-sql`, `--no-seed`, `--migrate-sqlite-users`)
  * `scripts/sql/001_ensure_tables.sql` (idempotent PostgreSQL DDL, default seeds, and role grants)

### 2.2 Authentication & Department RBAC
* **PostgreSQL RBAC Repository (`app/repositories/rbac.py`):** Manages permissions, departments, department-permission assignments, user CRUD, authentication (`scrypt` password hashing via `app/auth/security.py`), `last_login_at` tracking, and temple access mapping.
* **Auth Dependency & Session Cookies (`app/auth/rbac.py`, `app/routers/auth.py`):**
  * Signed HTTP-only cookie (`tva_session` by default, HMAC-SHA256).
  * Supports `AUTH_BACKEND=postgres` (default) and `AUTH_BACKEND=sqlite` (legacy fallback via `app/auth/store.py`).
  * Login IP rate limiting (`10` attempts / `300s`).
  * `super_admin` department is protected against deactivation and against losing `users:manage` or `departments:manage`.

### 2.3 Registered API Endpoints (26 Total)

| Area | Method & Path | Required Permission | Purpose |
|---|---|---|---|
| **Auth** | `POST /api/auth/login` | Public (rate-limited) | Authenticate & set session cookie |
| | `POST /api/auth/logout` | Public | Clear session cookie & site data |
| | `GET /api/auth/me` | Authenticated | Current user, department, permissions, temples |
| **Departments & Permissions** | `GET /api/permissions` | `departments:manage` or `users:manage` | List all available permission codes |
| | `GET /api/departments` | `departments:manage` or `users:manage` | List departments with permissions & user counts |
| | `GET /api/departments/{department_id}` | `departments:manage` or `users:manage` | Get single department details |
| | `POST /api/departments` | `departments:manage` | Create custom department + assign permissions |
| | `PATCH /api/departments/{department_id}` | `departments:manage` | Update department metadata, `active`, `all_temples`, or permissions |
| **Users** | `GET /api/users` | `users:manage` | List all dashboard users |
| | `GET /api/users/{user_id}` | `users:manage` | Get user details |
| | `POST /api/users` | `users:manage` | Create user assigned to a department & temples |
| | `PATCH /api/users/{user_id}` | `users:manage` | Update user profile, department, temples, password, or active flag |
| **Temples & Poojas** | `GET /api/temples` | `temples:read` | List temples (temple-scoped) |
| | `GET /api/temples/{temple_id}` | `temples:read` | Temple details + poojas (temple-scoped) |
| | `GET /api/temples/{temple_id}/poojas` | `temples:read` | List poojas for a temple (temple-scoped) |
| | `POST /api/temples` | `temples:write` + `all_temples` | Add a new temple |
| | `PATCH /api/temples/{temple_id}` | `temples:write` | Update temple fields or active flag (temple-scoped) |
| | `POST /api/temples/{temple_id}/poojas` | `poojas:write` | Add a new pooja/seva to a temple (temple-scoped) |
| | `PATCH /api/temples/{temple_id}/poojas/{pooja_id}` | `poojas:write` | Update pooja/seva details or price (temple-scoped) |
| **Knowledgebase** | `GET /api/knowledgebase` | `knowledgebase:read` | List knowledgebase documents (temple-scoped) |
| | `GET /api/knowledgebase/{document_id}` | `knowledgebase:read` | Get document metadata, `raw_markdown`, and entries |
| | `GET /api/knowledgebase/{document_id}/export` | `knowledgebase:read` | Download rendered `.md` file for `rag-ingest` |
| | `POST /api/knowledgebase` | `knowledgebase:write` | Create document from JSON (`entries` and/or `raw_markdown`) |
| | `POST /api/knowledgebase/import-markdown` | `knowledgebase:write` | Upload raw `.md` body (`text/markdown`) and parse sections |
| | `PATCH /api/knowledgebase/{document_id}` | `knowledgebase:write` | Update title, language, status (`draft`/`published`/`archived`), or `raw_markdown` |
| | `POST /api/knowledgebase/{document_id}/entries` | `knowledgebase:write` | Add a `##` section/entry and re-render `raw_markdown` |
| | `PATCH /api/knowledgebase/{document_id}/entries/{entry_id}` | `knowledgebase:write` | Update a section/entry, re-render `raw_markdown`, set `qdrant_synced=false` |
| **Analytics & Ops** | `GET /api/overview` | `overview:read` | KPI aggregates & daily call series (temple-scoped) |
| | `GET /api/calls` | `calls:read` | Filtered call logs with PII masking |
| | `GET /api/calls/{call_id}` | `transcripts:read` | Call detail + parsed transcript turns |
| | `GET /api/bookings` | `bookings:read` | Pooja bookings list with PII masking |
| | `GET /api/improvement/candidates` | `improvement:read` | Improvement candidates list |
| | `GET /api/improvement/candidates/{candidate_id}` | `improvement:read` | Candidate detail + audit events |
| | `GET /api/improvement/reviewers` | `improvement:read` | List improvement reviewers |
| | `GET /api/health` | Public (extra probes for `super_admin`) | DB read-only status + optional Qdrant/Gateway probes |

### 2.4 Knowledgebase Markdown Parser/Renderer
* `app/utils/knowledge_markdown.py` parses and renders Markdown matching `ai-telugu-voice-agent/services/rag-ingest/app/chunker.py`:
  * Frontmatter (`temple`, `slug`, `language`, `kind`)
  * `## Heading` sections
  * `~ ` spoken topic name
  * `> ` reviewed ready spoken answer
  * `? ` example caller questions
  * `Q: phrasing1 | phrasing2` / `A: answer` exact QA pairs
  * Body content

### 2.5 Test Suite Status
* `.\.venv\Scripts\python.exe -m pytest -v` passes **20/20 tests** across:
  * `tests/test_api.py`
  * `tests/test_admin_endpoints.py`
  * `tests/test_init_db.py`
  * `tests/test_utils.py`
  *(All DB sessions in tests are mocked; the live database has not been modified.)*

---

## 3. Database Schema Details (`temple` Schema)

### 3.1 Existing Core Tables (Already Managed by `ai-telugu-voice-agent` Alembic Migrations)
Do **not** alter these tables destructively; `scripts/sql/001_ensure_tables.sql` only includes them with `CREATE TABLE IF NOT EXISTS` for blank databases:

1. `temple.temples` — Temple catalogue (`id`, `slug`, `name`, `name_te`, `district`, `state`, `phone`, `active`, `created_at`)
2. `temple.poojas` — Sevas/poojas per temple (`id`, `temple_id`, `name`, `name_te`, `price_paise`, `duration_minutes`, `description`, `description_te`, `active`, `created_at`)
3. `temple.bookings` — Devotee bookings (`id`, `reference`, `caller_phone`, `temple_id`, `pooja_id`, `booking_date`, `status`, `price_paise`, `devotee_name`, `gotram`, `nakshatram`, `postal_address`, `attendance`, `notes`, `call_id`, `retention_until`, `created_at`, `updated_at`)
4. `temple.call_logs` — Call transcripts & outcomes (`id`, `call_id`, `room_name`, `caller_phone`, `transcript`, `turn_count`, `duration_seconds`, `outcome`, `booking_id`, `retention_until`, `improvement_consent`, `created_at`)
5. `temple.call_consents` — Pre-call consent flags keyed by `room_name`
6. `temple.reviewers` — Token-hashed reviewers for offline improvement triage (separate from dashboard users)
7. `temple.improvement_candidates` — Extracted improvement proposals (`queue`, `status`, `risk`, `evidence`, `proposal`, `approved_content`, `source_call_ids`)
8. `temple.improvement_events` — Append-only audit events for improvement candidates

### 3.2 New Tables to Be Created in the Live Database (7 Tables)

Full DDL is in [`scripts/sql/001_ensure_tables.sql`](../scripts/sql/001_ensure_tables.sql) and [`app/db/models.py`](../app/db/models.py).

#### 1. `temple.departments`
Defines user groups/departments and whether they can access all temples or only assigned ones.

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `id` | `BIGINT` | `GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY` | |
| `name` | `TEXT` | `NOT NULL UNIQUE` | Machine slug (e.g. `super_admin`, `temple_admin`, `knowledge_team`) |
| `display_name` | `TEXT` | `NOT NULL` | UI label |
| `description` | `TEXT` | Nullable | |
| `all_temples` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | `true` = unrestricted across all temples; `false` = uses `user_temple_access` |
| `is_system` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Protects built-in departments |
| `active` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` | Inactive department blocks login for its users |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

#### 2. `temple.permissions`
Master catalog of RBAC permission codes.

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `id` | `BIGINT` | `GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY` | |
| `code` | `TEXT` | `NOT NULL UNIQUE` | e.g. `temples:write`, `knowledgebase:write`, `departments:manage` |
| `resource` | `TEXT` | `NOT NULL` | Resource group (`overview`, `calls`, `temples`, `knowledgebase`, `users`, `departments`, etc.) |
| `action` | `TEXT` | `NOT NULL` | Action (`read`, `write`, `manage`, `unmask`) |
| `description` | `TEXT` | Nullable | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

*Index:* `ix_permissions_resource_action (resource, action)`

#### 3. `temple.department_permissions`
Join table mapping which permissions belong to each department.

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `department_id` | `BIGINT` | `NOT NULL REFERENCES temple.departments(id) ON DELETE CASCADE` | Composite PK `(department_id, permission_id)` |
| `permission_id` | `BIGINT` | `NOT NULL REFERENCES temple.permissions(id) ON DELETE CASCADE` | Composite PK `(department_id, permission_id)` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

#### 4. `temple.dashboard_users`
Admin dashboard user accounts.

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `id` | `BIGINT` | `GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY` | |
| `username` | `TEXT` | `NOT NULL UNIQUE`, `CHECK (length(username) >= 3)` | Stored lowercase |
| `display_name` | `TEXT` | `NOT NULL` | |
| `email` | `TEXT` | Nullable | |
| `password_hash` | `TEXT` | `NOT NULL` | `scrypt$...` salted hash |
| `department_id` | `BIGINT` | `NOT NULL REFERENCES temple.departments(id) ON DELETE RESTRICT` | Determines user's permissions |
| `active` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` | |
| `last_login_at` | `TIMESTAMPTZ` | Nullable | Updated on successful login |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

*Index:* `ix_dashboard_users_department_active (department_id, active)`

#### 5. `temple.user_temple_access`
Assigns specific temples to users whose department has `all_temples = false`.

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `user_id` | `BIGINT` | `NOT NULL REFERENCES temple.dashboard_users(id) ON DELETE CASCADE` | Composite PK `(user_id, temple_id)` |
| `temple_id` | `BIGINT` | `NOT NULL REFERENCES temple.temples(id) ON DELETE CASCADE` | Composite PK `(user_id, temple_id)` |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

*Index:* `ix_user_temple_access_temple_id (temple_id)`

#### 6. `temple.knowledge_documents`
Stores temple-specific or general knowledgebase documents.

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `id` | `BIGINT` | `GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY` | |
| `temple_id` | `BIGINT` | `REFERENCES temple.temples(id) ON DELETE CASCADE` | Nullable when `kind = 'general'` |
| `slug` | `TEXT` | `NOT NULL UNIQUE` | Matches temple slug for `kind = 'temple'` |
| `title` | `TEXT` | `NOT NULL` | |
| `kind` | `TEXT` | `NOT NULL DEFAULT 'temple'`, `CHECK (kind IN ('temple', 'general'))` | |
| `language` | `TEXT` | `NOT NULL DEFAULT 'te'` | |
| `source_path` | `TEXT` | Nullable | e.g. `temples/ainavilli-siddhi-vinayaka.md` |
| `raw_markdown` | `TEXT` | `NOT NULL DEFAULT ''` | Full `rag-ingest`-compatible Markdown |
| `status` | `TEXT` | `NOT NULL DEFAULT 'draft'`, `CHECK (status IN ('draft', 'published', 'archived'))` | Only `published` docs should sync to Qdrant |
| `version` | `INTEGER` | `NOT NULL DEFAULT 1`, `CHECK (version >= 1)` | Incremented on edits |
| `last_ingested_at` | `TIMESTAMPTZ` | Nullable | Populated by Qdrant sync job |
| `created_by` | `BIGINT` | `REFERENCES temple.dashboard_users(id) ON DELETE SET NULL` | |
| `updated_by` | `BIGINT` | `REFERENCES temple.dashboard_users(id) ON DELETE SET NULL` | |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

*Index:* `ix_knowledge_documents_temple_status (temple_id, status)`

#### 7. `temple.knowledge_entries`
Stores individual `##` sections within a knowledgebase document so UI forms can edit sevas/FAQs cleanly.

| Column | Type | Constraints / Default | Notes |
|---|---|---|---|
| `id` | `BIGINT` | `GENERATED BY DEFAULT AS IDENTITY PRIMARY KEY` | |
| `document_id` | `BIGINT` | `NOT NULL REFERENCES temple.knowledge_documents(id) ON DELETE CASCADE` | |
| `heading` | `TEXT` | `NOT NULL` | Section `##` heading |
| `topic` | `TEXT` | Nullable | `~ ` spoken topic |
| `ready_answer` | `TEXT` | Nullable | `> ` reviewed spoken answer |
| `example_asks` | `JSONB` | `NOT NULL DEFAULT '[]'::jsonb` | List of `? ` example questions |
| `qa_pairs` | `JSONB` | `NOT NULL DEFAULT '[]'::jsonb` | List of `{"q": [...], "a": "..."}` |
| `content` | `TEXT` | `NOT NULL DEFAULT ''` | Section body text |
| `sort_order` | `INTEGER` | `NOT NULL DEFAULT 0` | Display/render order |
| `active` | `BOOLEAN` | `NOT NULL DEFAULT TRUE` | |
| `qdrant_synced` | `BOOLEAN` | `NOT NULL DEFAULT FALSE` | Reset to `false` on every edit |
| `created_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |
| `updated_at` | `TIMESTAMPTZ` | `NOT NULL DEFAULT now()` | |

*Index:* `ix_knowledge_entries_document_order (document_id, sort_order)`

### 3.3 Seeded Default Data
* **Departments:**
  * `super_admin` (`all_temples = TRUE`, `is_system = TRUE`) → all 13 permissions
  * `temple_admin` (`all_temples = FALSE`, `is_system = TRUE`) → `overview:read`, `calls:read`, `transcripts:read`, `temples:read`, `bookings:read`, `knowledgebase:read`
* **Permissions (13):** `overview:read`, `calls:read`, `transcripts:read`, `temples:read`, `temples:write`, `poojas:write`, `knowledgebase:read`, `knowledgebase:write`, `bookings:read`, `improvement:read`, `pii:unmask`, `users:manage`, `departments:manage`.

---

## 4. What Is Still Pending & How to Build/Execute It

### Task 1: Apply Schema Creation & Role Grants to Live PostgreSQL
**Why pending:** The live database has not been altered yet. Also, in `ai-telugu-voice-agent/infra/postgres/init/roles.sql.in`, `temple_editor` (used by `.env`'s `PG_USER`) only has `SELECT, INSERT, UPDATE` (no `CREATE` and no `DELETE`), whereas `RbacRepository.update_department()` and `RbacRepository.update_user()` delete and re-insert rows in `department_permissions` and `user_temple_access`.

**How to do it:**
1. Start the SSH tunnel to PostgreSQL (e.g. `127.0.0.1:15432`).
2. Run [`scripts/sql/001_ensure_tables.sql`](../scripts/sql/001_ensure_tables.sql) as `temple_migrator` (or `postgres`):
   * Creates only missing tables (`CREATE TABLE IF NOT EXISTS`).
   * Seeds `departments`, `permissions`, and `department_permissions`.
   * Grants `SELECT, INSERT, UPDATE` to `temple_app`/`temple_editor`, `SELECT` to `temple_readonly`, and `DELETE` on `temple.department_permissions`, `temple.user_temple_access`, `temple.knowledge_entries` to `temple_editor`.
3. Optionally migrate existing local SQLite users (`./data/auth.db`) into PostgreSQL:
   ```powershell
   .\.venv\Scripts\python.exe -m scripts.init_db --check
   .\.venv\Scripts\python.exe -m scripts.init_db --migrate-sqlite-users
   ```
   *(Make sure `PG_MIGRATOR_USER` and `PG_MIGRATOR_PASSWORD` are set in `.env` if you want `scripts/init_db.py` to handle DDL.)*

---

### Task 2: Update Environment Configuration (`.env`)
Add/verify the new keys documented in [`.env.example`](../.env.example):
* `AUTH_BACKEND=postgres` (default in `app/config.py`; set to `sqlite` only as a temporary fallback before Task 1 is applied).
* `PG_MIGRATOR_USER=` and `PG_MIGRATOR_PASSWORD=` (DDL-capable credentials if using `scripts/init_db.py` or startup auto-creation).
* `DB_AUTO_CREATE_TABLES=false` (set to `true` only when `PG_MIGRATOR_USER` is configured and you want automatic missing-table checks at startup).

---

### Task 3: Knowledgebase → Qdrant Sync Pipeline (in `ai-telugu-voice-agent`)
**Why pending:** Creating or publishing a knowledgebase document in this dashboard API saves it to PostgreSQL (`temple.knowledge_documents` / `temple.knowledge_entries`) and allows `.md` export (`GET /api/knowledgebase/{id}/export`). However, **the live voice agent queries Qdrant (`temple_knowledge` and `temple_knowledge_qa`), not PostgreSQL**.

**How to build it:**
Recommended approach (keeps heavy `torch` / `sentence-transformers` / `intfloat/multilingual-e5-large` dependencies out of this lightweight dashboard API):
1. **Extend `ai-telugu-voice-agent/services/rag-ingest`:**
   * Add a `--from-postgres` (or `--sync-db`) mode to `services/rag-ingest/ingest.py`.
   * Query `temple.knowledge_documents` where `status = 'published'` (join `temple.temples` where `active = true` for `kind = 'temple'`).
   * Pass `raw_markdown` through the existing `chunk_document()`, `Embedder` (`intfloat/multilingual-e5-large`), and `QdrantStore` (`upsert()` + `replace_qa()` + `delete_missing_sources()`).
   * After successful Qdrant upsert, update `temple.knowledge_entries SET qdrant_synced = true` and `temple.knowledge_documents SET last_ingested_at = now()`.
   * Regenerate `STT_INITIAL_PROMPT` (`--export-vocabulary`) when new temple/seva terms are added.
2. **Optional Trigger Endpoint:**
   * Expose an internal trigger (e.g., `POST /api/knowledgebase/{document_id}/sync` in this dashboard API calling an internal endpoint on the voice-agent host, or running a scheduled/webhook ingest job on publish).
3. **Temple Aliases & Call Attribution:**
   * For new temples, check `_TEMPLE_ALIASES` in `app/repositories/dashboard.py` (add Telugu/transliterated aliases if callers spell the temple name differently) and check `TempleResolver` in `ai-telugu-voice-agent/services/agent`.

---

### Task 4: Frontend Dashboard UI Updates
**Why pending:** The frontend (`CORS_ORIGINS`, default `http://localhost:5173`) needs UI screens wired to the new backend endpoints:
1. **Auth & Navigation Gating:**
   * Read `permissions`, `department_name`, `all_temples`, and `temple_slugs` from `POST /api/auth/login` and `GET /api/auth/me`.
   * Show/hide sidebar items and action buttons based on `permissions` (`temples:write`, `poojas:write`, `knowledgebase:read`, `knowledgebase:write`, `users:manage`, `departments:manage`).
2. **Departments & Permissions Page:**
   * List permissions (`GET /api/permissions`) as grouped checkboxes by `resource`.
   * List/create/edit departments (`GET/POST/PATCH /api/departments`) with `all_temples` toggle and permission checkboxes.
3. **Users Management Page:**
   * Replace hardcoded `super_admin` / `temple_admin` role dropdown with a dynamic **Department** selector (`GET /api/departments`).
   * Show temple multi-select (`GET /api/temples`) only when the chosen department has `all_temples === false`.
4. **Temples & Poojas Pages:**
   * Add "New Temple" modal/form (`POST /api/temples`) for users with `temples:write` and `all_temples`.
   * Add "Edit Temple" (`PATCH /api/temples/{id}`), "Add Pooja" (`POST /api/temples/{id}/poojas`), and "Edit Pooja" (`PATCH /api/temples/{id}/poojas/{pooja_id}`).
5. **Knowledgebase Page:**
   * List documents (`GET /api/knowledgebase`), filter by temple/status.
   * Support **Create / Import `.md`** (`POST /api/knowledgebase` or `POST /api/knowledgebase/import-markdown`) and **Section Editor** (`POST/PATCH /api/knowledgebase/{id}/entries`) with fields for `heading`, `topic` (`~`), `ready_answer` (`>`), `example_asks` (`?`), `qa_pairs` (`Q:/A:`), and `content`.
   * Show `unsynced_entry_count` / `last_ingested_at` badge and an **Export `.md`** download button (`GET /api/knowledgebase/{id}/export`).

---

### Task 5: Optional Future API Enhancements
Not required for the current scope, but likely needed as dashboard operations grow:
* **Booking Status Management:** `PATCH /api/bookings/{booking_id}` (e.g., `pending` → `confirmed` / `cancelled` / `completed`) with audit logging.
* **Improvement Review Actions:** Proxy or implement candidate review decisions (`approve` / `reject` / `edit`) currently owned by `ai-telugu-voice-agent/services/api-gateway`.
* **Repository Hygiene:** Add a root `README.md` with quickstart instructions before pushing to GitHub.

---

## 5. Verification Checklist for Developers

1. **Run unit tests (no live DB required):**
   ```powershell
   .\.venv\Scripts\python.exe -m pytest -v
   ```
2. **Inspect generated DDL without touching DB:**
   ```powershell
   .\.venv\Scripts\python.exe -m scripts.init_db --print-sql
   ```
3. **Check live DB schema differences (read-only):**
   ```powershell
   .\.venv\Scripts\python.exe -m scripts.init_db --check
   ```
4. **Start local API server:**
   ```powershell
   .\.venv\Scripts\python.exe run.py
   ```
   Open Swagger UI at `http://127.0.0.1:8010/docs` to test all 26 endpoints interactively.
